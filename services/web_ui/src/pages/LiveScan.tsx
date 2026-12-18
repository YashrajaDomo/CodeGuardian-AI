import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { Activity, ArrowLeft, FileText, GitPullRequest, ShieldCheck, ShieldX, Wifi, WifiOff } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";
import { SeverityBadge, StatusBadge } from "@/components/badges";
import { BlockSkeleton, ErrorState, PageHeader } from "@/components/common";
import { Page } from "@/components/motion";
import { OverrideDialog, type ReviewAction } from "@/components/OverrideDialog";
import { ScanTimeline } from "@/components/ScanTimeline";
import { shieldKindFor, VerdictShield } from "@/components/VerdictShield";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { fmtDuration, fmtNumber, NODE_LABEL, SEVERITIES, shortId } from "@/lib/format";
import { buildTimeline } from "@/lib/timeline";
import { useScanEvents, type StreamState } from "@/lib/useScanEvents";
import type { RunStatus } from "@/lib/types";

const STREAM_LABEL: Record<StreamState, string> = {
  idle: "Idle",
  connecting: "Connecting…",
  open: "Live",
  reconnecting: "Reconnecting…",
  closed: "Stream ended",
  error: "Connection lost",
};

export function LiveScanPage() {
  const { scanId = "" } = useParams();
  const stream = useScanEvents(scanId);
  const detail = useQuery({
    queryKey: ["scan", scanId],
    queryFn: () => api.scan(scanId),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 4000 : false),
  });
  const [review, setReview] = useState<ReviewAction | null>(null);

  // refresh the run record when the stream finishes
  const { refetch } = detail;
  useEffect(() => {
    if (stream.finished) void refetch();
  }, [stream.finished, refetch]);

  const timeline = useMemo(() => buildTimeline(stream.events, detail.data?.mode), [stream.events, detail.data?.mode]);
  const status = (stream.finalStatus ?? detail.data?.status) as RunStatus | undefined;
  const decision = timeline.decision?.decision ?? detail.data?.decision?.decision;
  const shield = detail.data?.mode === "pr" && status && status !== "running" ? shieldKindFor(decision, status) : null;

  // aria-live announcement of the latest node transition
  const last = [...stream.events].reverse().find((e) => e.type.startsWith("node_") || e.type === "run_finished" || e.type === "decision");
  const announcement = last
    ? last.type === "run_finished"
      ? `Run finished: ${last.status}`
      : last.type === "decision"
        ? `Gate decision: ${last.decision}`
        : `${NODE_LABEL[last.node ?? ""] ?? last.node}${last.group ? ` (${last.group})` : ""} ${last.type.replace("node_", "")}`
    : "";

  // Only toast for runs watched while running (not when opening a finished scan).
  const watchedLive = useRef(false);
  if (detail.data?.status === "running") watchedLive.current = true;
  const announced = useRef(false);
  useEffect(() => {
    if (stream.finished && watchedLive.current && !announced.current && stream.events.length > 1) {
      announced.current = true;
      const s = stream.finalStatus;
      if (s === "completed") toast.success("Scan completed");
      else if (s === "awaiting_review") toast.warning("PR blocked · awaiting human review");
      else if (s === "failed") toast.error("Scan failed (fail closed)");
      else if (s) toast.info(`Run ${s}`);
    }
  }, [stream.finished, stream.finalStatus, stream.events.length]);

  const d = detail.data;
  const hasReport = Boolean(d?.urls?.json);
  const totalTokens = timeline.nodes.flatMap((n) => n.hops).reduce((a, h) => a + h.tokens, 0);
  const hops = timeline.nodes.flatMap((n) => n.hops).length;

  return (
    <Page title="Live scan">
      <PageHeader
        title="Live scan"
        description={
          <span className="font-mono">
            {scanId} {d ? `· ${d.mode === "pr" && d.pr ? `${d.pr.owner}/${d.pr.repo}#${d.pr.number}` : d.repo}` : ""}
          </span>
        }
        icon={<Activity className="h-5 w-5" />}
        actions={
          <>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${
                stream.state === "open" ? "border-sev-ok/50 text-sev-ok" : stream.state === "error" ? "border-sev-critical/50 text-sev-critical" : "border-glass-b text-muted-foreground"
              }`}
            >
              {stream.state === "error" ? <WifiOff className="h-3.5 w-3.5" aria-hidden="true" /> : <Wifi className="h-3.5 w-3.5" aria-hidden="true" />}
              {STREAM_LABEL[stream.state]}
              {stream.state === "open" && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-sev-ok" aria-hidden="true" />}
            </span>
            {status && <StatusBadge status={status} />}
            <Button asChild variant="outline" size="sm">
              <Link to="/scan">
                <ArrowLeft /> New scan
              </Link>
            </Button>
          </>
        }
      />
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {announcement}
      </div>

      {detail.isError && <ErrorState error={detail.error} onRetry={() => detail.refetch()} />}

      <div className="grid gap-4 xl:grid-cols-[1fr_360px]">
        <section aria-label="Timeline">
          {stream.events.length === 0 ? (
            <BlockSkeleton lines={8} />
          ) : (
            <ScanTimeline timeline={timeline} />
          )}
        </section>

        <aside className="flex flex-col gap-4" aria-label="Result">
          {shield && (
            <motion.div initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }}>
              <Card className="py-6">
                <CardContent className="flex flex-col items-center gap-4 pb-0">
                  <VerdictShield key={`${shield}-${status}`} kind={shield} caption={timeline.decision?.reason ?? d?.decision?.reason} />
                  {status === "awaiting_review" && (
                    <div className="flex flex-wrap justify-center gap-2">
                      <Button variant="success" onClick={() => setReview("override")}>
                        <ShieldCheck /> Override
                      </Button>
                      <Button variant="destructive" onClick={() => setReview("reject")}>
                        <ShieldX /> Reject
                      </Button>
                    </div>
                  )}
                  {d?.review && (
                    <p className="text-center text-xs text-muted-foreground">
                      {d.review.action === "approve" ? "Overridden" : "Rejected"} by <strong className="text-ink">{d.review.user}</strong>: “{d.review.reason}”
                    </p>
                  )}
                </CardContent>
              </Card>
            </motion.div>
          )}

          <Card>
            <CardHeader>
              <CardTitle>Run summary</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              {!d ? (
                <BlockSkeleton lines={3} className="border-0 p-0 shadow-none" />
              ) : (
                <>
                  <dl className="grid grid-cols-2 gap-x-3 gap-y-2 text-xs">
                    <dt className="text-muted-foreground">Mode</dt>
                    <dd className="uppercase">{d.mode}</dd>
                    <dt className="text-muted-foreground">Duration</dt>
                    <dd className="num">{fmtDuration(d.duration_s)}</dd>
                    <dt className="text-muted-foreground">A2A hops</dt>
                    <dd className="num">{hops}</dd>
                    <dt className="text-muted-foreground">Tokens</dt>
                    <dd className="num">{fmtNumber(d.tokens?.total_tokens ?? totalTokens)}</dd>
                    <dt className="text-muted-foreground">Report rebuilds</dt>
                    <dd className="num">{timeline.rebuilds}</dd>
                    <dt className="text-muted-foreground">Groups</dt>
                    <dd className="truncate font-mono" title={d.groups?.join(", ")}>
                      {d.groups?.length ? d.groups.length : "–"}
                    </dd>
                  </dl>
                  {d.summary && (
                    <div className="space-y-2">
                      <div className="eyebrow">Findings · risk {d.summary.risk_rating}</div>
                      <div className="flex flex-wrap gap-1.5">
                        {SEVERITIES.map((s) => (
                          <SeverityBadge key={s} severity={s} count={d.summary?.by_severity?.[s] ?? 0} />
                        ))}
                      </div>
                    </div>
                  )}
                  {d.errors && d.errors.length > 0 && (
                    <ul className="space-y-1 rounded-lg border border-sev-critical/40 bg-sev-critical/10 p-2 font-mono text-[11px] text-sev-critical" role="alert">
                      {d.errors.map((e) => (
                        <li key={e}>{e}</li>
                      ))}
                    </ul>
                  )}
                  <div className="flex flex-wrap gap-2 pt-1">
                    {hasReport && (
                      <Button asChild>
                        <Link to={`/reports/${scanId}`}>
                          <FileText /> Open report
                        </Link>
                      </Button>
                    )}
                    {d.mode === "pr" && (
                      <Button asChild variant="outline">
                        <Link to="/prs">
                          <GitPullRequest /> PR gate
                        </Link>
                      </Button>
                    )}
                  </div>
                  {!hasReport && status === "running" && <p className="text-xs text-muted-foreground">The report becomes available after the publish node.</p>}
                </>
              )}
            </CardContent>
          </Card>
          <p className="text-center font-mono text-[11px] text-muted-foreground">correlation id · {shortId(scanId)}</p>
        </aside>
      </div>

      {d && review && (
        <OverrideDialog
          run={d}
          action={review}
          open={review !== null}
          onOpenChange={(o) => !o && setReview(null)}
          onDone={() => {
            announced.current = false;
            watchedLive.current = true;
            stream.restart();
            void detail.refetch();
          }}
        />
      )}
    </Page>
  );
}
