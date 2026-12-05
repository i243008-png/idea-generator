import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { VerdictCard } from "../components/VerdictCard";
import { VerdictResult } from "../types";

const baseVerdict: VerdictResult = {
  idea_id: "idea_ui_1",
  version: 1,
  run_id: "run_ui_1",
  verdict: "GO",
  stability: "BORDERLINE",
  score: 70.5,
  confidence: 0.78,
  gates: {
    evidence: "pass",
    feasibility: "pass",
    risk: "pass",
    duplicate: "pass",
    reasons: {
      evidence: "Passed (5 sources)",
      feasibility: "Passed (100h fits)",
      risk: "No blocker",
      duplicate: "No duplicate",
    },
  },
  weights: {
    demand_pain: 15,
    competition: 15,
    differentiation: 15,
    feasibility: 25,
    risk: 10,
    learning: 20,
  },
  thresholds: { T_go: 70, T_no: 50, floor: 1.5 },
  scores: [
    {
      dimension: "demand_pain",
      score: 3.5,
      confidence: 0.8,
      evidence_ids: ["card_1#c0"],
      features: { n_sources: 5 },
      reason: "Strong developer demand",
      rubric_version: "demand_pain@v3",
      model: "scorer-lora@v2",
    },
    {
      dimension: "competition",
      score: 2.0,
      confidence: 0.7,
      evidence_ids: ["card_2#c0"],
      features: {},
      reason: "Several competitors",
      rubric_version: "competition@v3",
      model: "scorer-lora@v2",
    },
  ],
  what_would_make_go: [
    {
      change: "Narrow to underserved segment",
      dimension: "competition",
      target_score: 3.0,
      new_score: 73.5,
      new_verdict: "GO",
      new_stability: "STABLE",
    },
  ],
  sensitivity: { runs: 14, flipped: 2, flips_detail: ["Weight feasibility -20% flips GO to PIVOT"] },
  missing_evidence: [],
  versions: { engine: "m11@v1", rubrics: "r3", profile_weights: "w2" },
};

describe("VerdictCard", () => {
  it("renders verdict, stability, evidence chips, and triggers what-if", async () => {
    const onWhatIf = vi.fn().mockResolvedValue(undefined);
    render(<VerdictCard title="SchemaDiff" verdict={baseVerdict} onApplyWhatIf={onWhatIf} />);

    expect(screen.getByTestId("verdict-badge")).toHaveTextContent("GO");
    expect(screen.getByTestId("stability-badge")).toHaveTextContent("BORDERLINE");
    expect(screen.getByTestId("verdict-score")).toHaveTextContent("70.5 / 100");
    expect(screen.getByText("[card_1#c0]")).toBeInTheDocument();

    fireEvent.click(screen.getByText(/Apply → Compute v2/));
    await waitFor(() => expect(onWhatIf).toHaveBeenCalledTimes(1));
  });

  it("renders INSUFFICIENT_EVIDENCE missing details without guessing", () => {
    const insuff: VerdictResult = {
      ...baseVerdict,
      verdict: "INSUFFICIENT_EVIDENCE",
      missing_evidence: ["Need at least 3 independent sources (found 1)."],
    };
    render(<VerdictCard title="Thin Idea" verdict={insuff} />);
    expect(screen.getByTestId("insufficient-panel")).toHaveTextContent("Need at least 3 independent sources");
  });
});
