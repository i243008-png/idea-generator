import React, { useState } from "react";
import { api } from "../api";
import { VerdictResult } from "../types";

interface Props {
  token: string;
  ideas: any[];
  onRefresh: () => Promise<void>;
}

export const CompareView: React.FC<Props> = ({ token, ideas, onRefresh }) => {
  const [ideaA, setIdeaA] = useState("");
  const [ideaB, setIdeaB] = useState("");
  const [comparison, setComparison] = useState<any | null>(null);
  const [versions, setVersions] = useState<{ title: string; list: VerdictResult[] } | null>(null);

  const runCompare = async () => {
    if (!ideaA || !ideaB) return;
    const res = await api.compareIdeas(token, ideaA, ideaB);
    setComparison(res);
  };

  const loadVersions = async (id: string, title: string) => {
    const res = await api.getVersions(token, id);
    setVersions({ title, list: res.versions });
  };

  return (
    <div className="card">
      <div className="stream-header">
        <h3>Idea History, Versions &amp; Six-Dimension Comparison</h3>
        <button className="btn-secondary" onClick={onRefresh}>Refresh History</button>
      </div>

      <table className="data-table">
        <thead>
          <tr>
            <th>Idea</th>
            <th>Source</th>
            <th>Latest Verdict</th>
            <th>Score</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {ideas.map((item) => (
            <tr key={item.id}>
              <td>{item.title}</td>
              <td>{item.source}</td>
              <td>{item.latest_verdict?.verdict || "—"}</td>
              <td>{item.latest_verdict?.score?.toFixed(1) ?? "—"}</td>
              <td>
                <button className="btn-xs" onClick={() => loadVersions(item.id, item.title)}>
                  Versions
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {versions && (
        <div className="inline-box">
          <strong>Versions for {versions.title}:</strong>
          <ul>
            {versions.list.map((v) => (
              <li key={v.version}>
                v{v.version} — {v.verdict} ({v.stability}) · Score {v.score.toFixed(1)} · Conf{" "}
                {Math.round(v.confidence * 100)}%
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="compare-controls">
        <select value={ideaA} onChange={(e) => setIdeaA(e.target.value)}>
          <option value="">Select Idea A...</option>
          {ideas.map((i) => (
            <option key={i.id} value={i.id}>{i.title}</option>
          ))}
        </select>
        <select value={ideaB} onChange={(e) => setIdeaB(e.target.value)}>
          <option value="">Select Idea B...</option>
          {ideas.map((i) => (
            <option key={i.id} value={i.id}>{i.title}</option>
          ))}
        </select>
        <button onClick={runCompare}>Compare 6 Dimensions</button>
      </div>

      {comparison && (
        <table className="data-table">
          <thead>
            <tr>
              <th>Dimension</th>
              <th>{comparison.left.idea.title} ({comparison.left.verdict.verdict})</th>
              <th>{comparison.right.idea.title} ({comparison.right.verdict.verdict})</th>
            </tr>
          </thead>
          <tbody>
            {comparison.left.verdict.scores.map((ls: any, idx: number) => {
              const rs = comparison.right.verdict.scores[idx];
              return (
                <tr key={ls.dimension}>
                  <td>{ls.dimension}</td>
                  <td>{ls.score.toFixed(1)} / 5</td>
                  <td>{rs?.score?.toFixed(1) ?? "—"} / 5</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
};
