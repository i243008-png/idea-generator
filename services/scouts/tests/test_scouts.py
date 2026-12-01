"""Unit tests for M4 Scout Agents including source failure handling."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from services.scouts.main import app


def test_scout_handles_source_failure_gracefully() -> None:
    client = TestClient(app)

    async def fake_fetch(url: str, params=None):
        if "github.com" in url:
            raise RuntimeError("GitHub rate limit 429")
        if "hn.algolia.com" in url:
            return {
                "data": {
                    "hits": [
                        {
                            "objectID": "123",
                            "title": "Show HN: Local SQLite migration tool",
                            "url": "https://example.org/sqlite",
                            "created_at": "2026-10-01T00:00:00Z",
                        }
                    ]
                }
            }
        return {"data": {"data": {"children": []}}}

    with patch("services.scouts.main._fetch_via_m5", side_effect=fake_fetch):
        resp = client.post("/scout", json={"source": "all", "query": "sqlite", "limit": 5})
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] >= 1
    assert "github" in body["errors"]
