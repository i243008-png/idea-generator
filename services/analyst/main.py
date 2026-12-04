"""M7 Niche and Trend Analyst service."""

from __future__ import annotations

import os
from collections import Counter, defaultdict
from typing import Any

import httpx
from pydantic import BaseModel

from schemas.models import IdeaCard
from services.common.service_app import create_service_app

M6_KB_URL = os.getenv("M6_KB_URL", "http://kb:8000").rstrip("/")
SOURCE_NAMES = {"hackernews", "github", "reddit", "producthunt"}

app, metrics, logger = create_service_app(
    service_name="analyst",
    title="M7 Niche and Trend Analyst",
    readiness_check=lambda: True,
)


class AnalyzeRequest(BaseModel):
    cards: list[IdeaCard] | None = None
    niche_filter: str | None = None
    limit: int = 12


def analyze_niches(cards: list[IdeaCard], niche_filter: str | None = None) -> dict[str, Any]:
    """Cluster cards into niches, compute monthly time series, trend slope, and gaps."""
    by_niche: dict[str, list[IdeaCard]] = defaultdict(list)
    for card in cards:
        tags = [t.lower() for t in card.niche_tags if t.lower() not in SOURCE_NAMES]
        primary = tags[0] if tags else "general"
        if niche_filter and niche_filter.lower() not in primary:
            continue
        by_niche[primary].append(card)

    niches_out: list[dict[str, Any]] = []
    gaps_out: list[dict[str, Any]] = []

    for niche_name, group in by_niche.items():
        monthly: Counter[str] = Counter()
        problems: Counter[str] = Counter()
        sources: set[str] = set()
        evidence_ids: list[str] = []

        for c in group:
            month = c.published_at[:7]
            monthly[month] += 1
            sources.add(c.source)
            if c.problem:
                problems[c.problem.strip()] += 1
            if len(evidence_ids) < 6:
                evidence_ids.append(f"{c.id}#c0")

        sorted_months = sorted(monthly.keys())
        mention_counts = [monthly[month] for month in sorted_months]
        series = [{"month": m, "mentions": monthly[m]} for m in sorted_months]

        # Compute linear slope over second half vs first half of months
        if len(series) >= 2:
            mid = len(series) // 2
            first_half = sum(mention_counts[:mid]) / max(1, mid)
            second_half = sum(mention_counts[mid:]) / max(1, len(mention_counts) - mid)
            slope = round((second_half - first_half) / max(1.0, first_half), 3)
        else:
            slope = 0.0

        if slope >= 0.15:
            status = "rising"
        elif slope <= -0.10 or len(group) > 135 and slope < 0.05:
            status = "saturated"
        else:
            status = "flat"

        top_gaps = [p for p, _ in problems.most_common(3)]
        niches_out.append(
            {
                "niche_id": f"niche_{niche_name}",
                "name": niche_name,
                "size": len(group),
                "n_sources": len(sources),
                "trend_slope": slope,
                "trend_status": status,
                "monthly_series": series,
                "top_gaps": top_gaps,
                "evidence_ids": evidence_ids,
            }
        )
        for gap_idx, gap_text in enumerate(top_gaps):
            gaps_out.append(
                {
                    "gap_id": f"gap_{niche_name}_{gap_idx + 1}",
                    "niche": niche_name,
                    "trend_status": status,
                    "trend_slope": slope,
                    "description": gap_text,
                    "evidence_ids": evidence_ids[:3],
                }
            )

    niches_out.sort(key=lambda n: (n["trend_slope"], n["size"]), reverse=True)
    return {"niches": niches_out, "gaps": gaps_out, "total_cards_analyzed": len(cards)}


async def _fetch_cards_from_kb() -> list[IdeaCard]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(f"{M6_KB_URL}/cards", params={"limit": 2000})
        resp.raise_for_status()
        return [IdeaCard(**c) for c in resp.json().get("cards", [])]


@app.post("/analyze")
async def run_analysis(req: AnalyzeRequest) -> dict[str, Any]:
    metrics.inc("niche_analysis_calls_total")
    cards = req.cards if req.cards is not None else await _fetch_cards_from_kb()
    result = analyze_niches(cards, niche_filter=req.niche_filter)
    result["niches"] = result["niches"][: req.limit]
    return result
