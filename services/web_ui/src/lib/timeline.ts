import type { GateDecisionKind, ScanEvent } from "./types";

export type NodeStatus = "pending" | "running" | "done" | "failed" | "paused" | "skipped";

export interface Hop {
  key: string;
  agent: string;
  skill: string;
  mode: string;
  status: string;
  duration_s: number;
  tokens: number;
  task_id: string;
  attempt: number;
  error?: string;
}

export interface Lane {
  name: string;
  status: NodeStatus;
  duration_s?: number;
  summary?: Record<string, unknown>;
  error?: string;
}

export interface TimelineNode {
  id: string;
  status: NodeStatus;
  attempts: number;
  duration_s?: number;
  summary?: Record<string, unknown>;
  error?: string;
  lanes: Lane[];
  hops: Hop[];
  startedAt?: number;
}

export interface Timeline {
  nodes: TimelineNode[];
  decision?: { decision: GateDecisionKind; reason?: string; fail_closed?: boolean; counts?: Record<string, number> };
  status?: string;
  started: boolean;
  mode?: string;
  repo?: string;
  rebuilds: number;
  review?: { action?: string; user?: string };
}

const BASE_ORDER = ["prepare_repo", "scan", "validate_findings", "build_report", "validate_report", "decide_pr", "publish"];

const AGENT_NODE: Record<string, string> = {
  scanner: "scan",
  validator: "validate_findings",
  report: "build_report",
  "report-validator": "validate_report",
};

/** Fold the SSE event log into a per-node view of the LangGraph run. Pure, so it also renders stored events. */
export function buildTimeline(events: ScanEvent[], modeHint?: string): Timeline {
  const nodes = new Map<string, TimelineNode>();
  const get = (id: string) => {
    let n = nodes.get(id);
    if (!n) {
      n = { id, status: "pending", attempts: 0, lanes: [], hops: [] };
      nodes.set(id, n);
    }
    return n;
  };
  let mode = modeHint;
  let repo: string | undefined;
  let decision: Timeline["decision"];
  let status: string | undefined;
  let started = false;
  let review: Timeline["review"];
  const open: string[] = []; // nodes currently running, most recent last

  for (const ev of events) {
    switch (ev.type) {
      case "run_started":
        started = true;
        mode = (ev.mode as string) ?? mode;
        repo = ev.repo;
        break;
      case "node_started": {
        if (!ev.node) break;
        started = true;
        const n = get(ev.node);
        if (ev.node === "scan" && ev.group) {
          if (!n.lanes.find((l) => l.name === ev.group)) n.lanes.push({ name: ev.group, status: "running" });
          else n.lanes = n.lanes.map((l) => (l.name === ev.group ? { ...l, status: "running" } : l));
          if (n.attempts === 0) n.attempts = 1;
        } else {
          n.attempts += 1;
        }
        n.status = "running";
        n.error = undefined;
        n.startedAt = ev.t;
        if (!open.includes(ev.node)) open.push(ev.node);
        break;
      }
      case "node_completed":
      case "node_failed":
      case "node_paused": {
        if (!ev.node) break;
        const n = get(ev.node);
        const st: NodeStatus = ev.type === "node_completed" ? "done" : ev.type === "node_failed" ? "failed" : "paused";
        if (ev.node === "scan" && ev.group) {
          n.lanes = n.lanes.map((l) =>
            l.name === ev.group ? { ...l, status: st, duration_s: ev.duration_s, summary: ev.summary, error: ev.error } : l,
          );
          if (n.lanes.every((l) => l.status !== "running")) {
            n.status = n.lanes.some((l) => l.status === "failed") ? "failed" : "done";
            n.duration_s = Math.max(...n.lanes.map((l) => l.duration_s ?? 0));
            n.summary = {
              candidates: n.lanes.reduce((a, l) => a + Number(l.summary?.candidates ?? 0), 0),
              groups: n.lanes.length,
            };
            const i = open.indexOf("scan");
            if (i >= 0) open.splice(i, 1);
          }
          if (ev.error) n.error = ev.error;
        } else {
          n.status = st;
          n.duration_s = ev.duration_s;
          n.summary = ev.summary;
          n.error = ev.error;
          const i = open.indexOf(ev.node);
          if (i >= 0) open.splice(i, 1);
        }
        break;
      }
      case "a2a": {
        const agent = ev.agent ?? "agent";
        let target = AGENT_NODE[agent];
        if (!target) {
          // pr-gate hops: attribute to whichever gate-related node is running
          target =
            [...open].reverse().find((x) => ["decide_pr", "publish", "human_review", "fail"].includes(x)) ??
            (ev.skill === "publish_result" ? "publish" : "decide_pr");
        }
        const n = get(target);
        n.hops.push({
          key: `${ev.seq ?? n.hops.length}-${ev.task_id ?? ""}`,
          agent,
          skill: ev.skill ?? "",
          mode: ev.mode ?? "",
          status: ev.status ?? "",
          duration_s: Number(ev.duration_s ?? 0),
          tokens: Number(ev.tokens ?? ev.usage?.total_tokens ?? 0),
          task_id: ev.task_id ?? "",
          attempt: Number(ev.attempt ?? 0),
          error: ev.error,
        });
        break;
      }
      case "decision":
        if (ev.decision) decision = { decision: ev.decision, reason: ev.reason, fail_closed: ev.fail_closed, counts: ev.counts as Record<string, number> };
        break;
      case "review_submitted":
        review = { action: ev.action, user: ev.user };
        break;
      case "run_finished":
        status = ev.status;
        break;
    }
  }

  const order = [...BASE_ORDER];
  if (mode !== "pr") order.splice(order.indexOf("decide_pr"), 1);
  const showReview = nodes.has("human_review") || (mode === "pr" && decision?.decision === "block");
  if (showReview) order.push("human_review");
  if (nodes.has("fail")) order.push("fail");
  for (const id of nodes.keys()) if (!order.includes(id)) order.push(id);

  const failedRun = nodes.has("fail") || status === "failed";
  const list = order.map((id) => {
    const n = get(id);
    if (n.status === "pending" && failedRun && id !== "fail" && id !== "human_review") return { ...n, status: "skipped" as NodeStatus };
    if (n.status === "running" && status && status !== "running" && id !== "human_review") {
      return { ...n, status: (status === "failed" ? "failed" : "done") as NodeStatus };
    }
    return n;
  });

  return {
    nodes: list,
    decision,
    status,
    started,
    mode,
    repo,
    rebuilds: Math.max(0, (nodes.get("build_report")?.attempts ?? 0) - 1),
    review,
  };
}
