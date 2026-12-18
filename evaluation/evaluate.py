"""Precision / recall / F1 of a report against the seeded ground truth.

Matching: same file, |line - truth line| <= 3 and the same category; one-to-one.
Run: python -m evaluation.evaluate data/reports/<scan_id>.json
"""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

GROUND_TRUTH = Path(__file__).resolve().parent / "ground_truth.csv"
LINE_TOLERANCE = 3


def load_truth(path: Path = GROUND_TRUTH) -> list[dict]:
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["line"] = int(r["line"])
    return rows


def evaluate(findings: list[dict], truth: list[dict] | None = None) -> dict:
    truth = truth or load_truth()
    matched_truth: dict[str, dict] = {}
    false_positives = []
    for f in sorted(findings, key=lambda x: (x["file_path"], x["start_line"])):
        best = None
        for t in truth:
            if t["id"] in matched_truth or t["file"] != f["file_path"] or t["category"] != f["category"]:
                continue
            dist = min(abs(t["line"] - f["start_line"]), abs(t["line"] - f.get("end_line", f["start_line"])))
            if dist <= LINE_TOLERANCE and (best is None or dist < best[0]):
                best = (dist, t)
        if best:
            matched_truth[best[1]["id"]] = f
        else:
            false_positives.append(f)
    tp, fp = len(matched_truth), len(false_positives)
    fn = len(truth) - tp
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / len(truth) if truth else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    per_cat: dict[str, dict] = defaultdict(lambda: {"truth": 0, "found": 0})
    for t in truth:
        per_cat[t["category"]]["truth"] += 1
        per_cat[t["category"]]["found"] += t["id"] in matched_truth
    sev_ok = sum(1 for tid, f in matched_truth.items() if next(t for t in truth if t["id"] == tid)["severity"] == f["severity"])
    return {
        "tp": tp, "fp": fp, "fn": fn, "reported": tp + fp, "truth": len(truth),
        "precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3),
        "false_positive_rate": round(fp / (tp + fp), 3) if tp + fp else 0.0,
        "vulnerability_recall": round(per_cat["vulnerability"]["found"] / per_cat["vulnerability"]["truth"], 3)
        if per_cat["vulnerability"]["truth"] else 1.0,
        "severity_accuracy": round(sev_ok / tp, 3) if tp else 0.0,
        "per_category": {k: dict(v) for k, v in per_cat.items()},
        "missed": [t for t in truth if t["id"] not in matched_truth],
        "false_positives": [{"file": f["file_path"], "line": f["start_line"], "title": f["title"],
                             "category": f["category"]} for f in false_positives],
    }


def evaluate_report(report: dict) -> dict:
    return evaluate(report["findings"])


def append_results(row: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)


if __name__ == "__main__":
    rep = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    res = evaluate_report(rep)
    print(json.dumps({k: v for k, v in res.items() if k not in ("missed", "false_positives")}, indent=2))
    for m in res["missed"]:
        print("MISSED", m["id"], m["file"], m["line"], m["concept"])
    for f in res["false_positives"]:
        print("FP    ", f["file"], f["line"], f["title"])
