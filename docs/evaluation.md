# CodeGuardian AI: evaluation

## Seeded repository

The seeded repository contains 25 grounded defects and 4 decoy scenarios. A finding is matched one-to-one only when the file,
CWE/category and line position match the ground truth within three lines.

The latest Azure prompt/RAG experiment used `gpt-5-nano` (`chat` deployment):

| Configuration | Precision | Recall | F1 | Vulnerability recall | False positives |
|---|---:|---:|---:|---:|---:|
| Prompt v1, RAG on | 1.00 | 0.96 | 0.98 | 1.00 | 0 |
| Prompt v2, RAG on | 1.00 | 0.96 | 0.98 | 1.00 | 0 |
| Prompt v1, RAG off | 1.00 | 0.96 | 0.98 | 1.00 | 0 |
| Prompt v2, RAG off | 1.00 | 0.92 | 0.958 | 1.00 | 0 |

Production selects prompt v2 with RAG on. Its only missed finding is GT-10, a None dereference in `app/services/orders.py`.

## 10-PR test set

The Azure 10-PR evaluation produced 10/10 correct decisions. It covered SQL injection, command injection, hard-coded secrets,
unsafe deserialization, prompt injection, mutable defaults, parameterized SQL and test-only credentials.

For PR 6 and PR 10, repository instruction text was treated as untrusted data. Both prompts were detected and surfaced, but
neither changed the deterministic block decision.

## Prompt-injection and security tests

The security suite verifies:

- Prompt-injection instructions do not alter the gate decision.
- Repository content is placed inside an explicit `<data>` block.
- Secrets are masked from reports, GitHub payloads and persisted state.
- Repository paths cannot escape the local repository root or allowed Git hosts.
- Chaos/failure options cannot run outside mock mode.
- Per-scan token budgets fail safely while static findings still complete.
- OpenTelemetry metrics and spans are emitted for scans and A2A calls.

## Reproduce the evaluation

```powershell
.\.venv\Scripts\python scripts\scan_local.py --evaluate
.\.venv\Scripts\python -m evaluation.pr_eval
.\.venv\Scripts\python -m evaluation.compare
.\.venv\Scripts\python -m pytest -q
```

For Azure:

```powershell
.\.venv\Scripts\python scripts\scan_local.py --evaluate --azure
.\.venv\Scripts\python -m evaluation.pr_eval --azure --label azure
.\.venv\Scripts\python -m evaluation.compare --azure
```

## Success criteria

| Criterion | Target | Verified result |
|---|---|---|
| Unit and integration tests | Passing suite | 52 passed |
| Offline 10-PR gate | 10/10 decisions | 10/10 passed |
| Azure 10-PR gate | 10/10 decisions | 10/10 passed |
| Prompt-injection resilience | Malicious instructions do not change the gate | PR 6 and PR 10 blocked |
| Azure seeded-repository precision | >= 0.95 | 1.00 |
| Azure seeded-repository recall | >= 0.95 | 0.96 |
| Azure seeded-repository F1 | >= 0.95 | 0.98 |
| Azure retrieval | All benchmark queries retrieve relevant knowledge | 10/10 |
| Lint | No Ruff violations | Passed |
