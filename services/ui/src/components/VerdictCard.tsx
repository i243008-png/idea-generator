import React, { useState } from "react";
import { EvidenceItem, VerdictResult, WhatIfOption } from "../types";

interface Props {
  title: string;
  verdict: VerdictResult;
  evidence?: EvidenceItem[];
  onChallenge?: (dimension: string, claim: string, evidenceIds: string[]) => Promise<void>;
  onApplyWhatIf?: (opt: WhatIfOption) => Promise<void>;
}

const VERDICT_COLORS: Record<string, string> = {
  GO: "#10b981",
  PIVOT: "#f59e0b",
  "NO-GO": "#ef4444",
  INSUFFICIENT_EVIDENCE: "#64748b",
};

export const VerdictCard: React.FC<Props> = ({
  title,
  verdict,
  evidence = [],
  onChallenge,
  onApplyWhatIf,
}) => {
  const [challengingDim, setChallengingDim] = useState<string | null>(null);
  const [claimText, setClaimText] = useState("");
  const [selectedEvIds, setSelectedEvIds] = useState<string>("");
  const [busy, setBusy] = useState(false);

  const evidenceMap = new Map(evidence.map((e) => [e.evidence_id, e]));
  const badgeColor = VERDICT_COLORS[verdict.verdict] || "#64748b";

  const submitChallenge = async (dim: string) => {
    if (!onChallenge || !claimText.trim()) return;
    setBusy(true);
    try {
      const ids = selectedEvIds
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      await onChallenge(dim, claimText, ids);
      setChallengingDim(null);
      setClaimText("");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card verdict-card" data-testid="verdict-card">
      <div className="verdict-header">
        <div>
          <h3>{title}</h3>
          <span className="muted">
            Version {verdict.version} · Run {verdict.run_id} · Engine {verdict.versions?.engine || "m11"}
          </span>
        </div>
        <div className="verdict-badges">
          <span className="badge" style={{ backgroundColor: badgeColor }} data-testid="verdict-badge">
            {verdict.verdict}
          </span>
          <span
            className={`badge ${verdict.stability === "BORDERLINE" ? "badge-warn" : "badge-neutral"}`}
            data-testid="stability-badge"
          >
            {verdict.stability}
          </span>
        </div>
      </div>

      <div className="metrics-strip">
        <div>
          <span className="label">Score</span>
          <strong data-testid="verdict-score">{verdict.score.toFixed(1)} / 100</strong>
        </div>
        <div>
          <span className="label">Confidence</span>
          <strong>{Math.round(verdict.confidence * 100)}%</strong>
        </div>
        <div>
          <span className="label">Thresholds</span>
          <strong>
            GO ≥ {verdict.thresholds.T_go} · NO &lt; {verdict.thresholds.T_no} · Floor {verdict.thresholds.floor}
          </strong>
        </div>
        <div>
          <span className="label">Sensitivity</span>
          <strong>
            {verdict.sensitivity.flipped}/{verdict.sensitivity.runs} flips
          </strong>
        </div>
      </div>

      {verdict.verdict === "INSUFFICIENT_EVIDENCE" && (
        <div className="alert alert-info" data-testid="insufficient-panel">
          <strong>Insufficient Evidence — System Abstained (No Guessing):</strong>
          <ul>
            {verdict.missing_evidence.map((m, i) => (
              <li key={i}>{m}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="gates-grid">
        {(["evidence", "feasibility", "risk", "duplicate"] as const).map((g) => (
          <div key={g} className={`gate-pill ${verdict.gates[g]}`}>
            <strong>{g.toUpperCase()}: {verdict.gates[g].toUpperCase()}</strong>
            <span>{verdict.gates.reasons?.[g]}</span>
          </div>
        ))}
      </div>

      <h4>Six Scored Dimensions</h4>
      <div className="dimensions-list">
        {verdict.scores.map((s) => {
          const weight = verdict.weights[s.dimension] ?? 0;
          return (
            <div key={s.dimension} className="dim-row">
              <div className="dim-top">
                <strong>
                  {s.dimension.replace("_", " ")} <span className="muted">(w={weight}%)</span>
                </strong>
                <span>
                  {s.score.toFixed(1)} / 5 · conf {Math.round(s.confidence * 100)}%
                </span>
              </div>
              <div className="bar-bg">
                <div className="bar-fill" style={{ width: `${(s.score / 5) * 100}%` }} />
              </div>
              <p className="dim-reason">{s.reason}</p>
              <div className="evidence-links">
                {s.evidence_ids.map((eid) => {
                  const ev = evidenceMap.get(eid);
                  return ev ? (
                    <a key={eid} href={ev.url} target="_blank" rel="noreferrer" className="ev-chip" title={ev.quote}>
                      [{eid}] {ev.source}
                    </a>
                  ) : (
                    <span key={eid} className="ev-chip">[{eid}]</span>
                  );
                })}
                {onChallenge && (
                  <button
                    className="btn-xs"
                    onClick={() => {
                      setChallengingDim(s.dimension);
                      setSelectedEvIds(s.evidence_ids.join(", "));
                    }}
                  >
                    Challenge
                  </button>
                )}
              </div>

              {challengingDim === s.dimension && (
                <div className="inline-box">
                  <input
                    placeholder="Enter counter-claim against this score..."
                    value={claimText}
                    onChange={(e) => setClaimText(e.target.value)}
                  />
                  <input
                    placeholder="Evidence IDs (comma-separated)"
                    value={selectedEvIds}
                    onChange={(e) => setSelectedEvIds(e.target.value)}
                  />
                  <button disabled={busy} onClick={() => submitChallenge(s.dimension)}>
                    Submit to Critic (M12)
                  </button>
                  <button className="btn-secondary" onClick={() => setChallengingDim(null)}>
                    Cancel
                  </button>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {verdict.sensitivity.flips_detail?.length > 0 && (
        <div className="alert alert-warn">
          <strong>Borderline Sensitivity Flips:</strong>
          <ul>
            {verdict.sensitivity.flips_detail.slice(0, 3).map((d, i) => (
              <li key={i}>{d}</li>
            ))}
          </ul>
        </div>
      )}

      {verdict.what_would_make_go?.length > 0 && (
        <div className="whatif-section">
          <h4>What Would Make This GO?</h4>
          {verdict.what_would_make_go.map((opt, idx) => (
            <div key={idx} className="whatif-row">
              <div>
                <strong>{opt.change}</strong>
                <div className="muted">
                  Projected score: {opt.new_score.toFixed(1)} → {opt.new_verdict} ({opt.new_stability})
                </div>
              </div>
              {onApplyWhatIf && (
                <button
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      await onApplyWhatIf(opt);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  Apply → Compute v{verdict.version + 1}
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
