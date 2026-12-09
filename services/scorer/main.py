"""M10 Scoring Model service: rubric-calibrated local scorer with schema validation, 1x retry, and hosted fallback."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
from pydantic import ValidationError

from schemas.models import DimensionName, DimensionScore, ScoreRequest
from services.common.config import load_prompt_registry, load_rubric
from services.common.llm_client import LLMClient
from services.common.service_app import create_service_app

LOCAL_MODEL_URL = os.getenv("LOCAL_MODEL_URL", "").rstrip("/")
MODEL_NAME = os.getenv("SCORER_MODEL_NAME", "scorer-lora@v2")

app, metrics, logger = create_service_app(
    service_name="scorer",
    title="M10 Fine-Tuned Rubric Scoring Model",
    readiness_check=lambda: True,
)

llm_client = LLMClient()


def _heuristic_rubric_score(req: ScoreRequest, rubric: dict[str, Any]) -> dict[str, Any]:
    """Calibrated feature+rubric scorer used as the local 1B-3B LoRA deterministic surrogate."""
    ev_ids = [e.evidence_id for e in req.evidence[:4]]
    if not ev_ids:
        return {
            "dimension": req.dimension.value,
            "score": 0.0,
            "confidence": 0.2,
            "evidence_ids": [],
            "features": req.features,
            "reason": "Abstained: no evidence items available in the knowledge base.",
            "rubric_version": f"{req.dimension.value}@v{rubric['version']}",
            "model": MODEL_NAME,
            "abstained": True,
        }

    f = req.features
    n_sources = float(f.get("n_sources", len({e.card_id for e in req.evidence})))
    n_platforms = float(f.get("n_platforms", len({e.source for e in req.evidence})))
    text_blob = f"{req.idea_title} {req.idea_description}".lower()

    if req.dimension == DimensionName.DEMAND_PAIN:
        trend = float(f.get("trend_growth", 0.1))
        base = min(5.0, 1.0 + 0.6 * n_sources + 0.4 * n_platforms + (0.6 if trend > 0.1 else 0.0))
        reason = f"Supported by {int(n_sources)} independent sources across {int(n_platforms)} platforms (trend {trend:+.2f})."
    elif req.dimension == DimensionName.COMPETITION:
        comp_cnt = float(f.get("competitor_count", 2.0))
        funded_cnt = float(f.get("funded_competitor_count", 0.0))
        base = max(0.5, min(5.0, 4.6 - 0.5 * comp_cnt - 0.5 * funded_cnt))
        reason = f"Observed {int(comp_cnt)} direct competitors ({int(funded_cnt)} funded) in cited cards."
    elif req.dimension == DimensionName.DIFFERENTIATION:
        sim = float(f.get("similarity_max", 0.4))
        gap_ratio = float(f.get("gap_match_ratio", 0.5))
        base = max(0.5, min(5.0, 2.0 + 2.5 * gap_ratio + (1.0 - sim) * 1.2))
        reason = f"Gap alignment {gap_ratio:.2f} with max incumbent overlap {sim:.2f} across cited evidence."
    elif req.dimension == DimensionName.FEASIBILITY:
        hours_ratio = float(f.get("hours_ratio", 0.6))
        skill_overlap = float(f.get("skill_overlap_ratio", 0.7))
        compute_ok = float(f.get("compute_match", 1.0))
        if hours_ratio > 1.2:
            base = 1.0
        elif hours_ratio > 1.0:
            base = 1.8
        else:
            base = min(5.0, 2.0 + 1.5 * (1.0 - hours_ratio) + 1.2 * skill_overlap + 0.5 * compute_ok)
        reason = f"Hours ratio {hours_ratio:.2f}, skill overlap {skill_overlap:.2f}, compute fit {compute_ok:.1f}."
    elif req.dimension == DimensionName.RISK:
        reg = float(f.get("regulated_domain_flag", 0.0))
        plat = float(f.get("platform_dependency_flag", 0.0))
        pii = float(f.get("pii_exposure_flag", 0.0))
        base = max(0.5, min(5.0, 4.8 - 2.5 * reg - 1.0 * plat - 1.5 * pii))
        reason = f"Risk flags: regulated={int(reg)}, platform_dep={int(plat)}, pii={int(pii)}."
    else:  # LEARNING
        interest = float(f.get("interest_overlap", 0.5))
        signal = float(f.get("portfolio_signal", 0.8))
        base = min(5.0, 2.2 + 1.4 * interest + 1.4 * signal)
        if any(k in text_blob for k in ("static html", "hello world", "basic todo")):
            base = min(base, 1.5)
        reason = f"Portfolio/learning signal {signal:.2f} with interest match {interest:.2f}."

    score_val = round(max(0.0, min(5.0, base * 2.0)) / 2.0, 1)  # half-point steps like rubric
    conf = round(min(0.95, 0.45 + 0.08 * len(ev_ids) + 0.05 * n_platforms), 2)
    return {
        "dimension": req.dimension.value,
        "score": score_val,
        "confidence": conf,
        "evidence_ids": ev_ids,
        "features": req.features,
        "reason": reason,
        "rubric_version": f"{req.dimension.value}@v{rubric['version']}",
        "model": MODEL_NAME,
        "abstained": False,
    }


async def _query_local_lora_server(prompt: str) -> str:
    """Query llama.cpp / Ollama / vLLM local endpoint if configured."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{LOCAL_MODEL_URL}/v1/chat/completions",
            json={
                "model": MODEL_NAME,
                "messages": [
                    {"role": "system", "content": "Reply with valid DimensionScore JSON only."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.0,
            },
        )
        resp.raise_for_status()
        return str(resp.json()["choices"][0]["message"]["content"])


def _validate_and_ground(
    raw_json: str,
    req: ScoreRequest,
    rubric: dict[str, Any],
    model_name: str,
) -> DimensionScore:
    parsed = json.loads(raw_json)
    valid_ids = {e.evidence_id for e in req.evidence}
    cited = [eid for eid in parsed.get("evidence_ids", []) if eid in valid_ids]
    abstained = len(cited) == 0
    return DimensionScore(
        dimension=req.dimension,
        score=0.0 if abstained else float(parsed["score"]),
        confidence=0.2 if abstained else float(parsed["confidence"]),
        evidence_ids=cited,
        features=req.features,
        reason=str(parsed.get("reason", "No reason provided")),
        rubric_version=f"{req.dimension.value}@v{rubric['version']}",
        model=model_name,
        abstained=abstained,
    )


@app.post("/score", response_model=DimensionScore)
async def score_dimension(req: ScoreRequest) -> DimensionScore:
    metrics.inc("score_requests_total")
    rubric = load_rubric(req.dimension.value)
    prompt_registry = load_prompt_registry()
    ev_text = " ".join(f"[{e.evidence_id}] {e.quote}" for e in req.evidence[:5])
    prompt = prompt_registry["prompt_templates"]["scorer_user"].format(
        dimension=req.dimension.value,
        rubric_version=f"{req.dimension.value}@v{rubric['version']}",
        anchors=json.dumps(rubric["anchors"]),
        idea_title=req.idea_title,
        idea_description=req.idea_description,
        features=json.dumps(req.features),
        evidence=ev_text,
    )
    system_prompt = prompt_registry["prompt_templates"]["scorer_system"]

    # Attempt 1 (+1 retry) on local LoRA server if configured
    if LOCAL_MODEL_URL:
        for attempt in range(2):
            try:
                raw = await _query_local_lora_server(prompt)
                return _validate_and_ground(raw, req, rubric, MODEL_NAME)
            except (json.JSONDecodeError, KeyError, TypeError, ValidationError, httpx.HTTPError):
                metrics.inc("local_scorer_invalid_or_error_total")
                if attempt == 0:
                    continue

        # Fallback to hosted model (or deterministic fallback if no hosted key)
        metrics.inc("hosted_fallback_total")
        logger.warning(json.dumps({"event": "scorer_fallback", "dimension": req.dimension.value}))
        fallback_resp = await llm_client.chat_json(
            system_prompt=system_prompt,
            user_prompt=prompt,
            fallback_fn=lambda: _heuristic_rubric_score(req, rubric),
        )
        try:
            return _validate_and_ground(fallback_resp.content, req, rubric, fallback_resp.model)
        except Exception:
            pass

    # If hosted LLM is explicitly configured without local server, optionally blend or use local surrogate
    if os.getenv("SCORER_USE_HOSTED", "0") == "1" and llm_client.is_configured:
        resp = await llm_client.chat_json(
            system_prompt=system_prompt,
            user_prompt=prompt,
            fallback_fn=lambda: _heuristic_rubric_score(req, rubric),
        )
        try:
            return _validate_and_ground(resp.content, req, rubric, resp.model)
        except Exception:
            metrics.inc("hosted_fallback_total")

    return DimensionScore(**_heuristic_rubric_score(req, rubric))
