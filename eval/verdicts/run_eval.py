"""M13 Evaluation Harness: evaluates verdicts on labelled set + before/after threshold tuning."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from schemas.models import (
    ComputeTier,
    DimensionName,
    DimensionScore,
    GoalType,
    StudentProfile,
    VerdictInput,
)
from services.common.config import load_verdict_config
from services.verdict.engine import evaluate_verdict

LABELS = ["GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"]


def _row_to_input(row: dict[str, Any]) -> VerdictInput:
    dims = list(DimensionName)
    scores = [
        DimensionScore(
            dimension=dims[idx],
            score=float(row["scores"][idx]),
            confidence=0.85,
            evidence_ids=[f"{row['id']}#c{idx}"],
            features={},
            reason="Human-calibrated evaluation score",
            rubric_version=f"{dims[idx].value}@v3",
            model="eval-harness",
        )
        for idx in range(6)
    ]
    prof = StudentProfile(
        user_id="eval_student",
        skills=["python", "react", "docker"],
        hours_per_week=float(row["hours_per_week"]),
        weeks_available=int(row["weeks"]),
        team_size=int(row["team_size"]),
        compute=ComputeTier.LAPTOP,
        goal=GoalType(row["goal"]),
        interests=["devtools"],
    )
    return VerdictInput(
        idea_id=row["id"],
        run_id="eval_run",
        profile=prof,
        scores=scores,
        n_sources=int(row["n_sources"]),
        n_platforms=int(row["n_platforms"]),
        estimated_hours=float(row["estimated_hours"]),
        risk_blocker=row.get("risk_blocker"),
        duplicate_product=row.get("duplicate_product"),
    )


def evaluate_config(rows: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    matrix: dict[str, dict[str, int]] = {
        h: {p: 0 for p in LABELS} for h in LABELS
    }
    correct = 0
    false_go_on_nogo = 0
    for row in rows:
        pred = evaluate_verdict(_row_to_input(row), cfg=cfg).verdict.value
        human = row["human_verdict"]
        matrix[human][pred] += 1
        if pred == human:
            correct += 1
        if human == "NO-GO" and pred == "GO":
            false_go_on_nogo += 1
    return {
        "total": len(rows),
        "correct": correct,
        "accuracy": round(correct / max(1, len(rows)), 3),
        "false_go_on_human_nogo": false_go_on_nogo,
        "confusion_matrix": matrix,
    }


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    rows = [
        json.loads(line)
        for line in (root / "eval" / "verdicts" / "labelled_ideas.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    tuned_cfg = load_verdict_config()
    # Compare untuned baseline thresholds (T_go=75, T_no=45, floor=1.0) vs tuned ConfigMap
    before_cfg = deepcopy(tuned_cfg)
    before_cfg["thresholds"]["T_go"] = 75.0
    before_cfg["thresholds"]["T_no"] = 45.0
    before_cfg["thresholds"]["floor"] = 1.0

    before = evaluate_config(rows, before_cfg)
    after = evaluate_config(rows, tuned_cfg)
    report = {
        "baseline_definition": (
            "The before_tuning thresholds are a fixed, explicit comparator, not measured model results."
        ),
        "before_tuning": {"thresholds": before_cfg["thresholds"], **before},
        "after_tuning": {"thresholds": tuned_cfg["thresholds"], **after},
        "measurement_status": "measured",
        "label_status": (
            "provisional_unverified_labels: no independently recorded label review or reconciliation"
        ),
    }
    out = root / "eval" / "results" / "eval_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
