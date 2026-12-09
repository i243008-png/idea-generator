"""M2 unit tests: layered user/profile/verdict persistence and versioned cache hits."""

from __future__ import annotations

import os

os.environ["DISABLE_EXTERNAL_STORES"] = "1"

from fastapi.testclient import TestClient

from schemas.models import (
    DimensionName,
    DimensionScore,
    GoalType,
    StudentProfile,
    VerdictInput,
)
from services.data.routes import app
from services.verdict.engine import evaluate_verdict


def test_user_profile_verdict_and_cache_versioning() -> None:
    client = TestClient(app)
    reg = client.post("/users/register", json={"email": "maha@nu.edu.pk", "password": "secret"})
    assert reg.status_code == 200
    uid = reg.json()["id"]

    prof_resp = client.get(f"/profiles/{uid}")
    assert prof_resp.status_code == 200
    prof = StudentProfile(**prof_resp.json())
    assert prof.profile_version == 1

    # Update profile -> profile_version increments to 2
    updated_prof = prof.model_copy(update={"hours_per_week": 25, "goal": GoalType.STARTUP})
    put_resp = client.put(f"/profiles/{uid}", json=updated_prof.model_dump())
    assert put_resp.status_code == 200
    assert put_resp.json()["profile_version"] == 2

    scores = [
        DimensionScore(
            dimension=d,
            score=4.0,
            confidence=0.85,
            evidence_ids=[f"card_{i}#c0"],
            features={},
            reason="Verified evidence",
            rubric_version=f"{d.value}@v3",
            model="scorer-lora@v2",
        )
        for i, d in enumerate(DimensionName)
    ]
    v_res = evaluate_verdict(
        VerdictInput(
            idea_id="idea_m2_1",
            run_id="run_1",
            profile=StudentProfile(**put_resp.json()),
            scores=scores,
            n_sources=4,
            n_platforms=2,
            estimated_hours=100,
        )
    )
    save = client.post(
        "/verdicts",
        json={
            "user_id": uid,
            "title": "DevTools Helper",
            "description": "Async PR triage",
            "source": "own",
            "verdict": v_res.model_dump(),
            "profile_version": 2,
            "rubric_version": "r3",
        },
    )
    assert save.status_code == 200

    # Cache hit on matching profile_version=2, rubric_version=r3
    hit = client.get(
        "/cache/verdict",
        params={"idea_id": "idea_m2_1", "version": 1, "profile_version": 2, "rubric_version": "r3"},
    )
    assert hit.status_code == 200
    assert hit.json()["cache_hit"] is True

    # Cache miss when profile_version or rubric_version changes
    miss = client.get(
        "/cache/verdict",
        params={"idea_id": "idea_m2_1", "version": 1, "profile_version": 3, "rubric_version": "r3"},
    )
    assert miss.json()["cache_hit"] is False
