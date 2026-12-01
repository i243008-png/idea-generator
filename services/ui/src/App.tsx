import React, { useState } from "react";
import { api } from "./api";
import { AgentOpsView } from "./components/AgentOpsView";
import { AgentStreamPanel } from "./components/AgentStreamPanel";
import { CompareView } from "./components/CompareView";
import { VerdictCard } from "./components/VerdictCard";
import { RunResponse, StudentProfile, VerdictResult, WhatIfOption } from "./types";

export function App() {
  const [token, setToken] = useState("");
  const [email, setEmail] = useState("maha@nu.edu.pk");
  const [password, setPassword] = useState("secret123");
  const [authMode, setAuthMode] = useState<"login" | "register">("register");
  const [profile, setProfile] = useState<StudentProfile | null>(null);
  const [tab, setTab] = useState<"discover" | "validate" | "history" | "agentops">("discover");

  const [nicheWish, setNicheWish] = useState("devtools");
  const [deepSearch, setDeepSearch] = useState(false);

  const [ideaTitle, setIdeaTitle] = useState("");
  const [ideaDesc, setIdeaDesc] = useState("");
  const [targetUser, setTargetUser] = useState("");
  const [estHours, setEstHours] = useState<string>("");

  const [activeRun, setActiveRun] = useState<RunResponse | null>(null);
  const [ideas, setIdeas] = useState<any[]>([]);
  const [error, setError] = useState<string | null>(null);

  const handleAuth = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const res =
        authMode === "register"
          ? await api.register(email, password)
          : await api.login(email, password);
      setToken(res.access_token);
      const prof = await api.getProfile(res.access_token);
      setProfile(prof);
      const hist = await api.listIdeas(res.access_token);
      setIdeas(hist.ideas);
    } catch (err: any) {
      setError(err.message);
    }
  };

  const saveProfile = async () => {
    if (!profile) return;
    const updated = await api.updateProfile(token, profile);
    setProfile(updated);
  };

  const startDiscover = async () => {
    setError(null);
    try {
      const run = await api.discover(token, nicheWish, 4, deepSearch);
      setActiveRun(run);
      const hist = await api.listIdeas(token);
      setIdeas(hist.ideas);
    } catch (err: any) {
      setError(err.message);
    }
  };

  const startValidate = async () => {
    setError(null);
    try {
      const run = await api.validate(token, {
        title: ideaTitle,
        description: ideaDesc,
        target_user: targetUser,
        estimated_hours: estHours ? Number(estHours) : null,
        deep_search: deepSearch,
      });
      setActiveRun(run);
      const hist = await api.listIdeas(token);
      setIdeas(hist.ideas);
    } catch (err: any) {
      setError(err.message);
    }
  };

  const handleAnswer = async (answers: Record<string, string>) => {
    if (!activeRun) return;
    const run = await api.answerRun(token, activeRun.run_id, answers);
    setActiveRun(run);
    const hist = await api.listIdeas(token);
    setIdeas(hist.ideas);
  };

  const handleApprove = async (approved: boolean) => {
    if (!activeRun) return;
    const run = await api.approveRun(token, activeRun.run_id, approved);
    setActiveRun(run);
  };

  const handleWhatIf = async (ideaId: string, opt: WhatIfOption) => {
    const updated: VerdictResult = await api.applyWhatIf(
      token,
      ideaId,
      opt.dimension,
      opt.change,
      opt.target_score
    );
    if (activeRun?.result?.mode === "validate") {
      setActiveRun({ ...activeRun, result: { ...activeRun.result, verdict: updated } });
    } else if (activeRun?.result?.mode === "discover") {
      const next = activeRun.result.ranked_ideas.map((item: any) =>
        item.idea_id === ideaId ? { ...item, verdict: updated } : item
      );
      setActiveRun({ ...activeRun, result: { ...activeRun.result, ranked_ideas: next } });
    }
    const hist = await api.listIdeas(token);
    setIdeas(hist.ideas);
  };

  const handleChallenge = async (
    ideaId: string,
    dimension: string,
    claim: string,
    evidenceIds: string[]
  ) => {
    const res = await api.challengeClaim(token, ideaId, dimension, claim, evidenceIds);
    const updated = res.updated_verdict;
    if (activeRun?.result?.mode === "validate") {
      setActiveRun({ ...activeRun, result: { ...activeRun.result, verdict: updated } });
    }
  };

  if (!token) {
    return (
      <div className="auth-shell">
        <form className="card auth-card" onSubmit={handleAuth}>
          <h1>Idea Generator with Go / No-Go</h1>
          <p className="muted">Evidence-backed project discovery &amp; deterministic verdict engine</p>
          {error && <div className="alert alert-warn">{error}</div>}
          <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" />
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Password"
          />
          <button type="submit">{authMode === "register" ? "Create Account" : "Sign In"}</button>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setAuthMode(authMode === "register" ? "login" : "register")}
          >
            Switch to {authMode === "register" ? "Sign In" : "Create Account"}
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div>
          <h2>Idea Generator · Go / No-Go</h2>
          <span className="muted">Logged in as {email}</span>
        </div>
        <nav className="nav-tabs">
          {(["discover", "validate", "history", "agentops"] as const).map((t) => (
            <button
              key={t}
              className={tab === t ? "tab-active" : "btn-secondary"}
              onClick={() => setTab(t)}
            >
              {t.toUpperCase()}
            </button>
          ))}
        </nav>
      </header>

      {error && <div className="alert alert-warn">{error}</div>}

      {profile && (
        <section className="card profile-bar">
          <strong>Student Profile (v{profile.profile_version})</strong>
          <div className="profile-fields">
            <label>
              Skills
              <input
                value={profile.skills.join(", ")}
                onChange={(e) =>
                  setProfile({ ...profile, skills: e.target.value.split(",").map((s) => s.trim()) })
                }
              />
            </label>
            <label>
              Hours/wk
              <input
                type="number"
                value={profile.hours_per_week}
                onChange={(e) => setProfile({ ...profile, hours_per_week: Number(e.target.value) })}
              />
            </label>
            <label>
              Weeks
              <input
                type="number"
                value={profile.weeks_available}
                onChange={(e) => setProfile({ ...profile, weeks_available: Number(e.target.value) })}
              />
            </label>
            <label>
              Team
              <input
                type="number"
                value={profile.team_size}
                onChange={(e) => setProfile({ ...profile, team_size: Number(e.target.value) })}
              />
            </label>
            <label>
              Goal
              <select
                value={profile.goal}
                onChange={(e) => setProfile({ ...profile, goal: e.target.value as any })}
              >
                <option value="portfolio">Portfolio</option>
                <option value="startup">Startup</option>
                <option value="course_project">Course Project</option>
              </select>
            </label>
            <button onClick={saveProfile}>Save Profile</button>
          </div>
        </section>
      )}

      {tab === "discover" && (
        <section className="card">
          <h3>Discover Ideas From Market Gaps</h3>
          <div className="form-row">
            <input
              placeholder="Niche or interest (e.g. devtools, education, ai_ops)..."
              value={nicheWish}
              onChange={(e) => setNicheWish(e.target.value)}
            />
            <label className="checkbox">
              <input
                type="checkbox"
                checked={deepSearch}
                onChange={(e) => setDeepSearch(e.target.checked)}
              />
              Deep live search ($0.15)
            </label>
            <button onClick={startDiscover}>Discover &amp; Validate</button>
          </div>
        </section>
      )}

      {tab === "validate" && (
        <section className="card">
          <h3>Validate Your Idea</h3>
          <div className="stack">
            <input
              placeholder="Idea Title (e.g. SchemaDiff)"
              value={ideaTitle}
              onChange={(e) => setIdeaTitle(e.target.value)}
            />
            <textarea
              placeholder="Describe problem, solution, and technical wedge..."
              value={ideaDesc}
              onChange={(e) => setIdeaDesc(e.target.value)}
            />
            <div className="form-row">
              <input
                placeholder="Target user (optional — triggers clarifying question if omitted)"
                value={targetUser}
                onChange={(e) => setTargetUser(e.target.value)}
              />
              <input
                type="number"
                placeholder="Estimated hours (optional)"
                value={estHours}
                onChange={(e) => setEstHours(e.target.value)}
              />
              <button onClick={startValidate}>Run Validate</button>
            </div>
          </div>
        </section>
      )}

      <AgentStreamPanel
        run={activeRun}
        onAnswerClarification={handleAnswer}
        onApprove={handleApprove}
      />

      {activeRun?.result?.mode === "validate" && (
        <VerdictCard
          title={activeRun.result.title}
          verdict={activeRun.result.verdict}
          evidence={activeRun.result.evidence}
          onChallenge={(d, c, ids) => handleChallenge(activeRun.result.idea_id, d, c, ids)}
          onApplyWhatIf={(opt) => handleWhatIf(activeRun.result.idea_id, opt)}
        />
      )}

      {activeRun?.result?.mode === "discover" && (
        <div className="discover-results">
          {activeRun.result.ranked_ideas.map((item: any) => (
            <VerdictCard
              key={item.idea_id}
              title={`${item.title} [${item.niche}]`}
              verdict={item.verdict}
              evidence={item.evidence}
              onChallenge={(d, c, ids) => handleChallenge(item.idea_id, d, c, ids)}
              onApplyWhatIf={(opt) => handleWhatIf(item.idea_id, opt)}
            />
          ))}
        </div>
      )}

      {tab === "history" && (
        <CompareView
          token={token}
          ideas={ideas}
          onRefresh={async () => setIdeas((await api.listIdeas(token)).ideas)}
        />
      )}

      {tab === "agentops" && <AgentOpsView token={token} lastRunId={activeRun?.run_id} />}
    </div>
  );
}

export default App;
