import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { cn } from "@/lib/utils";

export type ShieldKind = "approve" | "warn" | "block" | "override" | "pending";

const COLORS: Record<ShieldKind, string> = {
  approve: "rgb(var(--ok))",
  warn: "rgb(var(--minor))",
  block: "rgb(var(--crit))",
  override: "rgb(var(--violet))",
  pending: "rgb(var(--major))",
};

const LABEL: Record<ShieldKind, string> = {
  approve: "APPROVE",
  warn: "APPROVE · WARNINGS",
  block: "BLOCK",
  override: "APPROVED · OVERRIDE",
  pending: "BLOCKED · AWAITING REVIEW",
};

const SHIELD = "M50 6 L88 20 V48 C88 72 72 88 50 96 C28 88 12 72 12 48 V20 Z";

/**
 * Animated gate verdict: the shield outline draws itself, then a check (approve) or an X (block) is
 * stroked in, followed by a pulse ring. Static when prefers-reduced-motion is set.
 */
export function VerdictShield({ kind, size = 132, caption, className }: { kind: ShieldKind; size?: number; caption?: string; className?: string }) {
  const reduce = useReducedMotion();
  const color = COLORS[kind];
  const draw = (delay: number, duration = 0.6) =>
    reduce
      ? { initial: { pathLength: 1, opacity: 1 }, animate: { pathLength: 1, opacity: 1 } }
      : {
          initial: { pathLength: 0, opacity: 0 },
          animate: { pathLength: 1, opacity: 1, transition: { pathLength: { delay, duration, ease: "easeInOut" as const }, opacity: { delay, duration: 0.01 } } },
        };
  const isCheck = kind === "approve" || kind === "warn" || kind === "override";

  return (
    <div className={cn("flex flex-col items-center gap-3", className)} role="status" aria-live="polite" aria-label={`Gate verdict: ${LABEL[kind]}`}>
      <div className="relative" style={{ width: size, height: size }}>
        {!reduce && kind !== "pending" && (
          <motion.span
            key={`pulse-${kind}`}
            className="absolute inset-0 rounded-full"
            style={{ boxShadow: `0 0 0 2px ${color}` }}
            initial={{ scale: 0.7, opacity: 0 }}
            animate={{ scale: [0.7, 1.25, 1.45], opacity: [0, 0.6, 0] }}
            transition={{ delay: 1.2, duration: 1.6, repeat: 2, ease: "easeOut" }}
            aria-hidden="true"
          />
        )}
        <motion.div
          className="absolute inset-[14%] rounded-full blur-2xl"
          style={{ background: color }}
          initial={{ opacity: 0 }}
          animate={{ opacity: 0.28 }}
          transition={{ delay: reduce ? 0 : 0.9, duration: 0.6 }}
          aria-hidden="true"
        />
        <svg viewBox="0 0 100 100" width={size} height={size} className="relative" aria-hidden="true">
          <motion.path
            key={`shield-${kind}`}
            d={SHIELD}
            fill="none"
            stroke={color}
            strokeWidth={4}
            strokeLinejoin="round"
            {...draw(0, 0.9)}
          />
          <motion.path
            d={SHIELD}
            fill={color}
            initial={{ opacity: 0 }}
            animate={{ opacity: 0.1 }}
            transition={{ delay: reduce ? 0 : 0.8, duration: 0.4 }}
          />
          <AnimatePresence mode="wait">
            {kind === "pending" ? (
              <motion.g key="pending" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                <motion.path d="M50 30 V54" stroke={color} strokeWidth={7} strokeLinecap="round" {...draw(0.9, 0.35)} />
                <motion.circle cx={50} cy={68} r={4.5} fill={color} initial={{ scale: 0 }} animate={{ scale: 1 }} transition={{ delay: reduce ? 0 : 1.3 }} />
              </motion.g>
            ) : isCheck ? (
              <motion.path
                key="check"
                d="M32 52 L45 65 L70 38"
                fill="none"
                stroke={color}
                strokeWidth={7}
                strokeLinecap="round"
                strokeLinejoin="round"
                exit={{ opacity: 0 }}
                {...draw(0.9, 0.45)}
              />
            ) : (
              <motion.g key="x" exit={{ opacity: 0 }}>
                <motion.path d="M35 35 L65 65" stroke={color} strokeWidth={7} strokeLinecap="round" {...draw(0.9, 0.3)} />
                <motion.path d="M65 35 L35 65" stroke={color} strokeWidth={7} strokeLinecap="round" {...draw(1.15, 0.3)} />
              </motion.g>
            )}
          </AnimatePresence>
        </svg>
      </div>
      <motion.div
        initial={reduce ? false : { opacity: 0, y: 6 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: reduce ? 0 : 1.2 }}
        className="text-center"
      >
        <div className="text-lg font-extrabold tracking-[0.12em]" style={{ color, textShadow: `0 0 18px ${color}` }}>
          {LABEL[kind]}
        </div>
        {caption && <p className="mt-1 max-w-md text-sm text-muted-foreground">{caption}</p>}
      </motion.div>
    </div>
  );
}

export function shieldKindFor(decision?: string, status?: string): ShieldKind | null {
  if (status === "overridden" || decision === "approve_override") return "override";
  if (status === "rejected") return "block";
  if (status === "awaiting_review") return "pending";
  if (decision === "approve") return "approve";
  if (decision === "approve_with_warnings") return "warn";
  if (decision === "block") return "block";
  return null;
}
