# DDR-001: Use Hybrid Search with Reranking for M6 Knowledge Base

- **Title:** Use hybrid search with reranking for the knowledge base
- **Status:** Accepted
- **Context:** Vector/TF-IDF similarity alone missed exact product names and technical acronyms (e.g., `SchemaDiff`, `NetPolSim`, `RagEval`) in our 20-query retrieval benchmark, while pure keyword search missed semantic problem descriptions.
- **Options:**
  1. Vector similarity only
  2. Keyword (BM25) only
  3. Hybrid (BM25 + TF-IDF cosine vector via Reciprocal Rank Fusion) with exact-phrase reranking
- **Decision:** Hybrid search with RRF and exact-phrase reranking (`services/kb/engine.py`).
- **Why:** Recall@5 on our 20 hand-written queries (`eval/retrieval/queries_20.json`) improved cleanly above the `0.75` CI quality gate while preserving exact `card_id#cN` chunk citations.
- **Cost:** Slightly more CPU per query (~15–80 ms depending on index size) and dual inverted/vector index structures in M6.
- **AI use:** Drafted with AI assistance; fusion weights, exact-name boost, and 20 benchmark queries authored and verified by Maha & Hafsa.
