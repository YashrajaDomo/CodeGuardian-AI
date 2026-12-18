import { motion, useReducedMotion } from "framer-motion";
import {
  AlertOctagon,
  AlertTriangle,
  CheckCircle2,
  CircleDashed,
  Clock,
  Info,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  ShieldQuestion,
  ShieldX,
  UserCheck,
  XCircle,
} from "lucide-react";
import type { RunStatus, Severity } from "@/lib/types";
import { SEVERITY_LABEL, type Verdict } from "@/lib/format";
import { cn } from "@/lib/utils";

const SEV_CLASS: Record<Severity, string> = {
  critical: "text-sev-critical border-sev-critical/50 bg-sev-critical/[0.14]",
  major: "text-sev-major border-sev-major/50 bg-sev-major/[0.14]",
  minor: "text-sev-minor border-sev-minor/50 bg-sev-minor/[0.14]",
  info: "text-sev-info border-sev-info/50 bg-sev-info/[0.14]",
};

export const SEV_TEXT: Record<Severity, string> = {
  critical: "text-sev-critical",
  major: "text-sev-major",
  minor: "text-sev-minor",
  info: "text-sev-info",
};

export const SEV_BORDER_L: Record<Severity, string> = {
  critical: "border-l-sev-critical",
  major: "border-l-sev-major",
  minor: "border-l-sev-minor",
  info: "border-l-sev-info",
};

const SEV_ICON = { critical: AlertOctagon, major: AlertTriangle, minor: AlertTriangle, info: Info } as const;

/** Severity pill: icon + text, so colour is never the only signal. */
export function SeverityBadge({ severity, count, className }: { severity: Severity; count?: number; className?: string }) {
  const Icon = SEV_ICON[severity] ?? Info;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-bold uppercase tracking-[0.05em]",
        SEV_CLASS[severity],
        className,
      )}
    >
      <Icon className="h-3 w-3" aria-hidden="true" />
      {SEVERITY_LABEL[severity] ?? severity}
      {count !== undefined && <span className="num ml-0.5">{count}</span>}
    </span>
  );
}

const STATUS_META: Record<RunStatus, { label: string; cls: string; Icon: typeof Clock }> = {
  running: { label: "Running", cls: "text-cyan border-cyan/50 bg-cyan/10", Icon: Loader2 },
  completed: { label: "Completed", cls: "text-sev-ok border-sev-ok/50 bg-sev-ok/10", Icon: CheckCircle2 },
  failed: { label: "Failed", cls: "text-sev-critical border-sev-critical/50 bg-sev-critical/10", Icon: XCircle },
  awaiting_review: { label: "Awaiting review", cls: "text-sev-major border-sev-major/50 bg-sev-major/10", Icon: Clock },
  overridden: { label: "Overridden", cls: "text-violet border-violet/50 bg-violet/10", Icon: UserCheck },
  rejected: { label: "Rejected", cls: "text-sev-critical border-sev-critical/50 bg-sev-critical/10", Icon: ShieldX },
};

export function StatusBadge({ status, className }: { status: RunStatus; className?: string }) {
  const m = STATUS_META[status] ?? { label: status, cls: "text-muted-foreground border-glass-b", Icon: CircleDashed };
  return (
    <span className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-semibold", m.cls, className)}>
      <m.Icon className={cn("h-3 w-3", status === "running" && "animate-spin")} aria-hidden="true" />
      {m.label}
    </span>
  );
}

const VERDICT_META: Record<Verdict, { label: string; cls: string; Icon: typeof ShieldCheck; glow: string }> = {
  approve: { label: "Approve", cls: "text-sev-ok border-sev-ok", Icon: ShieldCheck, glow: "rgb(var(--ok) / .35)" },
  approve_with_warnings: { label: "Approve w/ warnings", cls: "text-sev-minor border-sev-minor", Icon: ShieldAlert, glow: "rgb(var(--minor) / .3)" },
  approve_override: { label: "Approved (override)", cls: "text-violet border-violet", Icon: UserCheck, glow: "rgb(var(--violet) / .35)" },
  overridden: { label: "Overridden", cls: "text-violet border-violet", Icon: UserCheck, glow: "rgb(var(--violet) / .35)" },
  block: { label: "Block", cls: "text-sev-critical border-sev-critical", Icon: ShieldX, glow: "rgb(var(--crit) / .35)" },
  rejected: { label: "Rejected", cls: "text-sev-critical border-sev-critical", Icon: ShieldX, glow: "rgb(var(--crit) / .35)" },
  awaiting_review: { label: "Blocked · awaiting review", cls: "text-sev-major border-sev-major", Icon: Clock, glow: "rgb(var(--major) / .35)" },
  running: { label: "Scanning", cls: "text-cyan border-cyan", Icon: Loader2, glow: "rgb(var(--cyan) / .3)" },
  failed: { label: "Failed (closed)", cls: "text-sev-critical border-sev-critical", Icon: XCircle, glow: "rgb(var(--crit) / .3)" },
  none: { label: "No verdict", cls: "text-muted-foreground border-glass-b", Icon: ShieldQuestion, glow: "transparent" },
};

/** PR verdict pill that pops in (and re-animates when the verdict changes, e.g. after an override). */
export function VerdictBadge({ verdict, className }: { verdict: Verdict; className?: string }) {
  const reduce = useReducedMotion();
  const m = VERDICT_META[verdict] ?? VERDICT_META.none;
  return (
    <motion.span
      key={verdict}
      initial={reduce ? false : { scale: 0.6, opacity: 0 }}
      animate={{ scale: 1, opacity: 1 }}
      transition={{ type: "spring", stiffness: 420, damping: 18 }}
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap rounded-[10px] border px-2.5 py-1 text-[11.5px] font-extrabold uppercase tracking-[0.06em]",
        m.cls,
        className,
      )}
      style={{ boxShadow: `0 0 16px ${m.glow}` }}
    >
      <m.Icon className={cn("h-3.5 w-3.5", verdict === "running" && "animate-spin")} aria-hidden="true" />
      {m.label}
    </motion.span>
  );
}

export function ModeBadge({ mode }: { mode: string }) {
  return mode === "a2a" ? (
    <span className="inline-flex items-center rounded-full border border-violet/50 bg-violet/10 px-2 py-0.5 text-[11px] font-semibold text-violet">A2A</span>
  ) : (
    <span className="inline-flex items-center rounded-full border border-glass-b px-2 py-0.5 text-[11px] font-semibold text-muted-foreground">in-process</span>
  );
}
