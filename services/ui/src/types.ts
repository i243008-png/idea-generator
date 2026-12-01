export interface StudentProfile {
  user_id: string;
  skills: string[];
  hours_per_week: number;
  weeks_available: number;
  team_size: number;
  compute: "laptop" | "free_gpu" | "paid";
  goal: "startup" | "portfolio" | "course_project";
  interests: string[];
  profile_version: number;
}

export interface EvidenceItem {
  evidence_id: string;
  card_id: string;
  quote: string;
  source: string;
  url: string;
  retrieved_at?: string;
}

export interface DimensionScore {
  dimension: string;
  score: number;
  confidence: number;
  evidence_ids: string[];
  features: Record<string, number>;
  reason: string;
  rubric_version: string;
  model: string;
  abstained?: boolean;
}

export interface WhatIfOption {
  change: string;
  dimension: string;
  target_score: number;
  new_score: number;
  new_verdict: string;
  new_stability: string;
}

export interface VerdictResult {
  idea_id: string;
  version: number;
  run_id: string;
  verdict: "GO" | "PIVOT" | "NO-GO" | "INSUFFICIENT_EVIDENCE";
  stability: "STABLE" | "BORDERLINE";
  score: number;
  confidence: number;
  gates: {
    evidence: "pass" | "fail";
    feasibility: "pass" | "fail";
    risk: "pass" | "fail";
    duplicate: "pass" | "fail";
    reasons: Record<string, string>;
  };
  weights: Record<string, number>;
  thresholds: { T_go: number; T_no: number; floor: number };
  scores: DimensionScore[];
  weakest_dimension?: string;
  what_would_make_go: WhatIfOption[];
  sensitivity: { runs: number; flipped: number; flips_detail: string[] };
  missing_evidence: string[];
  versions: Record<string, string>;
}

export interface RunEvent {
  step_id: number;
  agent: string;
  kind: string;
  tool?: string;
  message: string;
  cost_usd: number;
  cache_hit?: boolean;
  ts: string;
}

export interface RunResponse {
  run_id: string;
  workflow: string;
  status: string;
  cost_usd: number;
  step_count: number;
  events: RunEvent[];
  clarifying_questions: { key: string; question: string; why: string }[];
  pending_approval?: { action: string; estimated_cost_usd: number; reason: string } | null;
  result?: any;
  error?: string | null;
}
