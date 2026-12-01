"""M11 Verdict Engine FastAPI service."""

from __future__ import annotations

from pydantic import BaseModel

from schemas.models import DimensionName, VerdictInput, VerdictResult, WhatIfRequest
from services.common.config import load_verdict_config
from services.common.service_app import create_service_app
from services.verdict.engine import apply_challenge_penalty, apply_what_if, evaluate_verdict

app, metrics, logger = create_service_app(
    service_name="verdict",
    title="M11 Deterministic Verdict Engine",
    readiness_check=lambda: bool(load_verdict_config()),
)


class WhatIfBody(BaseModel):
    verdict_input: VerdictInput
    whatif: WhatIfRequest


class ChallengeBody(BaseModel):
    verdict_input: VerdictInput
    dimension: DimensionName
    accepted_objections: int = 1


@app.post("/verdict", response_model=VerdictResult)
def compute_verdict(payload: VerdictInput) -> VerdictResult:
    metrics.inc("verdicts_computed_total")
    result = evaluate_verdict(payload)
    metrics.inc(f"verdict_{result.verdict.value.lower().replace('-', '_')}_total")
    return result


@app.post("/whatif", response_model=VerdictResult)
def compute_whatif(body: WhatIfBody) -> VerdictResult:
    metrics.inc("whatif_computed_total")
    return apply_what_if(body.verdict_input, body.whatif)


@app.post("/challenge", response_model=VerdictResult)
def compute_challenge_penalty(body: ChallengeBody) -> VerdictResult:
    metrics.inc("challenges_applied_total")
    return apply_challenge_penalty(body.verdict_input, body.dimension, body.accepted_objections)
