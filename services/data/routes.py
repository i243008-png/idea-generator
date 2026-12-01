"""M2 Routes: Layered FastAPI endpoints for users, profiles, ideas, versions, cache."""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, field_validator

from schemas.models import StudentProfile, VerdictResult
from services.common.service_app import create_service_app
from services.data.repositories import CacheRepository, DataRepository
from services.data.services import DataService

repo = DataRepository()
cache = CacheRepository()
svc = DataService(repo, cache)

app, metrics, logger = create_service_app(
    service_name="data-service",
    title="M2 Profile, Session and Cache Service",
    readiness_check=lambda: True,
)


class AuthPayload(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        val = v.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", val):
            raise ValueError("Invalid email address")
        return val


class SaveVerdictPayload(BaseModel):
    user_id: str
    title: str
    description: str
    source: str = "own"
    verdict: VerdictResult
    profile_version: int = 1
    rubric_version: str = "r3"


class RetrievalCacheBody(BaseModel):
    query: str
    filters: dict[str, Any] = {}
    rubric_version: str = "r3"
    items: Any = None


class ApprovalLogBody(BaseModel):
    run_id: str
    action: str
    decision: str


class TraceIndexBody(BaseModel):
    run_id: str
    user_id: str
    workflow: str
    cost: float
    latency: int
    status: str


@app.post("/users/register")
def register(body: AuthPayload) -> dict[str, Any]:
    try:
        return svc.register_user(body.email, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/users/verify")
def verify_user(body: AuthPayload) -> dict[str, Any]:
    user = svc.authenticate_user(body.email, body.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    return user


@app.get("/profiles/{user_id}", response_model=StudentProfile)
def get_profile(user_id: str) -> StudentProfile:
    prof = svc.get_profile(user_id)
    if not prof:
        raise HTTPException(status_code=404, detail="Profile not found")
    return prof


@app.put("/profiles/{user_id}", response_model=StudentProfile)
def update_profile(user_id: str, profile: StudentProfile) -> StudentProfile:
    if profile.user_id != user_id:
        profile = profile.model_copy(update={"user_id": user_id})
    return svc.update_profile(profile)


@app.post("/verdicts")
def save_verdict(body: SaveVerdictPayload) -> dict[str, Any]:
    return svc.save_verdict(
        user_id=body.user_id,
        title=body.title,
        description=body.description,
        source=body.source,
        verdict=body.verdict,
        profile_version=body.profile_version,
        rubric_version=body.rubric_version,
    )


@app.get("/cache/verdict")
def get_cached_verdict(
    idea_id: str,
    version: int,
    profile_version: int,
    rubric_version: str,
) -> dict[str, Any]:
    data, hit = svc.get_cached_verdict(idea_id, version, profile_version, rubric_version)
    metrics.inc("verdict_cache_hit_total" if hit else "verdict_cache_miss_total")
    return {"cache_hit": hit, "backend": cache.backend_name, "verdict": data}


@app.post("/cache/retrieval/get")
def get_cached_retrieval(body: RetrievalCacheBody) -> dict[str, Any]:
    data, hit = svc.get_cached_retrieval(body.query, body.filters, body.rubric_version)
    metrics.inc("retrieval_cache_hit_total" if hit else "retrieval_cache_miss_total")
    return {"cache_hit": hit, "backend": cache.backend_name, "items": data}


@app.post("/cache/retrieval/set")
def set_cached_retrieval(body: RetrievalCacheBody) -> dict[str, str]:
    svc.set_cached_retrieval(body.query, body.filters, body.rubric_version, body.items)
    return {"status": "cached"}


@app.get("/ideas/{user_id}")
def list_ideas(user_id: str) -> dict[str, Any]:
    return {"ideas": svc.list_ideas(user_id)}


@app.get("/ideas/{idea_id}/versions")
def get_versions(idea_id: str) -> dict[str, Any]:
    res = svc.get_idea_versions(idea_id)
    if not res:
        raise HTTPException(status_code=404, detail="Idea not found")
    return res


@app.get("/compare")
def compare(idea_1: str, idea_2: str) -> dict[str, Any]:
    res = svc.compare_ideas(idea_1, idea_2)
    if not res:
        raise HTTPException(status_code=404, detail="One or both ideas not found")
    return res


@app.post("/approvals")
def record_approval(body: ApprovalLogBody) -> dict[str, str]:
    repo.save_approval(body.run_id, body.action, body.decision)
    return {"status": "recorded"}


@app.post("/traces_index")
def record_trace_index(body: TraceIndexBody) -> dict[str, str]:
    repo.save_trace_index(
        body.run_id, body.user_id, body.workflow, body.cost, body.latency, body.status
    )
    return {"status": "recorded"}
