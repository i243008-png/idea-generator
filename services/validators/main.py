"""M9 Validation Agents: computes features and runs rubric scorers in parallel via M10."""

from __future__ import annotations

import asyncio
import os
import re
from typing import Any

import httpx
from pydantic import BaseModel

from schemas.models import (
    ComputeTier,
    DimensionName,
    DimensionScore,
    EvidenceItem,
    ScoreRequest,
    StudentProfile,
)
from services.common.config import load_rubric
from services.common.service_app import create_service_app
from services.scorer.main import _heuristic_rubric_score

M10_SCORER_URL = os.getenv("M10_SCORER_URL", "http://scorer:8000").rstrip("/")

app, metrics, logger = create_service_app(
    service_name="validators",
    title="M9 Parallel Validation Scorers",
    readiness_check=lambda: True,
)


class ValidateAgentsRequest(BaseModel):
    idea_title: str
    idea_description: str
    estimated_hours: float = 90.0
    profile: StudentProfile
    evidence: list[EvidenceItem]
    trend_growth: float = 0.15


def extract_features_and_gates(req: ValidateAgentsRequest) -> dict[str, Any]:
    """Compute numeric features from evidence & profile, plus risk/duplicate gate flags."""
    unique_cards = {e.card_id for e in req.evidence}
    unique_platforms = {e.source for e in req.evidence}
    text_lower = f"{req.idea_title} {req.idea_description}".lower()
    ev_text = " ".join(e.quote.lower() for e in req.evidence)

    # Skill overlap
    skill_hits = sum(
        1 for s in req.profile.skills if s.lower() in text_lower or s.lower() in ev_text
    )
    skill_overlap = skill_hits / max(1, len(req.profile.skills))

    avail_hours = req.profile.total_available_hours
    hours_ratio = round(req.estimated_hours / max(1.0, avail_hours), 3)

    needs_gpu = any(k in text_lower for k in ("train foundation", "multimodal llm", "pretrain", "gpu cluster"))
    compute_match = 0.0 if (needs_gpu and req.profile.compute == ComputeTier.LAPTOP) else 1.0

    # Risk indicators
    regulated_flag = 1.0 if any(
        k in text_lower for k in ("medical diagnosis", "prescription", "hipaa", "patient record", "trading bot", "banking credential")
    ) else 0.0
    pii_flag = 1.0 if any(k in text_lower for k in ("scrape private", "patient forum", "ssn", "credit card")) else 0.0
    platform_dep_flag = 1.0 if any(k in text_lower for k in ("scrape", "twitter bot", "instagram scraper")) else 0.0

    risk_blocker: str | None = None
    if regulated_flag > 0 or pii_flag > 0:
        risk_blocker = "Regulated medical/financial compliance or private PII scraping risk"

    # Competition & duplicate detection from evidence similarity
    title_tokens = {w for w in re.findall(r"[a-z0-9]{4,}", req.idea_title.lower())}
    exact_matches = [
        e for e in req.evidence
        if title_tokens and sum(1 for t in title_tokens if t in e.quote.lower()) >= min(2, len(title_tokens))
    ]
    competitor_count = float(min(6, len(exact_matches) + (1 if len(unique_cards) >= 4 else 0)))
    duplicate_product: str | None = None
    if any(k in text_lower for k in ("kanban", "todo app", "tweet writer", "chatgpt wrapper")) and len(exact_matches) >= 1:
        duplicate_product = exact_matches[0].quote[:45]

    gap_match_ratio = 0.75 if any(k in ev_text for k in ("slow", "missing", "gap", "fail", "struggle", "costly", "offline")) else 0.4
    interest_overlap = 1.0 if any(i.lower() in text_lower or i.lower() in ev_text for i in req.profile.interests) else 0.4
    portfolio_signal = 0.85 if req.estimated_hours >= 40 else 0.4

    return {
        "n_sources": len(unique_cards),
        "n_platforms": len(unique_platforms),
        "risk_blocker": risk_blocker,
        "duplicate_product": duplicate_product,
        "features": {
            DimensionName.DEMAND_PAIN: {
                "n_sources": float(len(unique_cards)),
                "n_platforms": float(len(unique_platforms)),
                "complaint_count": float(sum(1 for e in req.evidence if "slow" in e.quote.lower() or "problem" in e.quote.lower() or "waste" in e.quote.lower())),
                "trend_growth": req.trend_growth,
            },
            DimensionName.COMPETITION: {
                "competitor_count": competitor_count,
                "funded_competitor_count": 1.0 if "seed" in ev_text or "funded" in ev_text else 0.0,
                "n_sources": float(len(unique_cards)),
            },
            DimensionName.DIFFERENTIATION: {
                "gap_match_ratio": gap_match_ratio,
                "similarity_max": 0.85 if duplicate_product else 0.35,
                "n_sources": float(len(unique_cards)),
            },
            DimensionName.FEASIBILITY: {
                "hours_ratio": hours_ratio,
                "skill_overlap_ratio": round(skill_overlap, 2),
                "compute_match": compute_match,
                "team_size": float(req.profile.team_size),
            },
            DimensionName.RISK: {
                "regulated_domain_flag": regulated_flag,
                "platform_dependency_flag": platform_dep_flag,
                "pii_exposure_flag": pii_flag,
            },
            DimensionName.LEARNING: {
                "interest_overlap": interest_overlap,
                "skill_stretch_score": 0.8,
                "portfolio_signal": portfolio_signal,
            },
        },
    }


async def _call_m10_score(score_req: ScoreRequest) -> DimensionScore:
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(f"{M10_SCORER_URL}/score", json=score_req.model_dump())
            resp.raise_for_status()
            return DimensionScore(**resp.json())
    except Exception:
        # Local fallback keeps parallel scorers testable without live M10 container
        rubric = load_rubric(score_req.dimension.value)
        return DimensionScore(**_heuristic_rubric_score(score_req, rubric))


@app.post("/validate")
async def validate_idea_parallel(req: ValidateAgentsRequest) -> dict[str, Any]:
    """Run all rubric scorers in parallel and return 6 DimensionScores + computed gate metadata."""
    metrics.inc("parallel_validations_total")
    meta = extract_features_and_gates(req)
    feat_map = meta["features"]

    score_requests = [
        ScoreRequest(
            dimension=dim,
            idea_title=req.idea_title,
            idea_description=req.idea_description,
            profile=req.profile,
            evidence=req.evidence,
            features=feat_map[dim],
        )
        for dim in DimensionName
    ]
    # Execute parallel scoring tasks
    scores = await asyncio.gather(*(_call_m10_score(sr) for sr in score_requests))

    return {
        "scores": [s.model_dump() for s in scores],
        "n_sources": meta["n_sources"],
        "n_platforms": meta["n_platforms"],
        "estimated_hours": req.estimated_hours,
        "risk_blocker": meta["risk_blocker"],
        "duplicate_product": meta["duplicate_product"],
    }
