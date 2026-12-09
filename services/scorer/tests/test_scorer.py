"""Unit tests for M10 Scorer: schema validation, retry once on invalid JSON, and hosted fallback."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from schemas.models import (
    ComputeTier,
    DimensionName,
    EvidenceItem,
    GoalType,
    ScoreRequest,
    StudentProfile,
)
from services.scorer import main as scorer_main


def _sample_req() -> ScoreRequest:
    return ScoreRequest(
        dimension=DimensionName.DEMAND_PAIN,
        idea_title="SchemaDiff",
        idea_description="Zero-downtime Postgres migration dry-runner for CI",
        profile=StudentProfile(
            user_id="u1",
            skills=["python"],
            hours_per_week=15,
            weeks_available=12,
            team_size=2,
            compute=ComputeTier.LAPTOP,
            goal=GoalType.PORTFOLIO,
        ),
        evidence=[
            EvidenceItem(
                evidence_id="card_1#c0",
                card_id="card_1",
                quote="Migrations lock prod tables",
                source="hackernews",
                url="https://ex.com/1",
            )
        ],
        features={"n_sources": 4.0, "n_platforms": 2.0, "trend_growth": 0.3},
    )


def test_scorer_retries_invalid_json_then_falls_back() -> None:
    client = TestClient(scorer_main.app)
    with (
        patch.object(scorer_main, "LOCAL_MODEL_URL", "http://fake-local:8080"),
        patch.object(
            scorer_main,
            "_query_local_lora_server",
            new=AsyncMock(side_effect=["NOT JSON", "{bad"]),
        ) as mock_local,
    ):
        resp = client.post("/score", json=_sample_req().model_dump())
    assert resp.status_code == 200
    assert mock_local.call_count == 2  # initial + 1 retry
    data = resp.json()
    assert data["dimension"] == "demand_pain"
    assert data["evidence_ids"] == ["card_1#c0"]
    assert scorer_main.metrics.counters["hosted_fallback_total"] >= 1
