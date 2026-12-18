# CodeGuardian AI

An agentic code reviewer, vulnerability scanner and pull-request security gate on Microsoft Azure. Five A2A agents,
coordinated by a LangGraph workflow, scan a repository or a PR with static-analysis tools (through MCP servers) plus an LLM, validate
every finding against real code, write a report that is validated before release, and approve or block the PR with a
GitHub check, a review and annotations. A human can override with an audited reason.

- **Runs fully offline** (`USE_MOCKS=true`: heuristic or local LLM, Chroma, SQLite, local folder storage, mock GitHub) with
  `docker compose up --build`. **Switching to Azure changes only configuration.**
- Measured on the seeded repository with gpt-5-nano: **precision 1.00, recall 0.96, F1 0.98**. The 10-PR set scores **10/10**
  correct decisions. Details: [docs/evaluation.md](docs/evaluation.md).

## Architecture

```mermaid
flowchart LR
  subgraph GitHub
    PR[Pull request] -- webhook HMAC --> WH
    CK[Check run · review · annotations]
  end
  subgraph ACA["Azure Container Apps (env cae-codeguardian)"]
    UI[web-ui<br/>React · nginx] -- /api --> ORC
    WH[/webhooks/github/] --> ORC
    ORC[orchestrator<br/>FastAPI + LangGraph<br/>SSE · API key]
    ORC -- A2A JSON-RPC<br/>bearer token --> SC[scanner-agent]
    ORC -- A2A --> VA[validator-agent]
    ORC -- A2A --> RG[report-agent]
    ORC -- A2A --> RV[report-validator-agent]
    ORC -- A2A --> PG[pr-gate-agent]
    SC -- MCP --> RM[repo-mcp]
    SC -- MCP --> AM[analysis-mcp<br/>semgrep · bandit · ruff<br/>gitleaks · pip-audit · AST rules]
    VA -- MCP --> RM
    RV -- MCP --> RM
    RG -- MCP --> RPM[report-mcp]
    PG -- MCP --> GM[github-mcp]
  end
  GM --> CK
  RV -. optional .-> FA[Foundry agent<br/>report-validator]
  SC & VA & RV --> AOAI[Azure OpenAI<br/>gpt-5-nano · embeddings]
  SC & VA --> SR[AI Search<br/>knowledge + semantic memory]
  ORC & VA --> CDB[Cosmos DB<br/>history · feedback · overrides]
  RPM --> BL[Blob<br/>HTML · PDF · JSON reports]
  ACA -. managed identity .-> KV[Key Vault]
  ACA -. OpenTelemetry .-> AI[App Insights · Log Analytics<br/>workbook · alerts]
```

**Workflow (LangGraph, `services/orchestrator/graph.py`):** `prepare_repo` → `scan` (fan-out with `Send` over file
groups, merged by reducers) → `validate_findings` → `build_report` ⇄ `validate_report` (up to 2 rebuilds) → `decide_pr` →
`publish`. A blocked PR pauses in `human_review` (`interrupt`) until a reviewer approves an override or rejects it. Any error,
timeout or invalid report goes to `fail`, which **fails closed** (the PR is blocked). State is checkpointed (SQLite, one
thread per scan id), so runs survive restarts.

| Component | Path | Role |
|---|---|---|
| Shared library | `common/` | `Finding` schema, config + Key Vault secrets, LLM/embedding factories, A2A client/server, MCP client, memory, storage, telemetry, severity/CWE mapping, evidence checks |
| MCP servers | `mcp_servers/{repo,analysis,github,report}_mcp` | Tools as pure functions (`tools.py`); `server.py` only registers them; streamable HTTP + bearer token |
| Agents (A2A) | `services/{scanner,validator,report,report_validator,pr_gate}_agent` | Skills in `skills.py`, served by `a2a_server.py` with an agent card |
| Orchestrator | `services/orchestrator` | LangGraph, REST/SSE API, webhook, metrics |
| RAG | `rag/` | Security knowledge (OWASP, CWE, secure coding), hybrid search (vector + BM25) |
| Web UI | `services/web_ui` | Dashboard, live scan timeline, reports, PRs + override, agents + A2A trace, memory, evaluation |
| MAF track | `maf_track/` | Same PR gate on Microsoft Agent Framework (sequential and concurrent workflows), see [docs/maf_vs_langgraph.md](docs/maf_vs_langgraph.md) |
| Evaluation | `evaluation/` | Seeded repo (25 defects + 4 decoys), ground truth, 10-PR test set, prompt/RAG comparison |
| Infra | `infra/*.sh` | Azure CLI scripts (no Bicep): `setup.sh`, `deploy.sh`, `monitoring.sh` |

## Quick start (local, no Azure)

```powershell
docker compose up --build          # UI http://localhost:8081 · API http://localhost:8080/docs
```
Open the UI, choose **New scan** and use `local:seeded_repo`. To try the PR gate, run PR 1 (blocked) or PR 2 (approved)
against `local:pr`. Ports are configurable with `ORCH_PORT` / `UI_PORT`. For a real local LLM, set
`LOCAL_LLM_BASE_URL=http://host.docker.internal:11434/v1` (Ollama) in `.env`.

Without Docker:
```powershell
py -3.12 -m venv .venv; .\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q                                          # unit → workflow → security tests
.\.venv\Scripts\python -m uvicorn services.orchestrator.main:app --port 8080 # agents run in-process when *_A2A_URL is empty
cd services\web_ui; npm ci; npm run dev                                       # http://localhost:5173
.\.venv\Scripts\python scripts\scan_local.py --evaluate                       # CLI scan + precision/recall
```
semgrep runs in its own venv (`.tools/venv`, see PROGRESS.md) because its OpenTelemetry pins clash with chromadb.
The analysis-mcp image bundles every tool.

## Deploy to Azure

Prerequisites: Azure CLI logged in, Contributor on the target resource group, and Docker (only if ACR Tasks are unavailable).
```bash
# 1. Resources (idempotent). USE_RBAC=false = Contributor-only: keys in Key Vault instead of role assignments.
RG=Sample LOC=eastus USE_RBAC=false bash infra/setup.sh        # writes infra/.env.azure (no secrets)
python infra/smoke_test_aoai.py                                # chat · embeddings · Search · Cosmos · Blob
python -m rag.ingest --azure --reset                           # knowledge base into AI Search
# 2. Images (ACR Tasks, tag = git commit) + Container Apps (orchestrator and web-ui public, the rest internal)
bash infra/deploy.sh                                           # MIN_INTERNAL=0 → idle agents scale to zero
python infra/smoke_test_deploy.py                              # Phase 12 checkpoint against the deployed system
# 3. Workbook, alerts, budget
BUDGET_USD=50 bash infra/monitoring.sh
# 4. GitHub (real repository): webhook + branch protection; then GITHUB_MOCK=false and a GitHub App in Key Vault
GH_REPO=owner/repo ORCH_URL=https://<orchestrator-fqdn> WEBHOOK_SECRET=<kv webhook-secret> bash scripts/github_setup.sh
# After the demo
bash infra/deploy.sh --stop        # scale everything to zero      ·      bash infra/deploy.sh --delete
```
Optional Foundry agent (needs the **Azure AI User** role on the Foundry project):
`python -m services.report_validator_agent.foundry --azure --create`, then set `FOUNDRY_PROJECT_ENDPOINT` and `FOUNDRY_AGENT_ID`.

## Security model

- Repository content is **untrusted data**: it goes into prompts only inside `<data>…</data>`, and the system prompt says it is
  data, not instructions. Prompt-injection markers are flagged in the report. The gate decision is deterministic code
  (`services/pr_gate_agent/policy.py`), so model output can never approve a PR on its own.
- No hallucinated findings: every finding needs evidence that matches the file at the given lines (`common/evidence.py`).
  The report validator re-checks paths, lines, evidence, CWE ids and secret masking before release.
- Secrets: managed identity plus Key Vault references in Container Apps; secrets are masked in reports, logs and GitHub output
  (tested); `.env` and `infra/.env.azure` are git-ignored; images run as non-root.
- Network: only the orchestrator (API key, HMAC webhook) and the UI have external ingress. Agents and MCP servers are internal and
  require the internal bearer token. GitHub uses a read token for scanning and a separate write scope for checks and reviews.
- Fail closed: tool, agent or LLM errors and timeouts block the PR. Overrides need a reason (at least 10 characters) and are stored in an audit trail.
- Cost: per-scan token budget (`MAX_TOKENS_PER_SCAN`), file-size and file-count limits, an LLM file cap, a global time budget,
  an Azure budget alert, and scale-to-zero.

## Configuration reference

All settings are environment variables (`.env` locally, Container Apps env + Key Vault secret references on Azure); see
`.env.example`. Secrets are resolved env-first, then from Key Vault (`KEYVAULT_URL`, secret name in kebab-case).

| Variable | Default | Meaning |
|---|---|---|
| `USE_MOCKS` | `true` | Offline mode (heuristic/local LLM, Chroma, SQLite, local storage) |
| `GITHUB_MOCK` | `true` | Use recorded PR fixtures and log GitHub writes locally |
| `LOCAL_LLM_BASE_URL` / `LOCAL_LLM_MODEL` | – / `qwen2.5-coder:7b` | OpenAI-compatible local model for mock mode |
| `AOAI_ENDPOINT`, `CHAT_DEPLOYMENT`, `CHAT_MODEL`, `EMBED_DEPLOYMENT` | –, `chat`, `gpt-5-nano`, `embed` | Azure OpenAI |
| `REASONING_EFFORT`, `AOAI_API_VERSION` | `low`, `2025-04-01-preview` | Reasoning models (gpt-5 / o-series) |
| `SEARCH_ENDPOINT`, `SEARCH_INDEX`, `SEARCH_MEMORY_INDEX` | –, `security-knowledge`, `findings-memory` | AI Search (may share one index) |
| `COSMOS_ENDPOINT`, `COSMOS_DB` | –, `codeguardian` | Memory: history, feedback, overrides, run records |
| `BLOB_ACCOUNT_URL`, `REPORT_CONTAINER` | –, `reports` | Report storage |
| `KEYVAULT_URL`, `AZURE_CLIENT_ID` | – | Key Vault and user-assigned managed identity |
| `AOAI_API_KEY`, `SEARCH_API_KEY`, `BLOB_CONNECTION_STRING`, `COSMOS_KEY` | – | Key fallbacks (Key Vault secrets) for Contributor-only subscriptions |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | – | Enables OpenTelemetry export in every service |
| `SLACK_WEBHOOK_URL` | – | Optional Slack incoming webhook for completed scans and PR-gate outcomes |
| `JAEGER_UI_URL` | `http://localhost:16686` (Compose) | Jaeger UI base URL linked from Slack notifications |
| `API_KEY` | – | Orchestrator API key (`X-API-Key` or `?key=`); empty = open (local only) |
| `INTERNAL_TOKEN` | – | Bearer token between orchestrator, agents and MCP servers |
| `WEBHOOK_SECRET` | – | GitHub webhook HMAC secret; webhook returns 503 when unset (fail closed) |
| `GITHUB_APP_ID`, `GITHUB_PRIVATE_KEY`, `GITHUB_READ_TOKEN`, `GITHUB_WRITE_TOKEN`, `GITHUB_API_URL`, `ALLOWED_GIT_HOSTS` | | GitHub access (App preferred) |
| `*_MCP_URL` (`REPO`, `ANALYSIS`, `GITHUB`, `REPORT`) | – | MCP over HTTP; empty = in-process |
| `*_A2A_URL` (`SCANNER`, `VALIDATOR`, `REPORT`, `REPORT_VALIDATOR`, `PRGATE`) | – | A2A endpoints; empty = in-process |
| `A2A_TIMEOUT_SECONDS` | `300` | Per A2A task; one retry, then fail closed |
| `SCAN_TIMEOUT_SECONDS`, `TOOL_TIMEOUT_SECONDS` | `600`, `180` | Global and per-tool time budgets |
| `SCAN_PARALLEL_GROUPS` | `4` | LangGraph fan-out groups for full scans |
| `MAX_FILES`, `MAX_FILE_KB`, `MAX_LLM_FILES`, `MAX_TOKENS_PER_FILE`, `MAX_TOKENS_PER_SCAN`, `MAX_TOOL_CALLS` | `200`, `1000`, `8`, `6000`, `400000`, `400` | Cost and safety limits |
| `PROMPT_VERSION`, `USE_RAG`, `RAG_TOP_K` | `v2`, `true`, `5` | Chosen by the experiment in docs/evaluation.md |
| `PR_REVIEWERS` | – | Comma-separated users allowed to override (empty = any API-key holder) |
| `FOUNDRY_PROJECT_ENDPOINT`, `FOUNDRY_AGENT_ID` | – | Use the Foundry report-validator agent |
| `PUBLIC_BASE_URL`, `UI_BASE_URL` | `http://localhost:8080`, `http://localhost:5173` | Links in GitHub output, CORS |
| `DATA_DIR`, `WORK_DIR`, `LOCAL_REPOS_ROOT` | `data`, `.work`, `evaluation` | Local state, clone sandbox, `local:` repos |

## Documentation

- [docs/evaluation.md](docs/evaluation.md): metrics, prompt and RAG experiment, 10-PR set, injection tests, success criteria
- [docs/design_note.md](docs/design_note.md): what worked, what failed, trade-offs, improvements
- [docs/demo_script.md](docs/demo_script.md): 20-minute demo
- [docs/maf_vs_langgraph.md](docs/maf_vs_langgraph.md): LangGraph vs Microsoft Agent Framework
- [PROGRESS.md](PROGRESS.md): build log, run steps, library versions, open items
