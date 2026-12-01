import React, { useState } from "react";
import { RunResponse } from "../types";

interface Props {
  run: RunResponse | null;
  onAnswerClarification: (answers: Record<string, string>) => Promise<void>;
  onApprove: (approved: boolean) => Promise<void>;
}

export const AgentStreamPanel: React.FC<Props> = ({
  run,
  onAnswerClarification,
  onApprove,
}) => {
  const [answers, setAnswers] = useState<Record<string, string>>({});

  if (!run) return null;

  return (
    <div className="card stream-card" data-testid="agent-stream">
      <div className="stream-header">
        <strong>Live Agent Trace · Run {run.run_id}</strong>
        <span>
          Status: <strong>{run.status}</strong> · Steps: {run.step_count} · Spend:{" "}
          <strong>${run.cost_usd.toFixed(4)}</strong>
        </span>
      </div>

      <div className="stream-events">
        {run.events.map((ev) => (
          <div key={ev.step_id} className="event-line">
            <span className="agent-tag">{ev.agent}</span>
            {ev.tool && <span className="tool-tag">{ev.tool}</span>}
            <span>{ev.message}</span>
            <span className="muted">${ev.cost_usd.toFixed(4)}</span>
          </div>
        ))}
      </div>

      {run.status === "awaiting_clarification" && run.clarifying_questions.length > 0 && (
        <div className="alert alert-info">
          <strong>Clarifying Questions (Only Questions That Change the Verdict)</strong>
          {run.clarifying_questions.map((q) => (
            <div key={q.key} className="question-item">
              <label>{q.question}</label>
              <small className="muted">{q.why}</small>
              <input
                value={answers[q.key] || ""}
                onChange={(e) => setAnswers({ ...answers, [q.key]: e.target.value })}
                placeholder={`Answer for ${q.key}...`}
              />
            </div>
          ))}
          <button onClick={() => onAnswerClarification(answers)}>Submit Answers &amp; Continue</button>
        </div>
      )}

      {run.status === "awaiting_approval" && run.pending_approval && (
        <div className="alert alert-warn" data-testid="approval-prompt">
          <strong>Budget Approval Required (${run.pending_approval.estimated_cost_usd.toFixed(2)})</strong>
          <p>{run.pending_approval.reason}</p>
          <div className="btn-row">
            <button onClick={() => onApprove(true)}>Approve Deep Search</button>
            <button className="btn-secondary" onClick={() => onApprove(false)}>
              Decline (Use Existing KB)
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
