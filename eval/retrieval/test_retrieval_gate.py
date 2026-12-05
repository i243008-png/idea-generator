"""Synthetic fixture smoke gate: Recall@5 on 20 hand-written queries (runs in CI).

The bundled KB snapshot uses placeholder URLs and is not collected evidence. This
test catches retrieval regressions against its known fixture cards; it is not a
real-source retrieval-quality result for the project report.
"""

from __future__ import annotations

import json
from pathlib import Path

from services.kb.engine import HybridKnowledgeBase

BASELINE_RECALL_AT_5 = 0.75


def compute_recall_at_5(mode: str = "hybrid") -> tuple[float, int, int]:
    root = Path(__file__).resolve().parents[2]
    kb = HybridKnowledgeBase(root / "data" / "snapshots" / "seed_cards.jsonl")
    queries = json.loads((root / "eval" / "retrieval" / "queries_20.json").read_text(encoding="utf-8"))

    hits = 0
    for q in queries:
        results = kb.search(q["query"], top_k=5, niche=q.get("niche"), mode=mode)
        matched = any(
            q["expected_name"].lower() in kb.cards[item.card_id].name.lower()
            for item in results
        )
        if matched:
            hits += 1
    recall = hits / len(queries)
    return recall, hits, len(queries)


def test_retrieval_quality_gate() -> None:
    hybrid_recall, hits, total = compute_recall_at_5(mode="hybrid")
    assert total >= 20
    assert hybrid_recall >= BASELINE_RECALL_AT_5, (
        f"Retrieval Recall@5 dropped to {hybrid_recall:.2f} ({hits}/{total}) < {BASELINE_RECALL_AT_5}"
    )
