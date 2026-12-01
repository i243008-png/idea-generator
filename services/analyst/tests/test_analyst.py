"""Unit tests for M7 Niche and Trend Analyst."""

from __future__ import annotations

from schemas.models import IdeaCard
from services.analyst.main import analyze_niches


def test_niche_clustering_and_trend_classification() -> None:
    cards = []
    # Rising niche: 1 card in Jan, 5 cards in Nov
    cards.append(
        IdeaCard(
            id="r1",
            name="A1",
            summary="s",
            problem="Slow PR reviews",
            niche_tags=["devtools"],
            source="hackernews",
            url="https://ex.com/1",
            published_at="2026-01-10",
            text="Slow PR reviews",
        )
    )
    for i in range(5):
        cards.append(
            IdeaCard(
                id=f"r{i+2}",
                name=f"A{i+2}",
                summary="s",
                problem="Slow PR reviews",
                niche_tags=["devtools"],
                source="github",
                url=f"https://ex.com/r{i+2}",
                published_at="2026-11-10",
                text="Slow PR reviews",
            )
        )
    # Saturated niche: 5 cards in Jan, 1 in Nov
    for i in range(5):
        cards.append(
            IdeaCard(
                id=f"s{i}",
                name=f"S{i}",
                summary="s",
                problem="Too many Kanban clones",
                niche_tags=["productivity"],
                source="producthunt",
                url=f"https://ex.com/s{i}",
                published_at="2026-01-10",
                text="Too many Kanban clones",
            )
        )
    cards.append(
        IdeaCard(
            id="s9",
            name="S9",
            summary="s",
            problem="Too many Kanban clones",
            niche_tags=["productivity"],
            source="reddit",
            url="https://ex.com/s9",
            published_at="2026-11-10",
            text="Too many Kanban clones",
        )
    )

    out = analyze_niches(cards)
    by_name = {n["name"]: n for n in out["niches"]}
    assert by_name["devtools"]["trend_status"] == "rising"
    assert by_name["productivity"]["trend_status"] == "saturated"
    assert len(out["gaps"]) >= 2
