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
from services.common.config import load_prompt_registry
from services.common.llm_client import LLMResponse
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


def test_scorer_uses_versioned_prompt_templates() -> None:
    response = LLMResponse(
        content='{"score":4,"confidence":0.8,"evidence_ids":["card_1#c0"],"reason":"Evidence supports the score."}',
        model="test-model",
        tokens_in=10,
        tokens_out=10,
        cost_usd=0.0,
        latency_ms=1,
    )
    with (
        patch.object(scorer_main, "LOCAL_MODEL_URL", ""),
        patch.dict("os.environ", {"SCORER_USE_HOSTED": "1"}),
        patch.object(scorer_main.llm_client, "base_url", "https://example.test/v1"),
        patch.object(scorer_main.llm_client, "api_key", "test-key"),
        patch.object(scorer_main.llm_client, "chat_json", new=AsyncMock(return_value=response)) as mock_chat,
    ):
        result = TestClient(scorer_main.app).post("/score", json=_sample_req().model_dump())

    assert result.status_code == 200
    prompt_cfg = load_prompt_registry()
    assert mock_chat.call_args.kwargs["system_prompt"] == prompt_cfg["prompt_templates"]["scorer_system"]
    user_prompt = mock_chat.call_args.kwargs["user_prompt"]
    assert "demand_pain@v3" in user_prompt
    assert "card_1#c0" in user_prompt
