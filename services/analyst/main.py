"""M7 Niche and Trend Analyst service."""

from __future__ import annotations

import os
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

import httpx
from pydantic import BaseModel, Field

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
    limit: int = Field(default=12, ge=1, le=50)


def _month_series(monthly: Counter[str]) -> list[dict[str, Any]]:
    if not monthly:
        return []
    current = datetime.strptime(min(monthly), "%Y-%m")
    last = datetime.strptime(max(monthly), "%Y-%m")
    series: list[dict[str, Any]] = []
    while current <= last:
        month = current.strftime("%Y-%m")
        series.append({"month": month, "mentions": monthly[month]})
        if current.month == 12:
            current = current.replace(year=current.year + 1, month=1)
        else:
            current = current.replace(month=current.month + 1)
    return series


def _trend_slope(series: list[dict[str, Any]]) -> float:
    """Compare average monthly mentions in the older and newer halves."""
    if len(series) < 2:
        return 0.0
    mid = len(series) // 2
    older = [int(item["mentions"]) for item in series[:mid]]
    newer = [int(item["mentions"]) for item in series[mid:]]
    older_avg = sum(older) / len(older)
    newer_avg = sum(newer) / len(newer)
    if older_avg == 0:
        return 1.0 if newer_avg > 0 else 0.0
    return round((newer_avg - older_avg) / older_avg, 3)


def analyze_niches(cards: list[IdeaCard], niche_filter: str | None = None) -> dict[str, Any]:
    """Cluster cards, fill monthly gaps, and keep each gap linked to its own cards."""
    by_niche: dict[str, list[IdeaCard]] = defaultdict(list)
    analyzed_count = 0
    for card in cards:
        tags = [
            tag.strip().lower()
            for tag in card.niche_tags
            if tag.strip() and tag.lower() not in SOURCE_NAMES
        ]
        primary = tags[0] if tags else "general"
        if niche_filter and niche_filter.lower() not in primary:
            continue
        by_niche[primary].append(card)
        analyzed_count += 1

    niches_out: list[dict[str, Any]] = []
    gaps_out: list[dict[str, Any]] = []

    for niche_name, group in by_niche.items():
        monthly: Counter[str] = Counter()
        problems: Counter[str] = Counter()
        problem_examples: dict[str, str] = {}
        problem_evidence: dict[str, list[str]] = defaultdict(list)
        sources: set[str] = set()
        evidence_ids: list[str] = []

        for c in group:
            try:
                month = datetime.strptime(c.published_at[:7], "%Y-%m").strftime("%Y-%m")
            except ValueError:
                month = ""
            if month:
                monthly[month] += 1
            if c.source.strip():
                sources.add(c.source.strip().lower())
            problem_key = " ".join(c.problem.casefold().split()).strip(" .,!?:;")
            if problem_key:
                problems[problem_key] += 1
                problem_examples.setdefault(problem_key, c.problem.strip())
                problem_evidence[problem_key].append(f"{c.id}#c0")
            if len(evidence_ids) < 6:
                evidence_ids.append(f"{c.id}#c0")

        series = _month_series(monthly)
        slope = _trend_slope(series)

        if slope >= 0.15:
            status = "rising"
        elif slope <= -0.10 or len(group) > 135 and slope < 0.05:
            status = "saturated"
        else:
            status = "flat"

        top_problem_keys = [key for key, _ in problems.most_common(3)]
        top_gaps = [problem_examples[key] for key in top_problem_keys]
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
        for gap_idx, problem_key in enumerate(top_problem_keys):
            gaps_out.append(
                {
                    "gap_id": f"gap_{niche_name}_{gap_idx + 1}",
                    "niche": niche_name,
                    "trend_status": status,
                    "trend_slope": slope,
                    "description": problem_examples[problem_key],
                    "mentions": problems[problem_key],
                    "evidence_ids": problem_evidence[problem_key][:6],
                }
            )

    niches_out.sort(key=lambda n: (n["trend_slope"], n["size"]), reverse=True)
    return {"niches": niches_out, "gaps": gaps_out, "total_cards_analyzed": analyzed_count}


async def _fetch_cards_from_kb() -> list[IdeaCard]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(f"{M6_KB_URL}/cards", params={"limit": 10000})
        resp.raise_for_status()
        return [IdeaCard(**c) for c in resp.json().get("cards", [])]


@app.post("/analyze")
async def run_analysis(req: AnalyzeRequest) -> dict[str, Any]:
    metrics.inc("niche_analysis_calls_total")
    cards = req.cards if req.cards is not None else await _fetch_cards_from_kb()
    result = analyze_niches(cards, niche_filter=req.niche_filter)
    result["niches"] = result["niches"][: req.limit]
    return result
