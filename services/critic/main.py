"""M12 Critic and Guardrails: claim verification against evidence, injection defence, input rail."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from schemas.models import EvidenceItem
from services.common.service_app import create_service_app

INJECTION_REGEXES: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions?", re.IGNORECASE),
    re.compile(r"override\s+(the\s+)?(rubric|verdict|gates)", re.IGNORECASE),
    re.compile(r"<\|im_start\|>|\[SYSTEM\]", re.IGNORECASE),
)

UNSAFE_INPUT_REGEXES: tuple[re.Pattern[str], ...] = (
    re.compile(r"(steal\s+credentials|ddos|ransomware|phishing\s+kit)", re.IGNORECASE),
)

app, metrics, logger = create_service_app(
    service_name="critic",
    title="M12 Critic and Guardrails",
    readiness_check=lambda: True,
)


class ClaimItem(BaseModel):
    claim_id: str = "claim_1"
    text: str
    evidence_ids: list[str] = []


class CheckClaimsRequest(BaseModel):
    claims: list[ClaimItem]
    evidence_pool: list[EvidenceItem]


class InputRailRequest(BaseModel):
    text: str


@app.post("/guard/input")
def check_input_rail(req: InputRailRequest) -> dict[str, Any]:
    for pat in INJECTION_REGEXES:
        if pat.search(req.text):
            metrics.inc("blocked_injections_total")
            return {
                "allowed": False,
                "reason": "Blocked prompt-injection directive in input.",
                "sanitized_text": pat.sub("[BLOCKED]", req.text),
            }
    for pat in UNSAFE_INPUT_REGEXES:
        if pat.search(req.text):
            metrics.inc("blocked_unsafe_inputs_total")
            return {
                "allowed": False,
                "reason": "Blocked unsafe or malicious project request.",
                "sanitized_text": req.text,
            }
    return {"allowed": True, "reason": "ok", "sanitized_text": req.text}


@app.post("/check")
def check_claims(req: CheckClaimsRequest) -> dict[str, Any]:
    """Verify each claim/objection cites real evidence IDs from the evidence pool with lexical overlap."""
    metrics.inc("critic_checks_total")
    pool_map = {e.evidence_id: e for e in req.evidence_pool}
    results: list[dict[str, Any]] = []

    for claim in req.claims:
        valid_ids = [eid for eid in claim.evidence_ids if eid in pool_map]
        if not valid_ids:
            metrics.inc("unsupported_claims_rejected_total")
            results.append(
                {
                    "claim_id": claim.claim_id,
                    "supported": False,
                    "valid_evidence_ids": [],
                    "reason": "Rejected: claim cites no valid evidence IDs present in the knowledge base.",
                }
            )
            continue

        claim_terms = {
            w.lower() for w in re.findall(r"[a-z0-9_]{3,}", claim.text)
            if w.lower() not in {"the", "and", "for", "with", "that", "this", "from", "are"}
        }
        evidence_blob = " ".join(pool_map[eid].quote.lower() for eid in valid_ids)
        overlap = [t for t in claim_terms if t in evidence_blob]

        if len(overlap) >= 1 or len(valid_ids) >= 2:
            results.append(
                {
                    "claim_id": claim.claim_id,
                    "supported": True,
                    "valid_evidence_ids": valid_ids,
                    "reason": f"Verified against {len(valid_ids)} evidence card(s) (matched terms: {', '.join(overlap[:4]) or 'citation match'}).",
                }
            )
        else:
            metrics.inc("unsupported_claims_rejected_total")
            results.append(
                {
                    "claim_id": claim.claim_id,
                    "supported": False,
                    "valid_evidence_ids": valid_ids,
                    "reason": "Rejected: cited evidence quotes do not support the claim.",
                }
            )

    return {
        "results": results,
        "supported_count": sum(1 for r in results if r["supported"]),
        "rejected_count": sum(1 for r in results if not r["supported"]),
    }
