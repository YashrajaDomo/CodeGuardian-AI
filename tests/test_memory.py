"""Phase 7 checkpoint: memory, feedback suppression, new/existing/fixed tagging, checkpointer."""
from typing import TypedDict

from fastapi import FastAPI
from fastapi.testclient import TestClient

from common.memory import get_memory
from evaluation.evaluate import evaluate_report
from services.orchestrator.feedback_api import router
from services.pipeline import run_scan


async def test_scan_twice_existing_and_false_positive_suppressed(fresh_memory):
    first = await run_scan("local:seeded_repo")
    assert first["status"] == "completed"
    r1 = first["report"]
    assert r1["summary"]["new"] == r1["summary"]["total"] > 0

    # developer marks the weak-hash finding as a false positive through the feedback API
    target = next(f for f in r1["findings"] if f["concept"] == "weak-hash")
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    assert client.post("/feedback", json={"repo": "local:seeded_repo", "fingerprint": target["fingerprint"],
                                          "decision": "false_positive", "reason": "legacy hash, scheduled"},
                       headers={"x-api-key": "test-key"}).status_code == 422  # user is mandatory
    resp = client.post("/feedback", json={"repo": "local:seeded_repo", "fingerprint": target["fingerprint"],
                                          "decision": "false_positive", "reason": "legacy hash, migration planned",
                                          "user": "alice", "title": target["title"], "concept": target["concept"]},
                       headers={"x-api-key": "test-key"})
    assert resp.status_code == 201
    assert client.get("/feedback", params={"repo": "local:seeded_repo"}).status_code == 401  # no API key

    second = await run_scan("local:seeded_repo")
    r2 = second["report"]
    assert r2["summary"]["existing"] == r2["summary"]["total"] and r2["summary"]["new"] == 0
    assert target["fingerprint"] not in {f["fingerprint"] for f in r2["findings"]}
    sup = r2["suppressed"]
    assert len(sup) == 1 and sup[0]["user"] == "alice" and sup[0]["decision"] == "false_positive"
    runs = client.get("/memory/runs", params={"repo": "local:seeded_repo"}, headers={"x-api-key": "test-key"}).json()
    assert len(runs) == 2


async def test_fixed_tagging(fresh_memory):
    first = await run_scan("local:seeded_repo")
    mem = get_memory()
    # simulate a previous run that also contained an issue that no longer exists
    run = mem.get_run(first["scan_id"])
    run["fingerprints"].append("deadbeefdeadbeefdead")
    mem.record_run(run)
    from common.models import Finding

    ghost = Finding.model_validate({**first["report"]["findings"][0], "fingerprint": "deadbeefdeadbeefdead",
                                    "file_path": "app/old.py"})
    mem.save_findings("local:seeded_repo", first["scan_id"], [ghost])
    second = await run_scan("local:seeded_repo")
    assert second["report"]["summary"]["fixed"] == 1
    assert any(d["fix_status"] == "fixed" for d in mem.findings_history("local:seeded_repo"))


async def test_pipeline_meets_success_criteria(fresh_memory):
    out = await run_scan("local:seeded_repo")
    res = evaluate_report(out["report"])
    assert res["recall"] >= 0.8 and res["vulnerability_recall"] >= 0.9 and res["false_positive_rate"] <= 0.2
    assert out["validation"].status == "approved"
    assert set(out["urls"]) == {"json", "html", "pdf"}


def test_langgraph_checkpointer_survives_restart():
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, interrupt

    from common.checkpoint import get_checkpointer

    class S(TypedDict, total=False):
        value: int
        decision: str

    def step(s: S) -> S:
        return {"value": s["value"] + 1}

    def review(s: S) -> S:
        return {"decision": interrupt({"ask": "approve?"})}

    def build(cp):  # noqa: ANN001
        g = StateGraph(S)
        g.add_node("step", step)
        g.add_node("review", review)
        g.add_edge(START, "step")
        g.add_edge("step", "review")
        g.add_edge("review", END)
        return g.compile(checkpointer=cp)

    cfg = {"configurable": {"thread_id": "t-restart"}}
    build(get_checkpointer()).invoke({"value": 1}, cfg)  # pauses at the interrupt
    app2 = build(get_checkpointer())  # "restart": new saver/connection on the same durable file
    assert app2.get_state(cfg).values["value"] == 2
    final = app2.invoke(Command(resume="approve"), cfg)
    assert final["decision"] == "approve"
