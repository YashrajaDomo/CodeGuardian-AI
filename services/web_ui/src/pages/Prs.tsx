import { useQuery } from "@tanstack/react-query";
import { Activity, FileText, GitCommit, GitPullRequest, Send, ShieldCheck, ShieldX, User } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { SeverityBadge, VerdictBadge } from "@/components/badges";
import { CardsSkeleton, EmptyState, ErrorState, PageHeader } from "@/components/common";
import { GithubPostedSheet } from "@/components/GithubPostedSheet";
import { KpiCard } from "@/components/KpiCard";
import { Page, Stagger, StaggerItem } from "@/components/motion";
import { OverrideDialog, type ReviewAction } from "@/components/OverrideDialog";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import { fmtDuration, fmtRelative, SEVERITIES, shortId, verdictOf, type Verdict } from "@/lib/format";
import type { RunRecord } from "@/lib/types";
import { cn } from "@/lib/utils";

const ACCENT: Partial<Record<Verdict, string>> = {
  approve: "before:bg-sev-ok",
  approve_with_warnings: "before:bg-sev-minor",
  approve_override: "before:bg-violet",
  overridden: "before:bg-violet",
  block: "before:bg-sev-critical",
  rejected: "before:bg-sev-critical",
  awaiting_review: "before:bg-sev-major",
  failed: "before:bg-sev-critical",
  running: "before:bg-cyan",
};

type Filter = "all" | "awaiting" | "blocked" | "approved";

export function PrsPage() {
  const q = useQuery({
    queryKey: ["prs"],
    queryFn: () => api.prs(),
    refetchInterval: (query) => (query.state.data?.some((r) => r.status === "running") ? 4000 : 20_000),
  });
  const [filter, setFilter] = useState<Filter>("all");
  const [review, setReview] = useState<{ run: RunRecord; action: ReviewAction } | null>(null);
  const [posted, setPosted] = useState<RunRecord | null>(null);

  const runs = q.data ?? [];
  const counts = useMemo(() => {
    const v = runs.map(verdictOf);
    return {
      total: runs.length,
      awaiting: v.filter((x) => x === "awaiting_review").length,
      blocked: v.filter((x) => x === "block" || x === "rejected" || x === "awaiting_review" || x === "failed").length,
      approved: v.filter((x) => x === "approve" || x === "approve_with_warnings" || x === "overridden" || x === "approve_override").length,
    };
  }, [runs]);

  const shown = runs.filter((r) => {
    const v = verdictOf(r);
    if (filter === "awaiting") return v === "awaiting_review";
    if (filter === "blocked") return ["block", "rejected", "awaiting_review", "failed"].includes(v);
    if (filter === "approved") return ["approve", "approve_with_warnings", "overridden", "approve_override"].includes(v);
    return true;
  });

  return (
    <Page title="Pull requests">
      <PageHeader
        title="PR security gate"
        description="Gate decisions per pull request, human overrides and what was posted to GitHub"
        icon={<GitPullRequest className="h-5 w-5" />}
        actions={
          <Button asChild>
            <Link to="/scan">
              <GitPullRequest /> Scan a PR
            </Link>
          </Button>
        }
      />

      {q.isPending && <CardsSkeleton count={4} />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}

      {q.data && (
        <>
          <Stagger className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StaggerItem>
              <KpiCard label="PR scans" value={counts.total} icon={<GitPullRequest className="h-4 w-4" />} />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Awaiting review" value={counts.awaiting} icon={<User className="h-4 w-4" />} tone="major" />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Blocked" value={counts.blocked} icon={<ShieldX className="h-4 w-4" />} tone="critical" />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Approved" value={counts.approved} icon={<ShieldCheck className="h-4 w-4" />} tone="ok" />
            </StaggerItem>
          </Stagger>

          <Tabs value={filter} onValueChange={(v) => setFilter(v as Filter)}>
            <TabsList>
              <TabsTrigger value="all">All ({counts.total})</TabsTrigger>
              <TabsTrigger value="awaiting">Awaiting review ({counts.awaiting})</TabsTrigger>
              <TabsTrigger value="blocked">Blocked ({counts.blocked})</TabsTrigger>
              <TabsTrigger value="approved">Approved ({counts.approved})</TabsTrigger>
            </TabsList>
          </Tabs>

          {shown.length === 0 ? (
            <EmptyState title="No PR scans here" icon={<GitPullRequest className="h-5 w-5" />}>
              Start a PR scan from <Link to="/scan">New scan</Link> (mock: demo/shop #1 is blocked, #2 approved), or configure the GitHub webhook.
            </EmptyState>
          ) : (
            <Stagger as="ul" className="grid gap-3 xl:grid-cols-2">
              {shown.map((r) => {
                const v = verdictOf(r);
                const gate = r.decision ?? r.gate;
                const counts = gate?.counts ?? r.summary?.by_severity ?? {};
                return (
                  <StaggerItem as="li" key={r.scan_id}>
                    <article
                      className={cn(
                        "glass glass-hover relative h-full overflow-hidden p-4 pl-5 before:absolute before:inset-y-0 before:left-0 before:w-1",
                        ACCENT[v] ?? "before:bg-glass-b",
                      )}
                      aria-labelledby={`pr-${r.scan_id}`}
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0">
                          <h2 id={`pr-${r.scan_id}`} className="truncate text-[15px] font-semibold">
                            {r.pr?.title ?? "Pull request"}
                          </h2>
                          <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
                            <span className="font-mono text-ink">
                              {r.pr ? `${r.pr.owner}/${r.pr.repo}#${r.pr.number}` : r.repo}
                            </span>
                            {r.pr?.author && (
                              <span className="inline-flex items-center gap-1">
                                <User className="h-3 w-3" aria-hidden="true" /> {r.pr.author}
                              </span>
                            )}
                            {r.pr?.head_sha && (
                              <span className="inline-flex items-center gap-1 font-mono">
                                <GitCommit className="h-3 w-3" aria-hidden="true" /> {r.pr.head_sha.slice(0, 7)}
                              </span>
                            )}
                            <span>{fmtRelative(r.created_at)}</span>
                          </div>
                        </div>
                        <VerdictBadge verdict={v} />
                      </div>

                      {gate?.reason && <p className="mt-2 text-sm text-muted-foreground">{gate.reason}</p>}

                      <div className="mt-3 flex flex-wrap items-center gap-1.5">
                        {SEVERITIES.map((s) => (
                          <SeverityBadge key={s} severity={s} count={counts[s] ?? 0} className={(counts[s] ?? 0) === 0 ? "opacity-50" : ""} />
                        ))}
                        <span className="ml-auto font-mono text-[11px] text-muted-foreground">
                          {shortId(r.scan_id)} · {fmtDuration(r.duration_s)}
                        </span>
                      </div>

                      {r.review && (
                        <p className="mt-3 rounded-lg border border-violet/30 bg-violet/5 p-2 text-xs">
                          <strong className={r.review.action === "approve" ? "text-violet" : "text-sev-critical"}>
                            {r.review.action === "approve" ? "Override" : "Rejected"}
                          </strong>{" "}
                          by <strong>{r.review.user}</strong> · {fmtRelative(r.review.at)}: “{r.review.reason}”
                        </p>
                      )}
                      {gate?.fail_closed && <p className="mt-2 text-xs text-sev-critical">Fail-closed: the scan did not complete, so the PR is blocked.</p>}

                      <div className="mt-3 flex flex-wrap gap-2">
                        {r.status === "awaiting_review" && (
                          <>
                            <Button size="sm" variant="success" onClick={() => setReview({ run: r, action: "override" })}>
                              <ShieldCheck /> Override
                            </Button>
                            <Button size="sm" variant="destructive" onClick={() => setReview({ run: r, action: "reject" })}>
                              <ShieldX /> Reject
                            </Button>
                          </>
                        )}
                        {r.urls?.json && (
                          <Button asChild size="sm" variant="outline">
                            <Link to={`/reports/${r.scan_id}`}>
                              <FileText /> Report
                            </Link>
                          </Button>
                        )}
                        <Button asChild size="sm" variant="ghost">
                          <Link to={`/scans/${r.scan_id}/live`}>
                            <Activity /> Timeline
                          </Link>
                        </Button>
                        {r.pr && (
                          <Button size="sm" variant="ghost" onClick={() => setPosted(r)}>
                            <Send /> Posted to GitHub
                          </Button>
                        )}
                      </div>
                    </article>
                  </StaggerItem>
                );
              })}
            </Stagger>
          )}
        </>
      )}

      {review && (
        <OverrideDialog run={review.run} action={review.action} open onOpenChange={(o) => !o && setReview(null)} onDone={() => void q.refetch()} />
      )}
      {posted && <GithubPostedSheet run={posted} open onOpenChange={(o) => !o && setPosted(null)} />}
    </Page>
  );
}
