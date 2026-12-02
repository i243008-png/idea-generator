"""Shared quality checks for cards entering or leaving the data collectors."""

from __future__ import annotations

from urllib.parse import urlsplit

from schemas.models import IdeaCard


def filter_quality_cards(cards: list[IdeaCard]) -> list[IdeaCard]:
    """Keep cards with a usable web URL and enough product context for retrieval."""
    kept: list[IdeaCard] = []
    seen_urls: set[str] = set()
    for card in cards:
        parsed = urlsplit(card.url.strip())
        url_key = card.url.strip().rstrip("/").lower()
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        if len(card.name.strip()) < 4 or len(card.summary.strip()) < 20:
            continue
        if len(card.text.strip()) < 40 or card.summary.strip().lower() == "open source repository":
            continue
        if url_key in seen_urls:
            continue
        seen_urls.add(url_key)
        kept.append(card)
    return kept
