"""analysis-mcp server (streamable HTTP). Run: python -m mcp_servers.analysis_mcp.server"""
from mcp_servers.analysis_mcp.tools import TOOLS
from mcp_servers.common_server import build_server, run

mcp = build_server("analysis-mcp", TOOLS, "Static analysers (Semgrep, Bandit, pip-audit, Gitleaks, Ruff and "
                   "CodeGuardian rules). Output is normalised Finding JSON. Repositories are never executed.")

if __name__ == "__main__":
    run(mcp)
