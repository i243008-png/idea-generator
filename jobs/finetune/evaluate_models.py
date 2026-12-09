"""Measure base, adapter, and hosted scorer performance on reviewed test examples."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

DIMENSIONS = {
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
}
ROOT = Path(__file__).resolve().parents[2]


def _read_reviewed_test(path: Path, snapshot_path: Path) -> list[dict[str, Any]]:
    cards = {
        str(row["id"]): row
        for line in snapshot_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
        for row in [json.loads(line)]
    }
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(rows) < 60:
        raise ValueError(f"Need at least 60 reviewed test examples; found {len(rows)}.")

    for index, row in enumerate(rows, start=1):
        if row.get("human_checked") is not True or not str(row.get("checked_by", "")).strip():
            raise ValueError(f"Test row {index} is missing a human reviewer attestation.")
        idea_id = str(row.get("idea_id", "")).strip()
        dimension = row.get("dimension")
        if not idea_id or dimension not in DIMENSIONS:
            raise ValueError(f"Test row {index} has an invalid idea_id or dimension.")

        messages = row.get("messages")
        if not isinstance(messages, list) or len(messages) < 3:
            raise ValueError(f"Test row {index} must contain system, user, and answer messages.")
        expected = json.loads(messages[2]["content"])
        score = expected.get("score")
        if isinstance(score, bool) or not isinstance(score, float | int) or not 1 <= score <= 5:
            raise ValueError(f"Test row {index} has an invalid human score.")

        evidence_ids = expected.get("evidence_ids", [])
        if not isinstance(evidence_ids, list) or not evidence_ids:
            raise ValueError(f"Test row {index} must include human-reviewed evidence IDs.")
        for evidence_id in evidence_ids:
            card_id = str(evidence_id).split("#", 1)[0]
            card = cards.get(card_id)
            host = (urlparse(str(card.get("url", ""))).hostname or "").lower() if card else ""
            if (
                not card
                or urlparse(str(card.get("url", ""))).scheme != "https"
                or host.endswith(".example")
                or host.endswith(".invalid")
                or host == "example.com"
            ):
                raise ValueError(
                    f"Test row {index} cites {evidence_id!r}, which has no verified public source in the KB snapshot."
                )
        source_urls = row.get("source_urls")
        if not isinstance(source_urls, list) or not source_urls:
            raise ValueError(f"Test row {index} is missing source URL provenance.")
        expected_urls = {
            str(cards[str(evidence_id).split("#", 1)[0]]["url"])
            for evidence_id in evidence_ids
        }
        if set(source_urls) != expected_urls:
            raise ValueError(f"Test row {index} source URLs do not match its evidence IDs.")
        if not str(row.get("evidence_context", "")).strip():
            raise ValueError(f"Test row {index} is missing its evidence context.")
    return rows


class LocalRunner:
    def __init__(self, model_name_or_path: str, adapter_path: str | None = None) -> None:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(model_name_or_path)
        if self.tokenizer.pad_token is None:
            self.tokenizer.pad_token = self.tokenizer.eos_token
        if torch.cuda.is_available():
            compute_capability, _ = torch.cuda.get_device_capability(0)
            model_dtype: Any = (
                torch.bfloat16
                if compute_capability >= 8 and torch.cuda.is_bf16_supported()
                else torch.float16
            )
        else:
            model_dtype = "auto"
        self.model = AutoModelForCausalLM.from_pretrained(
            model_name_or_path,
            torch_dtype=model_dtype,
            device_map="auto",
        )
        if adapter_path:
            from peft import PeftModel

            self.model = PeftModel.from_pretrained(self.model, adapter_path)
        self.model.eval()
        self.hourly_cost = _optional_float("HF_COMPUTE_COST_USD_PER_HOUR")

    def __call__(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        prompt_text = self.tokenizer.apply_chat_template(
            messages[:2], tokenize=False, add_generation_prompt=True
        )
        inputs = self.tokenizer(prompt_text, return_tensors="pt")
        target_device = next(self.model.parameters()).device
        inputs = {k: v.to(target_device) for k, v in inputs.items()}
        input_len = int(inputs["input_ids"].shape[-1])
        start = time.perf_counter()
        with self.torch.inference_mode():
            output = self.model.generate(
                **inputs,
                max_new_tokens=256,
                do_sample=False,
                pad_token_id=self.tokenizer.eos_token_id,
            )
        elapsed_s = time.perf_counter() - start
        answer = self.tokenizer.decode(output[0][input_len:], skip_special_tokens=True)
        cost = elapsed_s * self.hourly_cost / 3600 if self.hourly_cost is not None else None
        return {"content": answer, "latency_ms": elapsed_s * 1000, "cost_usd": cost}


class HostedRunner:
    def __init__(self, model: str, base_url: str, api_key: str) -> None:
        self.model = model
        self.url = f"{base_url.rstrip('/')}/chat/completions"
        self.api_key = api_key
        self.input_rate = _optional_float("HOSTED_INPUT_COST_USD_PER_1K_TOKENS")
        self.output_rate = _optional_float("HOSTED_OUTPUT_COST_USD_PER_1K_TOKENS")

    def __call__(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        start = time.perf_counter()
        response = httpx.post(
            self.url,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "messages": messages[:2], "temperature": 0},
            timeout=60,
        )
        response.raise_for_status()
        data = response.json()
        usage = data.get("usage") or {}
        cost: float | None = None
        if self.input_rate is not None and self.output_rate is not None:
            cost = (
                int(usage.get("prompt_tokens", 0)) * self.input_rate
                + int(usage.get("completion_tokens", 0)) * self.output_rate
            ) / 1000
        return {
            "content": data["choices"][0]["message"]["content"],
            "latency_ms": (time.perf_counter() - start) * 1000,
            "cost_usd": cost,
        }


def _optional_float(name: str) -> float | None:
    value = os.getenv(name)
    if value is None or not value.strip():
        return None
    parsed = float(value)
    if parsed < 0:
        raise ValueError(f"{name} must be non-negative.")
    return parsed


def _score(raw: str, allowed_ids: set[str]) -> tuple[dict[str, Any] | None, bool]:
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None, False
    if not isinstance(value, dict):
        return None, False
    score = value.get("score")
    confidence = value.get("confidence")
    citations = value.get("evidence_ids")
    if (
        isinstance(score, bool)
        or not isinstance(score, float | int)
        or not 1 <= score <= 5
        or (
            confidence is not None
            and (
                isinstance(confidence, bool)
                or not isinstance(confidence, float | int)
                or not 0 <= confidence <= 1
            )
        )
        or not isinstance(citations, list)
        or (value.get("reason") is not None and not isinstance(value.get("reason"), str))
    ):
        return None, False
    grounded = bool(citations) and all(isinstance(item, str) and item in allowed_ids for item in citations)
    return value, grounded


def _parse_json(raw: str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return value if isinstance(value, dict) else {}


def evaluate_model(
    name: str,
    runner: Callable[[list[dict[str, str]]], dict[str, Any]],
    rows: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    observations: list[dict[str, Any]] = []
    latencies: list[float] = []
    costs: list[float] = []
    error_samples: list[str] = []
    valid_json = valid_output = grounded = error_count = 0
    total_error = 0.0
    within_one = 0
    valid_scores = 0
    for row in rows:
        expected = json.loads(row["messages"][2]["content"])
        allowed_ids = set(expected["evidence_ids"])
        error: str | None
        try:
            result = runner(row["messages"])
            raw = str(result["content"])
            latency = float(result["latency_ms"])
            cost = result.get("cost_usd")
        except Exception as exc:
            raw = ""
            latency = 0.0
            cost = None
            error = f"{type(exc).__name__}: {exc}"
            if error not in error_samples and len(error_samples) < 5:
                error_samples.append(error)
        else:
            error = None
        error_count += int(error is not None)
        parsed_json = _parse_json(raw)
        valid_json += int(parsed_json is not None)
        prediction, has_grounded_evidence = _score(raw, allowed_ids)
        if prediction is not None:
            valid_output += 1
            grounded += int(has_grounded_evidence)
            valid_scores += 1
            absolute_error = abs(float(prediction["score"]) - float(expected["score"]))
            total_error += absolute_error
            within_one += int(absolute_error <= 1.0)
        if latency > 0:
            latencies.append(latency)
        if isinstance(cost, float | int) and not isinstance(cost, bool):
            costs.append(float(cost))
        observations.append(
            {
                "idea_id": row["idea_id"],
                "dimension": row["dimension"],
                "human_score": float(expected["score"]),
                "prediction": prediction,
                "latency_ms": round(latency, 2),
                "cost_usd": cost,
                "error": error,
            }
        )

    count = len(rows)
    report: dict[str, Any] = {
        "model": name,
        "n": count,
        "json_syntax_rate": valid_json / count if count else None,
        "valid_json_rate": valid_output / count if count else None,
        "real_evidence_id_rate": grounded / count if count else None,
        "error_count": error_count,
        "mae": total_error / valid_scores if valid_scores else None,
        "within_1_point_rate": within_one / valid_scores if valid_scores else None,
        "mean_latency_ms": statistics.mean(latencies) if latencies else None,
        "mean_cost_usd": statistics.mean(costs) if costs else None,
        "cost_measurement": "measured" if costs else "not_configured",
    }
    if error_samples:
        report["error_samples"] = error_samples
    return report, observations


def _find_non_improvement(
    base: list[dict[str, Any]], tuned: list[dict[str, Any]]
) -> dict[str, Any] | None:
    candidates = []
    for base_row, tuned_row in zip(base, tuned, strict=True):
        if base_row["prediction"] is None or tuned_row["prediction"] is None:
            continue
        base_error = abs(base_row["prediction"]["score"] - base_row["human_score"])
        tuned_error = abs(tuned_row["prediction"]["score"] - tuned_row["human_score"])
        if tuned_error >= base_error:
            candidates.append((tuned_error - base_error, base_row, tuned_row, base_error, tuned_error))
    if not candidates:
        return None
    _, base_row, tuned_row, base_error, tuned_error = max(candidates, key=lambda item: item[0])
    return {
        "idea_id": base_row["idea_id"],
        "dimension": base_row["dimension"],
        "human_score": base_row["human_score"],
        "base_score": base_row["prediction"]["score"],
        "finetuned_score": tuned_row["prediction"]["score"],
        "base_absolute_error": base_error,
        "finetuned_absolute_error": tuned_error,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", type=Path, default=ROOT / "data/finetune/test.jsonl")
    parser.add_argument("--snapshot", type=Path, default=ROOT / "data/snapshots/real_cards.jsonl")
    parser.add_argument("--base-model", required=True, help="Hugging Face model ID or local directory")
    parser.add_argument("--adapter", required=True, help="Fine-tuned PEFT adapter or merged model directory")
    parser.add_argument(
        "--hosted-model",
        default=os.getenv("HOSTED_LLM_MODEL"),
        help="Optional model ID at the OpenAI-compatible endpoint",
    )
    parser.add_argument("--hosted-base-url", default=os.getenv("HOSTED_LLM_BASE_URL"))
    parser.add_argument("--output", type=Path, default=ROOT / "eval/results/finetune_comparison.json")
    args = parser.parse_args()

    hosted_api_key = os.getenv("HOSTED_LLM_API_KEY")
    hosted_configured = bool(args.hosted_model and args.hosted_base_url and hosted_api_key)
    hosted_partially_configured = bool(args.hosted_model or args.hosted_base_url or hosted_api_key)
    if hosted_partially_configured and not hosted_configured:
        raise SystemExit(
            "Hosted evaluation needs HOSTED_LLM_BASE_URL, HOSTED_LLM_API_KEY, "
            "and --hosted-model (or HOSTED_LLM_MODEL). Omit all three to run local models only."
        )
    rows = _read_reviewed_test(args.test, args.snapshot)
    base_report, base_rows = evaluate_model(
        args.base_model, LocalRunner(args.base_model), rows
    )
    adapter_config = Path(args.adapter) / "adapter_config.json"
    tuned_runner = (
        LocalRunner(args.base_model, adapter_path=args.adapter)
        if adapter_config.is_file()
        else LocalRunner(args.adapter)
    )
    tuned_report, tuned_rows = evaluate_model(args.adapter, tuned_runner, rows)
    if hosted_configured:
        hosted_report, _ = evaluate_model(
            args.hosted_model,
            HostedRunner(args.hosted_model, args.hosted_base_url or "", hosted_api_key or ""),
            rows,
        )
    else:
        hosted_report = {"model": "hosted_not_configured", "n": 0, "status": "not_run"}
    output = {
        "status": (
            "measured_with_errors"
            if any(item.get("error_count", 0) for item in (base_report, tuned_report, hosted_report))
            else "measured"
            if hosted_configured
            else "measured_local_only"
        ),
        "generated_at": datetime.now(UTC).isoformat(),
        "test_examples_count": len(rows),
        "human_checked_count": sum(row.get("human_checked") is True for row in rows),
        "comparison": [base_report, tuned_report, hosted_report],
        "fine_tuning_non_improvement_example": _find_non_improvement(base_rows, tuned_rows),
        "notes": [
            "Latency is measured per inference call and excludes model loading.",
            "Local model cost is null unless HF_COMPUTE_COST_USD_PER_HOUR is configured.",
            "Hosted cost is null unless both HOSTED_INPUT_COST_USD_PER_1K_TOKENS and HOSTED_OUTPUT_COST_USD_PER_1K_TOKENS are configured.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(f"Saved measured comparison for {len(rows)} reviewed examples to {args.output}")


if __name__ == "__main__":
    main()
