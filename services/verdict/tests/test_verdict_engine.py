"""Unit tests for M11 Verdict Engine: gates, thresholds, floor, worked example, sensitivity, what-if."""

from __future__ import annotations

from fastapi.testclient import TestClient

from schemas.models import (
    ComputeTier,
    DimensionName,
    DimensionScore,
    GateStatus,
    GoalType,
    StabilityLabel,
    StudentProfile,
    VerdictInput,
    VerdictLabel,
    WhatIfRequest,
)
from services.verdict.engine import apply_challenge_penalty, apply_what_if, evaluate_verdict
from services.verdict.main import app


def _make_profile(
    goal: GoalType = GoalType.PORTFOLIO,
    hours_per_week: float = 15,
    weeks: int = 12,
    team_size: int = 1,
) -> StudentProfile:
    return StudentProfile(
        user_id="u_test",
        skills=["python", "react"],
        hours_per_week=hours_per_week,
        weeks_available=weeks,
        team_size=team_size,
        compute=ComputeTier.LAPTOP,
        goal=goal,
        interests=["devtools"],
    )


def _make_scores(
    demand: float = 4.0,
    comp: float = 4.0,
    diff: float = 4.0,
    feas: float = 4.0,
    risk: float = 4.0,
    learn: float = 4.0,
    conf: float = 0.85,
    evidence: bool = True,
) -> list[DimensionScore]:
    vals = [
        (DimensionName.DEMAND_PAIN, demand, conf),
        (DimensionName.COMPETITION, comp, conf),
        (DimensionName.DIFFERENTIATION, diff, conf),
        (DimensionName.FEASIBILITY, feas, conf),
        (DimensionName.RISK, risk, conf),
        (DimensionName.LEARNING, learn, conf),
    ]
    return [
        DimensionScore(
            dimension=dim,
            score=val,
            confidence=c,
            evidence_ids=[f"card_1#{dim.value}"] if evidence else [],
            features={"n_sources": 5.0},
            reason=f"Evidence for {dim.value}",
            rubric_version=f"{dim.value}@v3",
            model="scorer-lora@v2",
            abstained=not evidence,
        )
        for dim, val, c in vals
    ]


def test_worked_example_from_project_description() -> None:
    """Verify Section 5.4 worked example: Portfolio 70.5 GO BORDERLINE -> what-if 73.5 STABLE GO."""
    scores = _make_scores(demand=3.5, comp=2.0, diff=3.0, feas=4.0, risk=3.5, learn=4.5, conf=0.8)
    # Give competition lowest confidence so score sensitivity +/-1 tests competition
    scores[1].confidence = 0.65

    payload = VerdictInput(
        idea_id="idea_worked",
        version=1,
        run_id="run_worked",
        profile=_make_profile(goal=GoalType.PORTFOLIO, hours_per_week=15, weeks=12),
        scores=scores,
        n_sources=5,
        n_platforms=3,
        estimated_hours=100.0,
    )
    res = evaluate_verdict(payload)
    assert res.score == 70.5
    assert res.verdict == VerdictLabel.GO
    assert res.stability == StabilityLabel.BORDERLINE
    assert res.sensitivity.runs == 14
    assert res.sensitivity.flipped > 0

    # Apply competition 2.0 -> 3.0 -> score becomes 73.5
    v2 = apply_what_if(
        payload,
        WhatIfRequest(
            dimension=DimensionName.COMPETITION,
            change="Narrow to less crowded segment",
            target_score=3.0,
        ),
    )
    assert v2.version == 2
    assert v2.score == 73.5
    assert v2.verdict == VerdictLabel.GO
    assert v2.stability == StabilityLabel.STABLE


def test_determinism_same_input_same_output() -> None:
    payload = VerdictInput(
        idea_id="idea_det",
        run_id="run_det",
        profile=_make_profile(),
        scores=_make_scores(),
        n_sources=4,
        n_platforms=2,
        estimated_hours=80.0,
    )
    assert evaluate_verdict(payload).model_dump() == evaluate_verdict(payload).model_dump()


def test_evidence_gate_fail_insufficient_evidence() -> None:
    payload = VerdictInput(
        idea_id="idea_ev",
        run_id="run_ev",
        profile=_make_profile(),
        scores=_make_scores(demand=5.0, comp=5.0, diff=5.0, feas=5.0, risk=5.0, learn=5.0),
        n_sources=2,
        n_platforms=1,
        estimated_hours=50.0,
    )
    res = evaluate_verdict(payload)
    assert res.gates.evidence == GateStatus.FAIL
    assert res.verdict == VerdictLabel.INSUFFICIENT_EVIDENCE
    assert len(res.missing_evidence) == 2


def test_feasibility_gate_same_idea_different_students() -> None:
    """Same 120h idea: GO for 200h team, NO-GO for 20h solo student."""
    scores = _make_scores(demand=4.5, comp=4.0, diff=4.0, feas=4.5, risk=4.5, learn=4.5)
    team_payload = VerdictInput(
        idea_id="idea_size",
        run_id="run_team",
        profile=_make_profile(hours_per_week=10, weeks=10, team_size=2),  # 200h
        scores=scores,
        n_sources=5,
        n_platforms=3,
        estimated_hours=120.0,
    )
    solo_payload = VerdictInput(
        idea_id="idea_size",
        run_id="run_solo",
        profile=_make_profile(hours_per_week=2, weeks=10, team_size=1),  # 20h
        scores=scores,
        n_sources=5,
        n_platforms=3,
        estimated_hours=120.0,
    )
    assert evaluate_verdict(team_payload).verdict == VerdictLabel.GO
    solo_res = evaluate_verdict(solo_payload)
    assert solo_res.gates.feasibility == GateStatus.FAIL
    assert solo_res.verdict == VerdictLabel.NO_GO
    assert "120.0h" in solo_res.gates.reasons["feasibility"]


def test_risk_and_duplicate_gates() -> None:
    risk_payload = VerdictInput(
        idea_id="idea_risk",
        run_id="run_r",
        profile=_make_profile(),
        scores=_make_scores(),
        n_sources=4,
        n_platforms=2,
        estimated_hours=60.0,
        risk_blocker="Unauthorized patient data scraping (HIPAA)",
    )
    risk_res = evaluate_verdict(risk_payload)
    assert risk_res.gates.risk == GateStatus.FAIL
    assert risk_res.verdict == VerdictLabel.NO_GO

    # Duplicate fails when differentiation < 3.0, passes when >= 3.0
    dup_fail = VerdictInput(
        idea_id="idea_dup",
        run_id="run_d1",
        profile=_make_profile(),
        scores=_make_scores(diff=2.5),
        n_sources=4,
        n_platforms=2,
        estimated_hours=60.0,
        duplicate_product="Trello",
    )
    dup_res = evaluate_verdict(dup_fail)
    assert dup_res.gates.duplicate == GateStatus.FAIL
    assert dup_res.verdict == VerdictLabel.NO_GO

    dup_pass = dup_fail.model_copy(
        update={"scores": _make_scores(diff=3.0)}
    )
    assert evaluate_verdict(dup_pass).gates.duplicate == GateStatus.PASS


def test_threshold_edges_floor_and_confidence() -> None:
    # Score exactly 70.0 -> GO
    go_edge = VerdictInput(
        idea_id="edge_go",
        run_id="r1",
        profile=_make_profile(),
        scores=_make_scores(demand=3.5, comp=3.5, diff=3.5, feas=3.5, risk=3.5, learn=3.5),
        n_sources=5,
        n_platforms=2,
        estimated_hours=50.0,
    )
    assert evaluate_verdict(go_edge).score == 70.0
    assert evaluate_verdict(go_edge).verdict == VerdictLabel.GO

    # Score above 70, but first-5 dimension below floor 1.5 -> PIVOT
    floor_breach = VerdictInput(
        idea_id="edge_floor",
        run_id="r2",
        profile=_make_profile(goal=GoalType.COURSE_PROJECT),
        scores=_make_scores(demand=1.0, comp=4.5, diff=4.5, feas=4.5, risk=4.5, learn=4.5),
        n_sources=5,
        n_platforms=2,
        estimated_hours=50.0,
    )
    floor_res = evaluate_verdict(floor_breach)
    assert floor_res.score >= 70.0
    assert floor_res.verdict == VerdictLabel.PIVOT
    assert floor_res.weakest_dimension == "demand_pain"

    # Below T_no=50 -> NO-GO
    low_score = VerdictInput(
        idea_id="edge_nogo",
        run_id="r3",
        profile=_make_profile(),
        scores=_make_scores(demand=2.0, comp=2.0, diff=2.0, feas=2.0, risk=2.0, learn=2.0),
        n_sources=5,
        n_platforms=2,
        estimated_hours=50.0,
    )
    assert evaluate_verdict(low_score).score == 40.0
    assert evaluate_verdict(low_score).verdict == VerdictLabel.NO_GO

    # Low confidence -> INSUFFICIENT_EVIDENCE
    low_conf = VerdictInput(
        idea_id="edge_conf",
        run_id="r4",
        profile=_make_profile(),
        scores=_make_scores(conf=0.2),
        n_sources=3,
        n_platforms=2,
        estimated_hours=50.0,
    )
    assert evaluate_verdict(low_conf).verdict == VerdictLabel.INSUFFICIENT_EVIDENCE


def test_pivot_what_if_and_challenge_penalty() -> None:
    payload = VerdictInput(
        idea_id="idea_pivot",
        run_id="run_p",
        profile=_make_profile(),
        scores=_make_scores(demand=3.0, comp=2.5, diff=3.0, feas=3.5, risk=3.5, learn=4.0),
        n_sources=5,
        n_platforms=2,
        estimated_hours=60.0,
    )
    res = evaluate_verdict(payload)
    assert res.verdict == VerdictLabel.PIVOT
    assert len(res.what_would_make_go) >= 1
    assert res.what_would_make_go[0].new_verdict == VerdictLabel.GO

    challenged = apply_challenge_penalty(payload, DimensionName.DEMAND_PAIN, accepted_objections=2)
    assert challenged.scores[0].score == 2.0
    assert challenged.scores[0].confidence == 0.65


def test_verdict_fastapi_endpoints() -> None:
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200

    payload = VerdictInput(
        idea_id="api_1",
        run_id="run_api",
        profile=_make_profile(),
        scores=_make_scores(),
        n_sources=4,
        n_platforms=2,
        estimated_hours=50.0,
    )
    resp = client.post("/verdict", json=payload.model_dump())
    assert resp.status_code == 200
    assert resp.json()["verdict"] == "GO"
