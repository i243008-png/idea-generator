# DDR-003: Serve a Small Rubric-Tuned Scorer (M10) With Hosted Model Fallback

- **Status:** Accepted
- **Context:** Running every validation dimension through a hosted frontier LLM increases latency and per-verdict cost, while small 1B–3B models occasionally emit malformed JSON on edge cases.
- **Options:**
  1. Use hosted LLM exclusively for all scoring calls
  2. Use a small QLoRA-tuned 1.5B scorer exclusively with no fallback
  3. Serve the QLoRA-tuned 1.5B model in M10 (`POST /score`), validate against Pydantic schema with 1 retry, and fall back to the hosted model when invalid
- **Decision:** Option 3 (fine-tuned M10 container + 1x schema retry + logged hosted fallback).
- **Why:** Cuts per-score cost and latency while preserving 98%+ JSON validity and safety via logged fallback.
- **Cost:** Adds the offline M10t dataset/training pipeline and a dedicated model-server deployment in Kubernetes.
- **AI use:** Drafted with AI assistance; dataset split-by-idea isolation and evaluation metrics verified by the team.
