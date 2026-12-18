// Types for the CodeGuardian AI orchestrator API (services/orchestrator/main.py).

export type Severity = "critical" | "major" | "minor" | "info";
export type Category = "vulnerability" | "bug" | "error" | "code_smell";
export type RunStatus = "running" | "completed" | "failed" | "awaiting_review" | "overridden" | "rejected";
export type ScanMode = "full" | "pr";
export type GateDecisionKind = "approve" | "approve_with_warnings" | "block" | "approve_override";
export type FeedbackDecision = "false_positive" | "accepted_risk" | "fixed";

export interface AppConfig {
  use_mocks: boolean;
  model: string;
  prompt_version: string;
  use_rag: boolean;
  scan_timeout_seconds?: number;
  max_files?: number;
  agents: Record<string, "a2a" | "in-process">;
  foundry_validator: boolean;
}

export interface Summary {
  total: number;
  by_severity: Partial<Record<Severity, number>>;
  by_category: Partial<Record<Category, number>>;
  risk_rating: string;
  blocking: number;
  new: number;
  existing: number;
  fixed: number;
  suppressed: number;
}

export interface TokenUsage {
  llm_calls?: number;
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
}

export interface PrRef {
  owner: string;
  repo: string;
  number: number;
  head_sha?: string;
  title?: string;
  html_url?: string;
  author?: string;
  base_ref?: string;
  head_ref?: string;
  check_run_id?: number;
}

export interface GateDecision {
  decision: GateDecisionKind;
  reason?: string;
  fail_closed?: boolean;
  blocking?: string[];
  counts?: Partial<Record<Severity, number>>;
  conclusion?: string;
  review_event?: string;
  override?: { user?: string; reason?: string } | null;
  [k: string]: unknown;
}

export interface ReportUrls {
  json?: string;
  html?: string;
  pdf?: string;
}

export interface ReviewRecord {
  user: string;
  reason: string;
  at: string;
  action: "approve" | "reject";
}

export interface RunRecord {
  scan_id: string;
  id?: string;
  repo: string;
  mode: ScanMode;
  status: RunStatus;
  ref?: string | null;
  commit?: string;
  pr?: PrRef | null;
  options?: ScanOptions;
  summary?: Summary;
  duration_s?: number;
  tokens?: TokenUsage;
  gate?: GateDecision | null;
  decision?: GateDecision | null;
  validation?: string;
  rejected?: number;
  urls?: ReportUrls;
  errors?: string[];
  top_files?: string[];
  review?: ReviewRecord;
  created_at?: string;
  started_at?: string;
  finished_at?: string;
  updated_at?: string;
}

export interface ScanEvent {
  seq?: number;
  type: ScanEventType;
  ts?: string;
  t?: number;
  node?: string;
  group?: string | null;
  duration_s?: number;
  summary?: Record<string, unknown>;
  error?: string;
  status?: string;
  // a2a hop
  agent?: string;
  skill?: string;
  task_id?: string;
  mode?: string;
  tokens?: number;
  attempt?: number;
  usage?: TokenUsage;
  // decision
  decision?: GateDecisionKind;
  reason?: string;
  fail_closed?: boolean;
  counts?: Partial<Record<Severity, number>>;
  // review_submitted
  action?: string;
  user?: string;
  repo?: string;
  [k: string]: unknown;
}

export type ScanEventType =
  | "run_started"
  | "node_started"
  | "node_completed"
  | "node_failed"
  | "node_paused"
  | "a2a"
  | "decision"
  | "review_submitted"
  | "run_finished";

export interface ScanDetail extends RunRecord {
  next: string[];
  running: boolean;
  report_status?: string | null;
  retry_count: number;
  groups: string[];
  events?: ScanEvent[];
  trace?: TraceHop[];
}

export interface ScanOptions {
  use_rag?: boolean;
  prompt_version?: "v1" | "v2";
  baseline?: boolean;
  groups?: number;
}

export interface ScanRequest {
  repo_url: string;
  ref?: string;
  mode: ScanMode;
  pr?: { owner: string; repo: string; number: number };
  options?: ScanOptions;
}

export interface Citation {
  source: string;
  title: string;
  url?: string;
}

export interface Finding {
  id: string;
  category: Category;
  severity: Severity;
  title: string;
  file_path: string;
  start_line: number;
  end_line: number;
  evidence: string;
  explanation: string;
  rule_id?: string;
  cwe?: string | null;
  owasp?: string | null;
  suggested_fix?: string;
  fix_example?: string | null;
  confidence: number;
  validated?: boolean;
  tools?: string[];
  concept?: string;
  citations?: Citation[];
  fingerprint: string;
  status?: "new" | "existing";
  validation_note?: string;
  extra?: Record<string, unknown>;
}

export interface SuppressedItem {
  finding: Finding;
  decision: string;
  reason?: string;
  user?: string;
  decided_at?: string;
}

export interface RejectedFinding {
  title: string;
  file_path: string;
  line?: number;
  tools?: string[];
  reason: string;
}

export interface ValidationCheck {
  name: string;
  passed: boolean;
  details: string;
}

export interface ReportValidation {
  status: string;
  defects: string[];
  warnings: string[];
  checks: ValidationCheck[];
  validator?: string;
  validated_at?: string;
}

export interface Report {
  schema_version?: string;
  scan: {
    scan_id: string;
    repo_url: string;
    repo_id?: string;
    ref?: string | null;
    commit?: string;
    mode: ScanMode;
    scanned_at?: string;
    generated_at?: string;
    model?: string;
    prompt_version?: string;
    rag?: boolean;
    baseline?: boolean;
    errors?: string[];
    pr?: PrRef | null;
    groups?: string[];
    tokens?: TokenUsage;
    gate?: GateDecision | null;
  };
  scope: {
    files_total: number;
    files_scanned: number;
    files_skipped: Array<string | { file?: string; path?: string; reason?: string }>;
    llm_reviewed_files?: string[];
    tools: Record<string, string>;
    tool_calls?: number;
    llm_calls?: number;
    hallucinations_dropped?: number;
    partial?: boolean;
    injection_markers?: string[];
    duration_s?: number;
    knowledge_sources?: string[];
    limits?: Record<string, number | string>;
  };
  summary: Summary;
  findings: Finding[];
  suppressed: SuppressedItem[];
  fixed: Array<Partial<Finding>>;
  rejected_count?: number;
  rejected: RejectedFinding[];
  removed_by_validation?: unknown[];
  validation: ReportValidation;
  appendix?: { limitations?: string[]; config?: Record<string, unknown> };
  top_risky_files: Array<{ file: string; score: number; findings: number }>;
  dependencies: Array<string | Finding>;
  secrets: Array<string | Finding>;
  code_quality: { smells: string[]; by_concept: Record<string, number>; files_with_smells: number };
  recommendations: { fix_first: string[]; fix_next: string[]; backlog: string[] };
}

export interface GithubMockEvent {
  kind: "check_run" | "check_run_update" | "review" | "comment" | string;
  at: string;
  id?: number;
  name?: string;
  head_sha?: string;
  status?: string;
  conclusion?: string;
  check_run_id?: number;
  title?: string;
  summary?: string;
  number?: number;
  event?: string;
  body?: string;
  commit_id?: string;
  annotations?: Array<{
    path: string;
    start_line: number;
    end_line: number;
    annotation_level: string;
    title: string;
    message: string;
  }>;
}

export interface AgentSkill {
  id: string;
  name: string;
  description?: string;
  tags?: string[];
}

export interface AgentCard {
  name: string;
  description?: string;
  version?: string;
  skills?: AgentSkill[];
  securitySchemes?: Record<string, Record<string, { scheme?: string; description?: string; [k: string]: unknown }>>;
  supportedInterfaces?: Array<{ url: string; protocolBinding?: string; protocolVersion?: string }>;
  capabilities?: { streaming?: boolean; pushNotifications?: boolean };
  provider?: { url?: string; organization?: string };
}

export interface AgentInfo {
  id: string;
  url: string | null;
  mode: "a2a" | "in-process";
  healthy: boolean;
  card: AgentCard | null;
  error?: string;
}

export interface TraceHop {
  seq?: number;
  t?: number;
  agent: string;
  skill: string;
  task_id: string;
  scan_id: string;
  status: string;
  attempt?: number;
  mode: string;
  started_at?: string;
  duration_s: number;
  tokens?: number;
  usage?: TokenUsage;
  error?: string;
}

export interface AgentTrace {
  scan_id: string;
  repo: string;
  mode: ScanMode;
  status: RunStatus;
  created_at: string;
  trace: TraceHop[];
}

export interface MemoryRepo {
  repo: string;
  last_scan?: string;
  scans: number;
}

export interface FindingHistory {
  id: string;
  repo: string;
  fingerprint: string;
  last_scan?: string;
  first_seen: string;
  last_seen: string;
  times_seen: number;
  fix_status: "open" | "fixed";
  finding: Partial<Finding>;
}

export interface FeedbackDoc {
  id?: string;
  repo: string;
  fingerprint: string;
  decision: FeedbackDecision;
  reason: string;
  user: string;
  finding_id?: string | null;
  rule_id?: string | null;
  file_path?: string | null;
  created_at?: string;
}

export interface FeedbackIn {
  repo: string;
  fingerprint: string;
  decision: FeedbackDecision;
  reason: string;
  user: string;
  finding_id?: string;
  rule_id?: string;
  file_path?: string;
  title?: string;
  concept?: string;
}

export interface OverrideDoc {
  id?: string;
  repo: string;
  pr_number: number;
  scan_id: string;
  user: string;
  reason: string;
  created_at: string;
}

export interface DashboardMetrics {
  kpis: {
    scans: number;
    running: number;
    awaiting_review: number;
    avg_duration_s: number;
    block_rate: number;
    validator_rejection_rate: number;
    avg_tokens_per_scan: number;
    findings_total: number;
    failed: number;
    pr_scans: number;
  };
  per_day: Array<{ day: string; scans: number; blocked: number; failed: number }>;
  by_severity: Array<{ severity: Severity; count: number }>;
  by_category: Array<{ category: Category; count: number }>;
  durations: Array<{ scan_id: string; duration_s: number; tokens: number }>;
  top_files: Array<{ file: string; scans: number }>;
  recent: RunRecord[];
}

export type CsvValue = string | number | boolean | null;
export type CsvRow = Record<string, CsvValue>;

export interface EvalRun {
  label: string;
  scan_id: string;
  prompt: string;
  rag: string | boolean;
  model: string;
  precision: number;
  recall: number;
  f1: number;
  tp: number;
  fp: number;
  fn: number;
  vuln_recall?: number;
  severity_accuracy?: number;
}

export interface EvaluationData {
  runs: EvalRun[];
  retrieval: Array<{ query: string; expected: string; hit: string | boolean; top_sources: string }>;
  comparison: CsvRow[];
  pr_tests: CsvRow[];
  injection: CsvRow[];
  targets: { recall: number; max_fp_rate: number };
}
