"""Shared quality checks for cards entering or leaving the data collectors."""

from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from schemas.models import IdeaCard


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def clean_card_text(value: str) -> str:
    """Remove markup and decode entities before indexing or displaying card text."""
    parser = _TextExtractor()
    parser.feed(value)
    parser.close()
    return " ".join(" ".join(parser.parts).split())


def normalize_url(url: str) -> str:
    """Create a stable URL key, ignoring fragments, tracking parameters, and common aliases."""
    parsed = urlsplit(url.strip())
    host = parsed.hostname
    if parsed.scheme.lower() not in {"http", "https"} or not host:
        return ""

    host = host.lower().removeprefix("www.")
    port = parsed.port
    if port and not (parsed.scheme.lower() == "http" and port == 80) and not (
        parsed.scheme.lower() == "https" and port == 443
    ):
        host = f"{host}:{port}"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"

    path = parsed.path.rstrip("/")
    if host.removeprefix("www.").split(":", 1)[0] == "github.com":
        path = path.lower()
    query = sorted(
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in {"ref", "source"}
    )
    return urlunsplit(("https", host, path, urlencode(query), ""))


def filter_quality_cards(cards: list[IdeaCard]) -> list[IdeaCard]:
    """Keep distinct cards with readable summaries and enough product context to retrieve."""
    kept: list[IdeaCard] = []
    seen_urls: set[str] = set()
    for card in cards:
        clean_card = card.model_copy(
            update={
                "name": clean_card_text(card.name),
                "summary": clean_card_text(card.summary),
                "problem": clean_card_text(card.problem),
                "customer": clean_card_text(card.customer),
                "niche_tags": [clean_card_text(tag) for tag in card.niche_tags],
                "text": clean_card_text(card.text),
            }
        )
        parsed = urlsplit(clean_card.url.strip())
        url_key = normalize_url(clean_card.url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc or not url_key:
            continue
        if len(clean_card.name) < 4 or len(clean_card.summary) < 20:
            continue
        if clean_card.summary.casefold() == clean_card.name.casefold():
            continue
        if len(clean_card.text) < 40 or clean_card.summary.casefold() == "open source repository":
            continue
        if url_key in seen_urls:
            continue
        seen_urls.add(url_key)
        kept.append(clean_card)
    return kept
