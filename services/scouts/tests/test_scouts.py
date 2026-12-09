"""Unit tests for M4 Scout Agents including source failure handling."""

from __future__ import annotations

import os
from typing import Any
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from services.scouts.main import (
    _normalize_hn,
    _normalize_producthunt,
    app,
    filter_quality_cards,
    scout_source,
)


def test_scout_handles_source_failure_gracefully() -> None:
    client = TestClient(app)

    async def fake_fetch(url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if "github.com" in url:
            raise RuntimeError("GitHub rate limit 429")
        if "hn.algolia.com" in url:
            return {
                "data": {
                    "hits": [
                        {
                            "objectID": "123",
                            "title": "Show HN: Local SQLite migration tool",
                            "story_text": (
                                "A local SQLite migration utility previews schema changes "
                                "before deployment."
                            ),
                            "url": "https://example.org/sqlite",
                            "created_at": "2026-10-01T00:00:00Z",
                        }
                    ]
                }
            }
        return {"data": {"data": {"children": []}}}

    with patch.dict(os.environ, {"PRODUCTHUNT_TOKEN": ""}):
        with patch("services.scouts.main._fetch_via_m5", side_effect=fake_fetch):
            resp = client.post("/scout", json={"source": "all", "query": "sqlite", "limit": 5})
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] >= 1
    assert "github" in body["errors"]
    assert body["skipped_sources"] == ["producthunt (PRODUCTHUNT_TOKEN is not configured)"]


async def test_producthunt_uses_m5_and_normalizes_public_posts() -> None:
    upstream: dict[str, Any] = {
        "data": {
            "posts": {
                "nodes": [
                    {
                        "id": "42",
                        "name": "Study Flow",
                        "tagline": "A focused planner for busy university students",
                        "description": "Organize coursework, deadlines, and weekly study plans.",
                        "url": "https://www.producthunt.com/products/study-flow",
                        "createdAt": "2026-11-29T12:00:00Z",
                        "topics": {"nodes": [{"name": "Education"}]},
                    }
                ]
            }
        }
    }
    with patch.dict(os.environ, {"PRODUCTHUNT_TOKEN": "test-token"}):
        with patch("services.scouts.main._fetch_via_m5", new_callable=AsyncMock) as fetch:
            fetch.return_value = upstream
            cards, error = await scout_source("producthunt", "education", limit=5)

    assert error is None
    assert len(cards) == 1
    assert cards[0].source == "producthunt"
    assert cards[0].niche_tags == ["education", "producthunt"]
    assert cards[0].url == "https://www.producthunt.com/products/study-flow"
    fetch.assert_awaited_once()
    call_args = fetch.await_args
    assert call_args is not None
    assert call_args.kwargs["method"] == "POST"
    assert call_args.kwargs["headers"] == {"Authorization": "Bearer test-token"}


def test_quality_filter_drops_incomplete_duplicate_and_non_web_cards() -> None:
    upstream: list[dict[str, Any]] = [
        {
            "id": "good",
            "name": "Useful Product",
            "tagline": "<p>A detailed &amp; useful summary for a real user task</p>",
            "description": "<p>A long enough product description for useful retrieval.</p>",
            "url": "https://www.example.com/product/?utm_source=feed#launch",
            "createdAt": "2026-11-29T12:00:00Z",
            "topics": {"nodes": []},
        },
        {
            "id": "duplicate",
            "name": "Useful Product Copy",
            "tagline": "A detailed summary that helps a real user task",
            "description": "A long enough product description for useful retrieval.",
            "url": "http://example.com/product/",
            "createdAt": "2026-11-29T12:00:00Z",
            "topics": {"nodes": []},
        },
        {
            "id": "short",
            "name": "Tiny",
            "tagline": "Short",
            "description": "",
            "url": "https://example.com/tiny",
            "topics": {"nodes": []},
        },
        {
            "id": "same-summary",
            "name": "Duplicate Summary Product",
            "tagline": "Duplicate Summary Product",
            "description": "A long enough product description for useful retrieval.",
            "url": "https://example.com/same-summary",
            "topics": {"nodes": []},
        },
        {
            "id": "invalid-url",
            "name": "Another Useful Product",
            "tagline": "A detailed summary that helps a real user task",
            "description": "A long enough product description for useful retrieval.",
            "url": "javascript:alert(1)",
            "topics": {"nodes": []},
        },
    ]
    valid = filter_quality_cards(_normalize_producthunt(upstream))
    assert [card.name for card in valid] == ["Useful Product"]
    assert valid[0].summary == "A detailed & useful summary for a real user task"
    assert "<p>" not in valid[0].text


def test_hn_quality_filter_uses_story_text_as_summary() -> None:
    hits: list[dict[str, Any]] = [
        {
            "objectID": "story-1",
            "title": "Show HN: SQLite migration helper",
            "story_text": "A useful tool that previews database migrations before deploy.",
            "url": "https://example.com/sqlite-helper",
        }
    ]
    cards = _normalize_hn(
        hits,
        "devtools",
    )

    valid = filter_quality_cards(cards)

    assert len(valid) == 1
    assert valid[0].summary.startswith("A useful tool")
