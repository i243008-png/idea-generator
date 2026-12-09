"""M6 Knowledge Base hybrid retrieval engine (BM25-style keyword + TF-IDF cosine vector + RRF reranker)."""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from schemas.models import EvidenceItem, IdeaCard, utc_now_iso
from services.common.card_quality import filter_quality_cards, normalize_url

TOKEN_RE = re.compile(r"[a-z0-9_]+")


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


def chunk_text(text: str, chunk_size: int = 240, overlap: int = 40) -> list[str]:
    text = text.strip()
    if len(text) <= chunk_size:
        return [text] if text else []
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + chunk_size)
        chunks.append(text[start:end].strip())
        if end == len(text):
            break
        start = max(0, end - overlap)
    return chunks


@dataclass
class ChunkRecord:
    evidence_id: str
    card_id: str
    text: str
    source: str
    url: str
    niche_tags: list[str]
    published_at: str
    tokens: list[str]
    tf: Counter[str]


class HybridKnowledgeBase:
    """In-memory / persistent-JSONL hybrid RAG store supporting >=1,500 cards with fast search."""

    def __init__(self, snapshot_path: Path | None = None) -> None:
        self.cards: dict[str, IdeaCard] = {}
        self.url_index: set[str] = set()
        self.chunks: list[ChunkRecord] = []
        self.doc_freq: Counter[str] = Counter()
        self.inverted_index: dict[str, list[int]] = defaultdict(list)
        self.ingestion_runs: list[dict[str, Any]] = []

        if snapshot_path and snapshot_path.exists():
            self.load_jsonl(snapshot_path)

    def load_jsonl(self, path: Path) -> dict[str, int]:
        cards: list[IdeaCard] = []
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    cards.append(IdeaCard(**json.loads(line)))
        return self.ingest_cards(cards, run_source=str(path.name))

    def ingest_cards(self, cards: list[IdeaCard], run_source: str = "manual") -> dict[str, int]:
        """Idempotent ingestion: deduplicates by card_id and URL."""
        added = 0
        quality_cards = filter_quality_cards(cards)
        dropped = len(cards) - len(quality_cards)
        for card in quality_cards:
            norm_url = normalize_url(card.url)
            if card.id in self.cards or norm_url in self.url_index:
                dropped += 1
                continue
            self.cards[card.id] = card
            self.url_index.add(norm_url)
            added += 1

            parts = chunk_text(card.text) or [card.summary]
            for c_idx, part in enumerate(parts):
                ev_id = f"{card.id}#c{c_idx}"
                toks = tokenize(f"{card.name} {' '.join(card.niche_tags)} {part}")
                tf = Counter(toks)
                rec_idx = len(self.chunks)
                self.chunks.append(
                    ChunkRecord(
                        evidence_id=ev_id,
                        card_id=card.id,
                        text=part,
                        source=card.source,
                        url=card.url,
                        niche_tags=card.niche_tags,
                        published_at=card.published_at,
                        tokens=toks,
                        tf=tf,
                    )
                )
                for term in tf:
                    self.doc_freq[term] += 1
                    self.inverted_index[term].append(rec_idx)

        self.ingestion_runs.append(
            {
                "run_id": f"ing_{len(self.ingestion_runs) + 1}",
                "source": run_source,
                "added": added,
                "dropped": dropped,
                "ts": utc_now_iso(),
            }
        )
        return {"added": added, "dropped": dropped, "total_cards": len(self.cards)}

    def _matches_filters(
        self,
        chunk: ChunkRecord,
        source: str | None = None,
        niche: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> bool:
        if source and chunk.source.lower() != source.lower():
            return False
        if niche and niche.lower() not in [t.lower() for t in chunk.niche_tags]:
            return False
        if date_from and chunk.published_at < date_from:
            return False
        if date_to and chunk.published_at > date_to:
            return False
        return True

    def search(
        self,
        query: str,
        top_k: int = 8,
        source: str | None = None,
        niche: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        mode: str = "hybrid",
    ) -> list[EvidenceItem]:
        """Hybrid BM25 keyword + TF-IDF cosine vector retrieval with RRF + exact-phrase reranking."""
        q_tokens = tokenize(query)
        if not q_tokens or not self.chunks:
            return []

        n_docs = len(self.chunks)
        avg_len = 35.0
        candidate_indices: set[int] = set()
        for t in q_tokens:
            candidate_indices.update(self.inverted_index.get(t, []))

        if not candidate_indices:
            return []

        bm25_scores: dict[int, float] = {}
        vec_scores: dict[int, float] = {}
        q_tf = Counter(q_tokens)
        q_norm = math.sqrt(
            sum(
                (cnt * math.log((n_docs + 1) / (self.doc_freq.get(t, 0) + 1))) ** 2
                for t, cnt in q_tf.items()
            )
        ) or 1.0

        for idx in candidate_indices:
            chunk = self.chunks[idx]
            if not self._matches_filters(chunk, source, niche, date_from, date_to):
                continue

            # BM25 keyword score
            bm25 = 0.0
            dl = max(1, len(chunk.tokens))
            for t in q_tf:
                f = chunk.tf.get(t, 0)
                if f == 0:
                    continue
                df = self.doc_freq.get(t, 1)
                idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
                k1, b = 1.5, 0.75
                bm25 += idf * ((f * (k1 + 1.0)) / (f + k1 * (1.0 - b + b * dl / avg_len)))
            bm25_scores[idx] = bm25

            # Dense-style TF-IDF cosine vector score
            dot = 0.0
            d_sq = 0.0
            for t, cnt in chunk.tf.items():
                idf = math.log((n_docs + 1) / (self.doc_freq.get(t, 0) + 1))
                w = cnt * idf
                d_sq += w * w
                if t in q_tf:
                    dot += w * (q_tf[t] * idf)
            vec_scores[idx] = dot / ((math.sqrt(d_sq) or 1.0) * q_norm)

        if not bm25_scores:
            return []

        if mode == "keyword":
            ranked = sorted(bm25_scores.items(), key=lambda kv: kv[1], reverse=True)
        elif mode == "vector":
            ranked = sorted(vec_scores.items(), key=lambda kv: kv[1], reverse=True)
        else:
            # Hybrid RRF fusion + exact phrase/name boost reranker
            bm25_order = {
                idx: rank + 1
                for rank, (idx, _) in enumerate(
                    sorted(bm25_scores.items(), key=lambda kv: kv[1], reverse=True)
                )
            }
            vec_order = {
                idx: rank + 1
                for rank, (idx, _) in enumerate(
                    sorted(vec_scores.items(), key=lambda kv: kv[1], reverse=True)
                )
            }
            q_lower = query.lower().strip()
            fused: list[tuple[int, float]] = []
            for idx in bm25_scores:
                rrf = (1.0 / (60 + bm25_order[idx])) + (1.0 / (60 + vec_order[idx]))
                chunk = self.chunks[idx]
                card = self.cards[chunk.card_id]
                # Reranker boost for exact product name or multi-term phrase matches
                exact_boost = 0.03 if q_lower in card.name.lower() or q_lower in chunk.text.lower() else 0.0
                coverage = sum(1 for t in set(q_tokens) if t in chunk.tf) / len(set(q_tokens))
                rerank_score = rrf + exact_boost + (0.015 * coverage)
                fused.append((idx, rerank_score))
            ranked = sorted(fused, key=lambda kv: kv[1], reverse=True)

        # Deduplicate per card_id so returned evidence spans independent cards
        results: list[EvidenceItem] = []
        seen_cards: set[str] = set()
        for idx, rel in ranked:
            chunk = self.chunks[idx]
            if chunk.card_id in seen_cards:
                continue
            seen_cards.add(chunk.card_id)
            results.append(
                EvidenceItem(
                    evidence_id=chunk.evidence_id,
                    card_id=chunk.card_id,
                    quote=chunk.text[:300],
                    source=chunk.source,
                    url=chunk.url,
                    niche_tags=chunk.niche_tags,
                    published_at=chunk.published_at,
                    relevance_score=round(float(rel), 4),
                )
            )
            if len(results) >= top_k:
                break
        return results

    def stats(self) -> dict[str, Any]:
        by_source: Counter[str] = Counter()
        by_niche: Counter[str] = Counter()
        dates: list[str] = []
        for card in self.cards.values():
            by_source[card.source] += 1
            for tag in card.niche_tags:
                if tag != card.source:
                    by_niche[tag] += 1
            dates.append(card.published_at)
        return {
            "total_cards": len(self.cards),
            "total_chunks": len(self.chunks),
            "sources": dict(by_source),
            "niches": dict(by_niche),
            "latest_published_at": max(dates) if dates else None,
            "earliest_published_at": min(dates) if dates else None,
            "ingestion_runs": self.ingestion_runs[-10:],
        }
