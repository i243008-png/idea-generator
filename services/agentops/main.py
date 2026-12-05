"""M13 AgenticOps service: trace store, JSONL volume + stdout, replay, drift, registry, dashboard."""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field

from schemas.models import TraceRecord, utc_now_iso
from services.common.config import (
    load_all_rubrics,
    load_budgets_config,
    load_prompt_registry,
    load_verdict_config,
)
from services.common.service_app import create_service_app

TRACES_DIR = Path(os.getenv("TRACES_DIR", str(Path(__file__).resolve().parents[2] / "traces")))
TRACES_DIR.mkdir(parents=True, exist_ok=True)
DRIFT_FILE = TRACES_DIR / "drift_reports.jsonl"
RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

app, metrics, logger = create_service_app(
    service_name="agentops",
    title="M13 AgenticOps Monitoring & Evaluation",
    readiness_check=lambda: True,
)

_run_traces: dict[str, list[dict[str, Any]]] = defaultdict(list)
def _read_drift_reports() -> list[dict[str, Any]]:
    if not DRIFT_FILE.exists():
        return []
    reports: list[dict[str, Any]] = []
    for line in DRIFT_FILE.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
            if isinstance(item, dict):
                reports.append(item)
        except json.JSONDecodeError:
            continue
    return reports


_drift_reports = _read_drift_reports()
_verdict_history: list[str] = []
_op_counters: Counter[str] = Counter()


class DriftInput(BaseModel):
    kb_stats: dict[str, Any]
    verdicts: list[str] = Field(default_factory=list)


class EventCounterBody(BaseModel):
    event: str  # fallback | approval_approved | approval_declined | blocked_injection | cache_hit | cache_miss
    count: int = 1
    verdict: str | None = None


@app.post("/trace")
def write_trace(record: TraceRecord) -> dict[str, Any]:
    if not RUN_ID_PATTERN.fullmatch(record.run_id):
        raise HTTPException(status_code=422, detail="Invalid run id format")
    payload = record.model_dump()
    _run_traces[record.run_id].append(payload)
    trace_file = _trace_path(record.run_id)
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


def _trace_path(run_id: str) -> Path:
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise HTTPException(status_code=422, detail="Invalid run id format")
    return TRACES_DIR / f"{run_id}.jsonl"


def _read_trace_file(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            row.setdefault("tokens_basis", "unmeasured")
            row.setdefault("cost_basis", "unmeasured")
            row.setdefault("latency_basis", "unmeasured")
            records.append(row)
    return records


def _load_all_traces() -> dict[str, list[dict[str, Any]]]:
    for path in TRACES_DIR.glob("*.jsonl"):
        run_id = path.stem
        if run_id == DRIFT_FILE.stem or not RUN_ID_PATTERN.fullmatch(run_id):
            continue
        try:
            _run_traces[run_id] = _read_trace_file(path)
        except (OSError, json.JSONDecodeError):
            continue
    return _run_traces


@app.get("/runs/{run_id}/trace")
def get_run_trace(run_id: str) -> dict[str, Any]:
    records = _run_traces.get(run_id)
    if records is None or len(records) == 0:
        trace_file = _trace_path(run_id)
        if trace_file.exists():
            records = _read_trace_file(trace_file)
            _run_traces[run_id] = records
    if not records:
        raise HTTPException(status_code=404, detail="Trace not found")

    cost_records = [r for r in records if r.get("cost_basis") in {"estimated", "measured"}]
    latency_records = [r for r in records if r.get("latency_basis") == "measured"]
    token_records = [r for r in records if r.get("tokens_basis") == "measured"]
    total_cost = round(sum(float(r.get("cost_usd", 0.0)) for r in cost_records), 6)
    total_latency = sum(int(r.get("latency_ms") or 0) for r in latency_records)
    total_tokens = sum(
        int(r.get("tokens_in", 0)) + int(r.get("tokens_out", 0)) for r in token_records
    )
    return {
        "run_id": run_id,
        "step_count": len(records),
        "total_cost_usd": total_cost,
        "total_latency_ms": total_latency,
        "total_tokens": total_tokens,
        "cost_measurement": "estimated_or_measured" if cost_records else "unmeasured",
        "latency_measurement": "measured" if latency_records else "unmeasured",
        "token_measurement": "measured" if token_records else "unmeasured",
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
        "prompt_version": load_prompt_registry()["prompt_version"],
        "prompt_registry": load_prompt_registry()["prompt_registry"],
        "prompt_templates": load_prompt_registry()["prompt_templates"],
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

    # Compare the full verdict distribution using total variation distance.
    prev = _drift_reports[-1] if _drift_reports else None
    shift_threshold = float(os.getenv("AGENTOPS_VERDICT_SHIFT_THRESHOLD", "0.25"))
    previous_dist = prev.get("verdict_distribution", {}) if prev else {}
    shift_distance: float | None = None
    if previous_dist and v_dist:
        previous_total = max(1, sum(previous_dist.values()))
        current_total = max(1, sum(v_dist.values()))
        labels = set(previous_dist) | set(v_dist)
        shift_distance = round(
            0.5
            * sum(
                abs(previous_dist.get(label, 0) / previous_total - v_dist.get(label, 0) / current_total)
                for label in labels
            ),
            4,
        )
    shift_alert = shift_distance is not None and shift_distance > shift_threshold

    fetched_at = stats.get("latest_fetched_at") or stats.get("latest_ingested_at")
    freshness: dict[str, Any] = {"latest_fetched_at": fetched_at, "age_hours": None, "status": "unknown"}
    if fetched_at:
        try:
            fetched = datetime.fromisoformat(str(fetched_at).replace("Z", "+00:00"))
            if fetched.tzinfo is None:
                fetched = fetched.replace(tzinfo=UTC)
            age_hours = max(0.0, (datetime.now(UTC) - fetched.astimezone(UTC)).total_seconds() / 3600)
            max_age_hours = float(os.getenv("AGENTOPS_MAX_DATA_AGE_HOURS", "168"))
            freshness = {
                "latest_fetched_at": fetched_at,
                "age_hours": round(age_hours, 2),
                "max_age_hours": max_age_hours,
                "status": "stale" if age_hours > max_age_hours else "fresh",
            }
        except (TypeError, ValueError):
            freshness["status"] = "invalid_timestamp"

    report = {
        "report_id": f"drift_{len(_drift_reports) + 1}",
        "generated_at": utc_now_iso(),
        "total_cards": total,
        "source_count": len(sources),
        "sources": sources,
        "niche_coverage_count": len(niches),
        "niches": niches,
        "latest_published_at": stats.get("latest_published_at"),
        "freshness": freshness,
        "verdict_distribution": v_dist,
        "previous_verdict_distribution": previous_dist,
        "verdict_shift_distance": shift_distance,
        "verdict_shift_threshold": shift_threshold,
        "verdict_shift_alert": shift_alert,
        "status": "warning"
        if shift_alert or freshness["status"] in {"stale", "invalid_timestamp"}
        else "freshness_unknown"
        if freshness["status"] == "unknown"
        else "healthy",
    }
    _drift_reports.append(report)
    with DRIFT_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(report) + "\n")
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
    runs = _load_all_traces()
    all_records = [r for recs in runs.values() for r in recs]
    by_agent_lat: dict[str, list[int]] = defaultdict(list)
    cost_records = [r for r in all_records if r.get("cost_basis") in {"estimated", "measured"}]
    total_cost = 0.0
    for r in all_records:
        if r.get("latency_basis") == "measured" and r.get("latency_ms") is not None:
            by_agent_lat[r["agent"]].append(int(r["latency_ms"]))
    total_cost = sum(float(r.get("cost_usd", 0.0)) for r in cost_records)

    n_runs = max(1, len(runs))
    hits = _op_counters["cache_hit"]
    misses = _op_counters["cache_miss"]
    hit_rate = round(hits / max(1, hits + misses), 3)

    return {
        "total_runs": len(runs),
        "total_trace_steps": len(all_records),
        "avg_cost_per_verdict_usd": round(total_cost / n_runs, 6) if cost_records else None,
        "cost_measurement": "estimated_or_measured" if cost_records else "unmeasured",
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
