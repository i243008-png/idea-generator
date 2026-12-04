"""Unit tests for M6 Knowledge Base: dedupe, hybrid retrieval, filters, citation IDs."""

from __future__ import annotations

from fastapi.testclient import TestClient

from schemas.models import IdeaCard
from services.kb.engine import HybridKnowledgeBase
from services.kb.main import app


def test_idempotent_ingestion_and_card_count() -> None:
    client = TestClient(app)
    stats = client.get("/stats").json()
    assert stats["total_cards"] >= 1500
    assert len(stats["sources"]) >= 2
    assert {"hackernews", "github"}.issubset(stats["sources"])

    # Re-ingest an existing card URL -> dropped without duplicate
    sample = client.get("/cards?limit=1").json()["cards"][0]
    res = client.post("/ingest", json={"cards": [sample], "run_source": "test_dedupe"}).json()
    assert res["added"] == 0
    assert res["dropped"] == 1


def test_hybrid_search_filters_and_citations() -> None:
    kb = HybridKnowledgeBase()
    kb.ingest_cards(
        [
            IdeaCard(
                id="c_hn_1",
                name="SchemaDiff",
                summary="Zero-downtime Postgres migration tool",
                problem="Production migrations lock tables",
                customer="backend devs",
                niche_tags=["devtools", "hackernews"],
                source="hackernews",
                url="https://example.com/1",
                published_at="2026-09-10",
                text="SchemaDiff solves Postgres migration table locks for small teams.",
            ),
            IdeaCard(
                id="c_gh_2",
                name="LectureRAG",
                summary="Offline lecture PDF citation tutor",
                problem="Chatbots hallucinate slide numbers",
                customer="students",
                niche_tags=["education", "github"],
                source="github",
                url="https://example.com/2",
                published_at="2026-04-01",
                text="LectureRAG indexes lecture PDFs offline for university courses.",
            ),
        ]
    )
    items = kb.search("SchemaDiff migration", niche="devtools", source="hackernews")
    assert len(items) == 1
    assert items[0].evidence_id.startswith("c_hn_1#c")
    assert items[0].card_id == "c_hn_1"


def test_ingestion_rejects_low_information_cards() -> None:
    kb = HybridKnowledgeBase()
    rejected = IdeaCard(
        id="low_quality",
        name="Tiny",
        summary="Short",
        source="hackernews",
        url="https://example.com/tiny",
        published_at="2026-11-30",
        text="Tiny.",
    )

    result = kb.ingest_cards([rejected])

    assert result == {"added": 0, "dropped": 1, "total_cards": 0}


def test_ingestion_deduplicates_normalized_urls_across_calls() -> None:
    kb = HybridKnowledgeBase()
    card = IdeaCard(
        id="canonical_url_1",
        name="Useful Product",
        summary="A detailed summary that explains a useful product task.",
        source="github",
        url="https://example.com/product",
        published_at="2026-11-30",
        text="A detailed product card with enough context for hybrid retrieval.",
    )
    duplicate = card.model_copy(
        update={
            "id": "canonical_url_2",
            "url": "http://www.example.com/product/?utm_source=feed#launch",
        }
    )

    first = kb.ingest_cards([card])
    second = kb.ingest_cards([duplicate])

    assert first == {"added": 1, "dropped": 0, "total_cards": 1}
    assert second == {"added": 0, "dropped": 1, "total_cards": 1}
