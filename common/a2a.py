"""A2A (Agent-to-Agent) layer shared by every agent service and the Orchestrator (guide Phase 9).

Server side: `create_a2a_app` wraps a dict of async skill handlers in a FastAPI app built with the official
A2A Python SDK (a2a-sdk 1.x): it publishes an agent card at /.well-known/agent-card.json (name, description,
skills, endpoint, bearer authentication), accepts A2A tasks over JSON-RPC at "/", and exposes /health.
Every task carries a JSON data part {"skill", "input", "scan_id"}; the result is returned as a data artifact.

Client side: `call_agent` discovers the card, sends a task and waits for its terminal state, with a timeout
and one retry. When the agent's `<AGENT>_A2A_URL` is empty (tests, CLI, USE_MOCKS without compose) the same
skill handler is called in-process, so behaviour is identical in both modes. Every hop is recorded in a trace
(agent, skill, task id, scan id, duration, status) through `trace_sink`.
"""
from __future__ import annotations

import asyncio
import importlib
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from common.config import get_settings
from common.logging import correlation_id, get_logger, log

logger = get_logger("cg.a2a")
logging.getLogger("a2a").setLevel(logging.WARNING)  # SDK loggers (card resolver is chatty)
logging.getLogger("httpx").setLevel(logging.WARNING)

SkillFn = Callable[[dict], Awaitable[dict]]

# agent name -> (settings attribute holding its URL, module with SKILLS/CARD)
AGENTS: dict[str, tuple[str, str]] = {
    "scanner": ("scanner_a2a_url", "services.scanner_agent.skills"),
    "validator": ("validator_a2a_url", "services.validator_agent.skills"),
    "report": ("report_a2a_url", "services.report_agent.skills"),
    "report-validator": ("report_validator_a2a_url", "services.report_validator_agent.skills"),
    "pr-gate": ("prgate_a2a_url", "services.pr_gate_agent.skills"),
}


@dataclass
class SkillSpec:
    id: str
    name: str
    description: str
    handler: SkillFn
    tags: list[str] = field(default_factory=list)


@dataclass
class AgentSpec:
    name: str
    description: str
    skills: dict[str, SkillSpec]
    version: str = "1.0.0"


class A2ACallError(RuntimeError):
    pass


# --------------------------------------------------------------------------- JSON helpers
def _jsonable(obj: Any) -> Any:
    """protobuf Value stores numbers as doubles: turn integral floats back into ints."""
    if isinstance(obj, float) and obj.is_integer():
        return int(obj)
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_jsonable(v) for v in obj]
    return obj


def to_payload(obj: Any) -> Any:
    """Pydantic models / nested structures -> plain JSON types."""
    from pydantic import BaseModel

    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if isinstance(obj, dict):
        return {k: to_payload(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [to_payload(v) for v in obj]
    return obj


# --------------------------------------------------------------------------- agent card
def build_agent_card(spec: AgentSpec, url: str):
    from a2a.types import (
        AgentCapabilities,
        AgentCard,
        AgentInterface,
        AgentProvider,
        AgentSkill,
        HTTPAuthSecurityScheme,
        SecurityRequirement,
        SecurityScheme,
    )

    card = AgentCard(
        name=spec.name,
        description=spec.description,
        version=spec.version,
        provider=AgentProvider(organization="CodeGuardian AI", url="https://github.com/codeguardian-ai"),
        supported_interfaces=[AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="1.0")],
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        skills=[AgentSkill(id=s.id, name=s.name, description=s.description, tags=s.tags or [s.id],
                           input_modes=["application/json"], output_modes=["application/json"])
                for s in spec.skills.values()],
    )
    card.security_schemes["bearer"].CopyFrom(SecurityScheme(http_auth_security_scheme=HTTPAuthSecurityScheme(
        scheme="bearer", description="Internal token (INTERNAL_TOKEN from Key Vault); only the Orchestrator holds it")))
    req = SecurityRequirement()
    req.schemes["bearer"].SetInParent()
    card.security_requirements.append(req)
    return card


def card_to_dict(card) -> dict:  # noqa: ANN001
    from google.protobuf.json_format import MessageToDict

    return MessageToDict(card, preserving_proto_field_name=False)


# --------------------------------------------------------------------------- server
def _executor(spec: AgentSpec):
    from a2a.helpers import get_data_parts, new_data_part, new_task_from_user_message, new_text_message
    from a2a.server.agent_execution import AgentExecutor
    from a2a.server.tasks import TaskUpdater

    class SkillExecutor(AgentExecutor):
        async def execute(self, context, event_queue) -> None:  # noqa: ANN001
            msg = context.message
            task = context.current_task or new_task_from_user_message(msg)
            if not context.current_task:
                await event_queue.enqueue_event(task)
            updater = TaskUpdater(event_queue, task.id, task.context_id)
            data = next(iter(get_data_parts(msg.parts)), None) or {}
            data = _jsonable(data)
            skill = spec.skills.get(data.get("skill", ""))
            correlation_id.set(data.get("scan_id") or task.id)
            if not skill:
                await updater.failed(new_text_message(f"unknown skill {data.get('skill')!r}", task_id=task.id,
                                                      context_id=task.context_id))
                return
            await updater.start_work()
            t0 = time.time()
            try:
                from common.llm import new_usage_scope

                scope = new_usage_scope(data.get("token_budget"))
                result = to_payload(await skill.handler(data.get("input") or {}))
                if isinstance(result, dict):
                    result["_usage"] = dict(scope)
                await updater.add_artifact([new_data_part(result)], name=skill.id)
                await updater.complete()
                log(logger, "a2a task completed", agent=spec.name, skill=skill.id, task_id=task.id,
                    duration_s=round(time.time() - t0, 2))
            except Exception as exc:
                log(logger, "a2a task failed", agent=spec.name, skill=skill.id, task_id=task.id, error=str(exc))
                await updater.failed(new_text_message(f"{type(exc).__name__}: {exc}"[:2000], task_id=task.id,
                                                      context_id=task.context_id))

        async def cancel(self, context, event_queue) -> None:  # noqa: ANN001
            from a2a.server.tasks import TaskUpdater as _TU

            await _TU(event_queue, context.task_id, context.context_id).cancel()

    return SkillExecutor()


def create_a2a_app(spec: AgentSpec, public_url: str | None = None):
    """FastAPI app: agent card (public), JSON-RPC A2A endpoint (bearer-protected), /health."""
    from a2a.server.request_handlers import DefaultRequestHandler
    from a2a.server.routes import add_a2a_routes_to_fastapi, create_agent_card_routes, create_jsonrpc_routes
    from a2a.server.tasks import InMemoryTaskStore
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from starlette.middleware.base import BaseHTTPMiddleware

    s = get_settings()
    url = public_url or f"http://{spec.name}:{s.mcp_port}/"
    card = build_agent_card(spec, url)
    handler = DefaultRequestHandler(agent_executor=_executor(spec), task_store=InMemoryTaskStore(), agent_card=card)
    app = FastAPI(title=spec.name, description=spec.description, version=spec.version)
    from common.telemetry import configure, instrument_app

    configure(spec.name)  # App Insights cloud role / Jaeger service = agent name
    instrument_app(app, excluded_urls="health,agent-card")  # continues the orchestrator's trace (traceparent)

    class BearerAuth(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):  # noqa: ANN001
            token = get_settings().secret("INTERNAL_TOKEN")
            open_path = request.url.path in ("/health", "/.well-known/agent-card.json", "/docs", "/openapi.json")
            if token and not open_path and request.headers.get("authorization", "") != f"Bearer {token}":
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            return await call_next(request)

    app.add_middleware(BearerAuth)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "agent": spec.name, "skills": sorted(spec.skills)}

    add_a2a_routes_to_fastapi(app, agent_card_routes=create_agent_card_routes(card),
                              jsonrpc_routes=create_jsonrpc_routes(handler, rpc_url="/"))
    return app


def run_agent(spec: AgentSpec) -> None:
    import os

    import uvicorn

    s = get_settings()
    port = int(os.environ.get("A2A_PORT", s.mcp_port))
    public = os.environ.get("A2A_PUBLIC_URL") or f"http://{os.environ.get('HOSTNAME_ALIAS', spec.name)}:{port}/"
    uvicorn.run(create_a2a_app(spec, public), host=s.mcp_host, port=port, log_level="warning")


# --------------------------------------------------------------------------- client
TraceSink = Callable[[dict], None]
trace_sink: ContextVar[TraceSink | None] = ContextVar("a2a_trace_sink", default=None)
# per-scan token budget shared by all hops of one scan (mutable dict, so parallel fan-out groups share it)
scan_budget: ContextVar[dict | None] = ContextVar("scan_budget", default=None)


def start_budget(used: int = 0) -> dict | None:
    limit = get_settings().max_tokens_per_scan
    b = {"limit": limit, "used": used} if limit > 0 else None
    scan_budget.set(b)
    return b


def remaining_budget() -> int | None:
    b = scan_budget.get()
    return None if b is None else max(0, b["limit"] - b["used"])


def spend_budget(usage: dict | None) -> None:
    b = scan_budget.get()
    if b is not None and usage:
        b["used"] += int(usage.get("total_tokens", 0) or 0)


def agent_url(agent: str) -> str:
    attr, _ = AGENTS[agent]
    return getattr(get_settings(), attr, "") or ""


def local_spec(agent: str) -> AgentSpec:
    return importlib.import_module(AGENTS[agent][1]).SPEC


async def fetch_card(agent: str) -> dict:
    """Agent card as a dict (remote via the well-known URL, else built from the local spec)."""
    url = agent_url(agent)
    if not url:
        return card_to_dict(build_agent_card(local_spec(agent), f"inprocess://{agent}")) | {"mode": "in-process"}
    import httpx

    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(url.rstrip("/") + "/.well-known/agent-card.json")
        r.raise_for_status()
        return r.json() | {"mode": "a2a"}


async def _remote_call(url: str, skill: str, payload: dict, scan_id: str, timeout: float) -> tuple[dict, str]:
    import httpx
    from a2a.client import ClientConfig, create_client
    from a2a.helpers import get_data_parts, new_data_message
    from a2a.types import Role, SendMessageConfiguration, SendMessageRequest, TaskState

    token = get_settings().secret("INTERNAL_TOKEN")
    headers = {"X-Correlation-ID": scan_id} | ({"Authorization": f"Bearer {token}"} if token else {})
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as http:
        client = await create_client(url, client_config=ClientConfig(streaming=False, httpx_client=http),
                                     resolver_http_kwargs={"headers": headers, "timeout": 10})
        msg = new_data_message({"skill": skill, "input": payload, "scan_id": scan_id,
                                "token_budget": remaining_budget()}, role=Role.ROLE_USER)
        req = SendMessageRequest(message=msg, configuration=SendMessageConfiguration(accepted_output_modes=["application/json"]))
        task = None
        try:
            async for resp in client.send_message(req):
                if resp.HasField("task"):
                    task = resp.task
                elif resp.HasField("message"):
                    data = get_data_parts(resp.message.parts)
                    return _jsonable(data[0] if data else {}), resp.message.message_id
        finally:
            await client.close()
    if task is None:
        raise A2ACallError("agent returned no task")
    if task.status.state != TaskState.TASK_STATE_COMPLETED:
        from a2a.helpers import get_message_text

        detail = get_message_text(task.status.message) if task.status.HasField("message") else ""
        raise A2ACallError(f"task {task.id} ended in {TaskState.Name(task.status.state)}: {detail}")
    for art in task.artifacts:
        data = get_data_parts(art.parts)
        if data:
            return _jsonable(data[0]), task.id
    raise A2ACallError(f"task {task.id} completed without a data artifact")


async def call_agent(agent: str, skill: str, payload: dict, scan_id: str | None = None,
                     timeout: float | None = None, retries: int = 1) -> dict:
    """Send a task to an agent (A2A if its URL is configured, else in-process). Times out, retries once,
    then raises A2ACallError so the workflow can fail closed."""
    s = get_settings()
    scan_id = scan_id or correlation_id.get() or uuid.uuid4().hex
    timeout = timeout or float(s.a2a_timeout_seconds)
    url = agent_url(agent)
    payload = to_payload(payload)
    last: Exception | None = None
    from common.telemetry import record_a2a, span

    for attempt in range(retries + 1):
        t0 = time.time()
        task_id = f"local-{uuid.uuid4().hex[:12]}"
        try:
            mode = "a2a" if url else "in-process"
            with span(f"a2a.{agent}.{skill}", scan_id=scan_id, agent=agent, skill=skill, attempt=attempt, mode=mode):
                if url:
                    result, task_id = await asyncio.wait_for(_remote_call(url, skill, payload, scan_id, timeout), timeout)
                else:
                    spec = local_spec(agent)
                    if skill not in spec.skills:
                        raise A2ACallError(f"{agent} has no skill {skill}")
                    result = await asyncio.wait_for(_inprocess(spec.skills[skill].handler, payload), timeout)
            _trace(agent, skill, task_id, scan_id, t0, "completed", attempt, mode,
                   usage=result.get("_usage") if isinstance(result, dict) else None)
            record_a2a(agent, skill, "completed", time.time() - t0, mode)
            spend_budget(result.get("_usage") if isinstance(result, dict) else None)
            return result
        except Exception as exc:  # timeout, connection refused, failed task
            last = exc
            record_a2a(agent, skill, "failed", time.time() - t0, "a2a" if url else "in-process")
            _trace(agent, skill, task_id, scan_id, t0, "failed", attempt, "a2a" if url else "in-process",
                   error=f"{type(exc).__name__}: {exc}"[:300])
            log(logger, "a2a call failed", agent=agent, skill=skill, attempt=attempt, error=str(exc)[:300])
    raise A2ACallError(f"{agent}.{skill} failed after {retries + 1} attempt(s): {type(last).__name__}: {last}")


async def _inprocess(handler: SkillFn, payload: dict) -> Any:
    from common.llm import new_usage_scope

    budget = remaining_budget()

    async def run() -> Any:  # own task => own context, so parallel calls keep separate usage scopes
        scope = new_usage_scope(budget)
        result = to_payload(await handler(payload))
        if isinstance(result, dict):
            result["_usage"] = dict(scope)
        return result

    return await asyncio.create_task(run())


def _trace(agent: str, skill: str, task_id: str, scan_id: str, t0: float, status: str, attempt: int, mode: str,
           error: str | None = None, usage: dict | None = None) -> None:
    from common.models import utcnow

    rec = {"agent": agent, "skill": skill, "task_id": task_id, "scan_id": scan_id, "status": status,
           "attempt": attempt, "mode": mode, "started_at": utcnow(), "duration_s": round(time.time() - t0, 3)}
    if error:
        rec["error"] = error
    if usage:
        rec["usage"] = usage
        rec["tokens"] = usage.get("total_tokens", 0)
    sink = trace_sink.get()
    if sink:
        sink(rec)
