"""Unit tests for M13 AgenticOps: trace writing, offline replay, drift, and dashboard."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from schemas.models import TraceKind, TraceRecord
from services.agentops import main as agentops


@pytest.fixture(autouse=True)
def isolate_agentops_storage(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    with TemporaryDirectory(prefix="agentops-test-", dir=agentops.TRACES_DIR) as directory:
        test_storage = Path(directory)
        monkeypatch.setattr(agentops, "TRACES_DIR", test_storage)
        monkeypatch.setattr(agentops, "DRIFT_FILE", test_storage / "drift_reports.jsonl")
        agentops._run_traces = defaultdict(list)
        agentops._drift_reports = []
        agentops._verdict_history = []
        agentops._op_counters = Counter()
        yield


def test_trace_replay_and_dashboard() -> None:
    client = TestClient(agentops.app)
    rec = TraceRecord(
        run_id="run_test_13",
        step_id=1,
        agent="kb_retriever",
        kind=TraceKind.TOOL_CALL,
        tool="search_kb",
        input={"query": "devtools"},
        output={"count": 4},
        cost_usd=0.002,
        cost_basis="estimated",
        latency_ms=42,
        latency_basis="measured",
        cache_hit=True,
    )
    assert client.post("/trace", json=rec.model_dump()).status_code == 200
    trace = client.get("/runs/run_test_13/trace").json()
    assert trace["step_count"] >= 1
    assert trace["total_cost_usd"] >= 0.002
    assert trace["latency_measurement"] == "measured"

    replay = client.post("/runs/run_test_13/replay").json()
    assert replay["mode"] == "offline_replay"
    assert replay["replay_cost_usd"] == 0.0

    dash = client.get("/dashboard").json()
    assert dash["total_runs"] >= 1
    assert dash["cache_hit_rate"] > 0.0


def test_drift_reports_unknown_freshness_without_fetch_timestamp() -> None:
    client = TestClient(agentops.app)
    response = client.post(
        "/drift/report",
        json={
            "kb_stats": {"total_cards": 8, "sources": {"demo": 8}, "niches": {"devtools": 8}},
            "verdicts": ["GO", "NO-GO"],
        },
    )
    assert response.status_code == 200
    report = response.json()
    assert report["freshness"]["status"] == "unknown"
    assert report["status"] == "freshness_unknown"
    assert report["verdict_shift_distance"] is None


def test_trace_rejects_path_like_run_id() -> None:
    client = TestClient(agentops.app)
    response = client.post(
        "/trace",
        json={
            "run_id": "../escape",
            "step_id": 1,
            "agent": "test",
            "kind": "decision",
        },
    )
    assert response.status_code == 422


def test_registry_exposes_versioned_scorer_prompt_text() -> None:
    registry = TestClient(agentops.app).get("/registry").json()
    assert registry["prompt_registry"]["scorer_system"] == "scorer-system@p1"
    assert "score, confidence" in registry["prompt_templates"]["scorer_system"]
    assert "{dimension}" in registry["prompt_templates"]["scorer_user"]
