# QLoRA training and measured evaluation

The training and evaluation scripts do not create labels or benchmark values. They require source-backed KB evidence and individually reviewed score labels. By default, they validate against `data/snapshots/real_cards.jsonl`; synthetic seed cards are not accepted as project evidence.

## Curated input

Prepare `data/finetune/reviewed_examples.jsonl`, one JSON object per `(idea, dimension)` row:

```json
{"idea_id":"real-idea-17","idea_title":"Example product","idea_description":"What the product does","dimension":"demand_pain","score":3.5,"evidence":[{"evidence_id":"card_abc123#c0","card_id":"card_abc123","quote":"A public, source-backed statement","source":"hackernews","url":"https://news.ycombinator.com/item?id=123"}],"label_source":"human","human_checked":true,"checked_by":"Maha"}
```

Draft labels may use `"label_source":"hosted_draft","human_checked":false` and omit `checked_by`; draft rows require confidence and a rationale. Human labels must use `"label_source":"human"`, set `human_checked` to `true`, and name the individual reviewer. Human confidence and rationale are optional and are kept out of the target JSON when absent. Each evidence card ID and URL must match a source-backed record in `data/snapshots/real_cards.jsonl`. Rows from the verdict-labelled set are rejected. Scores may use half-point increments from 1 through 5; coverage is checked for all six dimensions and integer score levels 1 through 5. At least 300 usable examples and 60 individually reviewed examples are required.

About one third of the human-reviewed idea IDs are held out deterministically, by sorted ID, as whole ideas. Reviewed rows for held-out ideas enter the test set; all other rows enter training. This keeps each idea in only one split while allowing reviewed rows in training. The generated `dataset_manifest.json` records input and output hashes and counts.

## Run on Colab or Kaggle

1. Start a GPU runtime and confirm it with `!nvidia-smi`. Put the repository, verified KB snapshot, and reviewed input file in the runtime or mounted Drive. Do not put API keys in the repository or notebook cells.
2. Install the training libraries (Colab's CUDA-enabled PyTorch is used as installed):

   ```bash
   pip install -r jobs/finetune/requirements-colab.txt
   ```

3. Build the checked dataset and train the QLoRA adapter. Use module invocation so the project imports resolve. `--skip-merge` avoids loading a second full-precision model at the end, which is useful on a T4. The script chooses FP16 for T4-class GPUs and BF16 only on supported newer GPUs.

   ```bash
   python -m jobs.finetune.build_dataset --source data/finetune/reviewed_examples.jsonl
   python -m jobs.finetune.train_lora \
     --train data/finetune/train.jsonl \
     --eval data/finetune/test.jsonl \
     --out /content/scorer-v2 \
     --skip-merge
   ```

   Training saves the adapter and `training_run.json` with the actual library versions, GPU, model revision, settings, duration, and trainer metrics. With this local output path, download the adapter and run record before the Colab session ends. Keep model weights outside Git.

4. Run the base-versus-adapter evaluation on the same reviewed test split. This local comparison works without a hosted API key:

   ```bash
   python -m jobs.finetune.evaluate_models \
     --base-model Qwen/Qwen2.5-1.5B-Instruct \
     --adapter /content/scorer-v2/adapter \
     --output /content/finetune_comparison.json
   ```

   To include a hosted model, also set `HOSTED_LLM_BASE_URL` and `HOSTED_LLM_API_KEY` through the runtime's secret manager, then pass `--hosted-model YOUR_PROVIDER_MODEL_ID`. The report marks an omitted hosted run as `hosted_not_configured` and labels its overall status `measured_local_only`. `HOSTED_INPUT_COST_USD_PER_1K_TOKENS` and `HOSTED_OUTPUT_COST_USD_PER_1K_TOKENS` are read only when supplied. `HF_COMPUTE_COST_USD_PER_HOUR` optionally records local GPU compute cost. Missing prices produce `null` cost values, never guessed costs. The report measures MAE, within-one-point rate, JSON syntax/schema validity, real evidence-ID rate, latency, and cost when configured. It also selects a real paired example where fine-tuning did not improve the score, if one occurred. Download the JSON report before the Colab session ends.

The evaluation refuses fewer than 60 reviewed rows, missing KB evidence IDs, and placeholder `.example` URLs. Local base-versus-adapter results are measured when the GPU run and evaluation complete; the hosted comparison must remain marked unconfigured until a valid endpoint and API key are supplied.
