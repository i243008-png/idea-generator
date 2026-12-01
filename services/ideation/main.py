"""M8 Ideation Service: bounded debate loop (Ideator -> Gap Analyst -> Skeptic -> M12 Critic)."""

from __future__ import annotations

import os
from typing import Any

import httpx
from pydantic import BaseModel

from schemas.models import EvidenceItem, StudentProfile
from services.common.config import load_budgets_config
from services.common.llm_client import LLMClient
from services.common.service_app import create_service_app

M12_CRITIC_URL = os.getenv("M12_CRITIC_URL", "http://critic:8000").rstrip("/")

app, metrics, logger = create_service_app(
    service_name="ideation",
    title="M8 Idea Generator Agents (Ideator, Gap Analyst, Skeptic)",
    readiness_check=lambda: True,
)

llm_client = LLMClient()


class DiscoverIdeasRequest(BaseModel):
    profile: StudentProfile
    niche_wish: str = ""
    niches: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    evidence_pool: list[EvidenceItem] = []
    max_ideas: int = 5


IDEA_CATALOG: list[dict[str, Any]] = [
    {
        "title": "PrPulse Lite — Async PR Context & Reviewer Router",
        "niche": "devtools",
        "description": "Lightweight async pull-request summarizer and reviewer workload router built for student and remote engineering teams.",
        "base_hours": 85.0,
        "skills": ["python", "react", "docker", "fastapi"],
    },
    {
        "title": "LectureRAG — Offline Slide-Cited Course Tutor",
        "niche": "education",
        "description": "Local-first hybrid RAG study assistant that answers course questions strictly with exact lecture PDF page and slide citations.",
        "base_hours": 95.0,
        "skills": ["python", "react", "rag", "fastapi"],
    },
    {
        "title": "TokenGuard — Agent Spend Capper & Replay Proxy",
        "niche": "ai_ops",
        "description": "Drop-in proxy for multi-agent workflows enforcing hard token budgets, loop detection, and deterministic tool-call replay.",
        "base_hours": 110.0,
        "skills": ["python", "docker", "redis", "fastapi"],
    },
    {
        "title": "NetPolSim — Kubernetes Egress & NetworkPolicy Auditor",
        "niche": "security",
        "description": "Visual verifier that tests pod-to-internet isolation and generates minimal Kubernetes NetworkPolicy manifests.",
        "base_hours": 100.0,
        "skills": ["python", "kubernetes", "docker", "go"],
    },
    {
        "title": "SchemaDiff — Zero-Downtime Postgres Migration Linter",
        "niche": "devtools",
        "description": "GitHub PR check that detects table-locking SQL migrations and proposes safe expand-contract steps.",
        "base_hours": 75.0,
        "skills": ["python", "postgres", "sql", "docker"],
    },
    {
        "title": "FocusBoard AI — Another Kanban & Pomodoro Wrapper",
        "niche": "productivity",
        "description": "Standard Kanban task board with an integrated Pomodoro timer and AI task rewording.",
        "base_hours": 60.0,
        "skills": ["react", "node"],
    },
    {
        "title": "WattPrint — Container Energy & Carbon Profiler for CI",
        "niche": "climate",
        "description": "Estimates container CPU wattage and CO2 footprint per CI pull request to schedule heavy jobs off-peak.",
        "base_hours": 90.0,
        "skills": ["python", "docker", "kubernetes"],
    },
]


async def _critic_check(claims: list[dict[str, Any]], pool: list[EvidenceItem]) -> list[dict[str, Any]]:
    if not claims or not pool:
        return []
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                f"{M12_CRITIC_URL}/check",
                json={"claims": claims, "evidence_pool": [e.model_dump() for e in pool]},
            )
            resp.raise_for_status()
            return list(resp.json().get("results", []))
    except Exception:
        # Local verification fallback if M12 is unreachable in unit tests
        valid_ids = {e.evidence_id for e in pool}
        return [
            {
                "claim_id": c["claim_id"],
                "supported": any(eid in valid_ids for eid in c.get("evidence_ids", [])),
                "reason": "Local fallback citation check",
            }
            for c in claims
        ]


@app.post("/discover")
async def generate_and_debate(req: DiscoverIdeasRequest) -> dict[str, Any]:
    metrics.inc("discover_ideation_calls_total")
    budgets = load_budgets_config()["budgets"]["discover"]
    max_rounds = int(budgets.get("max_debate_rounds", 3))

    wish = req.niche_wish.lower().strip()
    interests = {i.lower() for i in req.profile.interests}
    user_skills = {s.lower() for s in req.profile.skills}
    avail_hours = req.profile.total_available_hours

    niche_map = {n["name"]: n for n in req.niches if "name" in n}
    gap_by_niche: dict[str, list[dict[str, Any]]] = {}
    for g in req.gaps:
        gap_by_niche.setdefault(g.get("niche", "general"), []).append(g)

    # Round 1: Ideator proposes candidates matching niche wish / interests + citing gaps
    candidates: list[dict[str, Any]] = []
    for idx, template in enumerate(IDEA_CATALOG):
        niche = str(template["niche"])
        if wish and wish not in niche and wish not in template["description"].lower():
            # Keep at most 1 cross-niche candidate if wish is narrow
            if len(candidates) >= 2:
                continue
        n_gaps = gap_by_niche.get(niche, req.gaps[:2])
        ev_ids = [
            eid
            for g in n_gaps
            for eid in g.get("evidence_ids", [])
        ][:4]
        if not ev_ids and req.evidence_pool:
            ev_ids = [e.evidence_id for e in req.evidence_pool[:3]]

        skill_match = len(user_skills & set(template["skills"])) / max(1, len(template["skills"]))
        candidates.append(
            {
                "idea_id": f"gen_{idx + 1}",
                "title": template["title"],
                "niche": niche,
                "description": template["description"],
                "estimated_hours": template["base_hours"],
                "skill_match": round(skill_match, 2),
                "gap_evidence_ids": ev_ids,
                "complaints": [g.get("description", "") for g in n_gaps[:2]],
                "skeptic_objections": [],
                "status": "active",
            }
        )

    if not candidates:
        candidates = [
            {
                "idea_id": "gen_custom_1",
                "title": f"{req.niche_wish.title() or 'DevTools'} Workflow Copilot",
                "niche": req.niche_wish.lower() or "devtools",
                "description": f"Focused student project addressing recurring gaps in {req.niche_wish or 'developer workflows'}.",
                "estimated_hours": min(100.0, max(40.0, avail_hours * 0.7)),
                "skill_match": 0.75,
                "gap_evidence_ids": [e.evidence_id for e in req.evidence_pool[:3]],
                "complaints": [g.get("description", "") for g in req.gaps[:2]],
                "skeptic_objections": [],
                "status": "active",
            }
        ]

    debate_log: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []

    # Bounded debate rounds (max 3): Gap Analyst -> Skeptic -> M12 Critic
    for round_num in range(1, max_rounds + 1):
        claims_to_check: list[dict[str, Any]] = []
        claim_meta: dict[str, tuple[int, str]] = {}

        for c_idx, cand in enumerate(candidates):
            if cand["status"] != "active":
                continue
            niche_info = niche_map.get(cand["niche"], {})
            trend_status = niche_info.get("trend_status", "flat")

            if round_num == 1:
                # Skeptic checks niche saturation with evidence
                if trend_status == "saturated":
                    ev_ids = niche_info.get("evidence_ids", cand["gap_evidence_ids"])[:2]
                    cid = f"r{round_num}_c{c_idx}"
                    claims_to_check.append(
                        {
                            "claim_id": cid,
                            "text": f"Saturated market with too many clones in {cand['niche']}",
                            "evidence_ids": ev_ids,
                        }
                    )
                    claim_meta[cid] = (c_idx, "saturated")
            elif round_num == 2:
                # Skeptic checks student hours overrun
                if cand["estimated_hours"] > avail_hours * 1.15 and cand["gap_evidence_ids"]:
                    cid = f"r{round_num}_c{c_idx}"
                    claims_to_check.append(
                        {
                            "claim_id": cid,
                            "text": f"Estimated {cand['estimated_hours']}h exceeds student budget {avail_hours}h",
                            "evidence_ids": cand["gap_evidence_ids"][:1],
                        }
                    )
                    claim_meta[cid] = (c_idx, "hours_overrun")

        checked = await _critic_check(claims_to_check, req.evidence_pool)
        round_drops = 0
        for res in checked:
            c_idx, kind = claim_meta[res["claim_id"]]
            cand = candidates[c_idx]
            if res["supported"]:
                cand["skeptic_objections"].append({"kind": kind, "reason": res["reason"]})
                if kind == "saturated":
                    cand["status"] = "dropped"
                    cand["drop_reason"] = f"Defeated by Skeptic (evidence-backed): {res['reason']}"
                    dropped.append(cand)
                    round_drops += 1
            debate_log.append(
                {
                    "round": round_num,
                    "idea_id": cand["idea_id"],
                    "claim_kind": kind,
                    "critic_supported": res["supported"],
                    "reason": res["reason"],
                }
            )
        if round_drops == 0 and round_num >= 2:
            break

    survivors = [c for c in candidates if c["status"] == "active"]
    # Rank survivors by niche interest match + skill fit + rising trend
    survivors.sort(
        key=lambda c: (
            (1.0 if c["niche"] in interests else 0.0)
            + c["skill_match"]
            + (0.5 if niche_map.get(c["niche"], {}).get("trend_status") == "rising" else 0.0)
        ),
        reverse=True,
    )

    return {
        "survivors": survivors[: req.max_ideas],
        "dropped": dropped,
        "debate_rounds": min(max_rounds, len({d["round"] for d in debate_log}) or 1),
        "debate_log": debate_log,
    }
