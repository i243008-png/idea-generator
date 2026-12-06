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


def test_trend_series_fills_missing_months_and_gaps_cite_matching_cards() -> None:
    cards = [
        IdeaCard(
            id="a",
            name="A",
            summary="Example idea card",
            problem="Slow build logs",
            niche_tags=["devtools"],
            source="hackernews",
            url="https://example.com/a",
            published_at="2026-01-10",
            text="An example card with enough detail for the trend test.",
        ),
        IdeaCard(
            id="b",
            name="B",
            summary="Another example idea card",
            problem="Slow build logs.",
            niche_tags=["devtools"],
            source="github",
            url="https://example.com/b",
            published_at="2026-01-20",
            text="Another example card with enough detail for the trend test.",
        ),
        IdeaCard(
            id="c",
            name="C",
            summary="Third example idea card",
            problem="Need better exports",
            niche_tags=["devtools"],
            source="producthunt",
            url="https://example.com/c",
            published_at="2026-03-10",
            text="A third example card with enough detail for the trend test.",
        ),
        IdeaCard(
            id="d",
            name="D",
            summary="Education example card",
            problem="Need better course planning",
            niche_tags=["education"],
            source="reddit",
            url="https://example.com/d",
            published_at="2026-02-10",
            text="An education card that should not match the filter.",
        ),
    ]

    out = analyze_niches(cards, niche_filter="devtools")
    devtools = out["niches"][0]

    assert out["total_cards_analyzed"] == 3
    assert [month["month"] for month in devtools["monthly_series"]] == [
        "2026-01",
        "2026-02",
        "2026-03",
    ]
    assert devtools["monthly_series"][1]["mentions"] == 0
    assert out["gaps"][0]["description"] == "Slow build logs"
    assert out["gaps"][0]["evidence_ids"] == ["a#c0", "b#c0"]
