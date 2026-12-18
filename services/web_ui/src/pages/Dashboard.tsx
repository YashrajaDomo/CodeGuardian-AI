import { useQuery } from "@tanstack/react-query";
import { BarChart3, Clock3, Coins, FileWarning, Gauge, LayoutDashboard, Radar, ShieldX, Timer, UserCheck } from "lucide-react";
import { Link } from "react-router-dom";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChartCard, GlassTooltip, useAxisProps } from "@/components/charts";
import { CardsSkeleton, ChartSkeleton, EmptyState, ErrorState, PageHeader } from "@/components/common";
import { KpiCard } from "@/components/KpiCard";
import { Page, Stagger, StaggerItem } from "@/components/motion";
import { RunsTable } from "@/components/RunsTable";
import { SeverityDonut } from "@/components/SeverityDonut";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { categoryLabel, fmtDuration, fmtNumber, fmtPct, shortId } from "@/lib/format";
import { usePalette } from "@/lib/theme";

export function DashboardPage() {
  const q = useQuery({ queryKey: ["dashboard"], queryFn: api.dashboard, refetchInterval: 15_000 });
  const p = usePalette();
  const axis = useAxisProps();
  const d = q.data;

  return (
    <Page title="Dashboard">
      <PageHeader
        title="Security console"
        description="Live overview of scans, PR gate decisions and findings · refreshes every 15 s"
        icon={<LayoutDashboard className="h-5 w-5" />}
        actions={
          <Button asChild>
            <Link to="/scan">
              <Radar /> New scan
            </Link>
          </Button>
        }
      />

      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.isPending && (
        <>
          <CardsSkeleton count={8} />
          <div className="grid gap-4 lg:grid-cols-2">
            <ChartSkeleton />
            <ChartSkeleton />
          </div>
        </>
      )}

      {d && (
        <>
          <Stagger className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
            <StaggerItem>
              <KpiCard label="Scans" value={d.kpis.scans} icon={<BarChart3 className="h-4 w-4" />} hint={`${d.kpis.pr_scans} PR · ${d.kpis.running} running`} />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Avg duration" value={d.kpis.avg_duration_s} format={(n) => `${n.toFixed(1)} s`} icon={<Timer className="h-4 w-4" />} tone="violet" hint="per completed scan" />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Block rate" value={d.kpis.block_rate * 100} format={(n) => `${n.toFixed(0)}%`} icon={<ShieldX className="h-4 w-4" />} tone="critical" hint="of PR scans" />
            </StaggerItem>
            <StaggerItem>
              <KpiCard
                label="Validator rejects"
                value={d.kpis.validator_rejection_rate * 100}
                format={(n) => `${n.toFixed(1)}%`}
                icon={<Gauge className="h-4 w-4" />}
                tone="major"
                hint="candidates rejected"
              />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Tokens / scan" value={d.kpis.avg_tokens_per_scan} icon={<Coins className="h-4 w-4" />} tone="violet" hint="LLM usage" />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Findings" value={d.kpis.findings_total} icon={<FileWarning className="h-4 w-4" />} tone="major" hint="validated, all scans" />
            </StaggerItem>
            <StaggerItem>
              <KpiCard
                label="Awaiting review"
                value={d.kpis.awaiting_review}
                icon={<UserCheck className="h-4 w-4" />}
                tone={d.kpis.awaiting_review > 0 ? "major" : "ok"}
                hint={
                  d.kpis.awaiting_review > 0 ? (
                    <Link to="/prs" className="underline-offset-2 hover:underline">
                      Review blocked PRs →
                    </Link>
                  ) : (
                    "nothing blocked"
                  )
                }
              />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Failed" value={d.kpis.failed} icon={<Clock3 className="h-4 w-4" />} tone={d.kpis.failed > 0 ? "critical" : "ok"} hint="fail-closed runs" />
            </StaggerItem>
          </Stagger>

          <Stagger className="grid gap-4 lg:grid-cols-3">
            <StaggerItem className="lg:col-span-2">
              <ChartCard title="Scans per day" description="Completed scans with blocked PRs and failures">
                {d.per_day.length === 0 ? (
                  <EmptyState title="No scans yet">Start a scan to see activity.</EmptyState>
                ) : d.per_day.length < 3 ? (
                  <div className="h-64" role="img" aria-label="Bar chart of scans per day with blocked and failed counts">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={d.per_day} margin={{ top: 8, right: 8, left: -18, bottom: 0 }} barGap={4}>
                        <CartesianGrid stroke={p.grid} vertical={false} />
                        <XAxis dataKey="day" {...axis} />
                        <YAxis allowDecimals={false} {...axis} />
                        <Tooltip content={<GlassTooltip />} cursor={{ fill: p.grid }} />
                        <Legend wrapperStyle={{ fontSize: 12, color: p.muted }} />
                        <Bar dataKey="scans" name="Scans" fill={p.cyan} radius={[4, 4, 0, 0]} maxBarSize={48} />
                        <Bar dataKey="blocked" name="Blocked PRs" fill={p.critical} radius={[4, 4, 0, 0]} maxBarSize={48} />
                        <Bar dataKey="failed" name="Failed" fill={p.major} radius={[4, 4, 0, 0]} maxBarSize={48} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                ) : (
                  <div className="h-64" role="img" aria-label="Area chart of scans per day with blocked and failed overlays">
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={d.per_day} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                        <defs>
                          <linearGradient id="gScans" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor={p.cyan} stopOpacity={0.45} />
                            <stop offset="100%" stopColor={p.cyan} stopOpacity={0} />
                          </linearGradient>
                          <linearGradient id="gBlocked" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor={p.critical} stopOpacity={0.45} />
                            <stop offset="100%" stopColor={p.critical} stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid stroke={p.grid} vertical={false} />
                        <XAxis dataKey="day" {...axis} />
                        <YAxis allowDecimals={false} {...axis} />
                        <Tooltip content={<GlassTooltip />} cursor={{ stroke: p.muted, strokeDasharray: "3 3" }} />
                        <Legend wrapperStyle={{ fontSize: 12, color: p.muted }} />
                        <Area type="monotone" dataKey="scans" name="Scans" stroke={p.cyan} strokeWidth={2} fill="url(#gScans)" />
                        <Area type="monotone" dataKey="blocked" name="Blocked PRs" stroke={p.critical} strokeWidth={2} fill="url(#gBlocked)" />
                        <Area type="monotone" dataKey="failed" name="Failed" stroke={p.major} strokeWidth={2} strokeDasharray="4 3" fill="none" />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </ChartCard>
            </StaggerItem>

            <StaggerItem>
              <ChartCard title="Findings by severity" description="All validated findings">
                <SeverityDonut data={d.by_severity} />
              </ChartCard>
            </StaggerItem>

            <StaggerItem>
              <ChartCard title="Findings by category">
                <div className="h-56" role="img" aria-label="Bar chart of findings by category">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={d.by_category.map((c) => ({ ...c, label: categoryLabel(c.category) }))} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                      <CartesianGrid stroke={p.grid} vertical={false} />
                      <XAxis dataKey="label" {...axis} interval={0} />
                      <YAxis allowDecimals={false} {...axis} />
                      <Tooltip content={<GlassTooltip />} cursor={{ fill: p.grid }} />
                      <Bar dataKey="count" name="Findings" fill={p.violet} radius={[4, 4, 0, 0]} maxBarSize={44} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>
            </StaggerItem>

            <StaggerItem className="lg:col-span-2">
              <ChartCard title="Duration and tokens per scan" description="Last 30 scans, oldest → newest (separate scales)">
                {d.durations.length === 0 ? (
                  <EmptyState title="No completed scans" />
                ) : (
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                      <div className="eyebrow mb-1">Duration (s)</div>
                      <div className="h-48" role="img" aria-label="Line chart of scan duration in seconds">
                        <ResponsiveContainer width="100%" height="100%">
                          <LineChart data={d.durations} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                            <CartesianGrid stroke={p.grid} vertical={false} />
                            <XAxis dataKey="scan_id" tickFormatter={shortId} {...axis} minTickGap={16} />
                            <YAxis {...axis} />
                            <Tooltip content={<GlassTooltip formatter={(v) => fmtDuration(Number(v))} />} />
                            <Line type="monotone" dataKey="duration_s" name="Duration" stroke={p.cyan} strokeWidth={2} dot={{ r: 3 }} activeDot={{ r: 5 }} />
                          </LineChart>
                        </ResponsiveContainer>
                      </div>
                    </div>
                    <div>
                      <div className="eyebrow mb-1">Tokens</div>
                      {d.durations.every((x) => !x.tokens) ? (
                        <EmptyState title="No LLM tokens recorded" className="h-48">
                          The heuristic mock LLM does not consume tokens; connect Azure OpenAI or a local model to see usage.
                        </EmptyState>
                      ) : (
                      <div className="h-48" role="img" aria-label="Bar chart of LLM tokens per scan">
                        <ResponsiveContainer width="100%" height="100%">
                          <BarChart data={d.durations} margin={{ top: 8, right: 8, left: -10, bottom: 0 }}>
                            <CartesianGrid stroke={p.grid} vertical={false} />
                            <XAxis dataKey="scan_id" tickFormatter={shortId} {...axis} minTickGap={16} />
                            <YAxis {...axis} allowDecimals={false} />
                            <Tooltip content={<GlassTooltip formatter={(v) => fmtNumber(Number(v))} />} cursor={{ fill: p.grid }} />
                            <Bar dataKey="tokens" name="Tokens" fill={p.violet} radius={[4, 4, 0, 0]} maxBarSize={22} />
                          </BarChart>
                        </ResponsiveContainer>
                      </div>
                      )}
                    </div>
                  </div>
                )}
              </ChartCard>
            </StaggerItem>
          </Stagger>

          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-1">
              <CardHeader>
                <CardTitle>Top risky files</CardTitle>
              </CardHeader>
              <CardContent>
                {d.top_files.length === 0 ? (
                  <EmptyState title="No risky files yet" />
                ) : (
                  <ol className="space-y-2">
                    {d.top_files.map((f, i) => {
                      const max = d.top_files[0]?.scans || 1;
                      return (
                        <li key={f.file} className="space-y-1">
                          <div className="flex items-center justify-between gap-2 text-xs">
                            <span className="truncate font-mono" title={f.file}>
                              <span className="mr-2 text-muted-foreground">{i + 1}.</span>
                              {f.file}
                            </span>
                            <span className="num shrink-0 text-muted-foreground">
                              {f.scans} scan{f.scans === 1 ? "" : "s"}
                            </span>
                          </div>
                          <div className="h-1.5 overflow-hidden rounded-full bg-ink/10">
                            <div className="h-full rounded-full bg-gradient-to-r from-sev-major to-sev-critical" style={{ width: `${(f.scans / max) * 100}%` }} />
                          </div>
                        </li>
                      );
                    })}
                  </ol>
                )}
              </CardContent>
            </Card>
            <Card className="lg:col-span-2">
              <CardHeader className="flex-row items-center justify-between">
                <CardTitle>Recent scans</CardTitle>
                <Button asChild variant="link" size="sm">
                  <Link to="/reports">All reports →</Link>
                </Button>
              </CardHeader>
              <CardContent>
                {d.recent.length === 0 ? (
                  <EmptyState title="No scans yet">
                    <Link to="/scan">Start your first scan</Link>
                  </EmptyState>
                ) : (
                  <RunsTable runs={d.recent} caption="Recent scans" />
                )}
              </CardContent>
            </Card>
          </div>
          <p className="sr-only" aria-live="polite">
            Dashboard updated: {d.kpis.scans} scans, block rate {fmtPct(d.kpis.block_rate)}.
          </p>
        </>
      )}
    </Page>
  );
}
