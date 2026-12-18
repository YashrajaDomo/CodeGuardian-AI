import { AnimatePresence, motion } from "framer-motion";
import { BookOpen, CheckCircle2, ChevronDown, ExternalLink, ShieldOff, ThumbsDown, Wrench } from "lucide-react";
import { useState } from "react";
import { SEV_BORDER_L, SeverityBadge } from "@/components/badges";
import { CodeBlock, FixDiff } from "@/components/CodeView";
import { FEEDBACK_LABEL } from "@/components/FeedbackDialog";
import { Button } from "@/components/ui/button";
import { categoryLabel } from "@/lib/format";
import type { FeedbackDecision, Finding } from "@/lib/types";
import { cn } from "@/lib/utils";

export function cweUrl(cwe?: string | null): string | null {
  const m = cwe?.match(/CWE-(\d+)/i);
  return m ? `https://cwe.mitre.org/data/definitions/${m[1]}.html` : null;
}

export function owaspUrl(owasp?: string | null): string | null {
  const m = owasp?.match(/^(A\d{2}):(\d{4})\s+(.+)$/);
  if (!m) return owasp ? "https://owasp.org/Top10/" : null;
  const slug = encodeURIComponent(m[3].trim().replace(/\s+/g, "_")).replace(/%2D/g, "-");
  return `https://owasp.org/Top10/${m[1]}_${m[2]}-${slug}/`;
}

function safeUrl(u?: string): string | null {
  if (!u) return null;
  return /^https?:\/\//.test(u) ? u : null;
}

export function FindingCard({
  finding,
  feedback,
  onFeedback,
  defaultOpen = false,
}: {
  finding: Finding;
  feedback?: FeedbackDecision;
  onFeedback?: (f: Finding, d: FeedbackDecision) => void;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const f = finding;
  const conf = Math.round((f.confidence ?? 0) * 100);
  const bodyId = `finding-${f.id}`;
  const cwe = cweUrl(f.cwe);
  const owasp = owaspUrl(f.owasp);

  return (
    <article className={cn("glass glass-hover overflow-hidden border-l-[3px] !rounded-[14px]", SEV_BORDER_L[f.severity])} aria-labelledby={`${bodyId}-t`}>
      <h3 className="m-0">
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-controls={bodyId}
          className="flex w-full flex-wrap items-center gap-2 px-4 py-3 text-left focus-visible:shadow-glow"
        >
          <SeverityBadge severity={f.severity} />
          <span className="font-mono text-[11px] text-muted-foreground">{f.id}</span>
          <span id={`${bodyId}-t`} className="min-w-[200px] flex-1 font-semibold">
            {f.title}
          </span>
          <span className="font-mono text-xs text-muted-foreground">
            {f.file_path}:{f.start_line}
            {f.end_line !== f.start_line ? `-${f.end_line}` : ""}
          </span>
          <span className="rounded-md border border-glass-b px-1.5 py-0.5 text-[11px] text-muted-foreground">{categoryLabel(f.category)}</span>
          {f.status === "new" && <span className="rounded-md border border-cyan px-1.5 py-0.5 text-[11px] font-semibold text-cyan">NEW</span>}
          {feedback && <span className="rounded-md border border-violet/60 bg-violet/10 px-1.5 py-0.5 text-[11px] font-semibold text-violet">{FEEDBACK_LABEL[feedback]}</span>}
          <ChevronDown className={cn("h-4 w-4 text-muted-foreground transition-transform", open && "rotate-180")} aria-hidden="true" />
        </button>
      </h3>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            id={bodyId}
            key="body"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.25, ease: "easeOut" }}
            className="overflow-hidden"
          >
            <div className="space-y-4 px-4 pb-4">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted-foreground">
                {f.rule_id && (
                  <span>
                    Rule <code className="text-ink">{f.rule_id}</code>
                  </span>
                )}
                {f.cwe && (
                  <a href={cwe ?? undefined} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1">
                    {f.cwe} <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </a>
                )}
                {f.owasp && (
                  <a href={owasp ?? undefined} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1">
                    {f.owasp} <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </a>
                )}
                <span className="flex items-center gap-2">
                  Confidence
                  <span className="relative h-1.5 w-24 overflow-hidden rounded-full bg-ink/10" role="meter" aria-valuenow={conf} aria-valuemin={0} aria-valuemax={100} aria-label="Confidence">
                    <motion.span
                      className={cn("absolute inset-y-0 left-0 rounded-full", conf >= 80 ? "bg-sev-ok" : conf >= 60 ? "bg-cyan" : "bg-sev-major")}
                      initial={{ width: 0 }}
                      animate={{ width: `${conf}%` }}
                      transition={{ duration: 0.6 }}
                    />
                  </span>
                  <span className="num font-semibold text-ink">{conf}%</span>
                </span>
              </div>

              <CodeBlock code={f.evidence} startLine={f.start_line} highlight={[f.start_line, f.end_line]} label={`${f.file_path} · evidence`} />

              <div className="space-y-1.5">
                <h4 className="eyebrow">Explanation</h4>
                <p className="text-sm leading-relaxed">{f.explanation}</p>
                {f.validation_note && (
                  <p className="text-xs text-muted-foreground">
                    <CheckCircle2 className="mr-1 inline h-3.5 w-3.5 text-sev-ok" aria-hidden="true" />
                    Validator: {f.validation_note}
                  </p>
                )}
              </div>

              {(f.suggested_fix || f.fix_example) && (
                <div className="space-y-1.5">
                  <h4 className="eyebrow flex items-center gap-1.5">
                    <Wrench className="h-3.5 w-3.5" aria-hidden="true" /> Suggested fix
                  </h4>
                  {f.suggested_fix && <p className="text-sm">{f.suggested_fix}</p>}
                  {f.fix_example && <FixDiff before={f.evidence} after={f.fix_example} startLine={f.start_line} file={f.file_path} />}
                </div>
              )}

              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-2">
                  {f.tools && f.tools.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="eyebrow">Tools</span>
                      {f.tools.map((t) => (
                        <span key={t} className="rounded-full border border-violet/40 bg-violet/10 px-2 py-0.5 font-mono text-[11px] text-violet">
                          {t}
                        </span>
                      ))}
                    </div>
                  )}
                  {f.citations && f.citations.length > 0 && (
                    <div>
                      <span className="eyebrow flex items-center gap-1.5">
                        <BookOpen className="h-3.5 w-3.5" aria-hidden="true" /> Citations
                      </span>
                      <ul className="mt-1 space-y-0.5 text-xs">
                        {f.citations.map((c, i) => {
                          const u = safeUrl(c.url);
                          return (
                            <li key={i}>
                              {u ? (
                                <a href={u} target="_blank" rel="noreferrer noopener">
                                  {c.title}
                                </a>
                              ) : (
                                <span>{c.title}</span>
                              )}{" "}
                              <span className="text-muted-foreground">· {c.source}</span>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  )}
                  <div className="font-mono text-[10.5px] text-muted-foreground">fingerprint {f.fingerprint}</div>
                </div>
                {onFeedback && (
                  <div className="flex flex-wrap gap-1.5" role="group" aria-label={`Feedback for ${f.id}`}>
                    <Button size="sm" variant="outline" onClick={() => onFeedback(f, "false_positive")}>
                      <ThumbsDown /> False positive
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => onFeedback(f, "accepted_risk")}>
                      <ShieldOff /> Accepted risk
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => onFeedback(f, "fixed")}>
                      <CheckCircle2 /> Fixed
                    </Button>
                  </div>
                )}
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </article>
  );
}
