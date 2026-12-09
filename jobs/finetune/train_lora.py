"""Train a real 4-bit QLoRA adapter on a CUDA Colab/Kaggle runtime."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

HYPERPARAMS: dict[str, Any] = {
    "base_model": "Qwen/Qwen2.5-1.5B-Instruct",
    "lora_r": 16,
    "lora_alpha": 32,
    "lora_dropout": 0.05,
    "target_modules": ["q_proj", "k_proj", "v_proj", "o_proj"],
    "learning_rate": 2e-4,
    "epochs": 3,
    "batch_size": 4,
    "grad_accum": 4,
    "max_length": 768,
}


def _load_and_validate(train_path: Path, eval_path: Path) -> tuple[Any, Any]:
    from datasets import load_dataset

    if train_path.parent != eval_path.parent:
        raise ValueError("Train and evaluation files must come from the same generated dataset directory.")
    manifest_path = train_path.parent / "dataset_manifest.json"
    if not manifest_path.is_file():
        raise ValueError("Missing dataset_manifest.json; run build_dataset.py on reviewed source labels first.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    def sha256(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    source_path = Path(manifest["source_file"])
    snapshot_path = Path(__file__).resolve().parents[2] / "data/snapshots/real_cards.jsonl"
    verdict_path = Path(__file__).resolve().parents[2] / "eval/verdicts/labelled_ideas.jsonl"
    if not source_path.is_file() or sha256(source_path) != manifest.get("source_sha256"):
        raise ValueError("Reviewed source file is missing or differs from the generated dataset manifest.")
    if sha256(snapshot_path) != manifest.get("snapshot_sha256"):
        raise ValueError("KB snapshot differs from the snapshot used to validate this dataset.")
    if sha256(verdict_path) != manifest.get("verdict_labels_sha256"):
        raise ValueError("Verdict-labelled set differs from the version used to validate this dataset.")
    if sha256(train_path) != manifest.get("train_sha256") or sha256(eval_path) != manifest.get(
        "test_sha256"
    ):
        raise ValueError("Train or test file differs from its validated dataset manifest.")

    train_rows = [
        json.loads(line)
        for line in train_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    eval_rows = [
        json.loads(line)
        for line in eval_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(train_rows) + len(eval_rows) < 300:
        raise ValueError("Need at least 300 curated examples before training.")
    if len(eval_rows) < 60 or any(
        row.get("human_checked") is not True or not row.get("checked_by") for row in eval_rows
    ):
        raise ValueError("Evaluation split must contain at least 60 individually reviewed examples.")
    train_ideas = {str(row.get("idea_id", "")) for row in train_rows}
    eval_ideas = {str(row.get("idea_id", "")) for row in eval_rows}
    if not train_ideas or not eval_ideas or train_ideas & eval_ideas:
        raise ValueError("Train and evaluation splits must contain disjoint, non-empty idea sets.")
    verdict_path = Path(__file__).resolve().parents[2] / "eval/verdicts/labelled_ideas.jsonl"
    verdict_rows = [
        json.loads(line)
        for line in verdict_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    protected_ids = {str(row.get("id", "")) for row in verdict_rows}
    protected_titles = {str(row.get("title", "")).casefold() for row in verdict_rows}
    if any(
        str(row.get("idea_id", "")) in protected_ids
        or str(row.get("idea_title", "")).casefold() in protected_titles
        for row in train_rows
    ):
        raise ValueError("A verdict-labelled idea appears in training data.")
    dimensions = {"demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"}
    covered_dimensions: set[str] = set()
    covered_levels: set[int] = set()
    for row in train_rows + eval_rows:
        if not isinstance(row.get("messages"), list) or len(row["messages"]) != 3:
            raise ValueError("Each data row must contain system, user, and assistant messages.")
        if not row.get("evidence_context") or not row.get("source_urls"):
            raise ValueError("Dataset rows must come from the source-backed dataset builder.")
        if row.get("dimension") not in dimensions:
            raise ValueError("Dataset contains an unknown scoring dimension.")
        answer = json.loads(row["messages"][2]["content"])
        score = answer.get("score")
        if isinstance(score, bool) or not isinstance(score, float | int) or not 1 <= score <= 5:
            raise ValueError("Dataset contains an invalid score label.")
        covered_dimensions.add(row["dimension"])
        if float(score).is_integer():
            covered_levels.add(int(score))
    if covered_dimensions != dimensions or covered_levels != set(range(1, 6)):
        raise ValueError("Dataset must cover all six dimensions and integer score levels 1 through 5.")
    _validate_test_sources(eval_path)
    datasets = load_dataset(
        "json",
        data_files={"train": str(train_path), "validation": str(eval_path)},
    )
    return datasets["train"], datasets["validation"]


def _validate_test_sources(eval_path: Path) -> None:
    from jobs.finetune.evaluate_models import _read_reviewed_test

    _read_reviewed_test(
        eval_path,
        Path(__file__).resolve().parents[2] / "data/snapshots/real_cards.jsonl",
    )


def train(
    train_path: Path,
    eval_path: Path,
    output_dir: Path,
    base_model: str = str(HYPERPARAMS["base_model"]),
    merge: bool = True,
) -> None:
    import torch
    from peft import LoraConfig, PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    if not torch.cuda.is_available():
        raise RuntimeError("QLoRA needs a CUDA GPU. Select a Colab or Kaggle GPU runtime first.")

    train_data, eval_data = _load_and_validate(train_path, eval_path)
    tokenizer = AutoTokenizer.from_pretrained(base_model)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "right"

    # Some CUDA stacks report BF16 as supported on T4 (sm_75), but TRL's
    # chunked log-probability backward kernel requires sm_80 or newer.
    compute_capability, _ = torch.cuda.get_device_capability(0)
    use_bf16 = compute_capability >= 8 and bool(torch.cuda.is_bf16_supported())
    compute_dtype = torch.bfloat16 if use_bf16 else torch.float16
    quantization = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=compute_dtype,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        base_model,
        quantization_config=quantization,
        torch_dtype=compute_dtype,
        device_map="auto",
    )
    model.config.use_cache = False
    peft_config = LoraConfig(
        r=HYPERPARAMS["lora_r"],
        lora_alpha=HYPERPARAMS["lora_alpha"],
        lora_dropout=HYPERPARAMS["lora_dropout"],
        target_modules=HYPERPARAMS["target_modules"],
        task_type="CAUSAL_LM",
    )

    def to_prompt_completion(row: dict[str, Any]) -> dict[str, str]:
        messages = row["messages"]
        prompt = tokenizer.apply_chat_template(
            messages[:2], tokenize=False, add_generation_prompt=True
        )
        completion = messages[2]["content"] + (tokenizer.eos_token or "")
        return {"prompt": prompt, "completion": completion}

    train_data = train_data.map(to_prompt_completion, remove_columns=train_data.column_names)
    eval_data = eval_data.map(to_prompt_completion, remove_columns=eval_data.column_names)
    output_dir.mkdir(parents=True, exist_ok=True)
    config_values: dict[str, Any] = {
        "output_dir": str(output_dir / "checkpoints"),
        # SFTConfig may default to BF16 even when the model uses FP16. Set both
        # flags explicitly so T4-class GPUs do not select BF16 in the trainer.
        "bf16": use_bf16,
        "fp16": not use_bf16,
        "num_train_epochs": HYPERPARAMS["epochs"],
        "per_device_train_batch_size": HYPERPARAMS["batch_size"],
        "per_device_eval_batch_size": HYPERPARAMS["batch_size"],
        "gradient_accumulation_steps": HYPERPARAMS["grad_accum"],
        "learning_rate": HYPERPARAMS["learning_rate"],
        "eval_strategy": "epoch",
        "save_strategy": "epoch",
        "logging_steps": 10,
        "gradient_checkpointing": True,
        "report_to": "none",
    }
    config_parameters = inspect.signature(SFTConfig).parameters
    length_parameter = "max_length" if "max_length" in config_parameters else "max_seq_length"
    config_values[length_parameter] = HYPERPARAMS["max_length"]
    config = SFTConfig(**config_values)
    trainer = SFTTrainer(
        model=model,
        args=config,
        train_dataset=train_data,
        eval_dataset=eval_data,
        peft_config=peft_config,
        processing_class=tokenizer,
    )
    start = time.perf_counter()
    training_result = trainer.train()
    training_seconds = time.perf_counter() - start
    eval_metrics = trainer.evaluate()
    adapter_dir = output_dir / "adapter"
    trainer.save_model(str(adapter_dir))
    tokenizer.save_pretrained(adapter_dir)
    dataset_manifest = train_path.parent / "dataset_manifest.json"
    library_versions: dict[str, str] = {}
    for package in ("torch", "transformers", "datasets", "peft", "trl", "bitsandbytes"):
        try:
            library_versions[package] = version(package)
        except PackageNotFoundError:
            library_versions[package] = "not-installed"

    run_record = {
        "base_model": base_model,
        "hyperparameters": HYPERPARAMS,
        "compute_dtype": "bfloat16" if use_bf16 else "float16",
        "gpu": torch.cuda.get_device_name(0),
        "model_revision": getattr(model.config, "_commit_hash", None),
        "library_versions": library_versions,
        "train_examples": len(train_data),
        "reviewed_eval_examples": len(eval_data),
        "training_seconds": round(training_seconds, 2),
        "train_metrics": training_result.metrics,
        "evaluation_metrics": eval_metrics,
        "adapter_path": str(adapter_dir),
        "dataset_manifest_sha256": hashlib.sha256(dataset_manifest.read_bytes()).hexdigest(),
    }
    (output_dir / "training_run.json").write_text(
        json.dumps(run_record, indent=2, default=float), encoding="utf-8"
    )

    del trainer, model
    torch.cuda.empty_cache()
    if merge:
        # Reload in fp16/bf16 before merging; merging into the 4-bit training model is unsupported
        # for some quantization configurations.
        merge_base = AutoModelForCausalLM.from_pretrained(
            base_model,
            torch_dtype=compute_dtype,
            device_map="auto",
        )
        adapter = PeftModel.from_pretrained(merge_base, str(adapter_dir))
        merged = adapter.merge_and_unload()
        merged_dir = output_dir / "merged"
        merged.save_pretrained(merged_dir, safe_serialization=True)
        tokenizer.save_pretrained(merged_dir)
        run_record["merged_path"] = str(merged_dir)
        (output_dir / "training_run.json").write_text(
            json.dumps(run_record, indent=2, default=float), encoding="utf-8"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--eval", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--base-model", default=HYPERPARAMS["base_model"])
    parser.add_argument("--skip-merge", action="store_true")
    args = parser.parse_args()
    train(args.train, args.eval, args.out, args.base_model, merge=not args.skip_merge)


if __name__ == "__main__":
    main()
