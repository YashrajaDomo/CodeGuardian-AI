import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Check, CircleDashed, GitBranch, Loader2, PauseCircle, RotateCcw, SkipForward, X } from "lucide-react";
import { AGENT_LABEL, fmtDuration, fmtNumber, NODE_LABEL } from "@/lib/format";
import type { Hop, Lane, NodeStatus, Timeline, TimelineNode } from "@/lib/timeline";
import { cn } from "@/lib/utils";

const STATUS_STYLE: Record<NodeStatus, { ring: string; text: string; label: string }> = {
  pending: { ring: "border-glass-b", text: "text-muted-foreground", label: "Pending" },
  running: { ring: "border-cyan shadow-glow", text: "text-cyan", label: "Running" },
  done: { ring: "border-sev-ok/60", text: "text-sev-ok", label: "Done" },
  failed: { ring: "border-sev-critical shadow-[0_0_24px_rgb(var(--crit)/.25)]", text: "text-sev-critical", label: "Failed" },
  paused: { ring: "border-sev-major shadow-[0_0_24px_rgb(var(--major)/.25)]", text: "text-sev-major", label: "Paused (awaiting human)" },
  skipped: { ring: "border-glass-b border-dashed opacity-60", text: "text-muted-foreground", label: "Skipped" },
};

function StatusIcon({ status, className }: { status: NodeStatus; className?: string }) {
  const cls = cn("h-4 w-4", className);
  switch (status) {
    case "running":
      return <Loader2 className={cn(cls, "animate-spin")} aria-hidden="true" />;
    case "done":
      return <Check className={cls} aria-hidden="true" />;
    case "failed":
      return <X className={cls} aria-hidden="true" />;
    case "paused":
      return <PauseCircle className={cls} aria-hidden="true" />;
    case "skipped":
      return <SkipForward className={cls} aria-hidden="true" />;
    default:
      return <CircleDashed className={cls} aria-hidden="true" />;
  }
}

function summaryChips(summary?: Record<string, unknown>) {
  if (!summary) return null;
  const entries = Object.entries(summary).filter(([, v]) => v !== null && v !== undefined && v !== "");
  if (!entries.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {entries.map(([k, v]) => (
        <span key={k} className="rounded-md border border-glass-b bg-ink/[0.04] px-1.5 py-0.5 text-[11px]">
          <span className="text-muted-foreground">{k.replace(/_/g, " ")}:</span>{" "}
          <span className="num font-semibold">{Array.isArray(v) ? v.join(", ") : String(v)}</span>
        </span>
      ))}
    </div>
  );
}

function HopRow({ hop }: { hop: Hop }) {
  const ok = hop.status === "completed";
  return (
    <motion.li
      layout
      initial={{ opacity: 0, x: -8 }}
      animate={{ opacity: 1, x: 0 }}
      className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-glass-b bg-ink/[0.03] px-2 py-1 text-[11.5px]"
    >
      <span className="font-semibold text-violet">Orchestrator</span>
      <ArrowRight className="h-3 w-3 text-muted-foreground" aria-label="calls" />
      <span className="font-semibold">{AGENT_LABEL[hop.agent] ?? hop.agent}</span>
      <span className="font-mono text-muted-foreground">.{hop.skill}</span>
      <span className="rounded border border-glass-b px-1 text-[10px] uppercase text-muted-foreground">{hop.mode}</span>
      <span className="num">{Math.round(hop.duration_s * 1000)} ms</span>
      <span className="num text-muted-foreground">{fmtNumber(hop.tokens)} tok</span>
      {hop.attempt > 0 && <span className="text-sev-major">retry {hop.attempt}</span>}
      <span className={cn("ml-auto font-semibold", ok ? "text-sev-ok" : "text-sev-critical")}>{ok ? "✓ completed" : `✗ ${hop.status}`}</span>
      {hop.error && <span className="w-full text-sev-critical">{hop.error}</span>}
    </motion.li>
  );
}

function LaneCard({ lane }: { lane: Lane }) {
  const st = STATUS_STYLE[lane.status];
  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className={cn("relative min-w-[150px] flex-1 rounded-xl border bg-ink/[0.03] p-2.5", st.ring)}
    >
      <div className="flex items-center gap-1.5 text-xs">
        <GitBranch className="h-3.5 w-3.5 text-violet" aria-hidden="true" />
        <span className="truncate font-mono" title={lane.name}>
          {lane.name}
        </span>
      </div>
      <div className={cn("mt-1 flex items-center gap-1.5 text-[11px] font-semibold", st.text)}>
        <StatusIcon status={lane.status} className="h-3.5 w-3.5" />
        {st.label}
        {lane.duration_s !== undefined && <span className="num ml-auto font-normal text-muted-foreground">{fmtDuration(lane.duration_s)}</span>}
      </div>
      {lane.summary?.candidates !== undefined && (
        <div className="mt-1 text-[11px] text-muted-foreground">
          <span className="num font-semibold text-ink">{String(lane.summary.candidates)}</span> candidates
        </div>
      )}
      {lane.error && <div className="mt-1 text-[11px] text-sev-critical">{lane.error}</div>}
      {lane.status === "running" && (
        <div className="absolute inset-x-2 bottom-1 h-0.5 overflow-hidden rounded-full bg-cyan/10">
          <div className="h-full w-1/3 animate-[shimmer_1.2s_linear_infinite] bg-cyan" style={{ transform: "translateX(-100%)" }} />
        </div>
      )}
    </motion.div>
  );
}

function NodeCard({ node, index, isLast, rebuilds }: { node: TimelineNode; index: number; isLast: boolean; rebuilds: number }) {
  const reduce = useReducedMotion();
  const st = STATUS_STYLE[node.status];
  const looped = (node.id === "build_report" || node.id === "validate_report") && node.attempts > 1;
  return (
    <motion.li
      layout
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: reduce ? 0 : index * 0.05, type: "spring", stiffness: 260, damping: 24 }}
      className="relative pl-12"
      aria-label={`${NODE_LABEL[node.id] ?? node.id}: ${st.label}`}
    >
      {/* connector */}
      {!isLast && (
        <span className="absolute left-[19px] top-10 h-[calc(100%-1rem)] w-0.5 overflow-hidden rounded bg-glass-b" aria-hidden="true">
          <motion.span
            className="block w-full bg-gradient-to-b from-cyan to-violet"
            initial={{ height: 0 }}
            animate={{ height: node.status === "done" || node.status === "paused" ? "100%" : node.status === "running" ? "40%" : 0 }}
            transition={{ duration: reduce ? 0 : 0.6 }}
          />
        </span>
      )}
      {/* node dot */}
      <motion.span
        className={cn("absolute left-0 top-1 grid h-10 w-10 place-items-center rounded-full border-2 bg-bg2", st.ring, st.text)}
        animate={node.status === "running" && !reduce ? { scale: [1, 1.08, 1] } : { scale: 1 }}
        transition={node.status === "running" ? { repeat: Infinity, duration: 1.4 } : { type: "spring" }}
        aria-hidden="true"
      >
        <AnimatePresence mode="wait" initial={false}>
          <motion.span key={node.status} initial={{ scale: 0, rotate: -45 }} animate={{ scale: 1, rotate: 0 }} exit={{ scale: 0 }}>
            <StatusIcon status={node.status} />
          </motion.span>
        </AnimatePresence>
      </motion.span>

      <div className={cn("glass rounded-2xl border p-3.5 transition-shadow", st.ring)}>
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-semibold">{NODE_LABEL[node.id] ?? node.id}</h3>
          <code className="text-[11px] text-muted-foreground">{node.id}</code>
          {looped && (
            <span className="inline-flex items-center gap-1 rounded-full border border-sev-major/50 bg-sev-major/10 px-2 py-0.5 text-[11px] font-semibold text-sev-major">
              <RotateCcw className="h-3 w-3" aria-hidden="true" /> attempt {node.attempts}
              {node.id === "build_report" && rebuilds > 0 ? ` · ${rebuilds} rebuild${rebuilds > 1 ? "s" : ""}` : ""}
            </span>
          )}
          <span className={cn("ml-auto inline-flex items-center gap-1 text-xs font-semibold", st.text)}>{st.label}</span>
          {node.duration_s !== undefined && <span className="num text-xs text-muted-foreground">{fmtDuration(node.duration_s)}</span>}
        </div>
        {node.id === "validate_report" && node.summary?.status === "defects" && (
          <p className="mt-1 text-xs text-sev-major">Report defects found → looping back to build_report (max 2 rebuilds)</p>
        )}
        {(node.summary || node.error) && (
          <div className="mt-2 space-y-1.5">
            {node.id !== "scan" && summaryChips(node.summary)}
            {node.error && (
              <p className="rounded-md border border-sev-critical/40 bg-sev-critical/10 px-2 py-1 font-mono text-[11.5px] text-sev-critical" role="alert">
                {node.error}
              </p>
            )}
          </div>
        )}
        {node.lanes.length > 0 && (
          <div className="mt-3">
            <div className="eyebrow mb-1.5">Parallel groups · {node.lanes.length}</div>
            <div className="flex flex-wrap gap-2">
              {node.lanes.map((l) => (
                <LaneCard key={l.name} lane={l} />
              ))}
            </div>
          </div>
        )}
        {node.hops.length > 0 && (
          <div className="mt-3">
            <div className="eyebrow mb-1.5">A2A hops</div>
            <ul className="space-y-1">
              {node.hops.map((h) => (
                <HopRow key={h.key} hop={h} />
              ))}
            </ul>
          </div>
        )}
      </div>
    </motion.li>
  );
}

export function ScanTimeline({ timeline }: { timeline: Timeline }) {
  return (
    <ol className="flex flex-col gap-4" aria-label="LangGraph node timeline">
      {timeline.nodes.map((n, i) => (
        <NodeCard key={n.id} node={n} index={i} isLast={i === timeline.nodes.length - 1} rebuilds={timeline.rebuilds} />
      ))}
    </ol>
  );
}
