# DDR-002: Keep Verdict Decisions Strictly Deterministic in Code (M11)

- **Status:** Accepted
- **Context:** LLM judges drift across runs, ignore hard feasibility hour limits, and struggle to guarantee repeatability or sensitivity bounds.
- **Options:**
  1. Ask the LLM to output the final GO / PIVOT / NO-GO verdict directly
  2. Use LLM/LoRA only for evidence-grounded 0–5 dimension scores and compute all gates, weighted totals, confidence abstention, sensitivity flips, and what-if deltas in deterministic Python code (M11)
- **Decision:** Deterministic Verdict Engine (M11) backed by ConfigMap rules (`config/verdict_config.yaml`).
- **Why:** Guarantees 100% repeatability, makes every gate and threshold edge unit-testable, prevents false-GO predictions on infeasible or risky student projects, and powers instant What-If v2 recalculation.
- **Cost:** Requires maintaining explicit feature extractors in M9 and ConfigMap threshold tuning against our labelled evaluation set.
- **AI use:** Drafted with AI assistance; worked example math (Section 5.4) and gate ordering verified by hand and unit tests.
