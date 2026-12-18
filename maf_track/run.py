"""Run the MAF track on a PR:  python -m maf_track.run --pr 1 [--variant concurrent] [--azure]

Uses the mock GitHub fixtures (evaluation/pr_fixtures) unless GITHUB_MOCK=false.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", default="demo")
    ap.add_argument("--repo", default="shop")
    ap.add_argument("--pr", type=int, default=1)
    ap.add_argument("--variant", choices=["sequential", "concurrent"], default="sequential")
    ap.add_argument("--azure", action="store_true", help="use the Azure resources in infra/.env.azure")
    a = ap.parse_args()
    if a.azure:
        from infra.smoke_test_aoai import load_azure_env

        load_azure_env()
    from maf_track.workflows import run_pr

    out = asyncio.run(run_pr(a.owner, a.repo, a.pr, a.variant))
    print(json.dumps({k: v for k, v in out.items() if k != "gate_result"}, indent=2, default=str))
    return 0 if "error" not in out else 1


if __name__ == "__main__":
    sys.exit(main())
