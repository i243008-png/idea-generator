"""M6 Retrieval Quality Gate: Recall@5 on real-card queries."""

from __future__ import annotations

import json
from pathlib import Path

from services.kb.engine import HybridKnowledgeBase

BASELINE_RECALL_AT_5 = 0.75
SEARCH_MODES = ("keyword", "vector", "hybrid")


def compute_recall_at_5(mode: str) -> tuple[float, int, int]:
    root = Path(__file__).resolve().parents[2]
    kb = HybridKnowledgeBase(root / "data" / "snapshots" / "real_cards.jsonl")
    queries = json.loads(
        (root / "eval" / "retrieval" / "queries_20.json").read_text(encoding="utf-8")
    )

    hits = 0
    for query in queries:
        results = kb.search(query["query"], top_k=5, mode=mode)
        matched = any(
            query["expected_name"].lower() in kb.cards[item.card_id].name.lower()
            for item in results
        )
        if matched:
            hits += 1

    total = len(queries)
    return hits / total, hits, total


def test_retrieval_quality_gate() -> None:
    results_by_mode = {
        mode: compute_recall_at_5(mode)
        for mode in SEARCH_MODES
    }

    for mode, (recall, hits, total) in results_by_mode.items():
        print(f"{mode}: Recall@5 = {recall:.2f} ({hits}/{total})")
        assert total >= 20

    hybrid_recall = results_by_mode["hybrid"][0]
    assert hybrid_recall >= BASELINE_RECALL_AT_5, (
        f"Hybrid Recall@5 dropped to {hybrid_recall:.2f} "
        f"< {BASELINE_RECALL_AT_5}"
    )
