"""github-mcp server (streamable HTTP). Run: python -m mcp_servers.github_mcp.server"""
from mcp_servers.common_server import build_server, run
from mcp_servers.github_mcp.tools import TOOLS

mcp = build_server("github-mcp", TOOLS, "GitHub pull-request reads and check-run/review writes. Reads use a "
                   "read-only credential; writes use a separately scoped credential.")

if __name__ == "__main__":
    run(mcp)
