"""M13 AgenticOps service: trace store, JSONL volume + stdout, replay, drift, registry, dashboard."""

from __future__ import annotations

import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel

from schemas.models import TraceRecord, utc_now_iso
from services.common.config import load_all_rubrics, load_budgets_config, load_verdict_config
from services.common.service_app import create_service_app

TRACES_DIR = Path(os.getenv("TRACES_DIR", str(Path(__file__).resolve().parents[2] / "traces")))
TRACES_DIR.mkdir(parents=True, exist_ok=True)

app, metrics, logger = create_service_app(
    service_name="agentops",
    title="M13 AgenticOps Monitoring & Evaluation",
    readiness_check=lambda: True,
)

_run_traces: dict[str, list[dict[str, Any]]] = defaultdict(list)
_drift_reports: list[dict[str, Any]] = []
_verdict_history: list[str] = []
_op_counters: Counter[str] = Counter()


class DriftInput(BaseModel):
    kb_stats: dict[str, Any]
    verdicts: list[str] = []


class EventCounterBody(BaseModel):
    event: str  # fallback | approval_approved | approval_declined | blocked_injection | cache_hit | cache_miss
    count: int = 1
    verdict: str | None = None


@app.post("/trace")
def write_trace(record: TraceRecord) -> dict[str, Any]:
    payload = record.model_dump()
    _run_traces[record.run_id].append(payload)
    trace_file = TRACES_DIR / f"{record.run_id}.jsonl"
    with trace_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload) + "\n")
    # Emit structured JSON line to stdout as required by Guide Figure 3
    logger.info(json.dumps(payload))
    metrics.inc("trace_records_total")
    if record.cache_hit:
        _op_counters["cache_hit"] += 1
    elif record.kind.value == "tool_call":
        _op_counters["cache_miss"] += 1
    return {"status": "recorded", "run_id": record.run_id, "step_id": record.step_id}


@app.get("/runs/{run_id}/trace")
def get_run_trace(run_id: str) -> dict[str, Any]:
    records = _run_traces.get(run_id)
    if records is None or len(records) == 0:
        trace_file = TRACES_DIR / f"{run_id}.jsonl"
        if trace_file.exists():
            records = [
                json.loads(line)
                for line in trace_file.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            _run_traces[run_id] = records
    if not records:
        raise HTTPException(status_code=404, detail="Trace not found")

    total_cost = round(sum(float(r.get("cost_usd", 0.0)) for r in records), 6)
    total_latency = sum(int(r.get("latency_ms", 0)) for r in records)
    total_tokens = sum(int(r.get("tokens_in", 0)) + int(r.get("tokens_out", 0)) for r in records)
    return {
        "run_id": run_id,
        "step_count": len(records),
        "total_cost_usd": total_cost,
        "total_latency_ms": total_latency,
        "total_tokens": total_tokens,
        "records": records,
    }


@app.post("/runs/{run_id}/replay")
def replay_run(run_id: str) -> dict[str, Any]:
    """Deterministically replay a stored run using recorded tool outputs (zero LLM/network calls)."""
    trace_bundle = get_run_trace(run_id)
    replayed_steps = []
    for rec in trace_bundle["records"]:
        replayed_steps.append(
            {
                "step_id": rec["step_id"],
                "agent": rec["agent"],
                "kind": rec["kind"],
                "tool": rec.get("tool"),
                "recorded_output": rec.get("output"),
                "replay_cost_usd": 0.0,
            }
        )
    metrics.inc("replays_executed_total")
    return {
        "run_id": run_id,
        "mode": "offline_replay",
        "original_cost_usd": trace_bundle["total_cost_usd"],
        "replay_cost_usd": 0.0,
        "steps": replayed_steps,
    }


@app.post("/events")
def record_event(body: EventCounterBody) -> dict[str, Any]:
    _op_counters[body.event] += body.count
    metrics.inc(f"event_{body.event}_total", body.count)
    if body.verdict:
        _verdict_history.append(body.verdict)
    return {"status": "ok", "counters": dict(_op_counters)}


@app.get("/registry")
def get_registry() -> dict[str, Any]:
    """Versioned prompt, rubric, and verdict config registry."""
    rubrics = load_all_rubrics()
    v_cfg = load_verdict_config()
    b_cfg = load_budgets_config()
    return {
        "engine_version": v_cfg["engine_version"],
        "rubrics_version": v_cfg["rubrics_version"],
        "profile_weights_version": v_cfg["profile_weights_version"],
        "rubrics": {k: {"version": v["version"], "features": v["features"]} for k, v in rubrics.items()},
        "budgets": b_cfg["budgets"],
    }


@app.post("/drift/report")
def compute_drift_report(body: DriftInput) -> dict[str, Any]:
    stats = body.kb_stats
    niches = stats.get("niches", {})
    sources = stats.get("sources", {})
    total = int(stats.get("total_cards", 0))
    verdicts = body.verdicts or _verdict_history
    v_dist = dict(Counter(verdicts))

    # Compare verdict distribution against previous drift baseline if available
    prev = _drift_reports[-1] if _drift_reports else None
    shift_alert = False
    if prev and prev.get("verdict_distribution") and v_dist:
        prev_go = prev["verdict_distribution"].get("GO", 0) / max(1, sum(prev["verdict_distribution"].values()))
        curr_go = v_dist.get("GO", 0) / max(1, sum(v_dist.values()))
        shift_alert = abs(curr_go - prev_go) > 0.25

    report = {
        "report_id": f"drift_{len(_drift_reports) + 1}",
        "generated_at": utc_now_iso(),
        "total_cards": total,
        "source_count": len(sources),
        "sources": sources,
        "niche_coverage_count": len(niches),
        "niches": niches,
        "latest_published_at": stats.get("latest_published_at"),
        "verdict_distribution": v_dist,
        "verdict_shift_alert": shift_alert,
        "status": "warning" if shift_alert or total < 1500 else "healthy",
    }
    _drift_reports.append(report)
    return report


@app.get("/drift/latest")
def get_latest_drift() -> dict[str, Any]:
    if not _drift_reports:
        return {
            "report_id": "drift_0",
            "generated_at": utc_now_iso(),
            "total_cards": 0,
            "verdict_distribution": dict(Counter(_verdict_history)),
            "status": "no_ingestion_reported_yet",
        }
    return _drift_reports[-1]


@app.get("/dashboard")
def get_dashboard() -> dict[str, Any]:
    all_records = [r for recs in _run_traces.values() for r in recs]
    by_agent_lat: dict[str, list[int]] = defaultdict(list)
    total_cost = 0.0
    for r in all_records:
        by_agent_lat[r["agent"]].append(int(r.get("latency_ms", 0)))
        total_cost += float(r.get("cost_usd", 0.0))

    n_runs = max(1, len(_run_traces))
    hits = _op_counters["cache_hit"]
    misses = _op_counters["cache_miss"]
    hit_rate = round(hits / max(1, hits + misses), 3)

    return {
        "total_runs": len(_run_traces),
        "total_trace_steps": len(all_records),
        "avg_cost_per_verdict_usd": round(total_cost / n_runs, 6),
        "latency_per_agent_ms": {
            ag: round(sum(vals) / len(vals), 1) for ag, vals in by_agent_lat.items()
        },
        "cache_hit_rate": hit_rate,
        "fallbacks": _op_counters["fallback"],
        "approvals": {
            "approved": _op_counters["approval_approved"],
            "declined": _op_counters["approval_declined"],
        },
        "blocked_injections": _op_counters["blocked_injection"],
        "verdict_distribution": dict(Counter(_verdict_history)),
        "latest_drift": get_latest_drift(),
    }
