"""CLI: run the Phase 1 agent chain on a repository and (optionally) evaluate it.

Examples:
  python scripts/scan_local.py --repo local:seeded_repo --evaluate
  python scripts/scan_local.py --repo local:seeded_repo --baseline --evaluate     # Phase 5 baseline
  python scripts/scan_local.py --repo https://github.com/<owner>/<repo> --ref main
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="local:seeded_repo")
    ap.add_argument("--ref", default=None)
    ap.add_argument("--baseline", action="store_true", help="skip the Code Validation Agent (Phase 5 baseline)")
    ap.add_argument("--no-rag", action="store_true")
    ap.add_argument("--prompt", default=None, help="prompt version v1|v2")
    ap.add_argument("--evaluate", action="store_true")
    ap.add_argument("--label", default=None, help="label written to evaluation/results/runs.csv")
    ap.add_argument("--azure", action="store_true", help="use the Azure resources in infra/.env.azure (USE_MOCKS=false)")
    a = ap.parse_args()
    if a.azure:
        from infra.smoke_test_aoai import load_azure_env

        load_azure_env()
    if a.no_rag:
        os.environ["USE_RAG"] = "false"
    if a.prompt:
        os.environ["PROMPT_VERSION"] = a.prompt

    from common.config import reset_settings

    reset_settings()
    from services.pipeline import run_scan

    out = asyncio.run(run_scan(a.repo, a.ref, baseline=a.baseline))
    rep = out["report"]
    print(json.dumps({"scan_id": out["scan_id"], "status": out["status"], "summary": rep["summary"],
                      "urls": out["urls"], "validation": out["validation"].status,
                      "rejected": rep["rejected_count"]}, indent=2))
    if a.evaluate:
        from evaluation.evaluate import append_results, evaluate_report

        res = evaluate_report(rep)
        print(json.dumps({k: v for k, v in res.items() if k not in ("missed", "false_positives")}, indent=2))
        for m in res["missed"]:
            print("MISSED", m["id"], m["file"], m["line"], m["concept"])
        for f in res["false_positives"]:
            print("FP    ", f["file"], f["line"], f["title"])
        label = a.label or ("baseline" if a.baseline else "validated")
        append_results({"label": label, "scan_id": out["scan_id"], "prompt": rep["scan"]["prompt_version"],
                        "rag": rep["scan"]["rag"], "model": rep["scan"]["model"], "precision": res["precision"],
                        "recall": res["recall"], "f1": res["f1"], "tp": res["tp"], "fp": res["fp"], "fn": res["fn"],
                        "vuln_recall": res["vulnerability_recall"], "severity_accuracy": res["severity_accuracy"]},
                       Path(__file__).resolve().parent.parent / "evaluation" / "results" / "runs.csv")


if __name__ == "__main__":
    main()
