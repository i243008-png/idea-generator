"""Unit tests for M8 Ideation debate loop."""

from __future__ import annotations

from fastapi.testclient import TestClient

from schemas.models import EvidenceItem, StudentProfile
from services.ideation.main import app


def test_skeptic_drops_saturated_idea_with_evidence() -> None:
    client = TestClient(app)
    pool = [
        EvidenceItem(
            evidence_id="card_sat#c0",
            card_id="card_sat",
            quote="Saturated market with dozens of Kanban productivity clones",
            source="producthunt",
            url="https://ex.com/sat",
        ),
        EvidenceItem(
            evidence_id="card_dev#c0",
            card_id="card_dev",
            quote="PR reviews stall in distributed developer teams",
            source="hackernews",
            url="https://ex.com/dev",
        ),
    ]
    resp = client.post(
        "/discover",
        json={
            "profile": StudentProfile(
                user_id="u1",
                skills=["python", "react", "docker"],
                hours_per_week=15,
                weeks_available=12,
                team_size=2,
                interests=["devtools"],
            ).model_dump(),
            "niche_wish": "",
            "niches": [
                {"name": "productivity", "trend_status": "saturated", "evidence_ids": ["card_sat#c0"]},
                {"name": "devtools", "trend_status": "rising", "evidence_ids": ["card_dev#c0"]},
            ],
            "gaps": [
                {"niche": "devtools", "description": "PR reviews stall", "evidence_ids": ["card_dev#c0"]}
            ],
            "evidence_pool": [e.model_dump() for e in pool],
            "max_ideas": 5,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    dropped_titles = [d["title"] for d in body["dropped"]]
    assert any("Kanban" in t for t in dropped_titles)
    assert len(body["survivors"]) >= 1
    assert all(s["gap_evidence_ids"] for s in body["survivors"])
