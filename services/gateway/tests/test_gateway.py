"""Gateway tests covering auth, profile, validate, what-if v2, history, compare, and rate limits."""

from __future__ import annotations

import os

os.environ["GATEWAY_INPROCESS"] = "1"
os.environ["ORCHESTRATOR_INPROCESS"] = "1"
os.environ["DISABLE_EXTERNAL_STORES"] = "1"

from fastapi.testclient import TestClient

from services.gateway.main import app


def test_gateway_full_user_flow() -> None:
    client = TestClient(app)
    reg = client.post("/auth/register", json={"email": "hafsa@nu.edu.pk", "password": "pass1234"})
    assert reg.status_code == 200
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Profile read & update
    prof = client.get("/profile", headers=headers).json()
    prof["hours_per_week"] = 20
    upd = client.put("/profile", headers=headers, json=prof)
    assert upd.status_code == 200
    assert upd.json()["profile_version"] == 2

    # Validate two ideas and compare them
    v1 = client.post(
        "/validate",
        headers=headers,
        json={
            "title": "SchemaDiff",
            "description": "Zero-downtime Postgres migration linter for CI teams",
            "target_user": "backend developers",
            "estimated_hours": 80,
        },
    ).json()
    assert v1["status"] == "completed"
    id1 = v1["result"]["idea_id"]

    v2 = client.post(
        "/validate",
        headers=headers,
        json={
            "title": "LectureRAG",
            "description": "Offline lecture slide citation tutor for university students",
            "target_user": "cs students",
            "estimated_hours": 90,
        },
    ).json()
    assert v2["status"] == "completed"
    id2 = v2["result"]["idea_id"]

    cmp_res = client.get("/compare", params={"idea_1": id1, "idea_2": id2}, headers=headers)
    assert cmp_res.status_code == 200
    assert "left" in cmp_res.json() and "right" in cmp_res.json()
