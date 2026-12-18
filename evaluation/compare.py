"""Experiment (guide 8.3): two prompt versions x two retrieval settings on the same seeded repository.

  python -m evaluation.compare --azure          # 4 full scans with gpt-5-nano + Azure AI Search
  python -m evaluation.compare                  # offline (heuristic model: prompts make no difference)

Writes evaluation/results/comparison.csv (precision, recall, F1, vulnerability recall, FP, tokens, duration per
configuration) and appends each run to runs.csv. The production setting is chosen by `choice_key`.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIGS = [("v1", True), ("v2", True), ("v1", False), ("v2", False)]


async def run_one(prompt: str, rag: bool, prefix: str) -> dict:
    from common.config import reset_settings
    from evaluation.evaluate import append_results, evaluate_report

    os.environ["PROMPT_VERSION"] = prompt
    os.environ["USE_RAG"] = "true" if rag else "false"
    reset_settings()
    from services.pipeline import run_scan

    out = await run_scan("local:seeded_repo", None)
    rep = out["report"]
    res = evaluate_report(rep)
    label = f"{prefix}-prompt-{prompt}-rag-{'on' if rag else 'off'}"
    row = {"label": label, "scan_id": out["scan_id"], "prompt": prompt, "rag": rag, "model": rep["scan"]["model"],
           "precision": res["precision"], "recall": res["recall"], "f1": res["f1"], "tp": res["tp"], "fp": res["fp"],
           "fn": res["fn"], "vuln_recall": res["vulnerability_recall"], "severity_accuracy": res["severity_accuracy"]}
    append_results(row, HERE / "results" / "runs.csv")
    tokens = (rep["scan"].get("tokens") or {}).get("total_tokens", 0)
    cited = sum(bool(f.get("citations")) for f in rep["findings"])
    return row | {"citation_coverage": round(cited / max(1, len(rep["findings"])), 3), "tokens": tokens, "duration_s": rep["scope"].get("duration_s"),
                  "missed": ";".join(m["id"] for m in res["missed"]),
                  "false_positives": ";".join(f"{f['file']}:{f['line']}" for f in res["false_positives"])}


def choice_key(r: dict) -> tuple:
    """Selection rule: F1, then vulnerability recall, then citation coverage (the report spec requires a source
    citation per finding), then the injection-hardened prompt (v2), then fewer tokens."""
    return (float(r["f1"]), float(r["vuln_recall"]), float(r.get("citation_coverage") or 0),
            r["prompt"] == "v2", -int(r["tokens"] or 0))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--azure", action="store_true")
    ap.add_argument("--prefix", default=None)
    a = ap.parse_args()
    sys.path.insert(0, str(HERE.parent))
    if a.azure:
        from infra.smoke_test_aoai import load_azure_env

        load_azure_env()
    prefix = a.prefix or ("p13-azure" if a.azure else "p13-mock")
    rows = []
    for prompt, rag in CONFIGS:
        r = asyncio.run(run_one(prompt, rag, prefix))
        print(f"{r['label']:<32} P={r['precision']:.3f} R={r['recall']:.3f} F1={r['f1']:.3f} "
              f"vulnR={r['vuln_recall']:.2f} FP={r['fp']} tokens={r['tokens']} {r['duration_s']}s")
        rows.append(r)
    best = max(rows, key=choice_key)
    for r in rows:
        r["chosen"] = r is best
    with (HERE / "results" / "comparison.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"chosen: {best['label']}")


if __name__ == "__main__":
    main()
