import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  CheckCircle2,
  Download,
  ExternalLink,
  FileCode2,
  FileJson,
  FileText,
  FilterX,
  KeyRound,
  ListChecks,
  Package,
  Search,
  ShieldCheck,
  Sparkles,
  XCircle,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { SeverityBadge, VerdictBadge } from "@/components/badges";
import { ChartCard, GlassTooltip, useAxisProps } from "@/components/charts";
import { BlockSkeleton, CardsSkeleton, EmptyState, ErrorState, PageHeader } from "@/components/common";
import { FeedbackDialog } from "@/components/FeedbackDialog";
import { FindingCard } from "@/components/FindingCard";
import { Page, Stagger, StaggerItem } from "@/components/motion";
import { KpiCard } from "@/components/KpiCard";
import { SeverityDonut } from "@/components/SeverityDonut";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, ApiError, reportFileUrl } from "@/lib/api";
import { CATEGORIES, categoryLabel, fmtDate, fmtDuration, fmtNumber, SEVERITIES, verdictOf } from "@/lib/format";
import { usePalette } from "@/lib/theme";
import type { FeedbackDecision, Finding, Report, RunStatus, Severity } from "@/lib/types";
import { cn } from "@/lib/utils";

const ALL = "all";

function useFilters() {
  const [params, setParams] = useSearchParams();
  const get = (k: string) => params.get(k) ?? "";
  const setMany = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (!v || v === ALL) next.delete(k);
      else next.set(k, v);
    }
    setParams(next, { replace: true });
  };
  const sev = get("sev") ? (get("sev").split(",") as Severity[]) : [];
  return {
    sev,
    toggleSev: (s: Severity) => setMany({ sev: (sev.includes(s) ? sev.filter((x) => x !== s) : [...sev, s]).join(",") }),
    cat: get("cat") || ALL,
    status: get("status") || ALL,
    tool: get("tool") || ALL,
    file: get("file"),
    q: get("q"),
    tab: get("tab") || "findings",
    set: (k: string, v: string) => setMany({ [k]: v }),
    setMany,
    clear: () => setParams(get("tab") ? { tab: get("tab") } : {}, { replace: true }),
    active: ["sev", "cat", "status", "tool", "file", "q"].some((k) => params.has(k)),
  };
}

function resolveIds(ids: Array<string | Finding>, byId: Map<string, Finding>): Finding[] {
  return ids.map((x) => (typeof x === "string" ? byId.get(x) : x)).filter((x): x is Finding => Boolean(x));
}

export function ReportPage() {
  const { scanId = "" } = useParams();
  const q = useQuery({ queryKey: ["report", scanId], queryFn: () => api.report(scanId) });
  const run = useQuery({ queryKey: ["scan", scanId], queryFn: () => api.scan(scanId), retry: false });

  return (
    <Page title="Report">
      {q.isPending && (
        <>
          <BlockSkeleton lines={2} />
          <CardsSkeleton count={6} className="xl:grid-cols-6" />
          <BlockSkeleton lines={10} />
        </>
      )}
      {q.isError &&
        (q.error instanceof ApiError && q.error.status === 404 ? (
          <EmptyState title="Report not available yet" icon={<FileText className="h-5 w-5" />}>
            The scan may still be running or it failed before publishing. <Link to={`/scans/${scanId}/live`}>Open the live view</Link>.
          </EmptyState>
        ) : (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ))}
      {q.data && <ReportView report={q.data} scanId={scanId} status={run.data?.status} />}
    </Page>
  );
}

function ReportView({ report: r, scanId, status }: { report: Report; scanId: string; status?: RunStatus }) {
  const f = useFilters();
  const p = usePalette();
  const axis = useAxisProps();
  const [fb, setFb] = useState<{ finding: Finding; decision: FeedbackDecision } | null>(null);
  const [marked, setMarked] = useState<Record<string, FeedbackDecision>>({});
  const feedbackQ = useQuery({ queryKey: ["feedback", r.scan.repo_url], queryFn: () => api.feedback(r.scan.repo_url) });
  const feedbackByFp = useMemo(() => {
    const m: Record<string, FeedbackDecision> = {};
    for (const d of feedbackQ.data ?? []) m[d.fingerprint] = d.decision;
    return { ...m, ...marked };
  }, [feedbackQ.data, marked]);

  const byId = useMemo(() => new Map(r.findings.map((x) => [x.id, x])), [r.findings]);
  const tools = useMemo(() => Array.from(new Set(r.findings.flatMap((x) => x.tools ?? []))).sort(), [r.findings]);

  const filtered = useMemo(() => {
    const needle = f.q.toLowerCase();
    const file = f.file.toLowerCase();
    return r.findings.filter(
      (x) =>
        (f.sev.length === 0 || f.sev.includes(x.severity)) &&
        (f.cat === ALL || x.category === f.cat) &&
        (f.status === ALL || x.status === f.status) &&
        (f.tool === ALL || (x.tools ?? []).includes(f.tool)) &&
        (!file || x.file_path.toLowerCase().includes(file)) &&
        (!needle ||
          [x.title, x.explanation, x.evidence, x.rule_id, x.cwe, x.owasp, x.id, x.suggested_fix].some((s) => s?.toLowerCase().includes(needle))),
    );
  }, [r.findings, f.sev, f.cat, f.status, f.tool, f.file, f.q]);

  const gate = r.scan.gate;
  const verdict = r.scan.mode === "pr" ? verdictOf({ status: status ?? "completed", gate }) : null;
  const secrets = resolveIds(r.secrets, byId);
  const deps = resolveIds(r.dependencies, byId);
  const smells = resolveIds(r.code_quality.smells, byId);
  const openFeedback = (finding: Finding, decision: FeedbackDecision) => setFb({ finding, decision });

  return (
    <>
      <PageHeader
        title={r.scan.repo_url}
        icon={<FileText className="h-5 w-5" />}
        description={
          <span className="flex flex-wrap gap-x-3 gap-y-1">
            <span className="font-mono">{r.scan.scan_id}</span>
            {r.scan.commit && <span className="font-mono">commit {r.scan.commit.slice(0, 18)}</span>}
            <span>model {r.scan.model}</span>
            <span>prompt {r.scan.prompt_version}</span>
            <span>RAG {r.scan.rag ? "on" : "off"}</span>
            <span>{fmtDate(r.scan.scanned_at)}</span>
          </span>
        }
        actions={
          <>
            <Button asChild variant="outline" size="sm">
              <a href={reportFileUrl(scanId, "html")} target="_blank" rel="noreferrer">
                <ExternalLink /> View HTML
              </a>
            </Button>
            <Button asChild variant="outline" size="sm">
              <a href={reportFileUrl(scanId, "html", true)} download aria-label="Download HTML report">
                <FileCode2 /> HTML
              </a>
            </Button>
            <Button asChild variant="outline" size="sm">
              <a href={reportFileUrl(scanId, "pdf", true)} download aria-label="Download PDF report">
                <Download /> PDF
              </a>
            </Button>
            <Button asChild variant="outline" size="sm">
              <a href={reportFileUrl(scanId, "json", true)} download aria-label="Download JSON report">
                <FileJson /> JSON
              </a>
            </Button>
            <Button asChild variant="ghost" size="sm">
              <Link to={`/scans/${scanId}/live`}>
                <Activity /> Timeline
              </Link>
            </Button>
          </>
        }
      />

      <div className="glass flex flex-wrap items-center gap-3 px-4 py-3">
        <span className="eyebrow">Risk</span>
        <span
          className={cn(
            "rounded-[10px] border px-2.5 py-1 text-sm font-extrabold uppercase tracking-wider",
            r.summary.risk_rating === "Critical"
              ? "border-sev-critical text-sev-critical"
              : r.summary.risk_rating === "High"
                ? "border-sev-major text-sev-major"
                : r.summary.risk_rating === "Medium"
                  ? "border-sev-minor text-sev-minor"
                  : "border-sev-ok text-sev-ok",
          )}
        >
          {r.summary.risk_rating}
        </span>
        {verdict && (
          <>
            <span className="eyebrow ml-2">Gate</span>
            <VerdictBadge verdict={verdict} />
            {gate?.reason && <span className="text-xs text-muted-foreground">{gate.reason}</span>}
          </>
        )}
        <span className="eyebrow ml-2">Validation</span>
        <span className={cn("inline-flex items-center gap-1 text-sm font-semibold", r.validation.status === "approved" ? "text-sev-ok" : "text-sev-critical")}>
          {r.validation.status === "approved" ? <ShieldCheck className="h-4 w-4" aria-hidden="true" /> : <XCircle className="h-4 w-4" aria-hidden="true" />}
          {r.validation.status}
        </span>
        {r.scan.pr && (
          <a className="ml-auto text-xs" href={r.scan.pr.html_url} target="_blank" rel="noreferrer">
            {r.scan.pr.owner}/{r.scan.pr.repo}#{r.scan.pr.number} {r.scan.pr.title ? `· ${r.scan.pr.title}` : ""}
          </a>
        )}
      </div>

      <Stagger className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <StaggerItem>
          <KpiCard label="Findings" value={r.summary.total} icon={<ListChecks className="h-4 w-4" />} hint={`${r.summary.blocking} blocking`} />
        </StaggerItem>
        <StaggerItem>
          <KpiCard label="Critical" value={r.summary.by_severity.critical ?? 0} icon={<XCircle className="h-4 w-4" />} tone="critical" hint={`${r.summary.by_severity.major ?? 0} major`} />
        </StaggerItem>
        <StaggerItem>
          <KpiCard label="New" value={r.summary.new} icon={<Sparkles className="h-4 w-4" />} tone="violet" hint={`${r.summary.existing} existing · ${r.summary.fixed} fixed`} />
        </StaggerItem>
        <StaggerItem>
          <KpiCard label="Suppressed" value={r.summary.suppressed} icon={<FilterX className="h-4 w-4" />} tone="major" hint={`${r.rejected_count ?? r.rejected.length} rejected by validator`} />
        </StaggerItem>
        <StaggerItem>
          <KpiCard label="Files scanned" value={r.scope.files_scanned} icon={<FileCode2 className="h-4 w-4" />} hint={`of ${r.scope.files_total} · ${r.scope.files_skipped.length} skipped`} />
        </StaggerItem>
        <StaggerItem>
          <KpiCard
            label="Duration"
            value={r.scope.duration_s ?? 0}
            format={(n) => `${n.toFixed(1)} s`}
            icon={<Activity className="h-4 w-4" />}
            tone="ok"
            hint={`${fmtNumber(r.scan.tokens?.total_tokens ?? 0)} tokens`}
          />
        </StaggerItem>
      </Stagger>

      <div className="grid gap-4 lg:grid-cols-3">
        <ChartCard title="By severity">
          <SeverityDonut data={SEVERITIES.map((s) => ({ severity: s, count: r.summary.by_severity[s] ?? 0 }))} />
        </ChartCard>
        <ChartCard title="By category">
          <div className="h-56" role="img" aria-label={`Findings by category: ${CATEGORIES.map((c) => `${r.summary.by_category[c] ?? 0} ${categoryLabel(c)}`).join(", ")}`}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={CATEGORIES.map((c) => ({ label: categoryLabel(c), count: r.summary.by_category[c] ?? 0 }))} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                <CartesianGrid stroke={p.grid} vertical={false} />
                <XAxis dataKey="label" {...axis} interval={0} />
                <YAxis allowDecimals={false} {...axis} />
                <Tooltip content={<GlassTooltip />} cursor={{ fill: p.grid }} />
                <Bar dataKey="count" name="Findings" fill={p.violet} radius={[4, 4, 0, 0]} maxBarSize={44} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ChartCard>
        <ChartCard title="Top risky files" description="Weighted by severity · click to filter">
          {r.top_risky_files.length === 0 ? (
            <EmptyState title="No risky files" />
          ) : (
            <ol className="space-y-2.5">
              {r.top_risky_files.map((t) => {
                const max = r.top_risky_files[0]?.score || 1;
                return (
                  <li key={t.file}>
                    <button
                      type="button"
                      className="w-full rounded-md text-left focus-visible:shadow-glow"
                      onClick={() => f.setMany({ file: t.file, tab: "" })}
                      aria-label={`Filter findings to ${t.file}`}
                    >
                      <div className="flex justify-between gap-2 text-xs">
                        <span className="truncate font-mono">{t.file}</span>
                        <span className="num shrink-0 text-muted-foreground">
                          {t.findings} · score {t.score}
                        </span>
                      </div>
                      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-ink/10">
                        <div className="h-full rounded-full bg-gradient-to-r from-sev-major to-sev-critical" style={{ width: `${(t.score / max) * 100}%` }} />
                      </div>
                    </button>
                  </li>
                );
              })}
            </ol>
          )}
        </ChartCard>
      </div>

      <Tabs value={f.tab} onValueChange={(v) => f.set("tab", v === "findings" ? "" : v)}>
        <TabsList className="h-auto flex-wrap justify-start">
          <TabsTrigger value="findings">Findings ({r.findings.length})</TabsTrigger>
          <TabsTrigger value="suppressed">Suppressed & fixed ({r.suppressed.length + r.fixed.length})</TabsTrigger>
          <TabsTrigger value="deps">Dependencies & secrets ({deps.length + secrets.length})</TabsTrigger>
          <TabsTrigger value="quality">Code quality ({smells.length})</TabsTrigger>
          <TabsTrigger value="plan">Recommendations</TabsTrigger>
          <TabsTrigger value="validation">Validation</TabsTrigger>
          <TabsTrigger value="scope">Scope</TabsTrigger>
        </TabsList>

        <TabsContent value="findings" className="space-y-3">
          <div className="glass grid gap-3 p-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-[repeat(5,minmax(0,1fr))_auto]" role="search" aria-label="Filter findings">
            <div className="col-span-full flex flex-wrap items-center gap-1.5" role="group" aria-label="Severity filter">
              <span className="eyebrow mr-1">Severity</span>
              {SEVERITIES.map((s) => (
                <button
                  key={s}
                  type="button"
                  aria-pressed={f.sev.includes(s)}
                  onClick={() => f.toggleSev(s)}
                  className={cn("rounded-full transition-opacity focus-visible:shadow-glow", f.sev.length > 0 && !f.sev.includes(s) && "opacity-40")}
                >
                  <SeverityBadge severity={s} count={r.summary.by_severity[s] ?? 0} className={f.sev.includes(s) ? "ring-1 ring-current" : ""} />
                </button>
              ))}
            </div>
            <FilterSelect label="Category" value={f.cat} onChange={(v) => f.set("cat", v)} options={CATEGORIES.map((c) => [c, categoryLabel(c)] as const)} />
            <FilterSelect
              label="Status"
              value={f.status}
              onChange={(v) => f.set("status", v)}
              options={[
                ["new", "New"],
                ["existing", "Existing"],
              ]}
            />
            <FilterSelect label="Tool" value={f.tool} onChange={(v) => f.set("tool", v)} options={tools.map((t) => [t, t] as const)} />
            <div className="relative">
              <Label htmlFor="flt-file" className="sr-only">
                File path contains
              </Label>
              <FileCode2 className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden="true" />
              <Input id="flt-file" value={f.file} onChange={(e) => f.set("file", e.target.value)} placeholder="File path…" className="pl-8" />
            </div>
            <div className="relative">
              <Label htmlFor="flt-q" className="sr-only">
                Search text
              </Label>
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden="true" />
              <Input id="flt-q" type="search" value={f.q} onChange={(e) => f.set("q", e.target.value)} placeholder="Search title, CWE, evidence…" className="pl-8" />
            </div>
            <Button variant="ghost" size="sm" onClick={f.clear} disabled={!f.active} className="self-center">
              <FilterX /> Clear
            </Button>
          </div>
          <p className="text-xs text-muted-foreground" aria-live="polite">
            Showing {filtered.length} of {r.findings.length} findings
          </p>
          {filtered.length === 0 ? (
            <EmptyState title={r.findings.length ? "No findings match the filters" : "No findings"}>
              {r.findings.length ? "Clear filters to see all findings." : "The scan found nothing to report."}
            </EmptyState>
          ) : (
            <Stagger className="space-y-2.5">
              {filtered.map((x, i) => (
                <StaggerItem key={x.id}>
                  <FindingCard finding={x} feedback={feedbackByFp[x.fingerprint]} onFeedback={openFeedback} defaultOpen={i === 0 && filtered.length < 4} />
                </StaggerItem>
              ))}
            </Stagger>
          )}
        </TabsContent>

        <TabsContent value="suppressed" className="grid gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Suppressed by developer feedback</CardTitle>
            </CardHeader>
            <CardContent>
              {r.suppressed.length === 0 ? (
                <EmptyState title="Nothing suppressed">Mark a finding as false positive or accepted risk to suppress it in future scans.</EmptyState>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Finding</TableHead>
                      <TableHead>Decision</TableHead>
                      <TableHead>By</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {r.suppressed.map((s) => (
                      <TableRow key={s.finding.fingerprint}>
                        <TableCell>
                          <div className="font-medium">{s.finding.title}</div>
                          <div className="font-mono text-[11px] text-muted-foreground">
                            {s.finding.file_path}:{s.finding.start_line}
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="font-semibold text-violet">{s.decision.replace(/_/g, " ")}</div>
                          <div className="text-xs text-muted-foreground">{s.reason}</div>
                        </TableCell>
                        <TableCell className="text-xs">
                          {s.user}
                          <div className="text-muted-foreground">{fmtDate(s.decided_at)}</div>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>
                <CheckCircle2 className="h-4 w-4 text-sev-ok" aria-hidden="true" /> Fixed since last scan
              </CardTitle>
            </CardHeader>
            <CardContent>
              {r.fixed.length === 0 ? (
                <EmptyState title="No fixed findings">Findings appear here when a later scan no longer detects them.</EmptyState>
              ) : (
                <ul className="space-y-2">
                  {r.fixed.map((x, i) => (
                    <li key={x.fingerprint ?? i} className="flex items-start gap-2 rounded-lg border border-sev-ok/30 bg-sev-ok/5 p-2">
                      {x.severity && <SeverityBadge severity={x.severity} />}
                      <div>
                        <div className="text-sm font-medium line-through decoration-sev-ok/70">{x.title}</div>
                        <div className="font-mono text-[11px] text-muted-foreground">
                          {x.file_path}:{x.start_line}
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="deps" className="grid gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>
                <Package className="h-4 w-4 text-cyan" aria-hidden="true" /> Vulnerable dependencies
              </CardTitle>
            </CardHeader>
            <CardContent>
              {deps.length === 0 ? (
                <EmptyState title="No vulnerable dependencies" />
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Package</TableHead>
                      <TableHead>Advisory</TableHead>
                      <TableHead>Fix</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {deps.map((d) => {
                      const fixV = (d.extra?.fix_versions as string[] | undefined)?.join(", ");
                      return (
                        <TableRow key={d.id}>
                          <TableCell>
                            <code className="text-xs">{d.evidence}</code>
                            <div className="text-[11px] text-muted-foreground">{d.file_path}</div>
                          </TableCell>
                          <TableCell>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <SeverityBadge severity={d.severity} /> <span className="font-mono text-xs">{d.rule_id}</span>
                            </div>
                          </TableCell>
                          <TableCell className="text-xs">{fixV ? `≥ ${fixV}` : d.suggested_fix}</TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>
                <KeyRound className="h-4 w-4 text-sev-critical" aria-hidden="true" /> Secrets (masked)
              </CardTitle>
            </CardHeader>
            <CardContent>
              {secrets.length === 0 ? (
                <EmptyState title="No secrets detected" />
              ) : (
                <ul className="space-y-2">
                  {secrets.map((s) => (
                    <li key={s.id} className="rounded-lg border border-glass-b p-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <SeverityBadge severity={s.severity} />
                        <span className="text-sm font-medium">{s.title}</span>
                        <span className="ml-auto font-mono text-[11px] text-muted-foreground">
                          {s.file_path}:{s.start_line}
                        </span>
                      </div>
                      <code className="mt-1 block truncate rounded bg-code px-2 py-1 font-mono text-xs" title="Secret values are masked by the scanner">
                        {s.evidence}
                      </code>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="quality">
          <Card>
            <CardHeader>
              <CardTitle>Code quality</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4 lg:grid-cols-[280px_1fr]">
              <div>
                <div className="eyebrow mb-2">Smells by concept · {r.code_quality.files_with_smells} file(s)</div>
                {Object.keys(r.code_quality.by_concept).length === 0 ? (
                  <EmptyState title="No code smells" />
                ) : (
                  <ul className="space-y-1.5">
                    {Object.entries(r.code_quality.by_concept)
                      .sort((a, b) => b[1] - a[1])
                      .map(([k, v]) => (
                        <li key={k} className="flex items-center justify-between rounded-md border border-glass-b px-2 py-1 text-xs">
                          <span className="font-mono">{k}</span>
                          <span className="num font-semibold">{v}</span>
                        </li>
                      ))}
                  </ul>
                )}
              </div>
              <div className="space-y-2">
                {smells.map((s) => (
                  <FindingCard key={s.id} finding={s} feedback={feedbackByFp[s.fingerprint]} onFeedback={openFeedback} />
                ))}
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="plan" className="grid gap-4 lg:grid-cols-3">
          {(
            [
              ["fix_first", "Fix first", "border-sev-critical/50", "text-sev-critical"],
              ["fix_next", "Fix next", "border-sev-major/50", "text-sev-major"],
              ["backlog", "Backlog", "", "text-muted-foreground"],
            ] as const
          ).map(([key, label, border, text]) => {
            const items = resolveIds(r.recommendations[key], byId);
            return (
              <Card key={key} className={border}>
                <CardHeader>
                  <CardTitle className={text}>
                    {label} <span className="num text-muted-foreground">({items.length})</span>
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  {items.length === 0 ? (
                    <p className="text-sm text-muted-foreground">Nothing here.</p>
                  ) : (
                    <ol className="space-y-1.5">
                      {items.map((x) => (
                        <li key={x.id} className="flex items-start gap-2 text-sm">
                          <SeverityBadge severity={x.severity} className="mt-0.5" />
                          <button type="button" className="rounded text-left hover:text-cyan focus-visible:shadow-glow" onClick={() => f.setMany({ q: x.id, tab: "" })}>
                            <span className="font-mono text-[11px] text-muted-foreground">{x.id}</span> {x.title}
                          </button>
                        </li>
                      ))}
                    </ol>
                  )}
                </CardContent>
              </Card>
            );
          })}
        </TabsContent>

        <TabsContent value="validation" className="grid gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>
                Report validation record
                <span className={cn("text-xs", r.validation.status === "approved" ? "text-sev-ok" : "text-sev-critical")}>{r.validation.status}</span>
              </CardTitle>
              <p className="text-xs text-muted-foreground">
                {r.validation.validator} · {fmtDate(r.validation.validated_at)}
              </p>
            </CardHeader>
            <CardContent className="space-y-3">
              <ul className="space-y-1.5">
                {r.validation.checks.map((c) => (
                  <li key={c.name} className="flex items-start gap-2 text-sm">
                    {c.passed ? (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-sev-ok" aria-label="passed" />
                    ) : (
                      <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-sev-critical" aria-label="failed" />
                    )}
                    <span>
                      <code className="text-xs">{c.name}</code> <span className="text-xs text-muted-foreground">{c.details}</span>
                    </span>
                  </li>
                ))}
              </ul>
              {r.validation.defects.length > 0 && (
                <div className="rounded-lg border border-sev-critical/40 bg-sev-critical/10 p-2 text-xs text-sev-critical">
                  <div className="font-semibold">Defects</div>
                  <ul className="list-disc pl-4">
                    {r.validation.defects.map((d) => (
                      <li key={d}>{d}</li>
                    ))}
                  </ul>
                </div>
              )}
              {r.validation.warnings.length > 0 && (
                <div className="rounded-lg border border-sev-major/40 bg-sev-major/10 p-2 text-xs text-sev-major">
                  <div className="font-semibold">Warnings</div>
                  <ul className="list-disc pl-4">
                    {r.validation.warnings.map((d) => (
                      <li key={d}>{d}</li>
                    ))}
                  </ul>
                </div>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Rejected by the validator ({r.rejected.length})</CardTitle>
            </CardHeader>
            <CardContent>
              {r.rejected.length === 0 ? (
                <EmptyState title="No candidates rejected" />
              ) : (
                <ul className="space-y-2">
                  {r.rejected.map((x, i) => (
                    <li key={i} className="rounded-lg border border-glass-b p-2">
                      <div className="text-sm font-medium">{x.title}</div>
                      <div className="font-mono text-[11px] text-muted-foreground">
                        {x.file_path}
                        {x.line ? `:${x.line}` : ""} · {(x.tools ?? []).join(", ")}
                      </div>
                      <div className="mt-1 text-xs">{x.reason}</div>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="scope" className="grid gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Scope & method</CardTitle>
            </CardHeader>
            <CardContent>
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
                <dt className="text-muted-foreground">Files</dt>
                <dd className="num">
                  {r.scope.files_scanned} / {r.scope.files_total} scanned
                </dd>
                <dt className="text-muted-foreground">LLM-reviewed</dt>
                <dd className="num">{r.scope.llm_reviewed_files?.length ?? 0} files</dd>
                <dt className="text-muted-foreground">Tool calls</dt>
                <dd className="num">{r.scope.tool_calls ?? "–"}</dd>
                <dt className="text-muted-foreground">LLM calls</dt>
                <dd className="num">{r.scope.llm_calls ?? "–"}</dd>
                <dt className="text-muted-foreground">Hallucinations dropped</dt>
                <dd className="num">{r.scope.hallucinations_dropped ?? 0}</dd>
                <dt className="text-muted-foreground">Duration</dt>
                <dd className="num">{fmtDuration(r.scope.duration_s)}</dd>
                <dt className="text-muted-foreground">Partial</dt>
                <dd>{r.scope.partial ? "yes (budget hit)" : "no"}</dd>
                <dt className="text-muted-foreground">Groups</dt>
                <dd className="font-mono text-xs">{r.scan.groups?.join(" · ") || "–"}</dd>
              </dl>
              <div className="mt-4">
                <div className="eyebrow mb-1.5">Tools</div>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(r.scope.tools).map(([t, st]) => (
                    <span
                      key={t}
                      className={cn(
                        "rounded-full border px-2 py-0.5 font-mono text-[11px]",
                        st === "ok" ? "border-sev-ok/50 text-sev-ok" : st === "unavailable" ? "border-sev-major/50 text-sev-major" : "border-sev-critical/50 text-sev-critical",
                      )}
                    >
                      {t}: {st}
                    </span>
                  ))}
                </div>
              </div>
              {(r.scope.injection_markers?.length ?? 0) > 0 && (
                <p className="mt-3 rounded-md border border-sev-major/40 bg-sev-major/10 p-2 text-xs text-sev-major">
                  Prompt-injection markers detected and neutralised: {r.scope.injection_markers?.join(", ")}
                </p>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Knowledge sources & limits</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4 text-sm">
              <ul className="list-disc space-y-0.5 pl-5 text-xs">
                {(r.scope.knowledge_sources ?? []).map((k) => (
                  <li key={k}>{k}</li>
                ))}
              </ul>
              {r.scope.limits && (
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(r.scope.limits).map(([k, v]) => (
                    <span key={k} className="rounded-md border border-glass-b px-2 py-0.5 font-mono text-[11px]">
                      {k}={String(v)}
                    </span>
                  ))}
                </div>
              )}
              {r.scope.files_skipped.length > 0 && (
                <div>
                  <div className="eyebrow mb-1">Skipped files</div>
                  <ul className="font-mono text-[11px] text-muted-foreground">
                    {r.scope.files_skipped.map((s, i) => (
                      <li key={i}>{typeof s === "string" ? s : `${s.file ?? s.path ?? ""}${s.reason ? ` · ${s.reason}` : ""}`}</li>
                    ))}
                  </ul>
                </div>
              )}
              {r.appendix?.limitations && (
                <div>
                  <div className="eyebrow mb-1">Limitations</div>
                  <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
                    {r.appendix.limitations.map((l) => (
                      <li key={l}>{l}</li>
                    ))}
                  </ul>
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      <FeedbackDialog
        finding={fb?.finding ?? null}
        decision={fb?.decision ?? null}
        repo={r.scan.repo_url}
        onOpenChange={(o) => !o && setFb(null)}
        onDone={(fp, d) => setMarked((m) => ({ ...m, [fp]: d }))}
      />
    </>
  );
}

function FilterSelect({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: ReadonlyArray<readonly [string, string]>;
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger aria-label={`${label} filter`}>
        <SelectValue placeholder={label} />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ALL}>All {label.toLowerCase()}</SelectItem>
        {options.map(([v, l]) => (
          <SelectItem key={v} value={v}>
            {l}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
