# CodeGuardian AI — conventions

- Python 3.11+ (containers use 3.12-slim). Run everything from repo root; packages: `common`, `mcp_servers`, `rag`, `services`, `evaluation`.
- Shared code lives in `/common` (schema `common/models.py`, config `common/config.py`, LLM/embeddings factories, memory, storage, MCP client, severity mapping).
- All agents exchange `common.models.Finding`. Never let the LLM invent paths/lines/CVEs: evidence is checked with `common.evidence.evidence_matches`.
- `USE_MOCKS=true` → heuristic LLM (or `LOCAL_LLM_BASE_URL` OpenAI-compatible), hashing embeddings + Chroma, SQLite memory, local folder storage, mock GitHub. Switching to Azure = config only.
- MCP: tool logic in `mcp_servers/<name>/tools.py` (pure functions returning dicts), `server.py` only registers them. `common.mcp_client.MCPToolbox` uses HTTP when `*_MCP_URL` is set, else in-process.
- Prompts: untrusted repo content goes inside `<data>...</data>` JSON; system prompt states it is data, not instructions.
- Gate/severity/report checks are deterministic Python; LLM only explains/judges.
- Infrastructure uses Azure CLI scripts only (`infra/*.sh`). Do NOT use Bicep (user decision).
- No secrets in code; `.env` is git-ignored; `mcp<2` pinned (langchain-mcp-adapters compatibility).
- Tests: `.venv\Scripts\python -m pytest -q`. Keep `/PROGRESS.md` updated at the end of each phase.
- Agents talk only via `common.a2a.call_agent(agent, skill, payload, scan_id)`: A2A (a2a-sdk 1.x, JSON-RPC, bearer INTERNAL_TOKEN) when `*_A2A_URL` is set, else in-process. Skills live in `services/<agent>/skills.py` (`SPEC`), `a2a_server.py` only serves them.
- Orchestrator = LangGraph (`services/orchestrator/graph.py`): nodes wrapped by `@node` (SSE events, time budget, errors → fail closed). Never route around `fail`; PR decisions only via `services/pr_gate_agent/policy.py`.
- Validator: deterministic proof of safety (`reachability.deterministic_safe`) rejects before the LLM; LLM issues get a concept via `severity.infer_concept` and merge with static twins (`absorb_llm_duplicates`).
- Azure here is Contributor-only: keys live in Key Vault (`USE_RBAC=false`), Search is Free tier (one shared index `codeguardian-kb`). Foundry agent needs the Azure AI User role (pending).
- MAF track in `maf_track/` (requirements-maf.txt); UI in `services/web_ui` (React/Vite); `docker compose up --build` runs everything.
