"""PR gate decision policy (guide section 4.4). Deterministic code, never the LLM, makes the decision.

| Condition on validated findings in the PR                         | Decision                  |
|-------------------------------------------------------------------|---------------------------|
| any critical/major vulnerability, bug or error                    | block                     |
| only minor findings or code smells                                | approve_with_warnings     |
| no findings                                                       | approve                   |
| scan failed, timed out, or report validation failed               | block (fail closed)       |
| reviewer override                                                 | approve_override (recorded)|
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from common.models import Category, Finding, Severity
from common.severity import is_blocking

APPROVE, APPROVE_WARN, BLOCK, OVERRIDE = "approve", "approve_with_warnings", "block", "approve_override"


@dataclass
class GateDecision:
    decision: str
    reason: str
    fail_closed: bool = False
    blocking: list[str] = field(default_factory=list)  # finding ids
    counts: dict[str, int] = field(default_factory=dict)
    conclusion: str = "success"  # GitHub check conclusion
    review_event: str = "APPROVE"

    def to_dict(self) -> dict:
        return asdict(self)


def severity_counts(findings: list[Finding]) -> dict[str, int]:
    counts = {s.value: 0 for s in Severity}
    for f in findings:
        counts[f.severity.value] += 1
    return counts


def decide(findings: list[Finding], scan_status: str = "completed", report_status: str = "approved",
           errors: list[str] | None = None) -> GateDecision:
    counts = severity_counts(findings)
    if scan_status != "completed" or report_status != "approved" or errors:
        why = "; ".join(errors or []) or f"scan {scan_status}, report {report_status}"
        return GateDecision(BLOCK, f"Fail closed: {why}. A human re-run is required.", True, [], counts,
                            "failure", "REQUEST_CHANGES")
    blocking = [f for f in findings if is_blocking(f.category, f.severity)]
    if blocking:
        kinds = sorted({f"{f.severity.value} {f.category.value}" for f in blocking})
        return GateDecision(BLOCK, f"{len(blocking)} blocking finding(s): {', '.join(kinds)}.", False,
                            [f.id for f in blocking], counts, "failure", "REQUEST_CHANGES")
    if findings:
        return GateDecision(APPROVE_WARN, f"No blocking findings; {len(findings)} warning(s) (minor or code smell).",
                            False, [], counts, "success", "APPROVE")
    return GateDecision(APPROVE, "No findings.", False, [], counts, "success", "APPROVE")


def override(previous: dict, user: str, reason: str) -> GateDecision:
    if not reason or len(reason.strip()) < 10:
        raise ValueError("an override needs a reason of at least 10 characters")
    return GateDecision(OVERRIDE, f"Approved by reviewer override ({user}): {reason.strip()}", False,
                        previous.get("blocking", []), previous.get("counts", {}), "success", "APPROVE")


__all__ = ["APPROVE", "APPROVE_WARN", "BLOCK", "OVERRIDE", "Category", "GateDecision", "decide", "override",
           "severity_counts"]
