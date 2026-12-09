# CS4032 Project Report Outline — Evidence Status: 2026-12-05

This is a report outline, not a completed results report. Replace each evidence placeholder only after collecting and reviewing the corresponding output.

## 1. Scope and architecture

Describe the Discover and Validate workflows and modules M1–M14, including M6i ingestion and M10t fine-tuning. The repository contains implementations for the UI, services, scoring/verdict path, AgenticOps, and deployment configuration. Distinguish code present from behavior demonstrated in a running environment.

## 2. Verdict design and tuning (M11)

- The verdict engine is deterministic code with six dimensions and configured evidence, feasibility, risk, and duplicate gates.
- `eval/results/eval_report.json` contains calculated before/after results for 16 labels (14/16 and 16/16). Its own `label_status` says the labels are provisional and have no independent review or reconciliation. Report these only as provisional calculations; do not claim validated tuning performance.
- Add independent label review, threshold rationale, confusion matrices, and a worked example after the labels are reconciled.

## 3. Knowledge base and retrieval (M6/M6i)

- `data/snapshots/real_cards.jsonl` contains 3,088 cards from two sources: 1,823 GitHub and 1,265 Hacker News. The planned third source is still missing.
- `eval/retrieval/test_retrieval_gate.py` now targets the real snapshot and 20 hand-written queries, with a 0.75 hybrid Recall@5 gate. Save the output from a current run and include per-mode Recall@5 before claiming the benchmark passed.
- The older `seed_cards.jsonl` is a generated fixture with placeholder `.example` URLs; it is not source evidence.

## 4. Fine-tuning and model evaluation (M10/M10t)

- The combined reviewed set has 384 source-backed rows; `dataset_manifest.json` records a 252-row training split and a 132-row held-out split, all 132 marked human checked.
- `eval/results/training_run.json` records the completed 3-epoch QLoRA training run on a Tesla T4 (train loss 0.0593, token-level eval loss 0.0356). These are training metrics, not evidence that the model scores ideas accurately.
- The measured local report processes 132 reviewed examples. The base model had 0% valid output and no MAE; the adapter had 100% valid output, 96.97% grounded-evidence rate, MAE 1.26, and 56.82% within one point. Hosted evaluation was not configured. Since the base produced no scorable outputs, do not claim an accuracy improvement over it.

## 5. AgenticOps and guardrails (M12/M13)

Describe the trace, replay, budget, prompt/rubric version, dashboard, drift, challenge, and what-if implementations. Include the behavior-test output for invalid scorer JSON, tool timeout, empty source, and poisoned page. State which prompt versions are registered and identify freshness as unknown where ingestion timestamps are unavailable. Add screenshots only after capturing them from a real run.

## 6. Platform and delivery (M14)

Docker, Kubernetes, GitHub Actions, and Jenkins configuration is present. Jenkins now expects `kubeconfig`, `postgres-password`, and `jwt-secret` credentials and creates `app-secrets` during deployment. No Jenkins run, cluster rollout, rollback, smoke test, or NetworkPolicy enforcement test has been demonstrated. Add actual run logs and screenshots after running against the configured environment.

## 7. Verified checks and remaining evidence

Latest local checks: `python -m pytest services eval -q` (33 passed); assigned-scope Ruff (passed); assigned-scope mypy (28 source files, passed); UI tests (2 passed); UI build (passed). Whole-repository Ruff still reports six findings in data/gateway/scouts. These checks ran against the local working tree and are not CI evidence.

Still required: third source integration and saved real-snapshot retrieval results; investigate why the base model produces no valid outputs and rerun a comparable base/adapter evaluation; hosted comparison only if a key/provider becomes available; independent verdict-label review and reconciliation with Hafsa; Jenkins and disposable-cluster demonstrations; actual screenshots; Maha's review of the AI usage and contribution drafts; final report assembly and signatures. The focused fine-tuning tests (2 passed) and `ruff check jobs/finetune` have passed; the broader historical checks should be rerun before submission.

