import React, { useEffect, useState } from "react";
import { api } from "../api";

interface Props {
  token: string;
  lastRunId?: string;
}

export const AgentOpsView: React.FC<Props> = ({ token, lastRunId }) => {
  const [dash, setDash] = useState<any | null>(null);
  const [drift, setDrift] = useState<any | null>(null);
  const [trace, setTrace] = useState<any | null>(null);
  const [runLookup, setRunLookup] = useState(lastRunId || "");

  const loadAll = async () => {
    const [d, dr] = await Promise.all([api.getDashboard(token), api.getDrift(token)]);
    setDash(d);
    setDrift(dr);
    if (runLookup) {
      try {
        setTrace(await api.getTrace(token, runLookup));
      } catch {
        setTrace(null);
      }
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  return (
    <div className="card">
      <div className="stream-header">
        <h3>M13 AgenticOps Dashboard, Drift &amp; Trace Viewer</h3>
        <button className="btn-secondary" onClick={loadAll}>Refresh</button>
      </div>

      {dash && (
        <div className="metrics-strip">
          <div><span className="label">Total Runs</span><strong>{dash.total_runs}</strong></div>
          <div><span className="label">Avg Cost / Verdict ({dash.cost_measurement})</span><strong>{dash.avg_cost_per_verdict_usd == null ? "—" : `$${dash.avg_cost_per_verdict_usd}`}</strong></div>
          <div><span className="label">Measured Agent Latency</span><strong>{Object.keys(dash.latency_per_agent_ms || {}).length ? Object.entries(dash.latency_per_agent_ms).map(([agent, ms]) => `${agent}: ${ms} ms`).join(" · ") : "Unmeasured"}</strong></div>
          <div><span className="label">Cache Hit Rate</span><strong>{Math.round(dash.cache_hit_rate * 100)}%</strong></div>
          <div><span className="label">Fallbacks</span><strong>{dash.fallbacks}</strong></div>
          <div><span className="label">Blocked Injections</span><strong>{dash.blocked_injections}</strong></div>
        </div>
      )}

      {drift && (
        <div className="inline-box">
          <strong>Latest Drift Report ({drift.status})</strong>
          <div className="muted">
            Cards: {drift.total_cards} · Sources: {drift.source_count ?? "—"} · Freshness: {drift.freshness?.status ?? "unknown"} ·
            Verdict shift: {drift.verdict_shift_distance ?? "not measured"} · Verdicts: {JSON.stringify(drift.verdict_distribution)}
          </div>
        </div>
      )}

      <div className="compare-controls">
        <input
          placeholder="Run ID for trace inspection..."
          value={runLookup}
          onChange={(e) => setRunLookup(e.target.value)}
        />
        <button onClick={loadAll}>Load Trace</button>
      </div>

      {trace && (
        <>
          <div className="muted">Cost: {trace.cost_measurement}; latency: {trace.latency_measurement}; tokens: {trace.token_measurement}</div>
          <pre className="trace-box">{JSON.stringify(trace.records, null, 2)}</pre>
        </>
      )}
    </div>
  );
};
