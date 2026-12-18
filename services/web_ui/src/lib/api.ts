import { getSettings } from "./settings";
import type {
  AgentInfo,
  AgentTrace,
  AppConfig,
  DashboardMetrics,
  EvaluationData,
  FeedbackDoc,
  FeedbackIn,
  FindingHistory,
  GithubMockEvent,
  MemoryRepo,
  OverrideDoc,
  Report,
  RunRecord,
  ScanDetail,
  ScanRequest,
} from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public body?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function base(): string {
  return getSettings().apiBase.replace(/\/+$/, "");
}

/** Absolute API URL. withKey appends ?key= (EventSource and download links cannot send headers). */
export function apiUrl(path: string, params: Record<string, string | number | boolean | undefined> = {}, withKey = false) {
  const p = path.startsWith("/") ? path : `/${path}`;
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") qs.set(k, String(v));
  const key = getSettings().apiKey;
  if (withKey && key) qs.set("key", key);
  const q = qs.toString();
  return `${base()}${p}${q ? `?${q}` : ""}`;
}

/** Link to a stored report file (html/pdf/json), optionally as attachment. */
export function reportFileUrl(scanId: string, ext: "html" | "pdf" | "json", download = false) {
  return apiUrl(`/reports/${scanId}.${ext}`, { download: download ? "true" : undefined }, true);
}

function detailOf(body: unknown): string | undefined {
  if (!body || typeof body !== "object") return undefined;
  const d = (body as { detail?: unknown }).detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d))
    return d
      .map((x) => (x && typeof x === "object" && "msg" in x ? String((x as { msg: unknown }).msg) : JSON.stringify(x)))
      .join("; ");
  return undefined;
}

async function request<T>(path: string, init: RequestInit & { params?: Record<string, string | number | undefined> } = {}): Promise<T> {
  const { params, ...rest } = init;
  const headers = new Headers(rest.headers);
  headers.set("Accept", "application/json");
  if (rest.body) headers.set("Content-Type", "application/json");
  const key = getSettings().apiKey;
  if (key) headers.set("X-API-Key", key);
  let res: Response;
  try {
    res = await fetch(apiUrl(path, params ?? {}), { ...rest, headers });
  } catch (e) {
    throw new ApiError(0, `Cannot reach the API at ${base()} (${(e as Error).message})`);
  }
  const text = await res.text();
  let body: unknown = undefined;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!res.ok) {
    const msg =
      detailOf(body) ??
      (res.status === 401 ? "Invalid or missing API key (open Settings)" : `${res.status} ${res.statusText}`);
    throw new ApiError(res.status, msg, body);
  }
  return body as T;
}

const post = <T>(path: string, data: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(data) });

export const api = {
  health: () => request<{ status: string; mocks: boolean }>("/health"),
  config: () => request<AppConfig>("/config"),
  scans: (limit = 50, mode?: string) => request<RunRecord[]>("/scans", { params: { limit, mode } }),
  scan: (id: string) => request<ScanDetail>(`/scans/${encodeURIComponent(id)}`),
  startScan: (body: ScanRequest) => post<{ scan_id: string; status: string }>("/scans", body),
  report: (id: string) => request<Report>(`/scans/${encodeURIComponent(id)}/report`),
  prs: (limit = 100) => request<RunRecord[]>("/prs", { params: { limit } }),
  override: (id: string, user: string, reason: string) =>
    post<ScanDetail>(`/prs/${encodeURIComponent(id)}/override`, { user, reason }),
  reject: (id: string, user: string, reason: string) =>
    post<ScanDetail>(`/prs/${encodeURIComponent(id)}/reject`, { user, reason }),
  githubMock: (owner: string, repo: string) =>
    request<GithubMockEvent[]>(`/github/mock/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`),
  agents: () => request<AgentInfo[]>("/agents"),
  traces: (limit = 20) => request<AgentTrace[]>("/agents/traces", { params: { limit } }),
  memoryRepos: () => request<MemoryRepo[]>("/memory/repos"),
  memoryFindings: (repo: string) => request<FindingHistory[]>("/memory/findings", { params: { repo } }),
  memoryRuns: (repo: string) => request<RunRecord[]>("/memory/runs", { params: { repo } }),
  feedback: (repo: string) => request<FeedbackDoc[]>("/feedback", { params: { repo } }),
  addFeedback: (body: FeedbackIn) => post<FeedbackDoc>("/feedback", body),
  overrides: () => request<OverrideDoc[]>("/memory/overrides"),
  dashboard: () => request<DashboardMetrics>("/metrics/dashboard"),
  evaluation: () => request<EvaluationData>("/evaluation"),
};

export function errorMessage(e: unknown): string {
  if (e instanceof Error) return e.message;
  return String(e);
}
