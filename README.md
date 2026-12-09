# Idea Generator with Go / No-Go

CS4032 Software Construction and Development semester project by Maha and Hafsa. The application explores and validates project ideas and returns deterministic `GO`, `PIVOT`, `NO-GO`, or `INSUFFICIENT_EVIDENCE` verdicts. The verdict engine applies six rubric dimensions and hard gates; an LLM does not choose the verdict.

## Repository map

- `services/`: FastAPI modules and the React UI.
- `schemas/`, `config/`, `rubrics/`: shared models, policy configuration, and versioned score rubrics.
- `jobs/ingestion/`: ingestion jobs and a synthetic seed-card fixture generator.
- `jobs/finetune/`: reviewed-data preparation, QLoRA training, and measured base/adapter/hosted evaluation.
- `data/finetune/unverified_synthetic/`: archived examples retained for reference; these are synthetic fixtures and are not valid training or evaluation data.
- `eval/`: verdict/retrieval evaluation code and reports. The checked-in verdict report is provisional because the checked-in labels lack an independently recorded review and reconciliation log.
- `k8s/`, `Jenkinsfile`, `scripts/`: Kubernetes manifests and CI/CD helpers.
- `traces/`: local AgenticOps JSONL traces. Do not add secrets or private user data to traces.
- `docs/`: project records and submission templates. Complete contribution, label review, screenshots, and report evidence from actual work only.

## Local development

Create a local environment from `.env.example`; keep `.env` out of Git. Docker Compose runs the application stack:

```bash
docker compose up --build
```

The UI is available at `http://localhost:3000` and the gateway API at `http://localhost:8000/docs`. For the in-process development path, install `requirements-dev.txt`, then start the gateway with `GATEWAY_INPROCESS=1`, `ORCHESTRATOR_INPROCESS=1`, and `DISABLE_EXTERNAL_STORES=1`. Start the UI separately from `services/ui` with `npm install` and `npm run dev`. The in-process path is for local development and does not demonstrate the full distributed deployment.

## Checks

```bash
python -m pytest services eval -q
python -m ruff check services schemas jobs/finetune
python -m mypy --follow-imports=silent services/orchestrator services/validators services/scorer services/verdict services/critic services/agentops services/common schemas jobs/finetune
```

The scoped mypy command follows imported code silently so unrelated module ownership/type issues do not obscure the assigned scope. For full project type checking, run `python -m mypy services` and address findings with the relevant module owners. UI checks are `npm test` and `npm run build` in `services/ui`.

## Fine-tuning and evaluation

`data/snapshots/real_cards.jsonl` currently contains 3,088 source-backed cards: 1,823 GitHub and 1,265 Hacker News. A third source is still needed for the planned 3+ source coverage. The reviewed scorer dataset contains 384 rows (252 training, 132 held out), and `eval/results/training_run.json` records the completed three-epoch QLoRA run on a Tesla T4. Training loss and held-out token loss are recorded there; they are not the task-level comparison metrics.

The measured local comparison is in `eval/results/finetune_comparison.json` (`measured_local_only`, 132 held-out examples). The adapter returned valid outputs for 132/132 examples, with 96.97% grounded-evidence rate, MAE 1.26, and within-one-point rate 56.82%. The base model returned no outputs that passed validation, so a base MAE comparison is unavailable; the hosted model was not configured. Report this as measured adapter results and failed base output validation, not as an accuracy improvement over the base model.

For the Colab/Kaggle commands and dataset format, see [`jobs/finetune/README.md`](jobs/finetune/README.md). Keep API keys in runtime secrets and model weights outside Git. The fine-tuning comparison can run locally without a hosted key, but that report must say `measured_local_only` until a hosted model is actually evaluated.

## AgenticOps

M13 stores per-run JSONL traces, supports offline replay, exposes versioned scorer prompt text plus rubric/verdict versions, dashboard counters, and drift reports. Trace records identify token/cost/latency measurement provenance; unmeasured values are excluded from measured aggregates. Traces tag the scorer prompt version on scoring runs; other agent prompt templates still need to be moved into the registry. Drift freshness is `unknown` unless ingestion supplies a fetch/ingest timestamp. The KB currently has no such timestamp, so freshness must not be described as measured. The drift report compares verdict distributions using total variation distance.

## Jenkins and Kubernetes

Jenkins builds and tags images with the commit SHA, pushes them, applies manifests, waits for each deployment rollout, and runs a gateway smoke test. The nightly path runs the verdict evaluation before deploy and gates on an explicitly measured report with independently reviewed and reconciled labels. It will fail while the checked-in report remains provisional.

Kubernetes manifests include probes, resource requests/limits, scheduled ingestion/scout jobs, and network policies. The intended egress policy allows internet access only to the tool layer; use a CNI that enforces NetworkPolicy. The checked-in manifests intentionally contain no credentials. Jenkins requires credentials named `kubeconfig` (file), `postgres-password` (secret text), and `jwt-secret` (secret text); its deploy stage creates `app-secrets` from those credentials before applying workloads. Optional hosted-model and scout tokens are accepted by the secret helper; add corresponding Jenkins bindings to `HOSTED_LLM_API_KEY`, `GITHUB_TOKEN`, or `PRODUCTHUNT_TOKEN` if a deployed feature needs them. For local deployment, provide `POSTGRES_PASSWORD` and `JWT_SECRET` through your secret manager and run `scripts/create_k8s_secrets.sh`. Use `scripts/rollout_rollback_demo.sh` against a disposable cluster to demonstrate a rollout followed by rollback; it has not been run here.

No cluster rollout, smoke test against a cluster, or rollback demo is claimed by this repository state. Inspect the target context and manifests before running deployment scripts.

## Current evidence and limitations

The seed-card snapshot contains placeholder `.example` URLs and is synthetic, not collected source evidence; use the separate real snapshot for source-backed work. The real snapshot currently has only GitHub and Hacker News cards. The verdict label set remains provisional and needs independent review/reconciliation. The local fine-tuning comparison failed and the hosted comparison was not run. No Jenkins/cluster rollout, smoke test, rollback, or NetworkPolicy enforcement demo is claimed. Record only completed work in the contribution table and AI usage log, and attach actual run output/screenshots to the submission.
