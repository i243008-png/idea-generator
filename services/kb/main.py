"""M6 Knowledge Base FastAPI Service."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from schemas.models import EvidenceItem, IdeaCard
from services.common.service_app import create_service_app
from services.kb.engine import HybridKnowledgeBase

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "data" / "snapshots"
REAL_SNAPSHOT = SNAPSHOT_DIR / "real_cards.jsonl"
SEED_SNAPSHOT = SNAPSHOT_DIR / "seed_cards.jsonl"
DEFAULT_SNAPSHOT = REAL_SNAPSHOT if REAL_SNAPSHOT.exists() else SEED_SNAPSHOT
SNAPSHOT_FILE = Path(os.getenv("KB_SNAPSHOT_PATH", str(DEFAULT_SNAPSHOT)))

kb = HybridKnowledgeBase(SNAPSHOT_FILE if SNAPSHOT_FILE.exists() else None)

app, metrics, logger = create_service_app(
    service_name="kb",
    title="M6 Knowledge Base (Hybrid RAG)",
    readiness_check=lambda: len(kb.cards) > 0,
)


class SearchRequest(BaseModel):
    query: str
    top_k: int = 8
    source: str | None = None
    niche: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    mode: str = "hybrid"


class IngestRequest(BaseModel):
    cards: list[IdeaCard]
    run_source: str = "api"


@app.post("/search")
def search_kb(req: SearchRequest) -> dict[str, Any]:
    metrics.inc("kb_searches_total")
    items: list[EvidenceItem] = kb.search(
        query=req.query,
        top_k=req.top_k,
        source=req.source,
        niche=req.niche,
        date_from=req.date_from,
        date_to=req.date_to,
        mode=req.mode,
    )
    return {
        "query": req.query,
        "count": len(items),
        "items": [i.model_dump() for i in items],
    }


@app.post("/ingest")
def ingest_cards(req: IngestRequest) -> dict[str, int]:
    metrics.inc("kb_ingest_calls_total")
    return kb.ingest_cards(req.cards, run_source=req.run_source)


@app.get("/cards")
def list_cards(limit: int = 200, niche: str | None = None) -> dict[str, Any]:
    cards = list(kb.cards.values())
    if niche:
        cards = [c for c in cards if niche.lower() in [t.lower() for t in c.niche_tags]]
    return {"total": len(cards), "cards": [c.model_dump() for c in cards[:limit]]}


@app.get("/cards/{card_id}")
def get_card(card_id: str) -> IdeaCard:
    card = kb.cards.get(card_id)
    if not card:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Card not found")
    return card


@app.get("/stats")
def get_stats() -> dict[str, Any]:
    return kb.stats()
