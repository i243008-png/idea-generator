"""Unit tests for M13 AgenticOps: trace writing, offline replay, drift, and dashboard."""

from __future__ import annotations

from fastapi.testclient import TestClient

from schemas.models import TraceKind, TraceRecord
from services.agentops.main import app


def test_trace_replay_and_dashboard() -> None:
    client = TestClient(app)
    rec = TraceRecord(
        run_id="run_test_13",
        step_id=1,
        agent="kb_retriever",
        kind=TraceKind.TOOL_CALL,
        tool="search_kb",
        input={"query": "devtools"},
        output={"count": 4},
        cost_usd=0.002,
        latency_ms=42,
        cache_hit=True,
    )
    assert client.post("/trace", json=rec.model_dump()).status_code == 200
    trace = client.get("/runs/run_test_13/trace").json()
    assert trace["step_count"] >= 1
    assert trace["total_cost_usd"] >= 0.002

    replay = client.post("/runs/run_test_13/replay").json()
    assert replay["mode"] == "offline_replay"
    assert replay["replay_cost_usd"] == 0.0

    dash = client.get("/dashboard").json()
    assert dash["total_runs"] >= 1
    assert dash["cache_hit_rate"] > 0.0
