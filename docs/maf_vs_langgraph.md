# Microsoft Agent Framework vs LangGraph: CodeGuardian AI comparison (guide Phase 11B)

**Versions used:** LangGraph 1.3.3 (with langgraph-checkpoint-sqlite 3.2.0) · Microsoft Agent Framework: agent-framework-core 1.27.0,
agent-framework-openai 1.18.2, agent-framework-orchestrations 1.4.2 · azure-ai-projects 2.12.0 (Foundry Agent Service) · model: Azure OpenAI gpt-5-nano.

**What was built with each framework**
- **LangGraph** (`services/orchestrator/graph.py`, `runner.py`): the production workflow. It has 9 nodes and a fan-out over file groups merged with reducers.
  Report rebuilds loop at most twice, then the run fails closed. A global time budget applies, a human-review interrupt handles blocked PRs, and an SQLite checkpointer keeps state.
  A FastAPI wrapper adds SSE events.
- **MAF** (`maf_track/`): the PR Gate Agent is an `Agent` that uses the deterministic policy as a function tool, a publishing tool, and github-mcp through `MCPStreamableHTTPTool`.
  Two `WorkflowBuilder` workflows chain Scanner, Validator and PR Gate: one sequential (`add_chain`) and one concurrent (`add_fan_out_edges`/`add_fan_in_edges` running security and quality scans in parallel).
  Both call the same A2A agents as LangGraph.

| Dimension | LangGraph | Microsoft Agent Framework |
|---|---|---|
| **Lines of code** (non-blank, no comments/docstrings) | 388 graph + 77 runner + 48 events = **513** (all 9 nodes, retries, fail-closed routing, interrupt, SSE) | 109 workflows + 87 agent = **196** (prepare, scan, validate, gate; no retry loop, interrupt or SSE) |
| **State handling** | One typed `ScanState` (TypedDict); reducers (`operator.add`) merge parallel branches; conditional edges read the state | Typed messages flow between executors (`ScanTask` → `ScanOutcome` → `ValidatedSet`); executors can share data through `ctx.set_state`; fan-in delivers a `list[ScanOutcome]` |
| **Routing / control flow** | Conditional edges, `Send` fan-out, explicit loop (validate_report → build_report) | Edges, fan-out/fan-in, switch-case and multi-selection edge groups; loops need an explicit edge back plus `max_iterations` |
| **Human-in-the-loop** | `interrupt()` in `human_review`, then resume with `Command(resume=...)` on the same thread id. Used in production for PR overrides | `ctx.request_info(...)` with responses passed to `workflow.run(responses=...)`; the orchestrations builders add `with_request_info()`. Not used in our PR flow |
| **Checkpointing** | Pluggable savers (SQLite, Postgres, …), one thread per scan, survives restarts; we resume blocked PRs days later | `checkpoint_storage` on `WorkflowBuilder` with resume by `checkpoint_id` (file or in-memory storage out of the box) |
| **Agents and tools** | The graph orchestrates; agents are plain LangChain code (structured output, tools) | First-class `Agent` with a tool loop, middleware, MCP tools (`MCPStreamableHTTPTool`) and chat clients for Azure OpenAI and Foundry. The PR gate needed ~90 lines |
| **Observability** | Our own events and A2A traces, plus OpenTelemetry (Phase 13); LangSmith optional | Built-in OpenTelemetry (`agent_framework.observability`) for agent and tool spans; integrates with Foundry tracing |
| **Deployment** | Any Python host; our orchestrator is a FastAPI container on Container Apps | Any Python host; also fits Foundry hosted agents and Azure Functions durable agents (`agent-framework-azurefunctions`) |
| **Determinism** | The graph decides the route; the LLM only runs inside nodes | The workflow is deterministic, but an `Agent` chooses its own tool calls. Our gate keeps the decision in a tool and re-applies it if the model skips a call |

**Observed behaviour (same PR fixtures, Azure gpt-5-nano)**
- MAF concurrent workflow on PR 1: the agent called `decide_gate` and then `publish_gate_result` on its own and wrote the summary. Result: **block**.
  The security scan took 12.9 s and the quality scan 8.3 s, in parallel; 46.9 s end to end. PR 2: **approve**.
- LangGraph on the same PRs: **block** (paused at `human_review`, and the override was recorded) and **approve**.
  The full seeded-repo scan reached precision 1.00, recall 0.96 and F1 0.98.

**Conclusion.** LangGraph is the better fit for the governed gate. Explicit fail-closed routing, a bounded retry loop and a durable interrupt/resume are what a merge-blocking control needs, and every decision path stays visible in one graph.
MAF is more concise for agent-centric pieces: tool-calling agents, MCP tools, concurrent fan-out. It also integrates with Foundry and Azure-native hosting, so it suits the PR Gate agent and future Microsoft-hosted agents.
The two interoperate through A2A, so either framework can call the other's agents. Note that MAF and Foundry are evolving quickly (MAF went from 1.0 to 1.27 in months), so pin versions.
