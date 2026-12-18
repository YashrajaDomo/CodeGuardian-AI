"""Shared runner for MCP servers: streamable HTTP transport, /health route, optional bearer auth."""
from __future__ import annotations

import inspect
from collections.abc import Callable

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from common.config import get_settings


def build_server(name: str, tools: dict[str, Callable], instructions: str) -> FastMCP:
    s = get_settings()
    mcp = FastMCP(name, instructions=instructions, host=s.mcp_host, port=s.mcp_port, stateless_http=True,
                  json_response=True,
                  # ingress is internal-only in Container Apps; Host header varies by FQDN
                  transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    for tool_name, fn in tools.items():
        mcp.tool(name=tool_name, description=inspect.getdoc(fn))(fn)

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "server": name, "tools": sorted(tools)})

    return mcp


class BearerAuth(BaseHTTPMiddleware):
    def __init__(self, app, token: str) -> None:  # noqa: ANN001
        super().__init__(app)
        self.token = token

    async def dispatch(self, request: Request, call_next):  # noqa: ANN001
        if request.url.path != "/health" and request.headers.get("authorization") != f"Bearer {self.token}":
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


def run(mcp: FastMCP) -> None:
    from common.telemetry import configure

    s = get_settings()
    from common.telemetry import instrument_app

    configure(mcp.name)  # traces/logs of the MCP server to App Insights (Azure) or Jaeger (local)
    app = mcp.streamable_http_app()
    instrument_app(app, excluded_urls="health")  # tool calls join the calling agent's trace (traceparent)
    token = s.secret("INTERNAL_TOKEN")  # env locally, Key Vault on Azure
    if token:
        app.add_middleware(BearerAuth, token=token)
    uvicorn.run(app, host=s.mcp_host, port=s.mcp_port, log_level="warning")
