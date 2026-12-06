"""OpenAI-compatible LLM client with deterministic offline fallback and cost tracking."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass
class LLMResponse:
    content: str
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    used_fallback: bool = False


class LLMClient:
    """Calls an OpenAI-compatible chat endpoint if configured; otherwise falls back cleanly."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        self.base_url = (base_url or os.getenv("HOSTED_LLM_BASE_URL", "") or "").rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv("HOSTED_LLM_API_KEY", "")
        self.model = model or os.getenv("HOSTED_LLM_MODEL", "gpt-4o-mini") or "gpt-4o-mini"
        self.timeout_s = timeout_s

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    async def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        fallback_fn: Any = None,
    ) -> LLMResponse:
        start = time.perf_counter()
        if self.is_configured:
            try:
                async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                    resp = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        json={
                            "model": self.model,
                            "messages": [
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": user_prompt},
                            ],
                            "temperature": 0.1,
                            "response_format": {"type": "json_object"},
                        },
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    usage = data.get("usage", {})
                    tokens_in = int(usage.get("prompt_tokens", len(user_prompt) // 4))
                    tokens_out = int(usage.get("completion_tokens", 120))
                    cost = round((tokens_in * 0.00000015) + (tokens_out * 0.0000006), 6)
                    latency_ms = int((time.perf_counter() - start) * 1000)
                    content = data["choices"][0]["message"]["content"]
                    return LLMResponse(
                        content=content,
                        model=self.model,
                        tokens_in=tokens_in,
                        tokens_out=tokens_out,
                        cost_usd=cost,
                        latency_ms=latency_ms,
                    )
            except Exception:
                pass

        # Deterministic local fallback (used offline, in CI, or if hosted call fails)
        payload = fallback_fn() if callable(fallback_fn) else {"status": "fallback"}
        content = payload if isinstance(payload, str) else json.dumps(payload)
        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        tokens_in = max(32, (len(system_prompt) + len(user_prompt)) // 4)
        tokens_out = max(16, len(content) // 4)
        return LLMResponse(
            content=content,
            model="local-deterministic-fallback",
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=0.0,
            latency_ms=latency_ms,
            used_fallback=True,
        )
