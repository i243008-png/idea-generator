"""M3 Orchestrator service: Discover & Validate state machines, SSE events, budgets, approvals, Challenge, What-If."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from schemas.models import (
    ApprovalRequest,
    ChallengeRequest,
    ChallengeResponse,
    DimensionScore,
    DiscoverRequest,
    EvidenceItem,
    RunStatus,
    StudentProfile,
    TraceKind,
    TraceRecord,
    ValidateRequest,
    VerdictInput,
    VerdictResult,
    WhatIfRequest,
    utc_now_iso,
)
from services.common.config import (
    load_budgets_config,
    load_prompt_registry,
    load_verdict_config,
)
from services.common.service_app import create_service_app

M2_DATA_URL = os.getenv("M2_DATA_URL", "http://data-service:8000").rstrip("/")
M4_SCOUTS_URL = os.getenv("M4_SCOUTS_URL", "http://scouts:8000").rstrip("/")
M6_KB_URL = os.getenv("M6_KB_URL", "http://kb:8000").rstrip("/")
M7_ANALYST_URL = os.getenv("M7_ANALYST_URL", "http://analyst:8000").rstrip("/")
M8_IDEATION_URL = os.getenv("M8_IDEATION_URL", "http://ideation:8000").rstrip("/")
M9_VALIDATORS_URL = os.getenv("M9_VALIDATORS_URL", "http://validators:8000").rstrip("/")
M11_VERDICT_URL = os.getenv("M11_VERDICT_URL", "http://verdict:8000").rstrip("/")
M12_CRITIC_URL = os.getenv("M12_CRITIC_URL", "http://critic:8000").rstrip("/")
M13_AGENTICOPS_URL = os.getenv("M13_AGENTICOPS_URL", "http://agentops:8000").rstrip("/")

app, metrics, logger = create_service_app(
    service_name="orchestrator",
    title="M3 Multi-Agent Workflow Orchestrator",
    readiness_check=lambda: True,
)


@dataclass
class RunState:
    run_id: str
    user_id: str
    workflow: str  # discover | validate
    status: RunStatus
    profile: StudentProfile
    request_data: dict[str, Any]
    events: list[dict[str, Any]] = field(default_factory=list)
    clarifying_questions: list[dict[str, str]] = field(default_factory=list)
    pending_approval: dict[str, Any] | None = None
    cost_usd: float = 0.0
    step_count: int = 0
    result: dict[str, Any] | None = None
    error: str | None = None
    evidence_pool: list[EvidenceItem] = field(default_factory=list)
    verdict_inputs: dict[str, VerdictInput] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)


_runs: dict[str, RunState] = {}
_idea_latest_input: dict[str, tuple[str, str, VerdictInput, list[EvidenceItem]]] = {}


class StartDiscoverBody(BaseModel):
    user_id: str
    profile: StudentProfile
    request: DiscoverRequest


class StartValidateBody(BaseModel):
    user_id: str
    profile: StudentProfile
    request: ValidateRequest


class AnswerClarificationBody(BaseModel):
    answers: dict[str, str]


class ChallengeIdeaBody(BaseModel):
    user_id: str
    challenge: ChallengeRequest


class WhatIfIdeaBody(BaseModel):
    user_id: str
    whatif: WhatIfRequest


def _inprocess_mode() -> bool:
    return os.getenv("ORCHESTRATOR_INPROCESS", "0") == "1"


async def _post_json(url: str, payload: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        return dict(resp.json())


async def _emit_step(
    run: RunState,
    agent: str,
    kind: TraceKind,
    message: str,
    tool: str | None = None,
    inp: Any = "",
    out: Any = "",
    cost_usd: float = 0.002,
    latency_ms: int | None = None,
    cache_hit: bool = False,
) -> None:
    run.step_count += 1
    run.cost_usd = round(run.cost_usd + cost_usd, 6)
    event = {
        "step_id": run.step_count,
        "agent": agent,
        "kind": kind.value,
        "tool": tool,
        "message": message,
        "cost_usd": run.cost_usd,
        "step_cost_usd": cost_usd,
        "cache_hit": cache_hit,
        "status": run.status.value,
        "ts": utc_now_iso(),
    }
    run.events.append(event)

    trace = TraceRecord(
        run_id=run.run_id,
        step_id=run.step_count,
        agent=agent,
        kind=kind,
        tool=tool,
        input=inp,
        output=out,
        tokens_in=0,
        tokens_out=0,
        tokens_basis="unmeasured",
        cost_usd=cost_usd,
        cost_basis="estimated",
        latency_ms=latency_ms,
        latency_basis="measured" if latency_ms is not None else "unmeasured",
        model=None,
        prompt_version=(
            load_prompt_registry()["prompt_version"] if agent == "parallel_scorers" else None
        ),
        rubric_version=load_verdict_config()["rubrics_version"],
        engine_version=load_verdict_config()["engine_version"],
        cache_hit=cache_hit,
    )
    if _inprocess_mode():
        from services.agentops.main import write_trace

        write_trace(trace)
    else:
        try:
            await _post_json(f"{M13_AGENTICOPS_URL}/trace", trace.model_dump(), timeout=3.0)
        except Exception:
            pass


async def _guard_input(text: str) -> dict[str, Any]:
    if _inprocess_mode():
        from services.critic.main import InputRailRequest, check_input_rail

        return check_input_rail(InputRailRequest(text=text))
    return await _post_json(f"{M12_CRITIC_URL}/guard/input", {"text": text})


async def _search_kb(query: str, niche: str | None = None, top_k: int = 8) -> list[EvidenceItem]:
    if _inprocess_mode():
        from services.kb.main import SearchRequest, search_kb

        res = search_kb(SearchRequest(query=query, niche=niche, top_k=top_k))
    else:
        res = await _post_json(
            f"{M6_KB_URL}/search",
            {"query": query, "niche": niche, "top_k": top_k},
        )
    return [EvidenceItem(**i) for i in res.get("items", [])]


async def _run_scout(query: str) -> list[dict[str, Any]]:
    if _inprocess_mode():
        from services.scouts.main import ScoutRequest, run_scout

        res = await run_scout(ScoutRequest(source="all", query=query, limit=6))
    else:
        res = await _post_json(
            f"{M4_SCOUTS_URL}/scout",
            {"source": "all", "query": query, "limit": 6},
        )
    cards = res.get("cards", [])
    if cards:
        if _inprocess_mode():
            from schemas.models import IdeaCard
            from services.kb.main import IngestRequest, ingest_cards

            ingest_cards(IngestRequest(cards=[IdeaCard(**c) for c in cards], run_source="on_demand_scout"))
        else:
            await _post_json(
                f"{M6_KB_URL}/ingest",
                {"cards": cards, "run_source": "on_demand_scout"},
            )
    return list(cards)


async def _analyze_niches(niche_filter: str | None = None) -> dict[str, Any]:
    if _inprocess_mode():
        from services.analyst.main import analyze_niches
        from services.kb.main import kb

        return analyze_niches(list(kb.cards.values()), niche_filter=niche_filter)
    return await _post_json(f"{M7_ANALYST_URL}/analyze", {"niche_filter": niche_filter})


async def _ideate(
    profile: StudentProfile,
    niche_wish: str,
    niches: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    pool: list[EvidenceItem],
    max_ideas: int,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "profile": profile.model_dump(),
        "niche_wish": niche_wish,
        "niches": niches,
        "gaps": gaps,
        "evidence_pool": [e.model_dump() for e in pool],
        "max_ideas": max_ideas,
    }
    if _inprocess_mode():
        from services.ideation.main import DiscoverIdeasRequest, generate_and_debate

        return await generate_and_debate(DiscoverIdeasRequest.model_validate(payload))
    return await _post_json(f"{M8_IDEATION_URL}/discover", payload)


async def _validate_agents(
    title: str,
    description: str,
    estimated_hours: float,
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    trend_growth: float = 0.15,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "idea_title": title,
        "idea_description": description,
        "estimated_hours": estimated_hours,
        "profile": profile.model_dump(),
        "evidence": [e.model_dump() for e in evidence],
        "trend_growth": trend_growth,
    }
    if _inprocess_mode():
        from services.validators.main import ValidateAgentsRequest, validate_idea_parallel

        return await validate_idea_parallel(ValidateAgentsRequest.model_validate(payload))
    return await _post_json(f"{M9_VALIDATORS_URL}/validate", payload)


async def _compute_verdict(v_in: VerdictInput) -> VerdictResult:
    if _inprocess_mode():
        from services.verdict.engine import evaluate_verdict

        return evaluate_verdict(v_in)
    res = await _post_json(f"{M11_VERDICT_URL}/verdict", v_in.model_dump())
    return VerdictResult(**res)


async def _save_verdict_m2(
    user_id: str,
    title: str,
    description: str,
    source: str,
    verdict: VerdictResult,
    profile_version: int,
) -> None:
    if _inprocess_mode():
        from services.data.routes import svc

        svc.save_verdict(
            user_id=user_id,
            title=title,
            description=description,
            source=source,
            verdict=verdict,
            profile_version=profile_version,
            rubric_version=verdict.versions.get("rubrics", "r3"),
        )
        return
    try:
        await _post_json(
            f"{M2_DATA_URL}/verdicts",
            {
                "user_id": user_id,
                "title": title,
                "description": description,
                "source": source,
                "verdict": verdict.model_dump(),
                "profile_version": profile_version,
                "rubric_version": verdict.versions.get("rubrics", "r3"),
            },
        )
    except Exception:
        pass


def _estimate_hours_from_text(description: str, default_hours: float = 90.0) -> float:
    low = description.lower()
    if any(k in low for k in ("foundation model", "marketplace", "multiplayer", "erp", "platform")):
        return 220.0
    if any(k in low for k in ("cli", "extension", "linter", "static")):
        return 55.0
    return default_hours


def _detect_clarifying_questions(req: ValidateRequest) -> list[dict[str, str]]:
    """Ask only questions that change hard gates or differentiation scoring."""
    questions: list[dict[str, str]] = []
    if req.estimated_hours is None and "estimated_hours" not in req.clarifications:
        questions.append(
            {
                "key": "estimated_hours",
                "question": "Roughly how many total engineering hours will your MVP require (e.g. 60, 120, 240)?",
                "why": "Required for the Feasibility hard gate against your available student hours.",
            }
        )
    if not req.target_user.strip() and "target_user" not in req.clarifications and len(req.description.split()) < 15:
        questions.append(
            {
                "key": "target_user",
                "question": "Who is the specific target user and what differentiates this from existing tools?",
                "why": "Needed to run the Duplicate gate and Differentiation scoring accurately.",
            }
        )
    return questions[:2]


async def _execute_validate_pipeline(run: RunState, deep_search_approved: bool = False) -> None:
    req = ValidateRequest(**run.request_data)
    budgets = load_budgets_config()["budgets"]["default_run"]

    # 1. Input Rail (M12)
    guard = await _guard_input(f"{req.title} {req.description}")
    if not guard["allowed"]:
        run.status = RunStatus.FAILED
        run.error = guard["reason"]
        await _emit_step(
            run, "critic_guardrail", TraceKind.DECISION, f"Input blocked: {guard['reason']}", cost_usd=0.0
        )
        return

    # 2. Check clarifying questions (pause if needed)
    questions = _detect_clarifying_questions(req)
    if questions:
        run.clarifying_questions = questions
        run.status = RunStatus.AWAITING_CLARIFICATION
        await _emit_step(
            run,
            "intake_agent",
            TraceKind.DECISION,
            f"Asking {len(questions)} clarifying question(s) that affect the verdict.",
            cost_usd=0.001,
        )
        return

    # 3. Budget / Deep-search Approval Gate
    deep_cost = float(budgets["deep_search_threshold_usd"])
    if req.deep_search and not deep_search_approved and run.pending_approval is None:
        run.pending_approval = {
            "action": "deep_search",
            "estimated_cost_usd": deep_cost,
            "reason": f"Live deep search across Hacker News, GitHub & Reddit costs ~${deep_cost:.2f}. Approve?",
        }
        run.status = RunStatus.AWAITING_APPROVAL
        await _emit_step(
            run,
            "budget_guard",
            TraceKind.DECISION,
            f"Waiting for user approval on deep search (${deep_cost:.2f}).",
            cost_usd=0.0,
        )
        return

    run.status = RunStatus.RUNNING
    est_hours = float(
        req.estimated_hours
        or req.clarifications.get("estimated_hours")
        or _estimate_hours_from_text(req.description)
    )
    enriched_desc = req.description
    if req.target_user or req.clarifications.get("target_user"):
        tu = req.target_user or req.clarifications.get("target_user", "")
        enriched_desc = f"{enriched_desc} Target user: {tu}."

    # 4. On-demand scouts if deep search approved
    if deep_search_approved:
        scouted = await _run_scout(req.title)
        await _emit_step(
            run,
            "scout_agent",
            TraceKind.TOOL_CALL,
            f"Deep search collected {len(scouted)} fresh cards via M5.",
            tool="m4_scout",
            cost_usd=deep_cost,
        )

    # 5. Retrieve KB evidence
    t0 = time.perf_counter()
    evidence = await _search_kb(f"{req.title} {enriched_desc}", top_k=8)
    run.evidence_pool = evidence
    await _emit_step(
        run,
        "kb_retriever",
        TraceKind.TOOL_CALL,
        f"Retrieved {len(evidence)} evidence cards from M6 hybrid RAG.",
        tool="search_kb",
        out={"count": len(evidence)},
        cost_usd=0.002,
        latency_ms=int((time.perf_counter() - t0) * 1000),
    )

    # 6. Parallel 4+2 Validation Scorers (M9 -> M10)
    t1 = time.perf_counter()
    val_out = await _validate_agents(
        req.title, enriched_desc, est_hours, run.profile, evidence
    )
    scores = [DimensionScore(**s) for s in val_out["scores"]]
    await _emit_step(
        run,
        "parallel_scorers",
        TraceKind.LLM_CALL,
        "Executed 6 dimension rubric scorers in parallel via M10.",
        tool="m9_validate",
        cost_usd=0.008,
        latency_ms=int((time.perf_counter() - t1) * 1000),
    )

    # 7. Deterministic Verdict Engine (M11)
    idea_id = req.idea_id or f"idea_{uuid.uuid4().hex[:8]}"
    v_in = VerdictInput(
        idea_id=idea_id,
        idea_title=req.title,
        idea_description=enriched_desc,
        version=1,
        run_id=run.run_id,
        profile=run.profile,
        scores=scores,
        n_sources=int(val_out["n_sources"]),
        n_platforms=int(val_out["n_platforms"]),
        estimated_hours=est_hours,
        risk_blocker=val_out.get("risk_blocker"),
        duplicate_product=val_out.get("duplicate_product"),
    )
    verdict = await _compute_verdict(v_in)
    await _emit_step(
        run,
        "verdict_engine",
        TraceKind.DECISION,
        f"M11 deterministic verdict: {verdict.verdict.value} ({verdict.stability.value}, score {verdict.score}).",
        tool="m11_verdict",
        out={"verdict": verdict.verdict.value, "score": verdict.score},
        cost_usd=0.0,
    )

    # Save state for Challenge & What-If v2 + M2 persistence
    _idea_latest_input[idea_id] = (run.user_id, req.title, v_in, evidence)
    await _save_verdict_m2(
        run.user_id, req.title, enriched_desc, "own", verdict, run.profile.profile_version
    )

    run.status = RunStatus.COMPLETED
    run.result = {
        "mode": "validate",
        "idea_id": idea_id,
        "title": req.title,
        "description": enriched_desc,
        "verdict": verdict.model_dump(),
        "evidence": [e.model_dump() for e in evidence],
    }


async def _execute_discover_pipeline(run: RunState, deep_search_approved: bool = False) -> None:
    req = DiscoverRequest(**run.request_data)
    budgets = load_budgets_config()["budgets"]["default_run"]

    guard = await _guard_input(req.niche_wish or "general student project")
    if not guard["allowed"]:
        run.status = RunStatus.FAILED
        run.error = guard["reason"]
        return

    deep_cost = float(budgets["deep_search_threshold_usd"])
    if req.deep_search and not deep_search_approved and run.pending_approval is None:
        run.pending_approval = {
            "action": "deep_search",
            "estimated_cost_usd": deep_cost,
            "reason": f"Deep niche scouting across live APIs costs ~${deep_cost:.2f}. Approve?",
        }
        run.status = RunStatus.AWAITING_APPROVAL
        await _emit_step(
            run,
            "budget_guard",
            TraceKind.DECISION,
            f"Paused for user approval before exceeding budget (${deep_cost:.2f}).",
            cost_usd=0.0,
        )
        return

    run.status = RunStatus.RUNNING
    if deep_search_approved:
        scouted = await _run_scout(req.niche_wish or "developer tools")
        await _emit_step(
            run,
            "scout_agent",
            TraceKind.TOOL_CALL,
            f"On-demand scouts fetched {len(scouted)} cards.",
            tool="m4_scout",
            cost_usd=deep_cost,
        )

    # 1. Niche & Trend Analyst (M7)
    analysis = await _analyze_niches(req.niche_wish or None)
    niches = analysis.get("niches", [])
    gaps = analysis.get("gaps", [])
    await _emit_step(
        run,
        "niche_analyst",
        TraceKind.TOOL_CALL,
        f"Clustered {len(niches)} niches and extracted {len(gaps)} market gaps.",
        tool="m7_analyze",
        cost_usd=0.002,
    )

    # 2. Retrieve evidence pool from M6
    query_str = req.niche_wish or " ".join(run.profile.interests) or "devtools education"
    evidence_pool = await _search_kb(query_str, top_k=12)
    run.evidence_pool = evidence_pool
    await _emit_step(
        run,
        "kb_retriever",
        TraceKind.TOOL_CALL,
        f"Fetched {len(evidence_pool)} evidence cards for ideation debate.",
        tool="search_kb",
        cost_usd=0.002,
    )

    # 3. Ideator + Gap Analyst + Skeptic debate (M8)
    debate = await _ideate(
        run.profile, req.niche_wish, niches, gaps, evidence_pool, req.max_ideas
    )
    survivors = debate.get("survivors", [])
    dropped = debate.get("dropped", [])
    await _emit_step(
        run,
        "ideation_debate",
        TraceKind.LLM_CALL,
        f"Debate ({debate.get('debate_rounds', 1)} rounds): {len(survivors)} survived, {len(dropped)} dropped by Skeptic.",
        tool="m8_discover",
        cost_usd=0.01,
    )

    # 4. Validate each surviving idea in parallel
    ranked_ideas: list[dict[str, Any]] = []
    for cand in survivors:
        cand_ev = await _search_kb(f"{cand['title']} {cand['niche']}", top_k=6)
        combined_ev = {e.evidence_id: e for e in (cand_ev + evidence_pool)}
        ev_list = list(combined_ev.values())[:8]

        val_out = await _validate_agents(
            cand["title"],
            cand["description"],
            float(cand["estimated_hours"]),
            run.profile,
            ev_list,
        )
        scores = [DimensionScore(**s) for s in val_out["scores"]]
        idea_id = f"idea_{uuid.uuid4().hex[:8]}"
        v_in = VerdictInput(
            idea_id=idea_id,
            idea_title=cand["title"],
            idea_description=cand["description"],
            version=1,
            run_id=run.run_id,
            profile=run.profile,
            scores=scores,
            n_sources=int(val_out["n_sources"]),
            n_platforms=int(val_out["n_platforms"]),
            estimated_hours=float(cand["estimated_hours"]),
            risk_blocker=val_out.get("risk_blocker"),
            duplicate_product=val_out.get("duplicate_product"),
        )
        verdict = await _compute_verdict(v_in)
        _idea_latest_input[idea_id] = (run.user_id, cand["title"], v_in, ev_list)
        await _save_verdict_m2(
            run.user_id,
            cand["title"],
            cand["description"],
            "generated",
            verdict,
            run.profile.profile_version,
        )
        ranked_ideas.append(
            {
                "idea_id": idea_id,
                "title": cand["title"],
                "niche": cand["niche"],
                "description": cand["description"],
                "estimated_hours": cand["estimated_hours"],
                "gap_evidence_ids": cand["gap_evidence_ids"],
                "verdict": verdict.model_dump(),
                "evidence": [e.model_dump() for e in ev_list],
            }
        )

    ranked_ideas.sort(key=lambda x: x["verdict"]["score"], reverse=True)
    await _emit_step(
        run,
        "verdict_engine",
        TraceKind.DECISION,
        f"Validated and ranked {len(ranked_ideas)} surviving ideas via M11.",
        tool="m11_verdict",
        cost_usd=0.005,
    )

    run.status = RunStatus.COMPLETED
    run.result = {
        "mode": "discover",
        "ranked_ideas": ranked_ideas,
        "dropped_ideas": dropped,
        "niches": niches[:6],
    }


def _serialize_run(run: RunState) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "user_id": run.user_id,
        "workflow": run.workflow,
        "status": run.status.value,
        "cost_usd": run.cost_usd,
        "step_count": run.step_count,
        "events": run.events,
        "clarifying_questions": run.clarifying_questions,
        "pending_approval": run.pending_approval,
        "result": run.result,
        "error": run.error,
        "created_at": run.created_at,
    }


@app.post("/discover")
async def start_discover(body: StartDiscoverBody) -> dict[str, Any]:
    run_id = f"run_{uuid.uuid4().hex[:8]}"
    run = RunState(
        run_id=run_id,
        user_id=body.user_id,
        workflow="discover",
        status=RunStatus.RUNNING,
        profile=body.profile,
        request_data=body.request.model_dump(),
    )
    _runs[run_id] = run
    await _execute_discover_pipeline(run)
    return _serialize_run(run)


@app.post("/validate")
async def start_validate(body: StartValidateBody) -> dict[str, Any]:
    run_id = f"run_{uuid.uuid4().hex[:8]}"
    run = RunState(
        run_id=run_id,
        user_id=body.user_id,
        workflow="validate",
        status=RunStatus.RUNNING,
        profile=body.profile,
        request_data=body.request.model_dump(),
    )
    _runs[run_id] = run
    await _execute_validate_pipeline(run)
    return _serialize_run(run)


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    run = _runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return _serialize_run(run)


@app.get("/runs/{run_id}/events")
async def stream_run_events(run_id: str) -> StreamingResponse:
    run = _runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    async def event_gen():
        for ev in run.events:
            yield f"data: {json.dumps(ev)}\n\n"
            await asyncio.sleep(0.01)
        yield f"data: {json.dumps({'type': 'done', 'status': run.status.value, 'cost_usd': run.cost_usd})}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.post("/runs/{run_id}/answer")
async def answer_clarification(run_id: str, body: AnswerClarificationBody) -> dict[str, Any]:
    run = _runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.status != RunStatus.AWAITING_CLARIFICATION:
        raise HTTPException(status_code=409, detail="Run is not awaiting clarification")

    clar = dict(run.request_data.get("clarifications", {}))
    clar.update(body.answers)
    run.request_data["clarifications"] = clar
    if "estimated_hours" in body.answers:
        try:
            run.request_data["estimated_hours"] = float(body.answers["estimated_hours"])
        except ValueError:
            pass
    if "target_user" in body.answers:
        run.request_data["target_user"] = body.answers["target_user"]

    run.clarifying_questions = []
    await _execute_validate_pipeline(run)
    return _serialize_run(run)


@app.post("/runs/{run_id}/approve")
async def approve_step(run_id: str, body: ApprovalRequest) -> dict[str, Any]:
    run = _runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.status != RunStatus.AWAITING_APPROVAL:
        raise HTTPException(status_code=409, detail="Run is not awaiting approval")

    decision = "approved" if body.approved else "declined"
    run.pending_approval = {"action": "deep_search", "decision": decision}
    await _emit_step(
        run,
        "user_approval",
        TraceKind.DECISION,
        f"User {decision} deep search.",
        out={"approved": body.approved},
        cost_usd=0.0,
    )
    if run.workflow == "discover":
        await _execute_discover_pipeline(run, deep_search_approved=body.approved)
    else:
        await _execute_validate_pipeline(run, deep_search_approved=body.approved)
    return _serialize_run(run)


@app.post("/ideas/{idea_id}/challenge", response_model=ChallengeResponse)
async def challenge_idea_claim(idea_id: str, body: ChallengeIdeaBody) -> ChallengeResponse:
    stored = _idea_latest_input.get(idea_id)
    if not stored:
        raise HTTPException(status_code=404, detail="Idea state not found")
    user_id, title, v_in, pool = stored

    c_req = body.challenge
    challenge_started = time.perf_counter()
    if _inprocess_mode():
        from services.critic.main import CheckClaimsRequest, ClaimItem, check_claims

        check_res = check_claims(
            CheckClaimsRequest(
                claims=[ClaimItem(claim_id="user_challenge", text=c_req.claim, evidence_ids=c_req.evidence_ids)],
                evidence_pool=pool,
            )
        )
    else:
        check_res = await _post_json(
            f"{M12_CRITIC_URL}/check",
            {
                "claims": [{"claim_id": "user_challenge", "text": c_req.claim, "evidence_ids": c_req.evidence_ids}],
                "evidence_pool": [e.model_dump() for e in pool],
            },
        )

    item = check_res["results"][0]
    supported = bool(item["supported"])
    if supported:
        if _inprocess_mode():
            from services.verdict.engine import apply_challenge_penalty

            updated = apply_challenge_penalty(v_in, c_req.dimension, accepted_objections=1)
        else:
            res = await _post_json(
                f"{M11_VERDICT_URL}/challenge",
                {
                    "verdict_input": v_in.model_dump(),
                    "dimension": c_req.dimension.value,
                    "accepted_objections": 1,
                },
            )
            updated = VerdictResult(**res)
        # Persist updated scores into stored input
        v_in_new = v_in.model_copy(update={"scores": updated.scores})
        _idea_latest_input[idea_id] = (user_id, title, v_in_new, pool)
        await _save_verdict_m2(
            user_id, title, v_in.idea_description, "own", updated, v_in.profile.profile_version
        )
    else:
        updated = await _compute_verdict(v_in)

    response = ChallengeResponse(
        idea_id=idea_id,
        dimension=c_req.dimension,
        claim=c_req.claim,
        supported=supported,
        reason=item["reason"],
        updated_verdict=updated,
    )
    await _emit_step(
        _runs.get(v_in.run_id) or RunState(
            run_id=v_in.run_id,
            user_id=user_id,
            workflow="validate",
            status=RunStatus.COMPLETED,
            profile=v_in.profile,
            request_data={},
        ),
        "critic_challenge",
        TraceKind.DECISION,
        "Checked a user challenge and recalculated the deterministic verdict.",
        tool="m12_critic",
        inp={"claim": c_req.claim, "evidence_ids": c_req.evidence_ids},
        out=response.model_dump(mode="json"),
        latency_ms=round((time.perf_counter() - challenge_started) * 1000),
    )
    return response


@app.post("/ideas/{idea_id}/whatif", response_model=VerdictResult)
async def run_what_if(idea_id: str, body: WhatIfIdeaBody) -> VerdictResult:
    stored = _idea_latest_input.get(idea_id)
    if not stored:
        raise HTTPException(status_code=404, detail="Idea state not found")
    user_id, title, v_in, pool = stored

    whatif_started = time.perf_counter()
    if _inprocess_mode():
        from services.verdict.engine import apply_what_if

        v_next = apply_what_if(v_in, body.whatif)
    else:
        res = await _post_json(
            f"{M11_VERDICT_URL}/whatif",
            {"verdict_input": v_in.model_dump(), "whatif": body.whatif.model_dump()},
        )
        v_next = VerdictResult(**res)

    v_in_next = v_in.model_copy(update={"version": v_next.version, "scores": v_next.scores})
    _idea_latest_input[idea_id] = (user_id, title, v_in_next, pool)
    await _save_verdict_m2(
        user_id, title, v_in.idea_description, "own", v_next, v_in.profile.profile_version
    )
    await _emit_step(
        _runs.get(v_in.run_id) or RunState(
            run_id=v_in.run_id,
            user_id=user_id,
            workflow="validate",
            status=RunStatus.COMPLETED,
            profile=v_in.profile,
            request_data={},
        ),
        "whatif_engine",
        TraceKind.DECISION,
        "Recalculated the deterministic verdict for a what-if scenario.",
        tool="m11_verdict",
        inp=body.whatif.model_dump(mode="json"),
        out=v_next.model_dump(mode="json"),
        cost_usd=0.0,
        latency_ms=round((time.perf_counter() - whatif_started) * 1000),
    )
    return v_next
