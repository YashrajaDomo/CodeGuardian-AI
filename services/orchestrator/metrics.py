"""Dashboard metrics and evaluation results for the UI (computed from run records and evaluation CSVs)."""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from pathlib import Path

from common.memory import get_memory

RESULTS = Path(__file__).resolve().parents[2] / "evaluation" / "results"
SEVERITIES = ["critical", "major", "minor", "info"]
CATEGORIES = ["vulnerability", "bug", "error", "code_smell"]


def _num(v):  # noqa: ANN001
    try:
        f = float(v)
        return int(f) if f.is_integer() and "." not in str(v) else f
    except (TypeError, ValueError):
        return v


def read_csv(name: str) -> list[dict]:
    p = RESULTS / name
    if not p.exists():
        return []
    with p.open(encoding="utf-8") as fh:
        return [{k: _num(v) if k not in ("label", "scan_id", "query", "expected", "top_sources", "prompt", "model")
                 else v for k, v in row.items()} for row in csv.DictReader(fh)]


def light_run(r: dict) -> dict:
    return {k: v for k, v in r.items() if k not in ("events", "trace", "fingerprints")}


def dashboard(limit: int = 500) -> dict:
    runs = get_memory().list_runs(None, limit)
    done = [r for r in runs if r.get("status") in ("completed", "overridden", "awaiting_review", "rejected", "failed")]
    per_day: dict[str, dict] = defaultdict(lambda: {"scans": 0, "blocked": 0, "failed": 0})
    sev, cat = Counter(), Counter()
    durations, tokens, rejections = [], [], []
    pr_runs = [r for r in done if r.get("mode") == "pr"]
    blocked = 0
    for r in done:
        day = (r.get("created_at") or "")[:10]
        per_day[day]["scans"] += 1
        if r.get("status") == "failed":
            per_day[day]["failed"] += 1
        gate = r.get("gate") or r.get("decision") or {}
        if r.get("mode") == "pr" and gate.get("decision") == "block":
            blocked += 1
            per_day[day]["blocked"] += 1
        summ = r.get("summary") or {}
        sev.update({k: v for k, v in (summ.get("by_severity") or {}).items()})
        cat.update({k: v for k, v in (summ.get("by_category") or {}).items()})
        if r.get("duration_s"):
            durations.append(float(r["duration_s"]))
        if (r.get("tokens") or {}).get("total_tokens") is not None:
            tokens.append(int(r["tokens"]["total_tokens"]))
        total, rej = summ.get("total", 0), r.get("rejected", 0) or 0
        if total + rej:
            rejections.append(rej / (total + rej))
    files = Counter()
    for r in done[:50]:
        for f in r.get("top_files", []) or []:
            files[f] += 1
    avg = lambda xs: round(sum(xs) / len(xs), 2) if xs else 0  # noqa: E731
    return {
        "kpis": {"scans": len(done), "running": sum(1 for r in runs if r.get("status") == "running"),
                 "awaiting_review": sum(1 for r in runs if r.get("status") == "awaiting_review"),
                 "avg_duration_s": avg(durations), "block_rate": round(blocked / len(pr_runs), 3) if pr_runs else 0,
                 "validator_rejection_rate": round(avg(rejections), 3), "avg_tokens_per_scan": avg(tokens),
                 "findings_total": sum(sev.values()), "failed": sum(1 for r in done if r.get("status") == "failed"),
                 "pr_scans": len(pr_runs)},
        "per_day": [{"day": d, **v} for d, v in sorted(per_day.items()) if d],
        "by_severity": [{"severity": s, "count": sev.get(s, 0)} for s in SEVERITIES],
        "by_category": [{"category": c, "count": cat.get(c, 0)} for c in CATEGORIES],
        "durations": [{"scan_id": r["scan_id"], "duration_s": r.get("duration_s") or 0,
                       "tokens": (r.get("tokens") or {}).get("total_tokens", 0)} for r in reversed(done[:30])],
        "top_files": [{"file": f, "scans": n} for f, n in files.most_common(8)],
        "recent": [light_run(r) for r in runs[:12]],
    }


_PROM_CACHE: dict = {"at": 0.0, "text": ""}
PROM_CACHE_SECONDS = 5  # scrapes inside this window reuse the last result (memory may be Cosmos DB in Azure)


def _esc(v: object) -> str:
    return str(v).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def prometheus_text(limit: int = 5000) -> str:
    """Prometheus text exposition (format 0.0.4) of the stored run records.

    Values are recomputed from memory (not in-process counters), so they survive restarts and stay identical across
    replicas; hence every series is a gauge. Only aggregate counts: no repo names, paths or finding text.
    """
    import time
    from datetime import datetime

    now = time.time()
    if _PROM_CACHE["text"] and now - _PROM_CACHE["at"] < PROM_CACHE_SECONDS:
        return _PROM_CACHE["text"]
    runs = get_memory().list_runs(None, limit)
    by_status: Counter = Counter()
    decisions: Counter = Counter()
    sev, cat = Counter(), Counter()
    durations, tokens = [], []
    rejected = kept = 0
    last_ts = 0.0
    for r in runs:
        mode, status = r.get("mode") or "full", r.get("status") or "unknown"
        by_status[(mode, status)] += 1
        gate = r.get("gate") or r.get("decision") or {}
        if mode == "pr" and gate.get("decision"):
            decisions[gate["decision"]] += 1
        summ = r.get("summary") or {}
        sev.update(summ.get("by_severity") or {})
        cat.update(summ.get("by_category") or {})
        if status == "running":
            continue
        if r.get("duration_s"):
            durations.append(float(r["duration_s"]))
        if (r.get("tokens") or {}).get("total_tokens") is not None:
            tokens.append(int(r["tokens"]["total_tokens"]))
        kept += int(summ.get("total", 0) or 0)
        rejected += int(r.get("rejected", 0) or 0)
        try:
            last_ts = max(last_ts, datetime.fromisoformat(str(r.get("created_at"))).timestamp())
        except ValueError:
            pass

    lines: list[str] = []

    def metric(name: str, help_: str, samples: list[tuple[dict, float]]) -> None:
        lines.append(f"# HELP codeguardian_{name} {help_}")
        lines.append(f"# TYPE codeguardian_{name} gauge")
        for labels, value in samples:
            lab = ",".join(f'{k}="{_esc(v)}"' for k, v in labels.items())
            lines.append(f"codeguardian_{name}{{{lab}}} {value}" if lab else f"codeguardian_{name} {value}")

    metric("scans", "Stored scan runs by mode and status.",
           [({"mode": m, "status": s}, n) for (m, s), n in sorted(by_status.items())])
    metric("scans_running", "Scans currently running.", [({}, sum(n for (_, s), n in by_status.items()
                                                                     if s == "running"))])
    metric("pr_decisions", "PR gate decisions.", [({"decision": d}, n) for d, n in sorted(decisions.items())])
    metric("findings", "Validated findings across stored runs, by severity.",
           [({"severity": s}, sev.get(s, 0)) for s in SEVERITIES])
    metric("findings_by_category", "Validated findings across stored runs, by category.",
           [({"category": c}, cat.get(c, 0)) for c in CATEGORIES])
    metric("validator_rejected", "Candidate findings rejected by the validator.", [({}, rejected)])
    metric("validator_kept", "Candidate findings kept by the validator.", [({}, kept)])
    metric("scan_duration_seconds_sum", "Total duration of finished scans.", [({}, round(sum(durations), 3))])
    metric("scan_duration_seconds_count", "Finished scans with a duration.", [({}, len(durations))])
    metric("tokens_sum", "LLM tokens used by finished scans.", [({}, sum(tokens))])
    metric("last_scan_timestamp_seconds", "Start time of the newest finished scan (Unix).", [({}, last_ts)])
    text = "\n".join(lines) + "\n"
    _PROM_CACHE.update(at=now, text=text)
    return text


def evaluation() -> dict:
    runs = read_csv("runs.csv")
    comparison = read_csv("comparison.csv")
    return {"runs": runs, "retrieval": read_csv("retrieval_eval.csv"), "comparison": comparison,
            "pr_tests": read_csv("pr_tests.csv"), "injection": read_csv("injection_tests.csv"),
            "targets": {"recall": 0.8, "max_fp_rate": 0.2}}
