"""M1 API Gateway FastAPI application."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from collections import defaultdict, deque
from typing import Any

import httpx
from fastapi import Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from schemas.models import (
    ApprovalRequest,
    ChallengeRequest,
    DiscoverRequest,
    StudentProfile,
    ValidateRequest,
    WhatIfRequest,
)
from services.common.service_app import create_service_app

JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-in-k8s")
JWT_ALG = "HS256"
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MINUTE", "120"))

M2_DATA_URL = os.getenv("M2_DATA_URL", "http://data-service:8000").rstrip("/")
M3_ORCHESTRATOR_URL = os.getenv("M3_ORCHESTRATOR_URL", "http://orchestrator:8000").rstrip("/")
M13_AGENTICOPS_URL = os.getenv("M13_AGENTICOPS_URL", "http://agentops:8000").rstrip("/")

app, metrics, logger = create_service_app(
    service_name="gateway",
    title="M1 Public API Gateway",
    readiness_check=lambda: True,
)

security = HTTPBearer(auto_error=False)
_rate_hits: dict[str, deque[float]] = defaultdict(deque)


def _inprocess_mode() -> bool:
    return os.getenv("GATEWAY_INPROCESS", "0") == "1"


def _check_rate_limit(client_ip: str) -> None:
    now = time.time()
    q = _rate_hits[client_ip]
    while q and now - q[0] > 60.0:
        q.popleft()
    if len(q) >= RATE_LIMIT_PER_MIN:
        metrics.inc("rate_limit_blocked_total")
        raise HTTPException(status_code=429, detail="Rate limit exceeded")
    q.append(now)


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(val: str) -> bytes:
    pad = "=" * (-len(val) % 4)
    return base64.urlsafe_b64decode(val + pad)


def _create_token(user_id: str, email: str) -> str:
    header = _b64u_encode(json.dumps({"alg": JWT_ALG, "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64u_encode(
        json.dumps(
            {"sub": user_id, "email": email, "iat": int(time.time()), "exp": int(time.time()) + 86400},
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64u_encode(hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def _decode_token(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed JWT")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = _b64u_encode(
        hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    )
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise ValueError("Invalid signature")
    payload = json.loads(_b64u_decode(payload_b64))
    if int(payload.get("exp", 0)) < int(time.time()):
        raise ValueError("Token expired")
    return dict(payload)


def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(security),
) -> dict[str, str]:
    _check_rate_limit(request.client.host if request.client else "unknown")
    if not creds:
        raise HTTPException(status_code=401, detail="Missing bearer token")
    try:
        decoded = _decode_token(creds.credentials)
        return {"user_id": str(decoded["sub"]), "email": str(decoded["email"])}
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc


class AuthBody(BaseModel):
    email: str = Field(min_length=4, max_length=120)
    password: str = Field(min_length=4, max_length=128)


class AnswerBody(BaseModel):
    answers: dict[str, str]


async def _m2_request(method: str, path: str, json_body: Any = None, params: Any = None) -> dict[str, Any]:
    if _inprocess_mode():
        os.environ["DISABLE_EXTERNAL_STORES"] = "1"
        from fastapi.testclient import TestClient

        from services.data.routes import app as data_app

        with TestClient(data_app) as tc:
            resp = tc.request(method, path, json=json_body, params=params)
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "M2 error"))
            return dict(resp.json())

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.request(method, f"{M2_DATA_URL}{path}", json=json_body, params=params)
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "M2 error"))
        return dict(resp.json())


async def _m3_request(method: str, path: str, json_body: Any = None) -> dict[str, Any]:
    if _inprocess_mode():
        os.environ["ORCHESTRATOR_INPROCESS"] = "1"
        os.environ["DISABLE_EXTERNAL_STORES"] = "1"
        from fastapi.testclient import TestClient

        from services.orchestrator.main import app as orch_app

        with TestClient(orch_app) as tc:
            resp = tc.request(method, path, json=json_body)
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "M3 error"))
            return dict(resp.json())

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.request(method, f"{M3_ORCHESTRATOR_URL}{path}", json=json_body)
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "M3 error"))
        return dict(resp.json())


async def _m13_get(path: str) -> dict[str, Any]:
    if _inprocess_mode():
        from fastapi.testclient import TestClient

        from services.agentops.main import app as ops_app

        with TestClient(ops_app) as tc:
            resp = tc.get(path)
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail="M13 error")
            return dict(resp.json())

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{M13_AGENTICOPS_URL}{path}")
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail="M13 error")
        return dict(resp.json())


@app.post("/auth/register")
async def register(body: AuthBody, request: Request) -> dict[str, Any]:
    _check_rate_limit(request.client.host if request.client else "unknown")
    user = await _m2_request("POST", "/users/register", json_body=body.model_dump())
    token = _create_token(user["id"], user["email"])
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.post("/auth/login")
async def login(body: AuthBody, request: Request) -> dict[str, Any]:
    _check_rate_limit(request.client.host if request.client else "unknown")
    user = await _m2_request("POST", "/users/verify", json_body=body.model_dump())
    token = _create_token(user["id"], user["email"])
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.get("/profile")
async def get_profile(user: dict[str, str] = Depends(get_current_user)) -> dict[str, Any]:
    return await _m2_request("GET", f"/profiles/{user['user_id']}")


@app.put("/profile")
async def update_profile(
    profile: StudentProfile,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    updated = profile.model_copy(update={"user_id": user["user_id"]})
    return await _m2_request("PUT", f"/profiles/{user['user_id']}", json_body=updated.model_dump())


@app.post("/discover")
async def start_discover(
    req: DiscoverRequest,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    metrics.inc("discover_requests_total")
    profile = await _m2_request("GET", f"/profiles/{user['user_id']}")
    return await _m3_request(
        "POST",
        "/discover",
        json_body={"user_id": user["user_id"], "profile": profile, "request": req.model_dump()},
    )


@app.post("/validate")
async def start_validate(
    req: ValidateRequest,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    metrics.inc("validate_requests_total")
    profile = await _m2_request("GET", f"/profiles/{user['user_id']}")
    return await _m3_request(
        "POST",
        "/validate",
        json_body={"user_id": user["user_id"], "profile": profile, "request": req.model_dump()},
    )


@app.get("/runs/{run_id}")
async def get_run(run_id: str, user: dict[str, str] = Depends(get_current_user)) -> dict[str, Any]:
    return await _m3_request("GET", f"/runs/{run_id}")


@app.get("/runs/{run_id}/events")
async def get_run_events(run_id: str) -> StreamingResponse:
    if _inprocess_mode():
        from services.orchestrator.main import stream_run_events

        return await stream_run_events(run_id)

    async def proxy_sse():
        async with httpx.AsyncClient(timeout=30.0) as client:
            async with client.stream("GET", f"{M3_ORCHESTRATOR_URL}/runs/{run_id}/events") as r:
                async for line in r.aiter_lines():
                    yield f"{line}\n"

    return StreamingResponse(proxy_sse(), media_type="text/event-stream")


@app.post("/runs/{run_id}/answer")
async def answer_run(
    run_id: str,
    body: AnswerBody,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    return await _m3_request("POST", f"/runs/{run_id}/answer", json_body=body.model_dump())


@app.post("/runs/{run_id}/approve")
async def approve_run(
    run_id: str,
    body: ApprovalRequest,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    return await _m3_request("POST", f"/runs/{run_id}/approve", json_body=body.model_dump())


@app.post("/ideas/{idea_id}/challenge")
async def challenge_idea(
    idea_id: str,
    body: ChallengeRequest,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    return await _m3_request(
        "POST",
        f"/ideas/{idea_id}/challenge",
        json_body={"user_id": user["user_id"], "challenge": body.model_dump()},
    )


@app.post("/ideas/{idea_id}/whatif")
async def whatif_idea(
    idea_id: str,
    body: WhatIfRequest,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    return await _m3_request(
        "POST",
        f"/ideas/{idea_id}/whatif",
        json_body={"user_id": user["user_id"], "whatif": body.model_dump()},
    )


@app.get("/ideas")
async def list_ideas(user: dict[str, str] = Depends(get_current_user)) -> dict[str, Any]:
    return await _m2_request("GET", f"/ideas/{user['user_id']}")


@app.get("/ideas/{idea_id}/versions")
async def idea_versions(
    idea_id: str,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    return await _m2_request("GET", f"/ideas/{idea_id}/versions")


@app.get("/compare")
async def compare_ideas(
    idea_1: str,
    idea_2: str,
    user: dict[str, str] = Depends(get_current_user),
) -> dict[str, Any]:
    return await _m2_request("GET", "/compare", params={"idea_1": idea_1, "idea_2": idea_2})


@app.get("/agentops/dashboard")
async def agentops_dashboard(user: dict[str, str] = Depends(get_current_user)) -> dict[str, Any]:
    return await _m13_get("/dashboard")


@app.get("/agentops/drift")
async def agentops_drift(user: dict[str, str] = Depends(get_current_user)) -> dict[str, Any]:
    return await _m13_get("/drift/latest")


@app.get("/runs/{run_id}/trace")
async def run_trace(run_id: str, user: dict[str, str] = Depends(get_current_user)) -> dict[str, Any]:
    return await _m13_get(f"/runs/{run_id}/trace")
