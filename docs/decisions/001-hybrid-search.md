# DDR-001: Use Hybrid Search with Reranking for the Knowledge Base (M6)

- **Status:** Accepted
- **Context:** Vector-only search missed exact product names (such as `SchemaDiff`, `LectureRAG`, and `NetPolSim`) during initial 20-query retrieval checks, while keyword-only search missed paraphrased problem statements.
- **Options:**
  1. Vector-only cosine search
  2. Keyword-only BM25 search
  3. Hybrid BM25 + TF-IDF cosine fusion (RRF) with exact-phrase reranking
- **Decision:** Hybrid search with Reciprocal Rank Fusion and exact-phrase reranking.
- **Why:** Improves Recall@5 on the 20 hand-written queries above the 0.75 CI gate while preserving exact `card_id#chunk` citations and metadata filtering (`source`, `niche`, `date_from`, `date_to`).
- **Cost:** Slightly higher per-query computation (~10–40 ms) and dual index memory in M6.
- **AI use:** Drafted with AI assistance; options, RRF scoring formula, and 20-query benchmark verified by the team.
