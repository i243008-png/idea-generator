# DDR-002: Deterministic Code Verdict Engine (M11) Separate From LLM Scorers (M9/M10)

- **Title:** Keep final verdict, gates, thresholds, and sensitivity in deterministic Python code (M11)
- **Status:** Accepted
- **Context:** LLM judges drift across runs, ignore strict student-hour constraints, and struggle to guarantee repeatability or explain borderline flips.
- **Options:**
  1. Prompt an LLM to output the final GO / PIVOT / NO-GO verdict directly
  2. Use a hybrid rule + LLM tie-breaker
  3. Restrict models to producing evidence-cited dimension scores (M9/M10) and delegate all gates, weights, thresholds, sensitivity (14 perturbations), and what-if optimization to pure deterministic code (M11) loaded from a Kubernetes ConfigMap
- **Decision:** Pure deterministic Verdict Engine (`services/verdict/engine.py`) with zero LLM calls.
- **Why:** Guarantees 100% reproducibility for identical inputs, makes hard gates (Evidence, Feasibility, Risk, Duplicate) and threshold edges unit-testable, and enables exact 14-run sensitivity analysis (`STABLE` vs `BORDERLINE`).
- **Cost:** Requires maintaining explicit rubric YAML files and tuning thresholds (`T_go=70`, `T_no=50`, `floor=1.5`) via `eval/verdicts/run_eval.py`.
- **AI use:** Core architecture from project spec; sensitivity redistribution math and gate edge unit tests implemented and verified by Maha & Hafsa.
