"""End-to-end state-machine tests for M3 Orchestrator (in-process mode)."""

from __future__ import annotations

import os
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ["ORCHESTRATOR_INPROCESS"] = "1"
os.environ["DISABLE_EXTERNAL_STORES"] = "1"

import pytest
from fastapi.testclient import TestClient

from schemas.models import StudentProfile
from services.agentops import main as agentops
from services.orchestrator.main import app


@pytest.fixture(autouse=True)
def isolate_agentops_storage(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    with TemporaryDirectory(prefix="orchestrator-agentops-test-", dir=agentops.TRACES_DIR) as directory:
        test_storage = Path(directory)
        monkeypatch.setattr(agentops, "TRACES_DIR", test_storage)
        monkeypatch.setattr(agentops, "DRIFT_FILE", test_storage / "drift_reports.jsonl")
        agentops._run_traces = defaultdict(list)
        agentops._drift_reports = []
        agentops._verdict_history = []
        agentops._op_counters = Counter()
        yield


def test_validate_clarification_whatif_and_challenge() -> None:
    client = TestClient(app)
    prof = StudentProfile(
        user_id="u_orch",
        skills=["python", "react", "docker"],
        hours_per_week=15,
        weeks_available=12,
        team_size=2,
        interests=["devtools"],
    )
    # 1. Start validate without estimated_hours -> pauses for clarification
    r1 = client.post(
        "/validate",
        json={
            "user_id": "u_orch",
            "profile": prof.model_dump(),
            "request": {
                "title": "SchemaDiff",
                "description": "Zero-downtime Postgres migration dry-runner for CI teams",
                "target_user": "backend teams",
            },
        },
    )
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["status"] == "awaiting_clarification"
    assert b1["clarifying_questions"][0]["key"] == "estimated_hours"

    # 2. Answer clarification -> completes with verdict card
    r2 = client.post(
        f"/runs/{b1['run_id']}/answer",
        json={"answers": {"estimated_hours": "90"}},
    )
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["status"] == "completed"
    idea_id = b2["result"]["idea_id"]
    assert b2["result"]["verdict"]["verdict"] in (
        "GO",
        "PIVOT",
        "NO-GO",
        "INSUFFICIENT_EVIDENCE",
    )

    # 3. What-if creates version 2
    wi = client.post(
        f"/ideas/{idea_id}/whatif",
        json={
            "user_id": "u_orch",
            "whatif": {
                "dimension": "competition",
                "change": "Narrow to Postgres CI users",
                "target_score": 4.5,
            },
        },
    )
    assert wi.status_code == 200
    assert wi.json()["version"] == 2

    # 4. Challenge with bogus evidence is rejected
    ch = client.post(
        f"/ideas/{idea_id}/challenge",
        json={
            "user_id": "u_orch",
            "challenge": {
                "dimension": "demand_pain",
                "claim": "Nobody uses Postgres",
                "evidence_ids": ["fake_id#c9"],
            },
        },
    )
    assert ch.status_code == 200
    assert ch.json()["supported"] is False


def test_discover_budget_approval_prompt_and_sse() -> None:
    client = TestClient(app)
    prof = StudentProfile(
        user_id="u_orch",
        skills=["python", "react", "docker"],
        hours_per_week=15,
        weeks_available=12,
        team_size=2,
        interests=["devtools"],
    )
    r1 = client.post(
        "/discover",
        json={
            "user_id": "u_orch",
            "profile": prof.model_dump(),
            "request": {"niche_wish": "devtools", "max_ideas": 3, "deep_search": True},
        },
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "awaiting_approval"
    assert r1.json()["pending_approval"]["estimated_cost_usd"] == 0.15

    # Decline deep search -> still completes using existing KB
    r2 = client.post(
        f"/runs/{r1.json()['run_id']}/approve",
        json={"approved": False, "reason": "Keep budget low"},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "completed"
    assert len(r2.json()["result"]["ranked_ideas"]) >= 1

    # SSE stream works
    sse = client.get(f"/runs/{r1.json()['run_id']}/events")
    assert sse.status_code == 200
    assert "data:" in sse.text
