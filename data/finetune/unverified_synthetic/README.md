# Unverified synthetic fixtures

These files were generated from templated text and placeholder `card_*` evidence IDs. The prior `human_checked` and `checked_by` values were not verified; they have been cleared. These rows are retained only as a record of the old fixture and are not eligible for training or evaluation.

Use `data/finetune/reviewed_examples.jsonl` as the source for `jobs/finetune/build_dataset.py`. The builder writes validated `train.jsonl`, `test.jsonl`, and `dataset_manifest.json` only after source URL, evidence ID, label, coverage, and split checks pass.
