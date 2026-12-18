"""report-mcp server (streamable HTTP). Run: python -m mcp_servers.report_mcp.server"""
from mcp_servers.common_server import build_server, run
from mcp_servers.report_mcp.tools import TOOLS

mcp = build_server("report-mcp", TOOLS, "Store and retrieve CodeGuardian reports.")

if __name__ == "__main__":
    run(mcp)
