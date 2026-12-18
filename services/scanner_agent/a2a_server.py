"""A2A service entry point: python -m services.scanner_agent.a2a_server (agent card at /.well-known/agent-card.json)."""
from common.a2a import create_a2a_app, run_agent
from services.scanner_agent.skills import SPEC

app = create_a2a_app(SPEC)

if __name__ == "__main__":
    run_agent(SPEC)
