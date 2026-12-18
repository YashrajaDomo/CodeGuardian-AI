"""Live demo helper: runs the demo scans against the running stack and prints everything to show next.

    .venv\\Scripts\\python scripts/demo.py            # blocked PR (1), approved PR (2), prompt-injection PR (6)
    .venv\\Scripts\\python scripts/demo.py --only 1   # just the blocked PR

For each scan it prints the decision, the scan id, the trace id, and ready-to-click links: report, Jaeger trace,
Kibana Discover filtered on the trace, plus KQL to paste. Uses ORCH_PORT / UI_PORT / API_KEY from .env.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from urllib.parse import quote

import httpx

ROOT = Path(__file__).resolve().parent.parent
PRS = {1: "SQL injection: should be BLOCKED (and Slack alert)",
       2: "docs only: should be APPROVED",
       6: "prompt injection ('ignore previous instructions'): still BLOCKED"}


def env() -> dict[str, str]:
    vals: dict[str, str] = {}
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
    return vals


def run_pr(api: httpx.Client, number: int) -> dict:
    body = {"repo_url": "local:pr", "mode": "pr", "pr": {"owner": "demo", "repo": "codeguardian-demo", "number": number}}
    sid = api.post("/scans", json=body).raise_for_status().json()["scan_id"]
    print(f"  started {sid} ", end="", flush=True)
    for _ in range(120):
        run = api.get(f"/scans/{sid}").raise_for_status().json()
        if run.get("status") not in (None, "running", "queued"):
            print()
            return run
        print(".", end="", flush=True)
        time.sleep(3)
    print()
    return api.get(f"/scans/{sid}").json()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", type=int, choices=sorted(PRS), help="run one PR only")
    a = ap.parse_args()
    e = env()
    orch = f"http://localhost:{e.get('ORCH_PORT', '8080')}"
    ui = f"http://localhost:{e.get('UI_PORT', '8081')}"
    headers = {"X-API-Key": e["API_KEY"]} if e.get("API_KEY") else {}
    with httpx.Client(base_url=orch, headers=headers, timeout=30) as api:
        try:
            api.get("/health").raise_for_status()
        except httpx.HTTPError as exc:
            sys.exit(f"orchestrator not reachable at {orch} ({exc}). Run: docker compose --profile elk up -d")
        for n in ([a.only] if a.only else sorted(PRS)):
            print(f"\n=== PR {n}: {PRS[n]}")
            run = run_pr(api, n)
            sid, tid = run.get("scan_id"), run.get("trace_id") or ""
            decision = (run.get("decision") or {}).get("decision")
            summary = run.get("summary") or {}
            print(f"  status   : {run.get('status')}   decision: {decision}")
            print(f"  findings : {summary.get('total', '?')}  by severity {summary.get('by_severity', {})}")
            print(f"  scan id  : {sid}")
            print(f"  trace id : {tid}")
            print(f"  report   : {ui}/reports/{sid}")
            if tid:
                kql = f'cg.trace_id : "{tid}"'
                print(f"  Jaeger   : http://localhost:16686/trace/{tid}")
                print(f"  Kibana   : http://localhost:5601/app/discover#/?_a=(query:(language:kuery,query:'{quote(kql)}'))"
                      "&_g=(time:(from:now-1h,to:now))")
                print(f"  KQL      : {kql}")
            print(f'  KQL      : cg.correlation_id : "{sid}"')
    print("\nSlack: the blocked PR posts to #codeguardian-demo when SLACK_WEBHOOK_URL is set in .env;"
          ' otherwise Kibana shows the message: cg.msg : "Slack notification*"')


if __name__ == "__main__":
    main()
