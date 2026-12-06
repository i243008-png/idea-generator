"""End-to-end check: real cards -> M7 gaps -> M8 discover -> ranked survivors."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from schemas.models import IdeaCard
from services.analyst.main import analyze_niches
from services.ideation.main import app

CARDS = Path(__file__).resolve().parents[3] / "data" / "snapshots" / "real_cards.jsonl"
EVIDENCE_ID = re.compile(r"^[\w-]+#c\d+$")


def _load_cards() -> list[IdeaCard]:
    lines = CARDS.read_text(encoding="utf-8").splitlines()
    return [IdeaCard(**json.loads(line)) for line in lines if line.strip()]


def _collect_ids(value: object) -> set[str]:
    if isinstance(value, str):
        return {value} if EVIDENCE_ID.match(value) else set()
    if isinstance(value, list):
        return set().union(*[_collect_ids(v) for v in value]) if value else set()
    if isinstance(value, dict):
        return set().union(*[_collect_ids(v) for v in value.values()]) if value else set()
    return set()


@pytest.mark.skipif(not CARDS.exists(), reason="real_cards.jsonl not found")
def test_discover_returns_ideas_grounded_in_real_evidence() -> None:
    cards = _load_cards()
    analysis = analyze_niches(cards)
    assert analysis["gaps"], "M7 produced no gaps from real cards"

    by_id = {f"{c.id}#c0": c for c in cards}
    gap_ids = sorted(_collect_ids(analysis["gaps"]))
    pool = [
        {
            "evidence_id": eid,
            "card_id": by_id[eid].id,
            "quote": by_id[eid].text[:240],
            "source": by_id[eid].source,
            "url": by_id[eid].url,
        }
        for eid in gap_ids
        if eid in by_id
    ]
    assert pool, "gap evidence ids do not match any real card"

    body = {
        "profile": {
            "user_id": "e2e-test",
            "skills": ["python", "fastapi"],
            "hours_per_week": 10,
            "weeks_available": 8,
            "team_size": 2,
            "interests": ["developer tools"],
        },
        "niche_wish": "",
        "niches": analysis["niches"][:12],
        "gaps": analysis["gaps"],
        "evidence_pool": pool,
        "max_ideas": 5,
    }
    resp = TestClient(app).post("/discover", json=body)
    assert resp.status_code == 200, resp.text
    result = resp.json()

    survivors = result.get("survivors", [])
    print("survivors:", len(survivors), "dropped:", len(result.get("dropped", [])))
    assert survivors, "discover returned no ranked ideas"

    valid = {p["evidence_id"] for p in pool}
    cited = _collect_ids(survivors)
    assert cited, "survivors cite no evidence"
    assert cited <= valid, f"survivors cite unknown evidence: {cited - valid}"
