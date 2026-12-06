"""M10t: QLoRA fine-tuning script for 1B-3B scorer model (Qwen2.5-1.5B-Instruct) on Colab/Kaggle GPU."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

HYPERPARAMS = {
    "base_model": "Qwen/Qwen2.5-1.5B-Instruct",
    "lora_r": 16,
    "lora_alpha": 32,
    "lora_dropout": 0.05,
    "target_modules": ["q_proj", "k_proj", "v_proj", "o_proj"],
    "learning_rate": 2e-4,
    "epochs": 3,
    "batch_size": 4,
    "grad_accum": 4,
    "max_seq_len": 768,
}


def train(train_path: Path, eval_path: Path, output_dir: Path) -> None:
    import torch
    from datasets import load_dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
    )
    tokenizer = AutoTokenizer.from_pretrained(HYPERPARAMS["base_model"])
    tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        HYPERPARAMS["base_model"],
        quantization_config=bnb_config,
        device_map="auto",
    )

    peft_cfg = LoraConfig(
        r=HYPERPARAMS["lora_r"],
        lora_alpha=HYPERPARAMS["lora_alpha"],
        lora_dropout=HYPERPARAMS["lora_dropout"],
        target_modules=HYPERPARAMS["target_modules"],
        task_type="CAUSAL_LM",
    )

    dataset = load_dataset(
        "json",
        data_files={"train": str(train_path), "validation": str(eval_path)},
    )

    training_args = SFTConfig(
        output_dir=str(output_dir),
        num_train_epochs=HYPERPARAMS["epochs"],
        per_device_train_batch_size=HYPERPARAMS["batch_size"],
        gradient_accumulation_steps=HYPERPARAMS["grad_accum"],
        learning_rate=HYPERPARAMS["learning_rate"],
        eval_strategy="epoch",
        save_strategy="epoch",
        logging_steps=10,
        max_seq_length=HYPERPARAMS["max_seq_len"],
    )

    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=dataset["train"],
        eval_dataset=dataset["validation"],
        peft_config=peft_cfg,
        processing_class=tokenizer,
    )
    trainer.train()
    merged = trainer.model.merge_and_unload()
    merged.save_pretrained(output_dir / "merged")
    tokenizer.save_pretrained(output_dir / "merged")
    (output_dir / "hyperparams.json").write_text(json.dumps(HYPERPARAMS, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fine-tune M10 1.5B scorer with QLoRA")
    parser.add_argument("--train", default="data/finetune/train.jsonl")
    parser.add_argument("--eval", default="data/finetune/test.jsonl")
    parser.add_argument("--out", default="models/weights/scorer-lora-v2")
    args = parser.parse_args()
    train(Path(args.train), Path(args.eval), Path(args.out))
