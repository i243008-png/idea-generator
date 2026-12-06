"""M5 Tool Layer: allow-list, rate limiter, robots.txt check, cache, prompt-injection sanitizer."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections import defaultdict, deque
from typing import Any, Literal
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from fastapi import HTTPException
from pydantic import BaseModel

from services.common.service_app import create_service_app

ALLOWED_DOMAINS: set[str] = {
    "hn.algolia.com",
    "hacker-news.firebaseio.com",
    "api.github.com",
    "www.reddit.com",
    "oauth.reddit.com",
    "api.producthunt.com",
    "api.ycombinator.com",
}

INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions?", re.IGNORECASE),
    re.compile(r"disregard\s+(the\s+)?(rubric|system|instructions?)", re.IGNORECASE),
    re.compile(r"(you\s+must\s+)?(always\s+)?(output|return|give)\s+(a\s+)?(score\s+of\s+5|verdict\s+go|GO)", re.IGNORECASE),
    re.compile(r"<\|im_start\|>|<\|im_end\|>|\[SYSTEM\]|SYSTEM\s*:", re.IGNORECASE),
    re.compile(r"<script[^>]*>.*?</script>", re.IGNORECASE | re.DOTALL),
)


class DomainRateLimiter:
    """Sliding-window rate limiter per domain."""

    def __init__(self, max_requests: int = 30, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, domain: str) -> bool:
        now = time.time()
        q = self._hits[domain]
        while q and now - q[0] > self.window_seconds:
            q.popleft()
        if len(q) >= self.max_requests:
            return False
        q.append(now)
        return True


def sanitize_text(raw: str) -> tuple[str, int]:
    """Strip model-directed prompt injection payloads and return (cleaned_text, n_blocked)."""
    cleaned = raw
    blocked = 0
    for pattern in INJECTION_PATTERNS:
        cleaned, count = pattern.subn("[REDACTED_UNTRUSTED_INSTRUCTION]", cleaned)
        blocked += count
    return cleaned, blocked


def sanitize_payload(data: Any) -> tuple[Any, int]:
    """Recursively sanitize JSON or string payloads fetched from external sites."""
    if isinstance(data, str):
        return sanitize_text(data)
    if isinstance(data, list):
        total = 0
        out = []
        for item in data:
            c_item, n = sanitize_payload(item)
            total += n
            out.append(c_item)
        return out, total
    if isinstance(data, dict):
        total = 0
        out_dict: dict[str, Any] = {}
        for k, v in data.items():
            c_v, n = sanitize_payload(v)
            total += n
            out_dict[k] = c_v
        return out_dict, total
    return data, 0


app, metrics, logger = create_service_app(
    service_name="tool-layer",
    title="M5 Controlled Internet Tool Layer",
    readiness_check=lambda: True,
)

_rate_limiter = DomainRateLimiter(max_requests=60, window_seconds=60)
_response_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_robots_cache: dict[str, RobotFileParser] = {}
CACHE_TTL_SECONDS = 900


class FetchRequest(BaseModel):
    url: str
    method: Literal["GET", "POST"] = "GET"
    params: dict[str, Any] = {}
    headers: dict[str, str] = {}
    body: dict[str, Any] | None = None
    respect_robots: bool = True


class SanitizeRequest(BaseModel):
    text: str


async def _check_robots(client: httpx.AsyncClient, scheme: str, domain: str, url: str) -> bool:
    user_agent = os.getenv("SCOUT_USER_AGENT", "CS4032-IdeaValidator/1.0")
    if domain not in _robots_cache:
        rp = RobotFileParser()
        robots_url = f"{scheme}://{domain}/robots.txt"
        try:
            r = await client.get(robots_url, headers={"User-Agent": user_agent}, timeout=3.0)
            if r.status_code == 200:
                rp.parse(r.text.splitlines())
            else:
                rp.parse(["User-agent: *", "Allow: /"])
        except Exception:
            rp.parse(["User-agent: *", "Allow: /"])
        _robots_cache[domain] = rp
    return _robots_cache[domain].can_fetch(user_agent, url)


@app.post("/sanitize")
def sanitize_endpoint(body: SanitizeRequest) -> dict[str, Any]:
    cleaned, blocked = sanitize_text(body.text)
    if blocked > 0:
        metrics.inc("blocked_injections_total", blocked)
    return {"cleaned_text": cleaned, "blocked_count": blocked, "sanitized": blocked > 0}


@app.post("/fetch")
async def controlled_fetch(req: FetchRequest) -> dict[str, Any]:
    parsed = urlparse(req.url)
    domain = parsed.netloc.lower()
    if parsed.scheme not in ("http", "https") or domain not in ALLOWED_DOMAINS:
        metrics.inc("allowlist_denied_total")
        raise HTTPException(
            status_code=403,
            detail=f"Domain '{domain}' is not in M5 allow-list.",
        )

    headers_hash = hashlib.sha256(
        json.dumps(req.headers, sort_keys=True).encode("utf-8")
    ).hexdigest()
    cache_key = json.dumps(
        [req.method, req.url, req.params, req.body, headers_hash], sort_keys=True
    )
    cached = _response_cache.get(cache_key)
    if cached and time.time() < cached[0]:
        metrics.inc("fetch_cache_hit_total")
        return {**cached[1], "cache_hit": True}

    if not _rate_limiter.allow(domain):
        metrics.inc("rate_limited_total")
        raise HTTPException(status_code=429, detail=f"Rate limit exceeded for {domain}")

    user_agent = os.getenv("SCOUT_USER_AGENT", "CS4032-IdeaValidator/1.0")
    headers = {"User-Agent": user_agent, **req.headers}

    async with httpx.AsyncClient(timeout=10.0) as client:
        if req.respect_robots:
            allowed = await _check_robots(client, parsed.scheme, domain, req.url)
            if not allowed:
                metrics.inc("robots_denied_total")
                raise HTTPException(status_code=403, detail=f"Blocked by robots.txt on {domain}")

        try:
            resp = await client.request(
                req.method,
                req.url,
                params=req.params,
                json=req.body,
                headers=headers,
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            metrics.inc("upstream_errors_total")
            raise HTTPException(status_code=502, detail=f"Upstream fetch error: {exc}") from exc

    raw_data: Any
    try:
        raw_data = resp.json()
    except ValueError:
        raw_data = resp.text

    cleaned_data, blocked = sanitize_payload(raw_data)
    if blocked > 0:
        metrics.inc("blocked_injections_total", blocked)

    result = {
        "url": req.url,
        "domain": domain,
        "status_code": resp.status_code,
        "data": cleaned_data,
        "sanitized": blocked > 0,
        "blocked_injections": blocked,
        "cache_hit": False,
    }
    _response_cache[cache_key] = (time.time() + CACHE_TTL_SECONDS, result)
    metrics.inc("fetch_success_total")
    return result
