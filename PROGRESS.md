# CodeGuardian AI — progress

## Status
| Phase (this build) | Guide phases | State |
|---|---|---|
| Phase 1 | 1–7: infra, skeleton, MCP servers, RAG, scanner, validators, report, memory, seeded repo, tests | **Done, verified on Azure** |
| Phase 2 | 8–11: LangGraph, A2A services, PR gate, Foundry + MAF, web UI, docker-compose | **Done** (2 items need user action, see Open items) |
| Phase 3 | 12–14: Azure deploy, telemetry, evaluation, security tests, docs | **Implementation complete** (external Azure role/GitHub setup may remain) |

## Azure environment (live, subscription "Azure subscription 1", RG `Sample`, eastus)
The signed-in user is **Contributor on RG `Sample` only**, so role assignments are impossible. `infra/setup.sh` therefore runs
with `USE_RBAC=false`: service keys are stored in Key Vault (access policies) and read at runtime by the managed identity
or the operator. Cosmos DB uses Entra ID through its data-plane role. No key lives in code, `.env` or images.
- Reused (user-created): Foundry `codeguardianai` (AIServices, project `Sample-proj`) with deployments `chat` = **gpt-5-nano**
  2025-08-07 and `embed` = text-embedding-3-small; AI Search `codeguardianai-search` (**Free tier**, 3-index quota; two
  indexes `cg-knowledge`/`cg-memory` belong to someone else and are untouched), so knowledge and semantic memory share
  one index `codeguardian-kb`; Log Analytics `log-codeguardianai-43xnkz46bloum`; App Insights `appi-codeguardianai-7105`.
- Created by `setup.sh` (suffix 27897): ACR `acrcodeguard27897`, Container Apps env `cae-codeguardian`, Cosmos DB
  serverless `cosmos-codeguard27897` (db `codeguardian`, 5 containers pk `/repo`), storage `stcodeguard27897` (container
  `reports`, shares `cgdata`/`cgwork`), Key Vault `kv-codeguard27897` (secrets aoai-api-key, search-api-key,
  blob-connection-string, acr-password, storage-account-key, webhook-secret, internal-token), identity `id-codeguard`.
  A failed first run had left duplicates (`acrcodeguard28322`, `cosmos-codeguard28322`); they were deleted, and the script now
  persists its suffix first.
- Outputs (no secrets): `infra/.env.azure` (git-ignored). The `--azure` flag on the scripts loads it.

## Results
| Run | Model | Precision | Recall | F1 | FP |
|---|---|---|---|---|---|
| Phase 5 baseline (no validator) | heuristic (offline) | 0.862 | 1.00 | 0.926 | 4 (the decoys) |
| Phase 6 validated, 6 analysers | heuristic (offline) | 1.00 | 1.00 | 1.00 | 0 |
| Phase 6 on Azure, first run | **gpt-5-nano** | 0.657 | 0.92 | 0.767 | 12 |
| Phase 6 on Azure after the precision fixes | **gpt-5-nano** | **1.00** | **0.96** | **0.98** | 0 (missed GT-10 None-deref) |
- First Azure run: gpt-5-nano omitted CWE ids, so LLM issues never merged with the identical static findings
  (duplicates counted as FP), and it confirmed the 3 decoys. Fixes: `severity.infer_concept`, `scanner.absorb_llm_duplicates`,
  and proven-safe findings (test fixture, `usedforsecurity=False`, constant-only SQL, placeholder secret) are rejected
  deterministically before the LLM (`reachability.safe_reason`).
- Retrieval on Azure AI Search (hybrid, real embeddings): 10/10 (`evaluation/results/retrieval_eval.csv`).
- `python infra/smoke_test_aoai.py`: chat, embeddings, AI Search, Cosmos DB and Blob all PASS through the app's own code path.

## Done in Phase 1 (guide 1–7)
Infra (Azure CLI only, no Bicep), `/common` (schema, config + Key Vault secrets, logging, LLM/embeddings, memory, storage,
MCP client, severity/CWE, evidence, dedupe, checkpointer), MCP servers (repo, analysis with semgrep/bandit/ruff/gitleaks/pip-audit +
AST rules, github REST + mock, report), RAG (6 docs, 61 chunks, hybrid), Scanner, Code Validation, Report Generator (JSON/HTML/PDF),
Report Validation (11 mechanical checks + LLM judgement), memory (history, feedback, overrides, semantic memory), seeded repo
(25 defects + 4 decoys), evaluation, PR fixtures. MCP Inspector checkpoint passed.

## Done in Phase 2 (guide 8–11)
- **LangGraph** (`services/orchestrator/graph.py`): state from section 4.8; nodes prepare_repo, scan (fan-out with `Send` over
  directory groups, reducers merge candidates), validate_findings, build_report, validate_report (≤2 rebuilds, then `fail`),
  decide_pr, publish, human_review (`interrupt`), fail (fail closed, blocks the PR). Global time budget; durable
  AsyncSqliteSaver (thread = scan id). API `services/orchestrator/main.py`: POST/GET /scans, SSE /scans/{id}/events,
  reports, PRs + override/reject, agents + traces, memory, metrics, evaluation, webhook. Checkpoint: breaking the report on purpose
  loops twice and fails closed (test).
- **A2A** (`common/a2a.py`, a2a-sdk 1.4.1): each agent (scanner, validator, report, report-validator, pr-gate) is its own
  FastAPI service with an agent card (skills, endpoint, bearer scheme), a JSON-RPC endpoint protected by INTERNAL_TOKEN (Key Vault) and /health.
  The orchestrator uses only `call_agent` (card discovery, task, artifact) with timeout and 1 retry, then fails closed. Per-task token usage
  and traces carry `scan_id`. Checkpoint in Docker Compose: a full scan travels orchestrator → scanner ×4 groups → validator →
  report → report-validator over A2A with one correlation id. With the validator container stopped, it retries once and fails closed.
- **PR gate**: `services/pr_gate_agent/policy.py` (section 4.4 in code), check run + annotations + review + comment via
  github-mcp, HMAC-verified webhook with event filter and delivery de-dup (`services/orchestrator/webhook.py`), human override
  with mandatory reason (≥10 chars, optional `PR_REVIEWERS` allow-list) stored in memory. Checkpoint on the GitHub mock:
  PR 1 (SQL injection) is blocked with annotations; PR 2 (docs) is approved; the override flips the check to success.
  `scripts/github_setup.sh` creates the webhook and branch protection on a real repository.
- **Foundry (11A)**: `services/report_validator_agent/foundry.py` creates the `report-validator` prompt agent (checklist
  instructions, repo-mcp MCP tool, strict JSON schema) and calls it through the Responses API with an agent reference. `remote.py`
  keeps mechanical checks local and falls back to local judgement if Foundry fails. **Blocked:** see Open items.
- **MAF (11B)**: `maf_track/`: PR Gate as a MAF `Agent` (policy tool, publish tool, github-mcp `MCPStreamableHTTPTool`);
  sequential and concurrent (security ∥ quality) `WorkflowBuilder` workflows. Run on Azure: gpt-5-nano called decide_gate → publish_gate_result,
  then blocked PR 1. Comparison: `docs/maf_vs_langgraph.md`.
- **Web UI**: `services/web_ui` (React + Vite + TS + Tailwind + shadcn/ui + Framer Motion + Recharts), nginx image on port 8081.
- **Docker**: one Dockerfile per service (python:3.12-slim, non-root uid 10001, pinned deps, healthcheck; the analysis image
  bundles semgrep 1.189 in its own venv, plus bandit, ruff, pip-audit and checksum-verified gitleaks 8.30.1), `docker-compose.yml`.
- Tests: 52 passing, including orchestrator quality, telemetry, security, MCP, report, RAG and memory coverage.

## Run steps
```powershell
.\.venv\Scripts\pip install -r requirements-dev.txt -r requirements-maf.txt
.\.venv\Scripts\python -m pytest -q                                   # 52 tests
docker compose up --build                                             # UI http://localhost:8081, API http://localhost:8080/docs
.\.venv\Scripts\python -m uvicorn services.orchestrator.main:app --port 8080   # orchestrator without Docker (agents in-process)
.\.venv\Scripts\python scripts\scan_local.py --evaluate [--azure]     # evaluation offline or on Azure
.\.venv\Scripts\python infra\smoke_test_aoai.py                       # Azure checkpoint
.\.venv\Scripts\python -m rag.ingest --azure --reset; .\.venv\Scripts\python -m rag.eval_retrieval --azure
.\.venv\Scripts\python -m maf_track.run --pr 1 --variant concurrent [--azure]
```
Azure setup (this subscription): `RG=Sample LOC=eastus USE_RBAC=false AOAI_NAME=codeguardianai SEARCH_NAME=codeguardianai-search
LAW_NAME=log-codeguardianai-43xnkz46bloum APPI_NAME=appi-codeguardianai-7105 SEARCH_INDEX=codeguardian-kb
SEARCH_MEMORY_INDEX=codeguardian-kb bash infra/setup.sh`. Compose on Azure: copy `infra/.env.azure` into `.env`, set `USE_MOCKS=false`, and provide
credentials to the containers (`az login` does not reach them; use the managed identity in Container Apps, Phase 3).

## Open items
- ~~Foundry agent (11A) needs the role "Azure AI User"~~ → **done 2026-12-17** on `foundry-yashraj-codeguard/codeguardian`
  (see the last section). When Container Apps are recreated, grant the same role to their managed identity.
- **Real GitHub PR checkpoint (Phase 10)** needs a test repository plus a GitHub App or tokens from the user; `scripts/github_setup.sh`
  creates the webhook and branch protection (needs `gh`, which is not installed here). Verified on the GitHub mock.
- Azure deployment scripts and monitoring are implemented; execute `bash infra/deploy.sh` and `bash infra/monitoring.sh` for the live environment.

## Live verification (historical: these Azure resources were deleted later, see "Azure: the whole previous deployment is gone")
- Optional Slack notifications are wired to terminal orchestrator outcomes: completed scans, blocked PRs awaiting review,
  overrides, rejections and failures. Messages include finding counts, report links and Jaeger trace links; webhook failures
  are logged and do not change scan or PR-gate results. `SLACK_WEBHOOK_URL` is configured locally in `.env`.
- Azure Container Apps are deployed in the `Sample` resource group and the public orchestrator health endpoint passes.
- Deployed smoke test passed: authentication, Azure mode, 5-agent A2A discovery, internal network boundary, SQL-injection block,
  docs approval, correlation trace and signed/unsigned webhook checks.
- Azure Application Insights workbook `CodeGuardian AI: operations and cost` was installed.
- Azure scheduled alerts `cg-failed-scans`, `cg-a2a-failures`, and `cg-pr-latency` were installed.
- A PowerShell monitoring alternative is available at `infra/monitoring.ps1` for Windows environments without Bash/WSL.
- The cost-budget API remains blocked until the signed-in account receives the required Azure Cost Management authorization.

## User-owned Foundry migration (2026-12-14)
- Confirmed Azure CLI is signed in as user 17 and `yashraj-foundry` is an OpenAI S0 resource in East US.
- Created `chat` on `gpt-5-nano` (version `2025-08-07`, GlobalStandard capacity 1) and verified a live invocation through the app's chat-model factory.
- `text-embedding-3-small` deployment `embed` could not be created: the subscription has 0 remaining TPM quota (2000/2000 in use).
- Production remains configured for `codeguardianai` until the matching embedding deployment is available; changing only the chat endpoint would break embeddings.
- Both keys on `yashraj-foundry` were rotated; the new key is stored in Key Vault without printing it. The active production credential was restored to its prior version so the existing deployment remains configured as before.
- A follow-up deployed smoke test passed health, auth, Azure mode, A2A discovery, ingress isolation, PR decisions, and webhook checks; its trace-correlation assertion did not pass on that run.
- Next: obtain East US quota for `text-embedding-3-small`, deploy `embed`, then update `infra/.env.azure` and redeploy Container Apps. Real GitHub still requires a repository and GitHub App credentials.

## Hardening and verification (2026-12-14, later)
- **Trace-correlation smoke failure explained and fixed:** the run status (`awaiting_review`, or `completed` from the publish node)
  was persisted before the A2A trace, so a poller could read a final status with an empty trace. The trace is now written with
  the status, `/scans/{id}` falls back to the live event bus, and `running` reflects the real task state (it stayed `true`
  forever before). The smoke test also waits for `running: false`. Regression test in `tests/test_orchestrator.py`.
- **Secret masking gap (found in the Azure sample report):** gpt-5-nano quoted the hard-coded secret in `validation_note`.
  Secret values are now masked in every free-text field (validator and report generator), and the report validator flags
  `unmasked_secret` in any field (`common/evidence.py`, test in `tests/test_security.py`).
- **Telemetry feedback loop:** MCP servers exported the Azure Monitor exporter's own HTTP logs (~5,000 traces per hour each).
  `common/telemetry.configure` silences those loggers in every service.
- **Container images (Trivy 0.69, HIGH/CRITICAL, fixable):** OS packages are patched at build time and nginx is now 1.31-alpine.
  gitleaks 8.30.1 is rebuilt from its tag with a current Go toolchain and patched x/crypto, x/text and compress (the published
  binary carried 40 findings), and semgrep's mcp is bumped to 1.30.0. Result: orchestrator 0, analysis-mcp 0, web-ui 0
  (previously 9 / 40 / 80).
- **Monitoring scripts:** `monitoring.ps1` checks every `az` exit code (previously a failed budget call printed success); both
  scripts report an existing-but-unchanged budget as a warning and a missing budget as an error. The budget `cg-budget`
  (50 USD/month on RG Sample) exists and the latest PUT succeeded with the current account.
- **Naming:** scripts take `OWNER` (default `yashraj` in `setup.sh`) for every resource they create, e.g. `styashrajcg<SUF>`,
  `kv-yashraj-cg<SUF>`, and alerts `yashraj-cg-*`. Existing live resources keep their current names until the infrastructure
  is recreated (renaming Azure resources means recreating them).
- Deployed smoke test after the redeploy: ALL PASSED (11/11, including the trace-correlation check).
- Tests: 53 passed · ruff clean · Azure PR set 10/10 (median 27 s) · prompt/RAG experiment: v2 + RAG chosen (equal F1 0.98,
  100% vs 0% citation coverage).

## Library versions (validated)
Python 3.14.7 host / 3.12 containers · pydantic 2.14.4 · fastapi 0.168.0 · uvicorn 0.56.0 · mcp 1.30.0 (<2 for
langchain-mcp-adapters 0.3.1) · langchain 1.6.0 · langchain-core 1.9.4 · langchain-openai 1.8.9 · langgraph 1.3.3 ·
langgraph-checkpoint-sqlite 3.2.0 · aiosqlite 0.22.1 · a2a-sdk 1.4.1 · sse-starlette 3.8.0 · azure-ai-projects 2.12.0 ·
agent-framework-core 1.27.0 · agent-framework-openai 1.18.2 · agent-framework-orchestrations 1.4.2 · azure-identity 1.27.1 ·
azure-search-documents 12.1.0 · azure-cosmos 4.17.1 · azure-storage-blob 12.31.1 · azure-keyvault-secrets 4.12.0 ·
openai 3.68.0 · chromadb 1.5.9 · rank-bm25 0.2.2 · reportlab 5.1.3 · jinja2 3.1.6 · semgrep 1.189.0 · gitleaks 8.30.1 ·
bandit 1.9.4 · ruff 0.17.7 · pip-audit 2.10.1 · pytest 9.2.0 · Docker 29.8 · Node 24.21 / npm 11.19

## Run and verification (2026-12-15)
- Local stack rebuilt (`ORCH_PORT=18080 UI_PORT=18081 docker compose up --build -d`): 11 containers healthy; mock full scan of
  `local:seeded_repo` completed (25 findings, report approved).
- Azure: the first scan after idle failed closed because internal agents and MCP servers had `minReplicas=0` and their cold
  start exceeded the 10 s A2A agent-card timeout. All nine internal apps now run with `--min-replicas 1`
  (`az containerapp update`); `bash infra/deploy.sh --stop` scales back to zero. Deployed smoke test: ALL PASSED (11/11).

## Monitoring: Prometheus + Grafana (2026-12-16)
- `docker-compose.yml` adds cAdvisor (`ghcr.io/google/cadvisor:v0.61.1`; gcr.io no longer has new tags), node-exporter
  v1.13.1, Prometheus v3.17.0 and Grafana 13.3.3 on their own `monitoring` network (no access to agents). Prometheus on
  127.0.0.1:9090, Grafana on 127.0.0.1:3001 (3000 is taken on this host); data kept in volumes `prometheus-data`, `grafana-data`.
- `monitoring/prometheus.yml` scrapes cadvisor, node and prometheus every 15 s (`promtool check config` passes).
- Verified: all 3 targets UP, cAdvisor sees 52 containers, node-exporter reports host memory, Grafana health ok.
- Next: add the Prometheus data source in Grafana and import grafana.com dashboards 14282/893 (containers), 1860 (host),
  3662 (Prometheus). CodeGuardian's own metrics (scans, PR decisions) still need a `/metrics` endpoint in the services.

## Grafana provisioning (2026-12-17)
- Done as code, no manual UI steps: `monitoring/grafana/provisioning/datasources/prometheus.yml` (default data source,
  fixed uid `prometheus`) and `provisioning/dashboards/dashboards.yml` load every JSON in `monitoring/grafana/dashboards`
  into the folder "CodeGuardian": `cadvisor.json` (grafana.com 14282), `node-exporter.json` (1860), `prometheus.json` (3662).
  Export placeholders (`${DS_PROMETHEUS}`, `${DS_THEMIS}`) were replaced by that uid; dashboard uids `cg-cadvisor`, `cg-node`,
  `cg-prometheus`. Both folders are mounted read-only in `docker-compose.yml`.
- Verified: Grafana log "inserting datasource ... uid=prometheus" and "finished to provision dashboards", 0 errors after
  restart; Prometheus targets cadvisor/node/prometheus all UP; dashboard metrics return data (62 containers, 8 CPUs,
  host memory, Prometheus 3.17.0).
- The Grafana admin password was changed at first login and is kept in the `grafana-data` volume (no longer the `.env`
  value), so API checks need that password.
- Still open: CodeGuardian's own `/metrics` endpoint (scans, findings, PR decisions) and a dashboard for it. → done below.

## App metrics + Azure state (2026-12-17)
- **`GET /metrics`** on the orchestrator (`services/orchestrator/metrics.py: prometheus_text`): Prometheus text format,
  gauges recomputed from stored run records (survive restarts, same on every replica), cached 15 s, aggregate counts only
  (no repo names, paths or finding text). Series: `codeguardian_scans{mode,status}`, `_scans_running`,
  `_pr_decisions{decision}`, `_findings{severity}`, `_findings_by_category{category}`, `_validator_rejected/_kept`,
  `_scan_duration_seconds_sum/_count`, `_tokens_sum`, `_last_scan_timestamp_seconds`. Protected by the API key, which
  `require_key` now also accepts as `Authorization: Bearer`. Test: `tests/test_orchestrator.py::test_prometheus_metrics_endpoint`.
- Compose: the orchestrator joins the `monitoring` network (Prometheus still cannot reach agents or MCP servers); the
  Prometheus entrypoint writes `API_KEY` to `/tmp/cg_api_key` inside the container (`none` when empty) for the
  `codeguardian` scrape job (30 s). Grafana dashboard `monitoring/grafana/dashboards/codeguardian.json` (uid `cg-app`,
  15 panels: up, scans, running, failed, PR block rate, durations, findings by severity/category, validator rejection
  rate, tokens, last scan, scans/tokens per hour).
- Verified live (ORCH_PORT=18080, UI_PORT=18081; 8080 is used by another project's container): mock full scan completed,
  all 4 Prometheus targets UP, every `cg-app` panel query returns data (tokens are 0 in mock mode). Grafana did not pick up
  a newly added dashboard file on the Windows bind mount until `docker compose restart grafana`.
- Tests: 57 passed · ruff clean.
- **Azure: the whole previous deployment is gone** from RG `Sample` (Foundry `codeguardianai`, `yashraj-foundry`, Search,
  Cosmos DB, storage, Key Vault, ACR, Container Apps env + apps, `id-codeguard`, Log Analytics, App Insights). No
  soft-deleted copies, no delete events visible. The signed-in user is now **Owner** on RG `Sample` (was Contributor).
- New resource from the user: **`foundry-yashraj-codeguard`** (eastus, kind `OpenAI`, S0). Created deployments `chat` =
  gpt-5-nano 2025-08-07 (GlobalStandard, 10K TPM) and `embed` = text-embedding-3-small v1 (**DataZoneStandard**, 10K TPM;
  Standard 350/350 and GlobalStandard 2000/2000 quota are used up in eastus). Live call through the app's factories:
  chat OK, embeddings 1536-d OK. Kind `OpenAI` cannot hold a Foundry project, so the Foundry agent (11A) needs an
  AI Services (Foundry) resource. `infra/.env.azure` still points at the deleted resources until the infra is recreated.

## Foundry agent (guide 11A) done on foundry-yashraj-codeguard (2026-12-17)
- User rule: everything AI runs on **`foundry-yashraj-codeguard` only**. It was upgraded in place from kind `OpenAI` to
  `AIServices` with project management (ARM PATCH, api-version 2025-06-01, system-assigned identity); endpoint, keys and
  the `chat`/`embed` deployments were kept.
- Project **`codeguardian`**: `https://foundry-yashraj-codeguard.services.ai.azure.com/api/projects/codeguardian`.
  Role Azure AI User (`53ca6127-db72-4b80-b1b0-d745d6d5456d`; the name lookup fails in az 2.90) granted to the user on the
  project (the user is now Owner on RG `Sample`).
- `python -m services.report_validator_agent.foundry --create` → **`FOUNDRY_AGENT_ID=report-validator:1`** (prompt agent on
  `chat`, strict JSON schema; no MCP tool because repo-mcp has no public URL yet: pass `--mcp-url` once deployed).
- `--test`: good report → `approved []`; corrupted copy → `defects [path_not_found, line_out_of_range, evidence_mismatch]`.
- In-app path `validate_report_remote_or_local`: 11 mechanical checks pass locally, then the Responses API call to the agent
  (HTTP 200) adds check `foundry_agent_judgement` (approved). Any Foundry error still falls back to local validation.
- `infra/.env.azure`: AOAI_NAME/AOAI_ENDPOINT → foundry-yashraj-codeguard, plus FOUNDRY_PROJECT_ENDPOINT and FOUNDRY_AGENT_ID.
- Local Docker containers cannot use `az login`, so the report-validator container needs Azure credentials (managed
  identity in Container Apps) to call the agent; without them it falls back to local validation.
- A separate resource `foundry-yashraj-cg-agents` created by mistake before the user's rule was deleted (project, then
  account); the purge needs a subscription-level permission, so Azure purges it after its 48 h soft-delete window.
- Local stack on foundry-yashraj-codeguard only: `USE_MOCKS=false` with only the AOAI/Foundry values set already keeps
  memory (SQLite), storage (./data) and search (Chroma) local, since those fall back when their endpoints are empty.
  `rag/store.py` now uses one Chroma collection per embedding model (`<index>-<embed deployment>` for Azure embeddings),
  so 1536-d vectors never mix with the hashing vectors; `ensure_ingested` fills the new collection
  (test `tests/test_rag.py::test_chroma_collection_is_per_embedding_model`). Tests: 58 passed · ruff clean.
- Demo timing: `codeguardian` scrape 30 s → 10 s and `/metrics` cache 15 s → 5 s (a mock scan lasts ~40 s and was
  seen as running only after 20 s); dashboard `cg-app` refreshes every 10 s over the last hour. Measured: running scan
  visible after 10 s; orchestrator stop → target DOWN after 11 s, start → UP after 12 s.
- Pending: Entra service principal `codeguardian-local` (Azure AI User on the project, Cognitive Services OpenAI User on
  the account) with its id/secret/tenant in `.env`, so containers can call the agent (they cannot use `az login`).

## Logging: ELK (2026-12-17)
- Compose profile **`elk`** (nothing runs without it): Elasticsearch, Kibana and Filebeat **9.5.8** (no Logstash: the
  services already log JSON, Filebeat decodes it), plus one-shot `elk-setup` and `kibana-setup`. Own `logging` network,
  ports on localhost only (ES 9200, Kibana 5601). Memory caps: ES 1 GB (heap 512 MB), Kibana 1 GB, Filebeat 128 MB.
- `monitoring/elk/filebeat.yml`: Docker autodiscover limited to the 11 app containers (other projects and the
  monitoring containers are ignored), drops `/health` and `/metrics` request lines, decodes the JSON under `cg.*`,
  sets `service.name` from the container name. Writes as user `cg_filebeat` (write-only to `codeguardian-logs*`).
- `setup-elasticsearch.sh`: kibana_system password, lifecycle `codeguardian-logs` (daily rollover, delete after 7 days),
  index template for data stream `codeguardian-logs` (explicit scalar `cg.*` fields, `dynamic: false` so odd fields
  never reject an event), role + user for Filebeat. Security on; passwords only in `.env` (generated, git-ignored).
- `kibana_objects.py` → `kibana-objects.ndjson`, imported by `setup-kibana.sh`: data view `codeguardian-logs`, saved
  searches "errors and failures" and "scan trace across agents", 6 Lens charts, dashboard **CodeGuardian: logs**
  (`/app/dashboards#/view/cg-logs-dashboard`).
- Verified: setup and import (10/10 objects) succeeded; a mock scan's `correlation_id` appears in scanner, validator,
  report and report-validator logs with A2A durations; 0 `/metrics` lines stored; only codeguardian containers; no
  OOM kills. Tests 58 passed · ruff clean.

## Tracing: Jaeger + trace ids in logs (2026-12-18)
- Every service runs an OTel SDK tracer (`common/telemetry.py`), exports OTLP/gRPC to **Jaeger 2.23** (`http://localhost:16686`,
  in-memory, 50k traces) and instruments httpx + FastAPI/Starlette, so `traceparent` carries **one trace per scan** across
  orchestrator -> A2A agents -> MCP servers (root span `scan`, trace id stored on the run as `trace_id`).
- `common/logging.py` stamps `trace_id` / `span_id` on every JSON log line -> `cg.trace_id` in Elasticsearch; Kibana shows it
  as a link to the Jaeger trace. Grafana data sources: Jaeger (trace -> "Logs for this span" in ES) and
  `CodeGuardian logs` (ES, read-only user `cg_grafana`, each `cg.trace_id` links back to Jaeger).
- Verified live: PR scan `scan-22e696bb3075` -> trace `2bf14f…` with 596 spans over 9 services; log lines of scanner,
  report etc. carry the same trace id; Prometheus targets cadvisor/codeguardian/node/prometheus all UP. Tests 61 passed · ruff clean.
- Fixes: `monitoring/elk/setup-elasticsearch.sh` had CRLF line endings (`set: -: invalid option`, elk-setup exit 2) -> LF.
- Filebeat no longer uses the Docker API (autodiscover timed out when the engine was busy and missed recreated
  containers): it reads `/var/lib/docker/containers/*/*-json.log` directly and keeps only JSON lines with
  `app=codeguardian`; `service.name` comes from the `service` field that `telemetry.configure(<service>)` now stamps on
  every log line (`common/logging.set_service`). docker.sock mount removed; Filebeat memory 256 MB.
- Verified after rebuild: scan `scan-dec4403bee22` -> trace `dad5e611…` with 574 spans over 9 services in Jaeger, and the
  same `cg.trace_id` in Elasticsearch from orchestrator, scanner, validator, report, report-validator and pr-gate.
- Ops note: when Docker is overloaded, health checks time out and `compose up` can leave containers in `Created`
  (UI 502): `docker compose up -d --no-deps <service>` or `docker start` them.

## Demo kit + Slack preview (2026-12-18)
- `docs/DEMO.md`: 15-minute demo (architecture, blocked PR, Prometheus, Grafana, Jaeger, ELK with KQL, Slack, approved and
  prompt-injection PRs) with what to show and what to say. `scripts/demo.py [--only 1|2|6]` runs the demo PRs against
  the running stack and prints decision, scan id, trace id, report/Jaeger/Kibana links and KQL.
- Slack (`services/orchestrator/slack.py`) without `SLACK_WEBHOOK_URL` now logs "Slack notification skipped" with the exact
  message as `preview` (searchable in Kibana); with the webhook it posts as before. Note (resolved 2026-12-18): `SLACK_WEBHOOK_URL` was **not**
  in `.env` yet (earlier note said it was): create an Incoming Webhook for `#codeguardian-demo` and add it.
- Verified: PR 1 -> blocked (1 critical, awaiting_review); PR 2 -> approved, Slack preview with report + Jaeger links in ES.
- Slack live: webhook for `#codeguardian-demo` set in `.env`; PR 1 scan `scan-65516047c2ce` -> "Slack notification sent" (HTTP 200 from Slack).
- Backup (2026-12-18): `Desktop\CodeGuardian_AI_backups\CodeGuardian_AI_2026-12-18_working.zip` (project + .env + data, no .venv/node_modules) and image tags `codeguardian/<service>:backup-2026-12-18`; restore steps in `RESTORE.md` there.
- GitHub (2026-12-18): public repo https://github.com/YashrajaDomo/CodeGuardian-AI (branch `main`, link in `REPO_LINK.txt`). `.env`, `data/`, `.venv`, `node_modules`, `infra/.env.azure` are git-ignored; commits use the GitHub no-reply email; `.gitattributes` keeps `*.sh`/YAML/Dockerfiles LF.

## Real model locally + Foundry restored (2026-12-18)
- `foundry-yashraj-codeguard` had been deleted (soft-deleted) from the shared RG `Sample`; recovered with
  `az cognitiveservices account recover` (same endpoint, deployments `chat` = gpt-5-nano and `embed` kept) and protected
  with the delete lock `keep-foundry-yashraj-codeguard` (CanNotDelete).
- Local stack now runs on the real model: `.env` has `USE_MOCKS=false`, AOAI endpoint/key/deployments only, so memory
  (SQLite), storage (./data) and vectors (Chroma) stay local. Mock-mode `.env` kept in `Desktop\CodeGuardian_AI_backups\.env.before-azure`.
  Verified: chat "OK", embeddings 1536-d; PR 1 scan `scan-a03abb8b528f` -> block (1 critical), awaiting_review, Slack sent.
- `infra/setup.sh` gained `SKIP_SEARCH=true` (no Azure AI Search; apps use Chroma) and keeps FOUNDRY_* values on rerun.
- Azure redeploy was started and then stopped at the user's request (local stack is enough). Partially created, empty:
  id-yashraj-codeguard, law-yashraj-codeguardian, appi-yashraj-codeguardian, acryashrajcg27897, cae-yashraj-codeguardian,
  cosmos-yashraj-cg27897. `infra/.env.azure` unchanged. Real GitHub PR test still pending (needs a public orchestrator URL).
