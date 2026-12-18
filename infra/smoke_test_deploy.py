"""Phase 12 checkpoint against the deployed Container Apps (orchestrator public URL, everything else internal).

  python infra/smoke_test_deploy.py [--url https://cg-orchestrator...] [--skip-full]

Checks: /health; every agent discovered over A2A (internal ingress); internal services are not reachable from
outside; a PR that adds SQL injection is blocked and a docs-only PR approved (GitHub mock unless GITHUB_MOCK=false);
optional full scan with report URLs; a signed webhook delivery is accepted and an unsigned one rejected.
The API key and webhook secret are read from Key Vault with your az login and never printed.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx

ENV = Path(__file__).resolve().parent / ".env.azure"


def az(*args: str) -> str:
    return subprocess.run(["az", *args, "-o", "tsv"], capture_output=True, text=True, check=True, shell=sys.platform == "win32").stdout.strip()


def env() -> dict:
    return dict(line.split("=", 1) for line in ENV.read_text().splitlines() if "=" in line and not line.startswith("#"))


def wait(c: httpx.Client, sid: str, limit: int = 900) -> dict:
    t0 = time.time()
    while time.time() - t0 < limit:
        st = c.get(f"/scans/{sid}").json()
        if st["status"] not in ("running", "queued") and not st.get("running"):  # graph task finished, trace stored
            return st
        time.sleep(5)
    raise TimeoutError(sid)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url")
    ap.add_argument("--skip-full", action="store_true")
    a = ap.parse_args()
    e = env()
    kv = e["KEYVAULT_URL"].split("//")[1].split(".")[0]
    url = a.url or "https://" + az("containerapp", "show", "-g", e["RG"], "-n", "cg-orchestrator",
                                   "--query", "properties.configuration.ingress.fqdn")
    key = az("keyvault", "secret", "show", "--vault-name", kv, "-n", "api-key", "--query", "value")
    secret = az("keyvault", "secret", "show", "--vault-name", kv, "-n", "webhook-secret", "--query", "value")
    ok = True

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        ok &= bool(cond)
        print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")

    with httpx.Client(base_url=url, headers={"X-API-Key": key}, timeout=60) as c:
        check("orchestrator /health", c.get("/health").status_code == 200, url)
        check("API rejects a missing key", httpx.get(url + "/scans", timeout=30).status_code == 401)
        cfg = c.get("/config").json()
        check("Azure mode", cfg["use_mocks"] is False, cfg["model"])
        for _ in range(12):  # idle agents scale to zero: allow a few cold starts
            agents = c.get("/agents", timeout=180).json()
            if all(x.get("card") for x in agents):
                break
            time.sleep(15)
        check("5 agents discovered over A2A (internal ingress)", len(agents) == 5 and all(
            x.get("mode") == "a2a" and x.get("card") for x in agents),
            ", ".join(f"{x['id']}:{'card' if x.get('card') else 'no card'}" for x in agents))
        internal = url.replace("cg-orchestrator", "cg-scanner-agent")
        try:
            r = httpx.get(internal + "/health", timeout=15)
            check("agents not reachable from the internet", r.status_code in (403, 404), f"HTTP {r.status_code}")
        except httpx.HTTPError as exc:
            check("agents not reachable from the internet", True, type(exc).__name__)

        res = {}
        for n in (1, 2):
            sid = c.post("/scans", json={"repo_url": "local:pr", "mode": "pr",
                                         "pr": {"owner": "demo", "repo": "azure", "number": n}}).json()["scan_id"]
            res[n] = wait(c, sid)
        d1, d2 = ((res[n].get("decision") or {}).get("decision") for n in (1, 2))
        check("PR 1 (SQL injection) blocked", d1 == "block", f"{res[1]['status']} {res[1].get('duration_s')}s")
        check("PR 2 (docs) approved", d2 in ("approve", "approve_with_warnings"), f"{res[2]['status']}")
        hops = {(t["agent"], t["mode"]) for t in res[1].get("trace", [])}
        check("PR scan crossed all agents over A2A with one correlation id",
              {a for a, m in hops if m == "a2a"} >= {"scanner", "validator", "report", "report-validator", "pr-gate"}
              and all(t["scan_id"] == res[1]["scan_id"] for t in res[1].get("trace", [])))

        body = json.dumps({"action": "opened", "repository": {"full_name": "demo/azure-hook", "clone_url": "local:pr"},
                           "pull_request": {"number": 2, "title": "docs", "head": {"sha": "2" * 40, "ref": "d"},
                                            "base": {"ref": "main"}, "user": {"login": "dev"}, "html_url": "x"}}).encode()
        h = {"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": f"smoke-{int(time.time())}",
             "Content-Type": "application/json"}
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        check("unsigned webhook rejected", httpx.post(url + "/webhooks/github", content=body, headers=h, timeout=30).status_code == 401)
        r = httpx.post(url + "/webhooks/github", content=body, headers=h | {"X-Hub-Signature-256": sig}, timeout=30)
        check("signed webhook accepted", r.status_code == 202, r.text[:80])

        if not a.skip_full:
            sid = c.post("/scans", json={"repo_url": "local:seeded_repo"}).json()["scan_id"]
            st = wait(c, sid, 1800)
            check("full scan of the seeded repository", st["status"] == "completed",
                  f"{(st.get('summary') or {}).get('total')} findings, {st.get('duration_s')}s, report {bool(st.get('urls'))}")
    print("ALL PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
