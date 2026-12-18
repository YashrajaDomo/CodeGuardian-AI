import { useQuery } from "@tanstack/react-query";
import { CheckSquare, FileWarning, Send, MessageSquare, PlayCircle, RefreshCw } from "lucide-react";
import { EmptyState, ErrorState, BlockSkeleton } from "@/components/common";
import { SeverityBadge } from "@/components/badges";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { api, ApiError } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import type { GithubMockEvent, RunRecord, Severity } from "@/lib/types";
import { cn } from "@/lib/utils";

const LEVEL_SEV: Record<string, Severity> = { failure: "critical", warning: "major", notice: "info" };

function relevant(ev: GithubMockEvent, run: RunRecord): boolean {
  const pr = run.pr;
  if (!pr) return false;
  if (run.created_at && ev.at < run.created_at.slice(0, 19)) return false;
  if (ev.kind === "check_run") return ev.id === pr.check_run_id || ev.head_sha === pr.head_sha;
  if (ev.kind === "check_run_update") return ev.check_run_id === pr.check_run_id;
  return ev.number === pr.number;
}

const KIND_META: Record<string, { label: string; Icon: typeof Send }> = {
  check_run: { label: "Check run created", Icon: PlayCircle },
  check_run_update: { label: "Check run completed", Icon: CheckSquare },
  review: { label: "Pull request review", Icon: FileWarning },
  comment: { label: "PR comment", Icon: MessageSquare },
};

export function GithubPostedSheet({ run, open, onOpenChange }: { run: RunRecord; open: boolean; onOpenChange: (o: boolean) => void }) {
  const pr = run.pr;
  const q = useQuery({
    queryKey: ["github-mock", pr?.owner, pr?.repo],
    queryFn: () => api.githubMock(pr!.owner, pr!.repo),
    enabled: open && Boolean(pr),
    retry: false,
  });
  const events = (q.data ?? []).filter((e) => relevant(e, run));

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right">
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <Send className="h-5 w-5" aria-hidden="true" /> Posted to GitHub
          </SheetTitle>
          <SheetDescription>
            {pr ? `${pr.owner}/${pr.repo}#${pr.number}` : run.repo} · events since this scan started (check runs, annotations, reviews, comments)
          </SheetDescription>
        </SheetHeader>
        <div className="mt-4 space-y-3">
          {q.isPending && <BlockSkeleton lines={6} />}
          {q.isError &&
            (q.error instanceof ApiError && q.error.status === 404 ? (
              <EmptyState title="GitHub mock not active">The orchestrator talks to real GitHub; open the pull request on github.com to see the posted check run and review.</EmptyState>
            ) : (
              <ErrorState error={q.error} onRetry={() => q.refetch()} />
            ))}
          {q.data && events.length === 0 && <EmptyState title="Nothing posted for this scan" icon={<RefreshCw className="h-5 w-5" />} />}
          <ol className="space-y-3">
            {events.map((e, i) => {
              const m = KIND_META[e.kind] ?? { label: e.kind, Icon: Send };
              const failed = e.conclusion === "failure" || e.event === "REQUEST_CHANGES";
              return (
                <li key={i} className={cn("rounded-xl border p-3", failed ? "border-sev-critical/40" : "border-glass-b")}>
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <m.Icon className="h-4 w-4 text-cyan" aria-hidden="true" />
                    <span className="font-semibold">{m.label}</span>
                    {e.status && <span className="rounded border border-glass-b px-1.5 text-[11px]">{e.status}</span>}
                    {e.conclusion && (
                      <span className={cn("rounded border px-1.5 text-[11px] font-semibold", e.conclusion === "success" ? "border-sev-ok/50 text-sev-ok" : e.conclusion === "failure" ? "border-sev-critical/50 text-sev-critical" : "border-sev-minor/50 text-sev-minor")}>
                        {e.conclusion}
                      </span>
                    )}
                    {e.event && (
                      <span className={cn("rounded border px-1.5 text-[11px] font-semibold", e.event === "APPROVE" ? "border-sev-ok/50 text-sev-ok" : e.event === "REQUEST_CHANGES" ? "border-sev-critical/50 text-sev-critical" : "border-glass-b")}>
                        {e.event}
                      </span>
                    )}
                    <time className="ml-auto text-[11px] text-muted-foreground" dateTime={e.at}>
                      {fmtDate(e.at)}
                    </time>
                  </div>
                  {e.title && <div className="mt-1 text-sm font-medium">{e.title}</div>}
                  {(e.summary || e.body) && (
                    <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap rounded-lg bg-code p-2 font-mono text-[11.5px] leading-relaxed">{e.summary ?? e.body}</pre>
                  )}
                  {e.annotations && e.annotations.length > 0 && (
                    <div className="mt-2 space-y-1.5">
                      <div className="eyebrow">Annotations ({e.annotations.length})</div>
                      {e.annotations.map((a, j) => (
                        <div key={j} className="rounded-lg border border-glass-b p-2 text-xs">
                          <div className="flex flex-wrap items-center gap-2">
                            <SeverityBadge severity={LEVEL_SEV[a.annotation_level] ?? "info"} />
                            <code>
                              {a.path}:{a.start_line}
                            </code>
                          </div>
                          <div className="mt-1 font-medium">{a.title}</div>
                          <p className="mt-0.5 whitespace-pre-wrap text-muted-foreground">{a.message}</p>
                        </div>
                      ))}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      </SheetContent>
    </Sheet>
  );
}
