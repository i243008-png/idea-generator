"""Canonical JSON / Pydantic schemas shared across modules M1-M13."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class IdeaStage(str, Enum):
    LAUNCHED = "launched"
    SEED = "seed"
    GROWTH = "growth"
    IDEA = "idea"
    UNKNOWN = "unknown"


class ComputeTier(str, Enum):
    LAPTOP = "laptop"
    FREE_GPU = "free_gpu"
    PAID = "paid"


class GoalType(str, Enum):
    STARTUP = "startup"
    PORTFOLIO = "portfolio"
    COURSE_PROJECT = "course_project"


class DimensionName(str, Enum):
    DEMAND_PAIN = "demand_pain"
    COMPETITION = "competition"
    DIFFERENTIATION = "differentiation"
    FEASIBILITY = "feasibility"
    RISK = "risk"
    LEARNING = "learning"


class VerdictLabel(str, Enum):
    GO = "GO"
    PIVOT = "PIVOT"
    NO_GO = "NO-GO"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class StabilityLabel(str, Enum):
    STABLE = "STABLE"
    BORDERLINE = "BORDERLINE"


class GateStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"


class TraceKind(str, Enum):
    TOOL_CALL = "tool_call"
    LLM_CALL = "llm_call"
    DECISION = "decision"


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    AWAITING_CLARIFICATION = "awaiting_clarification"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class IdeaCard(BaseModel):
    """Idea card stored in M6 Knowledge Base."""

    id: str
    name: str
    summary: str
    problem: str = ""
    customer: str = ""
    niche_tags: list[str] = Field(default_factory=list)
    stage: IdeaStage = IdeaStage.UNKNOWN
    funding_usd: int | None = None
    source: str
    url: str
    published_at: str
    fetched_at: str = Field(default_factory=utc_now_iso)
    text: str


class StudentProfile(BaseModel):
    """Student profile stored in M2."""

    user_id: str
    skills: list[str] = Field(default_factory=list)
    hours_per_week: float = Field(ge=1, le=120)
    weeks_available: int = Field(ge=1, le=104)
    team_size: int = Field(ge=1, le=20)
    compute: ComputeTier = ComputeTier.LAPTOP
    goal: GoalType = GoalType.PORTFOLIO
    interests: list[str] = Field(default_factory=list)
    profile_version: int = 1

    @property
    def total_available_hours(self) -> float:
        return self.hours_per_week * self.weeks_available * self.team_size


class EvidenceItem(BaseModel):
    """Evidence snippet retrieved from M6."""

    evidence_id: str
    card_id: str
    quote: str
    source: str
    url: str
    retrieved_at: str = Field(default_factory=utc_now_iso)
    niche_tags: list[str] = Field(default_factory=list)
    published_at: str | None = None
    relevance_score: float = 0.0


class DimensionScore(BaseModel):
    """Score produced by M9 validators using M10 scoring model."""

    dimension: DimensionName
    score: float = Field(ge=0.0, le=5.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: list[str] = Field(default_factory=list)
    features: dict[str, float] = Field(default_factory=dict)
    reason: str
    rubric_version: str
    model: str
    abstained: bool = False

    @field_validator("score")
    @classmethod
    def round_score(cls, v: float) -> float:
        return round(float(v), 2)

    @field_validator("confidence")
    @classmethod
    def round_conf(cls, v: float) -> float:
        return round(float(v), 2)


class GatesResult(BaseModel):
    evidence: GateStatus
    feasibility: GateStatus
    risk: GateStatus
    duplicate: GateStatus
    reasons: dict[str, str] = Field(default_factory=dict)


class WhatIfOption(BaseModel):
    change: str
    dimension: DimensionName
    target_score: float
    new_score: float
    new_verdict: VerdictLabel
    new_stability: StabilityLabel


class SensitivityResult(BaseModel):
    runs: int
    flipped: int
    flips_detail: list[str] = Field(default_factory=list)


class VerdictInput(BaseModel):
    """Input to M11 Verdict Engine POST /verdict."""

    idea_id: str
    idea_title: str = ""
    idea_description: str = ""
    version: int = 1
    run_id: str
    profile: StudentProfile
    scores: list[DimensionScore]
    n_sources: int = Field(ge=0)
    n_platforms: int = Field(ge=0)
    estimated_hours: float = Field(ge=0.0)
    risk_blocker: str | None = None
    duplicate_product: str | None = None
    weights_override: dict[str, float] | None = None
    thresholds_override: dict[str, float] | None = None


class VerdictResult(BaseModel):
    """Deterministic verdict JSON output from M11."""

    idea_id: str
    version: int
    run_id: str
    verdict: VerdictLabel
    stability: StabilityLabel
    score: float
    confidence: float
    gates: GatesResult
    weights: dict[str, float]
    thresholds: dict[str, float]
    scores: list[DimensionScore]
    weakest_dimension: str | None = None
    what_would_make_go: list[WhatIfOption] = Field(default_factory=list)
    sensitivity: SensitivityResult
    missing_evidence: list[str] = Field(default_factory=list)
    versions: dict[str, str] = Field(default_factory=dict)


class TraceRecord(BaseModel):
    """Trace record written to M13 for every agent/tool/decision step."""

    run_id: str
    step_id: int
    parent_step: int | None = None
    agent: str
    kind: TraceKind
    tool: str | None = None
    input: Any = ""
    output: Any = ""
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_basis: str = "unmeasured"
    cost_usd: float = 0.0
    cost_basis: str = "unmeasured"
    latency_ms: int | None = None
    latency_basis: str = "unmeasured"
    retries: int = 0
    model: str | None = None
    prompt_version: str | None = None
    rubric_version: str | None = None
    engine_version: str | None = None
    cache_hit: bool = False
    error: str | None = None
    ts: str = Field(default_factory=utc_now_iso)


class DiscoverRequest(BaseModel):
    niche_wish: str = ""
    max_ideas: int = Field(default=5, ge=1, le=10)
    deep_search: bool = False


class ValidateRequest(BaseModel):
    idea_id: str | None = None
    title: str
    description: str
    target_user: str = ""
    estimated_hours: float | None = None
    clarifications: dict[str, str] = Field(default_factory=dict)
    deep_search: bool = False


class ScoreRequest(BaseModel):
    dimension: DimensionName
    idea_title: str
    idea_description: str
    profile: StudentProfile
    evidence: list[EvidenceItem]
    features: dict[str, float] = Field(default_factory=dict)
    rubric_version: str | None = None


class ApprovalRequest(BaseModel):
    approved: bool
    reason: str = ""


class ApprovalResponse(BaseModel):
    run_id: str
    approved: bool
    status: RunStatus


class ChallengeRequest(BaseModel):
    dimension: DimensionName
    claim: str
    evidence_ids: list[str] = Field(default_factory=list)


class ChallengeResponse(BaseModel):
    idea_id: str
    dimension: DimensionName
    claim: str
    supported: bool
    reason: str
    updated_verdict: VerdictResult


class WhatIfRequest(BaseModel):
    dimension: DimensionName
    change: str
    target_score: float = Field(ge=0.0, le=5.0)
