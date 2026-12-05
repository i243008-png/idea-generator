"""M11 Deterministic Verdict Engine (plain code, zero LLM calls)."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from schemas.models import (
    DimensionName,
    DimensionScore,
    GatesResult,
    GateStatus,
    SensitivityResult,
    StabilityLabel,
    VerdictInput,
    VerdictLabel,
    VerdictResult,
    WhatIfOption,
    WhatIfRequest,
)
from services.common.config import load_verdict_config

FIRST_FIVE_DIMENSIONS: tuple[DimensionName, ...] = (
    DimensionName.DEMAND_PAIN,
    DimensionName.COMPETITION,
    DimensionName.DIFFERENTIATION,
    DimensionName.FEASIBILITY,
    DimensionName.RISK,
)

ALL_DIMENSIONS: tuple[DimensionName, ...] = FIRST_FIVE_DIMENSIONS + (DimensionName.LEARNING,)

SUGGESTION_TEMPLATES: dict[DimensionName, str] = {
    DimensionName.DEMAND_PAIN: "Validate recurring pain with 2+ more independent user reports or problem interviews",
    DimensionName.COMPETITION: "Narrow to an underserved niche segment with fewer direct competitors",
    DimensionName.DIFFERENTIATION: "Add a clear technical or workflow wedge missing in existing tools",
    DimensionName.FEASIBILITY: "Reduce MVP scope to fit comfortably inside available student hours and compute",
    DimensionName.RISK: "Remove regulated-data or single-platform API dependencies from the core scope",
    DimensionName.LEARNING: "Incorporate high-signal engineering components aligned with your portfolio goals",
}


def compute_weighted_score(
    scores_map: dict[DimensionName, DimensionScore],
    weights: dict[str, float],
) -> float:
    """Weighted sum of (weight * score) divided by 5 so result is on 0..100."""
    total_weight = sum(weights.values()) or 100.0
    weighted_sum = sum(
        weights[dim.value] * scores_map[dim].score for dim in ALL_DIMENSIONS if dim in scores_map
    )
    # Normalize to 100-point scale even if custom weights don't exactly sum to 100
    return round((weighted_sum / (5.0 * total_weight)) * 100.0, 2)


def compute_overall_confidence(
    scores_map: dict[DimensionName, DimensionScore],
    n_sources: int,
) -> float:
    """0.7 * mean(dimension confidence) + 0.3 * min(1, n_sources / 5)."""
    if not scores_map:
        return 0.0
    confs = [scores_map[d].confidence for d in ALL_DIMENSIONS if d in scores_map]
    mean_conf = sum(confs) / len(confs)
    source_factor = min(1.0, max(0, n_sources) / 5.0)
    return round(0.7 * mean_conf + 0.3 * source_factor, 2)


def evaluate_gates(
    payload: VerdictInput,
    scores_map: dict[DimensionName, DimensionScore],
    cfg: dict[str, Any],
) -> tuple[GatesResult, VerdictLabel | None, list[str]]:
    """Evaluate the 4 hard gates in strict order."""
    gate_cfg = cfg["gates"]
    min_sources = int(gate_cfg["min_sources"])
    min_platforms = int(gate_cfg["min_platforms"])
    dup_bypass = float(gate_cfg["duplicate_differentiation_bypass"])

    reasons: dict[str, str] = {}
    missing_evidence: list[str] = []

    # 1. Evidence gate
    evidence_ok = payload.n_sources >= min_sources and payload.n_platforms >= min_platforms
    if not evidence_ok:
        evidence_status = GateStatus.FAIL
        if payload.n_sources < min_sources:
            missing_evidence.append(
                f"Need at least {min_sources} independent sources (found {payload.n_sources})."
            )
        if payload.n_platforms < min_platforms:
            missing_evidence.append(
                f"Need evidence across at least {min_platforms} platforms (found {payload.n_platforms})."
            )
        reasons["evidence"] = " ".join(missing_evidence)
    else:
        evidence_status = GateStatus.PASS
        reasons["evidence"] = (
            f"Passed ({payload.n_sources} sources across {payload.n_platforms} platforms)."
        )

    # 2. Feasibility gate
    avail_hours = payload.profile.total_available_hours
    feasibility_ok = payload.estimated_hours <= avail_hours
    if not feasibility_ok:
        gap = round(payload.estimated_hours - avail_hours, 1)
        feasibility_status = GateStatus.FAIL
        reasons["feasibility"] = (
            f"Estimated {payload.estimated_hours:.1f}h exceeds available {avail_hours:.1f}h "
            f"(gap: {gap:.1f}h)."
        )
    else:
        feasibility_status = GateStatus.PASS
        reasons["feasibility"] = (
            f"Passed ({payload.estimated_hours:.1f}h fits within {avail_hours:.1f}h)."
        )

    # 3. Risk gate
    risk_ok = not bool(payload.risk_blocker and payload.risk_blocker.strip())
    if not risk_ok:
        risk_status = GateStatus.FAIL
        reasons["risk"] = f"Legal/safety blocker: {payload.risk_blocker}."
    else:
        risk_status = GateStatus.PASS
        reasons["risk"] = "No legal or safety blocker detected."

    # 4. Duplicate gate
    diff_score = scores_map[DimensionName.DIFFERENTIATION].score
    has_duplicate = bool(payload.duplicate_product and payload.duplicate_product.strip())
    duplicate_ok = (not has_duplicate) or (diff_score >= dup_bypass)
    if not duplicate_ok:
        duplicate_status = GateStatus.FAIL
        reasons["duplicate"] = (
            f"Duplicates existing product '{payload.duplicate_product}' "
            f"with differentiation {diff_score:.1f} < {dup_bypass:.1f}."
        )
    else:
        duplicate_status = GateStatus.PASS
        reasons["duplicate"] = (
            f"Passed (differentiation {diff_score:.1f} clears duplicate check)."
            if has_duplicate
            else "No direct same-user duplicate found."
        )

    gates = GatesResult(
        evidence=evidence_status,
        feasibility=feasibility_status,
        risk=risk_status,
        duplicate=duplicate_status,
        reasons=reasons,
    )

    if evidence_status == GateStatus.FAIL:
        return gates, VerdictLabel.INSUFFICIENT_EVIDENCE, missing_evidence
    if (
        feasibility_status == GateStatus.FAIL
        or risk_status == GateStatus.FAIL
        or duplicate_status == GateStatus.FAIL
    ):
        return gates, VerdictLabel.NO_GO, missing_evidence
    return gates, None, missing_evidence


def classify_score(
    score: float,
    confidence: float,
    scores_map: dict[DimensionName, DimensionScore],
    thresholds: dict[str, float],
) -> tuple[VerdictLabel, str | None, list[str]]:
    """Classify passing ideas into GO, PIVOT, NO-GO, or INSUFFICIENT_EVIDENCE."""
    min_conf = float(thresholds.get("min_confidence", 0.5))
    t_go = float(thresholds["T_go"])
    t_no = float(thresholds["T_no"])
    floor = float(thresholds["floor"])

    # Weakest dimension among all 6 (used to explain PIVOT / improvement target)
    weakest_dim: str | None = min(ALL_DIMENSIONS, key=lambda d: scores_map[d].score).value

    abstained_dims = [
        d.value for d in ALL_DIMENSIONS if scores_map[d].abstained or not scores_map[d].evidence_ids
    ]
    if confidence < min_conf or abstained_dims:
        missing: list[str] = []
        if confidence < min_conf:
            missing.append(f"Overall confidence {confidence:.2f} is below minimum {min_conf:.2f}.")
        if abstained_dims:
            missing.append(f"Missing cited evidence for: {', '.join(abstained_dims)}.")
        return VerdictLabel.INSUFFICIENT_EVIDENCE, weakest_dim, missing

    floor_breaches = [d for d in FIRST_FIVE_DIMENSIONS if scores_map[d].score < floor]
    if floor_breaches:
        weakest_breach = min(floor_breaches, key=lambda d: scores_map[d].score).value
        if score < t_no:
            return VerdictLabel.NO_GO, weakest_breach, []
        return VerdictLabel.PIVOT, weakest_breach, []

    if score >= t_go:
        return VerdictLabel.GO, weakest_dim, []
    if score >= t_no:
        return VerdictLabel.PIVOT, weakest_dim, []
    return VerdictLabel.NO_GO, weakest_dim, []


def _redistribute_weights(
    base_weights: dict[str, float],
    target_key: str,
    delta_pct: float,
) -> dict[str, float]:
    """Adjust target weight by +/-delta_pct and distribute delta proportionally across others."""
    old_val = base_weights[target_key]
    new_val = max(0.0, old_val * (1.0 + delta_pct))
    diff = new_val - old_val
    others_sum = sum(v for k, v in base_weights.items() if k != target_key)
    updated: dict[str, float] = {}
    for k, v in base_weights.items():
        if k == target_key:
            updated[k] = new_val
        elif others_sum > 0:
            updated[k] = max(0.0, v - diff * (v / others_sum))
        else:
            updated[k] = v
    return updated


def run_sensitivity(
    base_verdict: VerdictLabel,
    scores_map: dict[DimensionName, DimensionScore],
    weights: dict[str, float],
    thresholds: dict[str, float],
    confidence: float,
    cfg: dict[str, Any],
) -> SensitivityResult:
    """Run 14 sensitivity checks: 12 weight (+/-20%) + 2 least-confident score (+/-1.0)."""
    if base_verdict == VerdictLabel.INSUFFICIENT_EVIDENCE:
        return SensitivityResult(runs=0, flipped=0, flips_detail=[])

    sens_cfg = cfg["sensitivity"]
    weight_pct = float(sens_cfg["weight_delta_pct"])
    score_delta = float(sens_cfg["score_delta"])

    runs = 0
    flipped = 0
    flips_detail: list[str] = []

    # 1. Weight perturbations (+/- 20% on each of the 6 dimensions = 12 runs)
    for dim in ALL_DIMENSIONS:
        for sign, label in ((1.0, "+20%"), (-1.0, "-20%")):
            runs += 1
            mod_weights = _redistribute_weights(weights, dim.value, sign * weight_pct)
            mod_score = compute_weighted_score(scores_map, mod_weights)
            mod_verdict, _, _ = classify_score(mod_score, confidence, scores_map, thresholds)
            if mod_verdict != base_verdict:
                flipped += 1
                flips_detail.append(
                    f"Weight {dim.value} {label} -> score {mod_score:.1f} flips {base_verdict.value} to {mod_verdict.value}"
                )

    # 2. Least confident dimension score +/- 1.0 (2 runs)
    least_conf_dim = min(ALL_DIMENSIONS, key=lambda d: scores_map[d].confidence)
    for delta, label in ((score_delta, "+1.0"), (-score_delta, "-1.0")):
        runs += 1
        mod_map = deepcopy(scores_map)
        orig = mod_map[least_conf_dim].score
        mod_map[least_conf_dim].score = max(0.0, min(5.0, orig + delta))
        mod_score = compute_weighted_score(mod_map, weights)
        mod_verdict, _, _ = classify_score(mod_score, confidence, mod_map, thresholds)
        if mod_verdict != base_verdict:
            flipped += 1
            flips_detail.append(
                f"Least-confident score {least_conf_dim.value} {label} ({orig:.1f}->{mod_map[least_conf_dim].score:.1f}) "
                f"-> score {mod_score:.1f} flips {base_verdict.value} to {mod_verdict.value}"
            )

    return SensitivityResult(runs=runs, flipped=flipped, flips_detail=flips_detail)


def find_what_would_make_go(
    payload: VerdictInput,
    scores_map: dict[DimensionName, DimensionScore],
    weights: dict[str, float],
    thresholds: dict[str, float],
    confidence: float,
    cfg: dict[str, Any],
) -> list[WhatIfOption]:
    """Find minimal single-dimension score changes that turn the verdict into GO."""
    options: list[WhatIfOption] = []

    for dim in ALL_DIMENSIONS:
        orig_score = scores_map[dim].score
        if orig_score >= 5.0:
            continue

        # Try increments of 0.5 up to 5.0 to find the smallest delta achieving GO
        candidate = round(orig_score + 0.5, 1)
        while candidate <= 5.0:
            mod_map = deepcopy(scores_map)
            mod_map[dim].score = candidate
            _, gate_verdict, _ = evaluate_gates(payload, mod_map, cfg)
            if gate_verdict is None:
                new_score = compute_weighted_score(mod_map, weights)
                new_verdict, _, _ = classify_score(new_score, confidence, mod_map, thresholds)
                if new_verdict == VerdictLabel.GO:
                    sens = run_sensitivity(
                        new_verdict, mod_map, weights, thresholds, confidence, cfg
                    )
                    stability = (
                        StabilityLabel.BORDERLINE if sens.flipped > 0 else StabilityLabel.STABLE
                    )
                    options.append(
                        WhatIfOption(
                            change=f"{SUGGESTION_TEMPLATES[dim]} (raise {dim.value} {orig_score:.1f} -> {candidate:.1f})",
                            dimension=dim,
                            target_score=candidate,
                            new_score=new_score,
                            new_verdict=new_verdict,
                            new_stability=stability,
                        )
                    )
                    break
            candidate = round(candidate + 0.5, 1)

    # Sort by smallest required score delta, preferring STABLE GO first
    options.sort(
        key=lambda opt: (
            0 if opt.new_stability == StabilityLabel.STABLE else 1,
            round(opt.target_score - scores_map[opt.dimension].score, 2),
            -opt.new_score,
        )
    )
    return options[:3]


def evaluate_verdict(
    payload: VerdictInput,
    cfg: dict[str, Any] | None = None,
) -> VerdictResult:
    """Compute the complete deterministic verdict, stability, and what-if analysis."""
    active_cfg = cfg or load_verdict_config()
    scores_map: dict[DimensionName, DimensionScore] = {s.dimension: s for s in payload.scores}

    # Ensure all 6 dimensions exist; abstain on any missing dimension
    for dim in ALL_DIMENSIONS:
        if dim not in scores_map:
            scores_map[dim] = DimensionScore(
                dimension=dim,
                score=0.0,
                confidence=0.0,
                evidence_ids=[],
                features={},
                reason="Missing dimension score.",
                rubric_version="missing",
                model="none",
                abstained=True,
            )

    goal_weights: dict[str, float] = dict(active_cfg["weights"][payload.profile.goal.value])
    if payload.weights_override:
        for k, v in payload.weights_override.items():
            if k in goal_weights:
                goal_weights[k] = float(v)

    thresholds: dict[str, float] = dict(active_cfg["thresholds"])
    if payload.thresholds_override:
        for k, v in payload.thresholds_override.items():
            if k in thresholds:
                thresholds[k] = float(v)

    weighted_score = compute_weighted_score(scores_map, goal_weights)
    confidence = compute_overall_confidence(scores_map, payload.n_sources)
    gates, gate_verdict, gate_missing = evaluate_gates(payload, scores_map, active_cfg)

    weakest_dim: str | None = min(ALL_DIMENSIONS, key=lambda d: scores_map[d].score).value

    if gate_verdict is not None:
        verdict = gate_verdict
        missing_evidence = gate_missing
        sensitivity = SensitivityResult(runs=0, flipped=0, flips_detail=[])
        what_if: list[WhatIfOption] = []
        if gate_verdict == VerdictLabel.NO_GO and gates.duplicate == GateStatus.FAIL:
            what_if = find_what_would_make_go(
                payload, scores_map, goal_weights, thresholds, confidence, active_cfg
            )
    else:
        verdict, weakest_dim, missing_evidence = classify_score(
            weighted_score, confidence, scores_map, thresholds
        )
        sensitivity = run_sensitivity(
            verdict, scores_map, goal_weights, thresholds, confidence, active_cfg
        )
        what_if = (
            []
            if verdict in (VerdictLabel.GO, VerdictLabel.INSUFFICIENT_EVIDENCE)
            else find_what_would_make_go(
                payload, scores_map, goal_weights, thresholds, confidence, active_cfg
            )
        )

    stability = (
        StabilityLabel.BORDERLINE if sensitivity.flipped > 0 else StabilityLabel.STABLE
    )

    ordered_scores = [scores_map[d] for d in ALL_DIMENSIONS]
    return VerdictResult(
        idea_id=payload.idea_id,
        version=payload.version,
        run_id=payload.run_id,
        verdict=verdict,
        stability=stability,
        score=weighted_score,
        confidence=confidence,
        gates=gates,
        weights=goal_weights,
        thresholds={
            "T_go": float(thresholds["T_go"]),
            "T_no": float(thresholds["T_no"]),
            "floor": float(thresholds["floor"]),
        },
        scores=ordered_scores,
        weakest_dimension=weakest_dim,
        what_would_make_go=what_if,
        sensitivity=sensitivity,
        missing_evidence=missing_evidence,
        versions={
            "engine": str(active_cfg["engine_version"]),
            "rubrics": str(active_cfg["rubrics_version"]),
            "profile_weights": str(active_cfg["profile_weights_version"]),
        },
    )


def apply_what_if(
    payload: VerdictInput,
    req: WhatIfRequest,
    cfg: dict[str, Any] | None = None,
) -> VerdictResult:
    """Apply a requested dimension change and produce the next verdict version."""
    updated = deepcopy(payload)
    updated.version = payload.version + 1
    for score_item in updated.scores:
        if score_item.dimension == req.dimension:
            score_item.score = round(req.target_score, 2)
            score_item.reason = f"{score_item.reason} [What-if applied: {req.change}]"
            break
    return evaluate_verdict(updated, cfg=cfg)


def apply_challenge_penalty(
    payload: VerdictInput,
    dimension: DimensionName,
    accepted_objections: int,
    cfg: dict[str, Any] | None = None,
) -> VerdictResult:
    """Each accepted evidence-backed objection lowers score by 0.5 (max 1.0) and conf by 0.1."""
    updated = deepcopy(payload)
    if accepted_objections <= 0:
        return evaluate_verdict(updated, cfg=cfg)

    score_drop = min(1.0, 0.5 * accepted_objections)
    conf_drop = min(0.2, 0.1 * accepted_objections)
    for score_item in updated.scores:
        if score_item.dimension == dimension:
            score_item.score = round(max(0.0, score_item.score - score_drop), 2)
            score_item.confidence = round(max(0.0, score_item.confidence - conf_drop), 2)
            score_item.reason = f"{score_item.reason} [Challenged: -{score_drop:.1f} score]"
            break
    return evaluate_verdict(updated, cfg=cfg)
