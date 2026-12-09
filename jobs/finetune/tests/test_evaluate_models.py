"""Unit tests for jobs/finetune/evaluate_models.py (transformers 5.x BatchEncoding & error reporting)."""

from __future__ import annotations

import json
from types import SimpleNamespace

from jobs.finetune.evaluate_models import LocalRunner, evaluate_model


class _FakeTensor:
    def __init__(self, shape: tuple[int, ...], values: list[int] | None = None) -> None:
        self.shape = shape
        self.values = values or [101, 102, 103]

    def to(self, _device: object) -> _FakeTensor:
        return self


class _FakeBatchEncoding(dict):
    """Mimics transformers 5.x BatchEncoding: dict-like, has .to(), NO .shape attribute."""

    def to(self, _device: object) -> _FakeBatchEncoding:
        return self


class _FakeTokenizer:
    eos_token_id = 2
    pad_token = "<pad>"

    def apply_chat_template(
        self, messages: list[dict[str, str]], tokenize: bool = False, add_generation_prompt: bool = True
    ) -> object:
        assert tokenize is False
        assert add_generation_prompt is True
        return f"SYSTEM:{messages[0]['content']}\nUSER:{messages[1]['content']}"

    def __call__(self, _text: str, return_tensors: str = "pt") -> _FakeBatchEncoding:
        assert return_tensors == "pt"
        return _FakeBatchEncoding(
            {
                "input_ids": _FakeTensor((1, 4), [1, 2, 3, 4]),
                "attention_mask": _FakeTensor((1, 4), [1, 1, 1, 1]),
            }
        )

    def decode(self, tokens: list[int], skip_special_tokens: bool = True) -> str:
        assert skip_special_tokens is True
        assert tokens == [5, 6]
        return json.dumps({"score": 4.0, "confidence": 0.9, "evidence_ids": ["card_1#c0"], "reason": "ok"})


class _FakeModel:
    def parameters(self):
        yield SimpleNamespace(device="cpu")

    def generate(self, **kwargs: object) -> list[list[int]]:
        assert "input_ids" in kwargs
        assert "attention_mask" in kwargs
        return [[1, 2, 3, 4, 5, 6]]


def test_local_runner_handles_batch_encoding() -> None:
    runner = LocalRunner.__new__(LocalRunner)
    runner.torch = SimpleNamespace(inference_mode=lambda: _NoopCtx())
    runner.tokenizer = _FakeTokenizer()
    runner.model = _FakeModel()
    runner.hourly_cost = None

    res = runner(
        [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "usr"},
        ]
    )
    parsed = json.loads(res["content"])
    assert parsed["score"] == 4.0


class _NoopCtx:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *args: object) -> None:
        return None


def test_evaluate_model_captures_error_samples() -> None:
    rows = [
        {
            "idea_id": "idea_1",
            "dimension": "demand_pain",
            "messages": [
                {"role": "system", "content": "s"},
                {"role": "user", "content": "u"},
                {
                    "role": "assistant",
                    "content": json.dumps(
                        {"score": 4.0, "confidence": 0.9, "evidence_ids": ["card_1#c0"], "reason": "ok"}
                    ),
                },
            ],
        }
    ]

    def failing_runner(_msgs: list[dict[str, str]]) -> dict[str, object]:
        raise AttributeError("'BatchEncoding' object has no attribute 'shape'")

    report, _ = evaluate_model("broken", failing_runner, rows)
    assert report["error_count"] == 1
    assert report["error_samples"] == ["AttributeError: 'BatchEncoding' object has no attribute 'shape'"]
