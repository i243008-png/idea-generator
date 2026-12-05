# CS4032 Project Report Outline — Evidence Status: 2026-12-05

This is a report outline, not a completed results report. Replace each evidence placeholder only after collecting and reviewing the corresponding output.

## 1. Scope and architecture

Describe the Discover and Validate workflows and modules M1–M14, including M6i ingestion and M10t fine-tuning. The repository contains implementations for the UI, services, scoring/verdict path, AgenticOps, and deployment configuration. Distinguish code present from behavior demonstrated in a running environment.

## 2. Verdict design and tuning (M11)

- The verdict engine is deterministic code with six dimensions and configured evidence, feasibility, risk, and duplicate gates.
- `eval/results/eval_report.json` contains calculated before/after results for 16 labels (14/16 and 16/16). Its own `label_status` says the labels are provisional and have no independent review or reconciliation. Report these only as provisional calculations; do not claim validated tuning performance.
- Add independent label review, threshold rationale, confusion matrices, and a worked example after the labels are reconciled.

## 3. Knowledge base and retrieval (M6/M6i)

- `data/snapshots/seed_cards.jsonl` has 1,560 generated fixture cards with placeholder `.example` URLs. Source labels in the fixture are not collected evidence.
- The 20-query CI check now returns 20/20 against the synthetic fixture. It is a fixture smoke test, not a real-source retrieval benchmark.
- Required evidence still includes approved source collection, ingestion provenance, at least 1,500 real cards from at least three sources, and retrieval quality measured on at least 20 hand-written queries against that real snapshot.

## 4. Fine-tuning and model evaluation (M10/M10t)

- QLoRA training, dataset preparation, and base/adapter/hosted evaluation scripts are present.
- `eval/results/finetune_comparison.json` is `not_run`. No fine-tuning or three-model comparison is claimed.
- The synthetic examples in `data/finetune/unverified_synthetic/` do not satisfy the source-backed dataset requirement. Still needed: at least 300 reviewed examples, at least 60 hand-checked, idea-level split, held-out verdict labels, a GPU run, measured metrics, and a documented example where fine-tuning did not help.

## 5. AgenticOps and guardrails (M12/M13)

Describe the trace, replay, budget, prompt/rubric version, dashboard, drift, challenge, and what-if implementations. Include the behavior-test output for invalid scorer JSON, tool timeout, empty source, and poisoned page. State which prompt versions are registered and identify freshness as unknown where ingestion timestamps are unavailable. Add screenshots only after capturing them from a real run.

## 6. Platform and delivery (M14)

Docker, Kubernetes, GitHub Actions, and Jenkins configuration is present. Jenkins now expects `kubeconfig`, `postgres-password`, and `jwt-secret` credentials and creates `app-secrets` during deployment. No Jenkins run, cluster rollout, rollback, smoke test, or NetworkPolicy enforcement test has been demonstrated. Add actual run logs and screenshots after running against the configured environment.

## 7. Verified checks and remaining evidence

Latest local checks: `python -m pytest services eval -q` (33 passed); assigned-scope Ruff (passed); assigned-scope mypy (28 source files, passed); UI tests (2 passed); UI build (passed). Whole-repository Ruff still reports six findings in data/gateway/scouts. These checks ran against the local working tree and are not CI evidence.

Still required: real-source dataset and retrieval benchmark; GPU training and measured evaluation; independent human labels and reconciliation with Hafsa; Jenkins and disposable-cluster demonstrations; actual screenshots; Maha's review of the AI usage and contribution drafts; final report assembly and signatures.

