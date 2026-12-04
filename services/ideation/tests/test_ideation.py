"""Unit tests for M8 Ideation debate loop."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from schemas.models import EvidenceItem, StudentProfile
from services.ideation.main import DiscoverIdeasRequest, _ideate_from_evidence, app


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
    async def offline_ideator(*, system_prompt, user_prompt, fallback_fn):
        return SimpleNamespace(content=json.dumps(fallback_fn()))

    async def offline_critic(claims, _pool):
        return [
            {
                "claim_id": claim["claim_id"],
                "supported": True,
                "reason": "The cited cards describe the reported issue.",
            }
            for claim in claims
        ]

    with (
        patch("services.ideation.main.llm_client.chat_json", side_effect=offline_ideator),
        patch("services.ideation.main._critic_check", new_callable=AsyncMock) as critic_check,
    ):
        critic_check.side_effect = offline_critic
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
                    {
                        "name": "productivity",
                        "trend_status": "saturated",
                        "evidence_ids": ["card_sat#c0"],
                    },
                    {
                        "name": "devtools",
                        "trend_status": "rising",
                        "evidence_ids": ["card_dev#c0"],
                    },
                ],
                "gaps": [
                    {
                        "niche": "productivity",
                        "description": "Too many Kanban clones compete for student attention",
                        "evidence_ids": ["card_sat#c0"],
                    },
                    {
                        "niche": "devtools",
                        "description": "PR reviews stall",
                        "evidence_ids": ["card_dev#c0"],
                    },
                ],
                "evidence_pool": [e.model_dump() for e in pool],
                "max_ideas": 5,
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert "status" not in body
    dropped_titles = [d["title"] for d in body["dropped"]]
    assert any("Kanban" in t for t in dropped_titles)
    assert len(body["survivors"]) >= 1
    assert all(s["gap_evidence_ids"] for s in body["survivors"])


def test_ideator_returns_no_ideas_without_matching_evidence() -> None:
    req = DiscoverIdeasRequest(
        profile=StudentProfile(
            user_id="u2",
            skills=["python"],
            hours_per_week=10,
            weeks_available=8,
            team_size=1,
        ),
        niche_wish="education",
        gaps=[
            {
                "niche": "education",
                "description": "A reported course planning issue",
                "evidence_ids": ["missing-card#c0"],
            }
        ],
        evidence_pool=[],
    )

    ideas = asyncio.run(_ideate_from_evidence(req))

    assert ideas == []


def test_skill_match_is_fraction_of_idea_skills_the_student_has() -> None:
    evidence = EvidenceItem(
        evidence_id="card_dev#c0",
        card_id="card_dev",
        quote="PR reviews stall in distributed teams",
        source="hackernews",
        url="https://example.com/dev",
    )
    req = DiscoverIdeasRequest(
        profile=StudentProfile(
            user_id="u3",
            skills=["python", "react", "docker"],
            hours_per_week=10,
            weeks_available=8,
            team_size=1,
        ),
        gaps=[
            {
                "niche": "devtools",
                "description": "PR reviews stall",
                "evidence_ids": [evidence.evidence_id],
            }
        ],
        evidence_pool=[evidence],
    )

    async def offline_ideator(**_kwargs):
        return SimpleNamespace(
            content=json.dumps(
                {
                    "ideas": [
                        {
                            "title": "PR review helper",
                            "niche": "devtools",
                            "description": "A prototype for stalled PR reviews.",
                            "estimated_hours": 30,
                            "required_skills": ["python", "java"],
                            "evidence_ids": [evidence.evidence_id],
                        }
                    ]
                }
            )
        )

    with patch("services.ideation.main.llm_client.chat_json", side_effect=offline_ideator):
        ideas = asyncio.run(_ideate_from_evidence(req))

    assert ideas[0]["required_skills"] == ["python"]
    assert ideas[0]["skill_match"] == 0.5
