import { StudentProfile } from "./types";

declare global {
  interface Window {
    __APP_CONFIG__?: { API_BASE_URL?: string };
  }
}

export function getApiBaseUrl(): string {
  return (
    window.__APP_CONFIG__?.API_BASE_URL ||
    import.meta.env.VITE_API_BASE_URL ||
    "http://localhost:8000"
  ).replace(/\/$/, "");
}

async function apiFetch<T>(path: string, options: RequestInit = {}, token?: string): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const resp = await fetch(`${getApiBaseUrl()}${path}`, { ...options, headers });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  return resp.json() as Promise<T>;
}

export const api = {
  register: (email: string, password: string) =>
    apiFetch<{ access_token: string; user: { id: string; email: string } }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  login: (email: string, password: string) =>
    apiFetch<{ access_token: string; user: { id: string; email: string } }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  getProfile: (token: string) => apiFetch<StudentProfile>("/profile", {}, token),
  updateProfile: (token: string, profile: StudentProfile) =>
    apiFetch<StudentProfile>("/profile", { method: "PUT", body: JSON.stringify(profile) }, token),
  discover: (token: string, niche_wish: string, max_ideas: number, deep_search: boolean) =>
    apiFetch<any>(
      "/discover",
      { method: "POST", body: JSON.stringify({ niche_wish, max_ideas, deep_search }) },
      token
    ),
  validate: (
    token: string,
    body: {
      title: string;
      description: string;
      target_user: string;
      estimated_hours: number | null;
      deep_search: boolean;
    }
  ) => apiFetch<any>("/validate", { method: "POST", body: JSON.stringify(body) }, token),
  answerRun: (token: string, runId: string, answers: Record<string, string>) =>
    apiFetch<any>(`/runs/${runId}/answer`, { method: "POST", body: JSON.stringify({ answers }) }, token),
  approveRun: (token: string, runId: string, approved: boolean) =>
    apiFetch<any>(`/runs/${runId}/approve`, { method: "POST", body: JSON.stringify({ approved }) }, token),
  challengeClaim: (
    token: string,
    ideaId: string,
    dimension: string,
    claim: string,
    evidence_ids: string[]
  ) =>
    apiFetch<any>(
      `/ideas/${ideaId}/challenge`,
      { method: "POST", body: JSON.stringify({ dimension, claim, evidence_ids }) },
      token
    ),
  applyWhatIf: (
    token: string,
    ideaId: string,
    dimension: string,
    change: string,
    target_score: number
  ) =>
    apiFetch<any>(
      `/ideas/${ideaId}/whatif`,
      { method: "POST", body: JSON.stringify({ dimension, change, target_score }) },
      token
    ),
  listIdeas: (token: string) => apiFetch<{ ideas: any[] }>("/ideas", {}, token),
  getVersions: (token: string, ideaId: string) =>
    apiFetch<{ idea: any; versions: any[] }>(`/ideas/${ideaId}/versions`, {}, token),
  compareIdeas: (token: string, idea1: string, idea2: string) =>
    apiFetch<any>(`/compare?idea_1=${encodeURIComponent(idea1)}&idea_2=${encodeURIComponent(idea2)}`, {}, token),
  getDashboard: (token: string) => apiFetch<any>("/agentops/dashboard", {}, token),
  getDrift: (token: string) => apiFetch<any>("/agentops/drift", {}, token),
  getTrace: (token: string, runId: string) => apiFetch<any>(`/runs/${runId}/trace`, {}, token),
};
