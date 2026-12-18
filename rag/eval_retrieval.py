"""Phase 4 checkpoint: ten test questions; a hit means an expected source/CWE appears in the top-k.

Run: python -m rag.eval_retrieval  -> writes evaluation/results/retrieval_eval.csv
"""
from __future__ import annotations

import csv
from pathlib import Path

from rag.ingest import ensure_ingested
from rag.retrieve import retrieve

QUERIES = [
    ("How should SQL queries be built safely in Python?", {"CWE-89"}),
    ("How do I run an external shell command without command injection?", {"CWE-78"}),
    ("Is it safe to unpickle data received from a client?", {"CWE-502"}),
    ("Where should database passwords and API keys be stored?", {"CWE-798"}),
    ("Which algorithm should be used to hash user passwords?", {"CWE-327"}),
    ("How do I generate a secure random password reset token?", {"CWE-330"}),
    ("How to handle re.match returning None before calling group?", {"CWE-476"}),
    ("What is the organisation policy on swallowing exceptions?", {"CWE-390"}),
    ("How to fix a dependency with a known CVE reported by pip-audit?", {"CWE-1035"}),
    ("Why is a mutable default argument a bug?", {"CWE-1188"}),
]


def run(k: int = 5, out: Path | None = None) -> tuple[int, list[dict]]:
    ensure_ingested()
    rows, hits = [], 0
    for q, expected in QUERIES:
        passages = retrieve(q, language="python", k=k)
        got = [p.cwe_id for p in passages]
        hit = bool(expected & set(got))
        hits += hit
        rows.append({"query": q, "expected": ";".join(sorted(expected)), "hit": hit,
                     "top_sources": " | ".join(f"{p.title} ({p.source})" for p in passages[:3])})
    out = out or Path(__file__).resolve().parent.parent / "evaluation" / "results" / "retrieval_eval.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return hits, rows


if __name__ == "__main__":
    import sys

    if "--azure" in sys.argv:
        from infra.smoke_test_aoai import load_azure_env

        load_azure_env()
    n, results = run()
    for r in results:
        print(("HIT " if r["hit"] else "MISS"), r["query"], "->", r["top_sources"])
    print(f"{n}/{len(results)} queries returned the expected source")
