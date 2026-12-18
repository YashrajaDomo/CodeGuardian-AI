"""MCP toolbox used by every agent.

HTTP mode (``<SERVER>_MCP_URL`` set): tools are loaded into LangChain through langchain-mcp-adapters over
the streamable HTTP transport. In-process mode (URL empty, used by tests and the CLI): the same tool
functions are called directly and wrapped as LangChain StructuredTools, so agents see identical tools.
"""
from __future__ import annotations

import asyncio
import importlib
import inspect
import json
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool

from common.config import get_settings

SERVER_MODULES = {
    "repo": "mcp_servers.repo_mcp.tools",
    "analysis": "mcp_servers.analysis_mcp.tools",
    "github": "mcp_servers.github_mcp.tools",
    "report": "mcp_servers.report_mcp.tools",
}


class ToolBudgetExceeded(RuntimeError):
    pass


def _url_for(server: str) -> str:
    return getattr(get_settings(), f"{server}_mcp_url", "") or ""


def _parse(result: Any) -> Any:
    if isinstance(result, tuple) and len(result) == 2:  # (content, artifact)
        result = result[0]
    if isinstance(result, list):
        texts = [b.get("text", "") if isinstance(b, dict) else getattr(b, "text", str(b)) for b in result]
        result = texts[0] if len(texts) == 1 else "[" + ",".join(texts) + "]"
    if isinstance(result, str):
        try:
            return json.loads(result)
        except json.JSONDecodeError:
            return {"text": result}
    return result


class MCPToolbox:
    def __init__(self, max_calls: int | None = None) -> None:
        self.max_calls = max_calls or get_settings().max_tool_calls
        self.calls = 0
        self._tools: dict[str, dict[str, BaseTool]] = {}
        self._lock = asyncio.Lock()

    def mode(self, server: str) -> str:
        return "http" if _url_for(server) else "inprocess"

    async def tools(self, server: str) -> dict[str, BaseTool]:
        async with self._lock:
            if server not in self._tools:
                self._tools[server] = await self._load(server)
        return self._tools[server]

    async def langchain_tools(self, server: str) -> list[BaseTool]:
        return list((await self.tools(server)).values())

    async def _load(self, server: str) -> dict[str, BaseTool]:
        url = _url_for(server)
        if url:
            from langchain_mcp_adapters.client import MultiServerMCPClient

            headers = {}
            token = get_settings().secret("INTERNAL_TOKEN")
            if token:
                headers["Authorization"] = f"Bearer {token}"
            client = MultiServerMCPClient({server: {"transport": "streamable_http", "url": url, "headers": headers}})
            tools = await client.get_tools(server_name=server)
            return {t.name: t for t in tools}
        module = importlib.import_module(SERVER_MODULES[server])
        out: dict[str, BaseTool] = {}
        for name, fn in module.TOOLS.items():
            if inspect.iscoroutinefunction(fn):
                out[name] = StructuredTool.from_function(coroutine=fn, name=name, description=fn.__doc__ or name)
            else:
                out[name] = StructuredTool.from_function(func=fn, name=name, description=fn.__doc__ or name)
        return out

    async def call(self, server: str, tool: str, **args: Any) -> Any:
        self.calls += 1
        if self.calls > self.max_calls:
            raise ToolBudgetExceeded(f"tool-call budget of {self.max_calls} exceeded")
        tools = await self.tools(server)
        if tool not in tools:
            raise KeyError(f"MCP tool {server}.{tool} not available")
        t = tools[tool]
        try:
            if self.mode(server) == "inprocess" and t.coroutine is None:
                # run sync tools in a thread so long-running analysers don't block the event loop
                result = await asyncio.to_thread(t.func, **args)
            else:
                result = await t.ainvoke(args)
        except (ValueError, FileNotFoundError, PermissionError) as exc:
            return {"error": str(exc)}
        parsed = _parse(result)
        if isinstance(parsed, dict) and set(parsed) == {"text"} and str(parsed["text"]).lower().startswith("error"):
            return {"error": parsed["text"]}
        if isinstance(parsed, dict) and parsed.get("error") and parsed.get("fatal"):
            raise RuntimeError(f"{server}.{tool}: {parsed['error']}")
        return parsed
