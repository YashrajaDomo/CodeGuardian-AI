import { useQuery } from "@tanstack/react-query";
import { Brain, CheckCircle2, CircleDot, History, MessageSquareWarning, Search, UserCheck } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { SeverityBadge } from "@/components/badges";
import { BlockSkeleton, EmptyState, ErrorState, PageHeader } from "@/components/common";
import { FEEDBACK_LABEL } from "@/components/FeedbackDialog";
import { KpiCard } from "@/components/KpiCard";
import { Page, Stagger, StaggerItem } from "@/components/motion";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import { fmtDate, fmtRelative, shortId } from "@/lib/format";
import { cn } from "@/lib/utils";

type FixFilter = "all" | "open" | "fixed";

export function MemoryPage() {
  const repos = useQuery({ queryKey: ["memory-repos"], queryFn: api.memoryRepos });
  const [repo, setRepo] = useState("");
  useEffect(() => {
    if (!repo && repos.data?.length) setRepo(repos.data.find((r) => r.repo.includes("seeded"))?.repo ?? repos.data[0].repo);
  }, [repos.data, repo]);

  const findings = useQuery({ queryKey: ["memory-findings", repo], queryFn: () => api.memoryFindings(repo), enabled: !!repo });
  const feedback = useQuery({ queryKey: ["feedback", repo], queryFn: () => api.feedback(repo), enabled: !!repo });
  const overrides = useQuery({ queryKey: ["overrides"], queryFn: api.overrides });

  const [q, setQ] = useState("");
  const [fix, setFix] = useState<FixFilter>("all");
  const rows = useMemo(() => {
    const needle = q.toLowerCase();
    return (findings.data ?? [])
      .filter((h) => fix === "all" || h.fix_status === fix)
      .filter((h) => !needle || `${h.fingerprint} ${h.finding.title ?? ""} ${h.finding.file_path ?? ""} ${h.finding.rule_id ?? ""}`.toLowerCase().includes(needle))
      .sort((a, b) => (b.last_seen ?? "").localeCompare(a.last_seen ?? ""));
  }, [findings.data, q, fix]);
  const open = (findings.data ?? []).filter((h) => h.fix_status === "open").length;
  const fixed = (findings.data ?? []).length - open;

  return (
    <Page title="Memory">
      <PageHeader
        title="Memory"
        description="What CodeGuardian remembers per repository: finding history, developer feedback and PR overrides"
        icon={<Brain className="h-5 w-5" />}
        actions={
          <div className="grid gap-1 sm:w-72">
            <Label htmlFor="mem-repo">Repository</Label>
            {repos.isPending ? (
              <div className="h-9 animate-pulse rounded-md bg-ink/10" />
            ) : (
              <Select value={repo} onValueChange={setRepo}>
                <SelectTrigger id="mem-repo">
                  <SelectValue placeholder="Select a repository" />
                </SelectTrigger>
                <SelectContent>
                  {(repos.data ?? []).map((r) => (
                    <SelectItem key={r.repo} value={r.repo}>
                      {r.repo} · {r.scans} scan{r.scans === 1 ? "" : "s"}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </div>
        }
      />
      {repos.isError && <ErrorState error={repos.error} onRetry={() => repos.refetch()} />}
      {repos.data && repos.data.length === 0 && (
        <EmptyState title="Memory is empty">
          Run a <Link to="/scan">scan</Link> first; findings, feedback and overrides are remembered per repository.
        </EmptyState>
      )}

      {repo && (
        <>
          <Stagger className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StaggerItem>
              <KpiCard label="Tracked findings" value={findings.data?.length ?? 0} icon={<History className="h-4 w-4" />} />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Open" value={open} icon={<CircleDot className="h-4 w-4" />} tone="major" />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Fixed" value={fixed} icon={<CheckCircle2 className="h-4 w-4" />} tone="ok" />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Feedback decisions" value={feedback.data?.length ?? 0} icon={<MessageSquareWarning className="h-4 w-4" />} tone="violet" />
            </StaggerItem>
          </Stagger>

          <Card>
            <CardHeader className="gap-3 sm:flex-row sm:items-end sm:justify-between">
              <div className="space-y-1">
                <CardTitle>Findings history</CardTitle>
                <CardDescription>Fingerprints are stable across scans: new → existing → fixed</CardDescription>
              </div>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                <Tabs value={fix} onValueChange={(v) => setFix(v as FixFilter)}>
                  <TabsList>
                    <TabsTrigger value="all">All</TabsTrigger>
                    <TabsTrigger value="open">Open</TabsTrigger>
                    <TabsTrigger value="fixed">Fixed</TabsTrigger>
                  </TabsList>
                </Tabs>
                <div className="relative sm:w-64">
                  <Label htmlFor="mem-q" className="sr-only">
                    Search history
                  </Label>
                  <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden="true" />
                  <Input id="mem-q" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Title, file, fingerprint…" className="pl-8" />
                </div>
              </div>
            </CardHeader>
            <CardContent>
              {findings.isPending && <BlockSkeleton lines={8} className="border-0 shadow-none" />}
              {findings.isError && <ErrorState error={findings.error} onRetry={() => findings.refetch()} />}
              {findings.data &&
                (rows.length === 0 ? (
                  <EmptyState title="No findings in memory for this filter" />
                ) : (
                  <div className="max-h-[560px] overflow-auto">
                    <Table>
                      <caption className="sr-only">Findings history for {repo}</caption>
                      <TableHeader className="sticky top-0 z-10 bg-popover/90 backdrop-blur">
                        <TableRow className="hover:bg-transparent">
                          <TableHead>Fingerprint</TableHead>
                          <TableHead>Finding</TableHead>
                          <TableHead className="hidden md:table-cell">First seen</TableHead>
                          <TableHead className="hidden md:table-cell">Last seen</TableHead>
                          <TableHead className="text-right">Seen</TableHead>
                          <TableHead>Status</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {rows.map((h) => (
                          <TableRow key={h.id}>
                            <TableCell className="font-mono text-[11px] text-muted-foreground">{h.fingerprint}</TableCell>
                            <TableCell>
                              <div className="flex flex-wrap items-center gap-2">
                                {h.finding.severity && <SeverityBadge severity={h.finding.severity} />}
                                <span className="font-medium">{h.finding.title}</span>
                              </div>
                              <div className="font-mono text-[11px] text-muted-foreground">
                                {h.finding.file_path}
                                {h.finding.start_line ? `:${h.finding.start_line}` : ""}
                              </div>
                            </TableCell>
                            <TableCell className="hidden text-xs md:table-cell">{fmtDate(h.first_seen)}</TableCell>
                            <TableCell className="hidden text-xs md:table-cell">{fmtDate(h.last_seen)}</TableCell>
                            <TableCell className="num text-right">{h.times_seen}×</TableCell>
                            <TableCell>
                              <span
                                className={cn(
                                  "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold",
                                  h.fix_status === "fixed" ? "border-sev-ok/50 text-sev-ok" : "border-sev-major/50 text-sev-major",
                                )}
                              >
                                {h.fix_status === "fixed" ? <CheckCircle2 className="h-3 w-3" aria-hidden="true" /> : <CircleDot className="h-3 w-3" aria-hidden="true" />}
                                {h.fix_status}
                              </span>
                            </TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </div>
                ))}
            </CardContent>
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>
                  <MessageSquareWarning className="h-4 w-4 text-violet" aria-hidden="true" /> Feedback decisions (suppressions)
                </CardTitle>
                <CardDescription>False positives and accepted risks are suppressed in future scans of {repo}</CardDescription>
              </CardHeader>
              <CardContent>
                {feedback.isPending && <BlockSkeleton lines={4} className="border-0 shadow-none" />}
                {feedback.isError && <ErrorState error={feedback.error} />}
                {feedback.data &&
                  (feedback.data.length === 0 ? (
                    <EmptyState title="No feedback yet">Use the feedback buttons on a finding in any report.</EmptyState>
                  ) : (
                    <ul className="space-y-2">
                      {feedback.data.map((d) => (
                        <li key={d.id ?? d.fingerprint} className="rounded-lg border border-glass-b p-2.5">
                          <div className="flex flex-wrap items-center gap-2 text-sm">
                            <span
                              className={cn(
                                "rounded-full border px-2 py-0.5 text-[11px] font-semibold",
                                d.decision === "false_positive" ? "border-violet/50 text-violet" : d.decision === "fixed" ? "border-sev-ok/50 text-sev-ok" : "border-sev-major/50 text-sev-major",
                              )}
                            >
                              {FEEDBACK_LABEL[d.decision] ?? d.decision}
                            </span>
                            <span className="font-mono text-xs">{d.finding_id ?? d.fingerprint}</span>
                            {d.rule_id && <code className="text-[11px] text-muted-foreground">{d.rule_id}</code>}
                            <span className="ml-auto text-[11px] text-muted-foreground">
                              {d.user} · {fmtRelative(d.created_at)}
                            </span>
                          </div>
                          {d.file_path && <div className="mt-0.5 font-mono text-[11px] text-muted-foreground">{d.file_path}</div>}
                          <p className="mt-1 text-xs">{d.reason}</p>
                        </li>
                      ))}
                    </ul>
                  ))}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>
                  <UserCheck className="h-4 w-4 text-sev-major" aria-hidden="true" /> PR override audit log
                </CardTitle>
                <CardDescription>Every human override of a blocked PR, across repositories</CardDescription>
              </CardHeader>
              <CardContent>
                {overrides.isPending && <BlockSkeleton lines={4} className="border-0 shadow-none" />}
                {overrides.isError && <ErrorState error={overrides.error} />}
                {overrides.data &&
                  (overrides.data.length === 0 ? (
                    <EmptyState title="No overrides recorded">Blocked PRs that a reviewer approves appear here with name and reason.</EmptyState>
                  ) : (
                    <ol className="relative space-y-3 border-l border-glass-b pl-4">
                      {[...overrides.data]
                        .sort((a, b) => b.created_at.localeCompare(a.created_at))
                        .map((o) => (
                          <li key={o.id ?? `${o.scan_id}-${o.created_at}`} className="relative">
                            <span className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full bg-violet shadow-glow-violet" aria-hidden="true" />
                            <div className="flex flex-wrap items-center gap-2 text-sm">
                              <strong>{o.user}</strong>
                              <span className="text-muted-foreground">overrode</span>
                              <span className="font-mono text-xs">
                                {o.repo} #{o.pr_number}
                              </span>
                              <time className="ml-auto text-[11px] text-muted-foreground" dateTime={o.created_at}>
                                {fmtDate(o.created_at)}
                              </time>
                            </div>
                            <p className="mt-0.5 text-xs">“{o.reason}”</p>
                            <Link to={`/reports/${o.scan_id}`} className="text-[11px]">
                              scan {shortId(o.scan_id)} →
                            </Link>
                          </li>
                        ))}
                    </ol>
                  ))}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </Page>
  );
}
