import type { Category, GateDecisionKind, RunRecord, RunStatus, Severity } from "./types";

export const SEVERITIES: Severity[] = ["critical", "major", "minor", "info"];
export const CATEGORIES: Category[] = ["vulnerability", "bug", "error", "code_smell"];

export const SEVERITY_LABEL: Record<Severity, string> = {
  critical: "Critical",
  major: "Major",
  minor: "Minor",
  info: "Info",
};

export const CATEGORY_LABEL: Record<string, string> = {
  vulnerability: "Vulnerability",
  bug: "Bug",
  error: "Error",
  code_smell: "Code smell",
};

export function categoryLabel(c: string): string {
  return CATEGORY_LABEL[c] ?? c.replace(/_/g, " ");
}

export function fmtDuration(s?: number | null): string {
  if (s === undefined || s === null || Number.isNaN(s)) return "–";
  if (s < 1) return `${Math.round(s * 1000)} ms`;
  if (s < 60) return `${s.toFixed(s < 10 ? 2 : 1)} s`;
  const m = Math.floor(s / 60);
  return `${m}m ${Math.round(s % 60)}s`;
}

export function fmtNumber(n?: number | null, digits = 0): string {
  if (n === undefined || n === null || Number.isNaN(n)) return "–";
  return n.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}

export function fmtPct(n?: number | null, digits = 0): string {
  if (n === undefined || n === null || Number.isNaN(n)) return "–";
  return `${(n * 100).toFixed(digits)}%`;
}

export function fmtDate(iso?: string | null): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function fmtRelative(iso?: string | null): string {
  if (!iso) return "–";
  const d = new Date(iso).getTime();
  if (Number.isNaN(d)) return iso;
  const diff = (Date.now() - d) / 1000;
  if (diff < 45) return "just now";
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)} h ago`;
  return `${Math.round(diff / 86400)} d ago`;
}

export function shortId(id: string): string {
  return id.replace(/^scan-/, "").slice(0, 8);
}

export function repoLabel(r: RunRecord): string {
  if (r.mode === "pr" && r.pr) return `${r.pr.owner}/${r.pr.repo}#${r.pr.number}`;
  return r.repo;
}

/** Verdict shown for a PR run: status (awaiting review / overridden / rejected) wins over the gate decision. */
export type Verdict = GateDecisionKind | "awaiting_review" | "overridden" | "rejected" | "running" | "failed" | "none";

export function verdictOf(r: { status: RunStatus; gate?: { decision?: GateDecisionKind } | null; decision?: { decision?: GateDecisionKind } | null }): Verdict {
  if (r.status === "running") return "running";
  if (r.status === "awaiting_review") return "awaiting_review";
  if (r.status === "overridden") return "overridden";
  if (r.status === "rejected") return "rejected";
  const d = r.decision?.decision ?? r.gate?.decision;
  if (d) return d;
  if (r.status === "failed") return "failed";
  return "none";
}

export const NODE_LABEL: Record<string, string> = {
  prepare_repo: "Prepare repository",
  scan: "Scan (parallel groups)",
  validate_findings: "Validate findings",
  build_report: "Build report",
  validate_report: "Validate report",
  decide_pr: "Decide PR gate",
  publish: "Publish",
  human_review: "Human review",
  fail: "Fail closed",
};

export const AGENT_LABEL: Record<string, string> = {
  orchestrator: "Orchestrator",
  scanner: "Scanner",
  validator: "Validator",
  report: "Report",
  "report-validator": "Report validator",
  "pr-gate": "PR gate",
};
