"""Chat model factory: Azure OpenAI (production) or a local fallback (USE_MOCKS=true).

Local fallback order: LOCAL_LLM_BASE_URL (any OpenAI-compatible server such as Ollama) or, when unset,
the deterministic HeuristicChatModel so the whole system runs offline and reproducibly.
"""
from __future__ import annotations

import json
import re
import threading
from contextvars import ContextVar
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from common.config import get_settings

DATA_RE = re.compile(r"<data>(.*)</data>", re.DOTALL)


usage_scope: ContextVar[dict | None] = ContextVar("usage_scope", default=None)
token_budget: ContextVar[int | None] = ContextVar("token_budget", default=None)


class TokenBudgetExceeded(RuntimeError):
    """The scan's token budget is used up; callers fall back to deterministic results (fail safe)."""


def new_usage_scope(budget: int | None = None) -> dict:
    """Start a per-task usage counter (A2A task / scan) visible to LLM callbacks in this context.
    `budget` = tokens this task may still spend (remaining part of MAX_TOKENS_PER_SCAN), None = unlimited."""
    scope = {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    usage_scope.set(scope)
    token_budget.set(budget)
    return scope


def check_budget(value: Any = None) -> Any:
    """Raise before an LLM call once the task's share of the scan budget is spent."""
    budget, scope = token_budget.get(), usage_scope.get()
    if budget is not None and (budget <= 0 or (scope is not None and scope["total_tokens"] >= budget)):
        raise TokenBudgetExceeded(f"per-scan token budget exhausted ({budget} tokens available to this task)")
    return value


class UsageTracker(BaseCallbackHandler):
    """Collects token usage across all LLM calls (exported to telemetry), plus the current usage scope."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def on_llm_end(self, response, **kwargs: Any) -> None:  # noqa: ANN001
        usage = (response.llm_output or {}).get("token_usage") or {}
        if not usage:
            for gens in response.generations:
                for g in gens:
                    meta = getattr(getattr(g, "message", None), "usage_metadata", None) or {}
                    usage = {"prompt_tokens": meta.get("input_tokens", 0),
                             "completion_tokens": meta.get("output_tokens", 0)}
        with self.lock:
            self.calls += 1
            self.prompt_tokens += int(usage.get("prompt_tokens", 0) or 0)
            self.completion_tokens += int(usage.get("completion_tokens", 0) or 0)
            scope = usage_scope.get()
            if scope is not None:
                p, q = int(usage.get("prompt_tokens", 0) or 0), int(usage.get("completion_tokens", 0) or 0)
                scope["llm_calls"] += 1
                scope["prompt_tokens"] += p
                scope["completion_tokens"] += q
                scope["total_tokens"] += p + q

    def snapshot(self) -> dict[str, int]:
        with self.lock:
            return {"llm_calls": self.calls, "prompt_tokens": self.prompt_tokens,
                    "completion_tokens": self.completion_tokens,
                    "total_tokens": self.prompt_tokens + self.completion_tokens}


usage_tracker = UsageTracker()


def _messages_from(inp: Any) -> list[BaseMessage]:
    if hasattr(inp, "to_messages"):
        return inp.to_messages()
    if isinstance(inp, str):
        return [HumanMessage(content=inp)]
    return list(inp)


def extract_data(messages: list[BaseMessage]) -> dict:
    for m in reversed(messages):
        content = m.content if isinstance(m.content, str) else json.dumps(m.content)
        match = DATA_RE.search(content)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                return {}
    return {}


class HeuristicChatModel(BaseChatModel):
    """Deterministic offline 'LLM' implementing the same structured-output contract as the real model."""

    @property
    def _llm_type(self) -> str:
        return "heuristic-mock"

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any) -> ChatResult:  # noqa: ANN001
        from common import mock_llm

        text = mock_llm.free_text(extract_data(messages), messages)
        msg = AIMessage(content=text, usage_metadata={"input_tokens": 0, "output_tokens": 0, "total_tokens": 0})
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def with_structured_output(self, schema, *, include_raw: bool = False, **kwargs: Any) -> Runnable:  # noqa: ANN001
        from common import mock_llm

        handler = mock_llm.HANDLERS[schema.__name__]

        def run(inp: Any) -> BaseModel:
            usage_tracker.calls += 1
            return schema.model_validate(handler(extract_data(_messages_from(inp))))

        return RunnableLambda(run)


_model_lock = threading.Lock()
_model: BaseChatModel | None = None


def get_chat_model() -> BaseChatModel:
    global _model
    with _model_lock:
        if _model is not None:
            return _model
        s = get_settings()
        if not s.use_mocks:
            from langchain_openai import AzureChatOpenAI

            from common.azure_auth import aoai_auth_kwargs

            kwargs: dict[str, Any] = {}
            if is_reasoning_model(s.chat_model):
                kwargs["reasoning_effort"] = s.reasoning_effort  # gpt-5/o-series: no temperature parameter
            else:
                kwargs["temperature"] = 0
            _model = AzureChatOpenAI(
                azure_endpoint=s.aoai_endpoint,
                azure_deployment=s.chat_deployment,
                model=s.chat_model or None,
                api_version=s.aoai_api_version,
                max_retries=6,  # exponential backoff on 429/5xx
                timeout=180,
                callbacks=[usage_tracker],
                **kwargs,
                **aoai_auth_kwargs(),
            )
        elif s.local_llm_base_url:
            from langchain_openai import ChatOpenAI

            _model = ChatOpenAI(base_url=s.local_llm_base_url, model=s.local_llm_model, api_key="local",
                                temperature=0, max_retries=2, timeout=300, callbacks=[usage_tracker])
        else:
            _model = HeuristicChatModel()
        return _model


def is_reasoning_model(name: str) -> bool:
    n = (name or "").lower()
    return n.startswith(("gpt-5", "o1", "o3", "o4"))


def reset_chat_model() -> None:
    global _model
    with _model_lock:
        _model = None


def structured(llm: BaseChatModel, schema: type[BaseModel]) -> Runnable:
    """Enforce structured output (function calling works on Azure OpenAI and most local servers)."""
    guard = RunnableLambda(check_budget)  # per-scan token budget (cost control)
    if isinstance(llm, HeuristicChatModel):
        return guard | llm.with_structured_output(schema)
    return guard | llm.with_structured_output(schema, method="function_calling")


def data_block(payload: dict) -> str:
    """Wrap untrusted data so prompts keep instructions and data separate."""
    return "<data>" + json.dumps(payload, ensure_ascii=False, default=str) + "</data>"


def model_name() -> str:
    s = get_settings()
    if not s.use_mocks:
        return f"azure-openai:{s.chat_model or s.chat_deployment} (deployment {s.chat_deployment})"
    if s.local_llm_base_url:
        return f"local:{s.local_llm_model}"
    return "heuristic-mock"
