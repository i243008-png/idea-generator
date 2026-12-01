"""Unit tests for M9 Parallel Validation Scorers."""

from __future__ import annotations

from fastapi.testclient import TestClient

from schemas.models import EvidenceItem, StudentProfile
from services.validators.main import app


def test_parallel_scorers_cite_evidence_or_abstain() -> None:
    client = TestClient(app)
    prof = StudentProfile(
        user_id="u1",
        skills=["python", "react"],
        hours_per_week=15,
        weeks_available=12,
        team_size=2,
        interests=["devtools"],
    )
    ev = [
        EvidenceItem(
            evidence_id=f"c{i}#c0",
            card_id=f"c{i}",
            quote="PR reviews stall and slow teams down",
            source=src,
            url=f"https://ex.com/{i}",
        )
        for i, src in enumerate(["hackernews", "github", "reddit", "producthunt"])
    ]
    resp = client.post(
        "/validate",
        json={
            "idea_title": "PrPulse",
            "idea_description": "Async PR review router in Python and React",
            "estimated_hours": 90,
            "profile": prof.model_dump(),
            "evidence": [e.model_dump() for e in ev],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["scores"]) == 6
    assert all(len(s["evidence_ids"]) > 0 and not s["abstained"] for s in body["scores"])

    # Empty evidence forces abstention on every scorer
    empty_resp = client.post(
        "/validate",
        json={
            "idea_title": "Unknown Niche App",
            "idea_description": "No data anywhere",
            "estimated_hours": 50,
            "profile": prof.model_dump(),
            "evidence": [],
        },
    )
    assert empty_resp.status_code == 200
    assert all(s["abstained"] is True for s in empty_resp.json()["scores"])
