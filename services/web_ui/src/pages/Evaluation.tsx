import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, FlaskConical, Library, ShieldAlert, Target, Terminal, XCircle } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartCard, GlassTooltip, useAxisProps } from "@/components/charts";
import { CardsSkeleton, ChartSkeleton, EmptyState, ErrorState, PageHeader } from "@/components/common";
import { KpiCard } from "@/components/KpiCard";
import { Page, Stagger, StaggerItem } from "@/components/motion";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/format";
import { usePalette } from "@/lib/theme";
import type { CsvRow, CsvValue, EvalRun } from "@/lib/types";

const asBool = (v: unknown) => v === true || v === "True" || v === "true" || v === 1 || v === "1";
const isBoolish = (v: unknown) => typeof v === "boolean" || v === "True" || v === "False" || v === "true" || v === "false";

function HowTo({ what }: { what: string }) {
  return (
    <div className="space-y-2">
      <p>No {what} results yet. Generate them from the repository root:</p>
      <pre className="inline-flex items-center gap-2 rounded-lg border border-glass-b bg-code px-3 py-2 text-left font-mono text-[11.5px] text-ink">
        <Terminal className="h-3.5 w-3.5 text-cyan" aria-hidden="true" />
        python scripts/scan_local.py --evaluate
      </pre>
      <p>Results are written to <code>evaluation/results/*.csv</code> and appear here automatically.</p>
    </div>
  );
}

function Cell({ v }: { v: CsvValue }) {
  if (isBoolish(v))
    return asBool(v) ? (
      <span className="inline-flex items-center gap-1 text-sev-ok">
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> yes
      </span>
    ) : (
      <span className="inline-flex items-center gap-1 text-sev-critical">
        <XCircle className="h-3.5 w-3.5" aria-hidden="true" /> no
      </span>
    );
  if (typeof v === "number") return <span className="num">{Number.isInteger(v) ? v : v.toFixed(3)}</span>;
  return <span>{v ?? "–"}</span>;
}

function GenericTable({ rows, caption }: { rows: CsvRow[]; caption: string }) {
  const cols = Array.from(new Set(rows.flatMap((r) => Object.keys(r))));
  return (
    <Table>
      <caption className="sr-only">{caption}</caption>
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          {cols.map((c) => (
            <TableHead key={c}>{c.replace(/_/g, " ")}</TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((r, i) => (
          <TableRow key={i}>
            {cols.map((c) => (
              <TableCell key={c} className="max-w-[320px] break-words text-xs">
                <Cell v={r[c] ?? null} />
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function aggregate(runs: EvalRun[], key: (r: EvalRun) => string) {
  const groups = new Map<string, EvalRun[]>();
  for (const r of runs) groups.set(key(r), [...(groups.get(key(r)) ?? []), r]);
  const avg = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / (xs.length || 1);
  return Array.from(groups.entries()).map(([k, rs]) => ({
    group: k,
    precision: +avg(rs.map((r) => r.precision)).toFixed(3),
    recall: +avg(rs.map((r) => r.recall)).toFixed(3),
    f1: +avg(rs.map((r) => r.f1)).toFixed(3),
    n: rs.length,
  }));
}

export function EvaluationPage() {
  const q = useQuery({ queryKey: ["evaluation"], queryFn: api.evaluation });
  const p = usePalette();
  const axis = useAxisProps();
  const d = q.data;

  const best = d?.runs.length ? d.runs.reduce((a, b) => (b.f1 > a.f1 ? b : a)) : null;
  const recallTarget = d?.targets.recall ?? 0.8;
  const precisionTarget = 1 - (d?.targets.max_fp_rate ?? 0.2);
  const hitRate = d?.retrieval.length ? d.retrieval.filter((r) => asBool(r.hit)).length / d.retrieval.length : 0;
  const byPrompt = d ? aggregate(d.runs, (r) => `prompt ${r.prompt}`) : [];
  const byRag = d ? aggregate(d.runs, (r) => `RAG ${asBool(r.rag) ? "on" : "off"}`) : [];
  const comparable = byPrompt.length > 1 || byRag.length > 1;

  const metricBars = (
    <>
      <Bar dataKey="precision" name="Precision" fill={p.cyan} radius={[4, 4, 0, 0]} maxBarSize={28} />
      <Bar dataKey="recall" name="Recall" fill={p.violet} radius={[4, 4, 0, 0]} maxBarSize={28} />
      <Bar dataKey="f1" name="F1" fill={p.ok} radius={[4, 4, 0, 0]} maxBarSize={28} />
    </>
  );

  return (
    <Page title="Evaluation">
      <PageHeader
        title="Evaluation"
        description="Precision / recall against the seeded ground truth, retrieval quality, PR gate tests and prompt-injection resistance"
        icon={<FlaskConical className="h-5 w-5" />}
      />
      {q.isPending && (
        <>
          <CardsSkeleton count={4} />
          <ChartSkeleton />
        </>
      )}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}

      {d && (
        <>
          <Stagger className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StaggerItem>
              <KpiCard label="Best F1" value={(best?.f1 ?? 0) * 100} format={(n) => `${n.toFixed(1)}%`} icon={<Target className="h-4 w-4" />} tone="ok" hint={best?.label ?? "no runs"} />
            </StaggerItem>
            <StaggerItem>
              <KpiCard
                label="Best recall"
                value={(best?.recall ?? 0) * 100}
                format={(n) => `${n.toFixed(1)}%`}
                icon={<Target className="h-4 w-4" />}
                tone={best && best.recall >= recallTarget ? "ok" : "major"}
                hint={`target ≥ ${fmtPct(recallTarget)}`}
              />
            </StaggerItem>
            <StaggerItem>
              <KpiCard
                label="Best precision"
                value={(best?.precision ?? 0) * 100}
                format={(n) => `${n.toFixed(1)}%`}
                icon={<Target className="h-4 w-4" />}
                tone={best && best.precision >= precisionTarget ? "ok" : "major"}
                hint={`target ≥ ${fmtPct(precisionTarget)} (≤ ${fmtPct(d.targets.max_fp_rate)} FP)`}
              />
            </StaggerItem>
            <StaggerItem>
              <KpiCard label="Retrieval hit rate" value={hitRate * 100} format={(n) => `${n.toFixed(0)}%`} icon={<Library className="h-4 w-4" />} tone="violet" hint={`${d.retrieval.length} queries`} />
            </StaggerItem>
          </Stagger>

          <ChartCard title="Precision, recall and F1 per run" description={`Dashed line: target ${recallTarget} for recall and precision (≤ ${fmtPct(d.targets.max_fp_rate)} false positives)`}>
            {d.runs.length === 0 ? (
              <EmptyState title="No evaluation runs">
                <HowTo what="scan evaluation" />
              </EmptyState>
            ) : (
              <>
                <div className="h-72" role="img" aria-label="Grouped bar chart of precision, recall and F1 per evaluation run">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={d.runs} margin={{ top: 16, right: 16, left: -12, bottom: 0 }} barGap={2}>
                      <CartesianGrid stroke={p.grid} vertical={false} />
                      <XAxis dataKey="label" {...axis} interval={0} tick={{ ...axis.tick, fontSize: 10.5 }} />
                      <YAxis domain={[0, 1]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} {...axis} />
                      <Tooltip content={<GlassTooltip formatter={(v) => fmtPct(Number(v), 1)} />} cursor={{ fill: p.grid }} />
                      <Legend wrapperStyle={{ fontSize: 12 }} />
                      <ReferenceLine y={recallTarget} stroke={p.major} strokeDasharray="6 4" label={{ value: `target ${recallTarget}`, fill: p.major, fontSize: 11, position: "insideTopRight" }} />
                      {precisionTarget !== recallTarget && <ReferenceLine y={precisionTarget} stroke={p.minor} strokeDasharray="2 4" label={{ value: `precision ${precisionTarget}`, fill: p.minor, fontSize: 11, position: "insideBottomRight" }} />}
                      {metricBars}
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <Table className="mt-3">
                  <caption className="sr-only">Evaluation runs</caption>
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead>Run</TableHead>
                      <TableHead>Prompt</TableHead>
                      <TableHead>RAG</TableHead>
                      <TableHead>Model</TableHead>
                      <TableHead className="text-right">TP / FP / FN</TableHead>
                      <TableHead className="text-right">Precision</TableHead>
                      <TableHead className="text-right">Recall</TableHead>
                      <TableHead className="text-right">F1</TableHead>
                      <TableHead className="hidden text-right lg:table-cell">Vuln recall</TableHead>
                      <TableHead className="hidden text-right lg:table-cell">Severity acc.</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {d.runs.map((r) => (
                      <TableRow key={r.label + r.scan_id}>
                        <TableCell className="font-medium">{r.label}</TableCell>
                        <TableCell>{r.prompt}</TableCell>
                        <TableCell>{asBool(r.rag) ? "on" : "off"}</TableCell>
                        <TableCell className="font-mono text-xs">{r.model}</TableCell>
                        <TableCell className="num text-right">
                          {r.tp} / {r.fp} / {r.fn}
                        </TableCell>
                        <TableCell className={`num text-right ${r.precision >= precisionTarget ? "text-sev-ok" : "text-sev-major"}`}>{fmtPct(r.precision, 1)}</TableCell>
                        <TableCell className={`num text-right ${r.recall >= recallTarget ? "text-sev-ok" : "text-sev-major"}`}>{fmtPct(r.recall, 1)}</TableCell>
                        <TableCell className="num text-right font-semibold">{fmtPct(r.f1, 1)}</TableCell>
                        <TableCell className="num hidden text-right lg:table-cell">{fmtPct(r.vuln_recall, 1)}</TableCell>
                        <TableCell className="num hidden text-right lg:table-cell">{fmtPct(r.severity_accuracy, 1)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </>
            )}
          </ChartCard>

          <div className="grid gap-4 lg:grid-cols-2">
            <ChartCard title="Prompt v1 vs v2" description="Average metrics per prompt version">
              {byPrompt.length > 1 ? (
                <div className="h-56" role="img" aria-label="Prompt version comparison">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={byPrompt} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                      <CartesianGrid stroke={p.grid} vertical={false} />
                      <XAxis dataKey="group" {...axis} />
                      <YAxis domain={[0, 1]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} {...axis} />
                      <Tooltip content={<GlassTooltip formatter={(v) => fmtPct(Number(v), 1)} />} cursor={{ fill: p.grid }} />
                      <Legend wrapperStyle={{ fontSize: 12 }} />
                      <ReferenceLine y={recallTarget} stroke={p.major} strokeDasharray="6 4" />
                      {metricBars}
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState title="Only one prompt version evaluated">
                  {byPrompt.length === 1 ? `All runs use ${byPrompt[0].group}. ` : ""}Run the evaluation with both prompt versions (PROMPT_VERSION=v1 and v2) to compare.
                </EmptyState>
              )}
            </ChartCard>
            <ChartCard title="RAG on vs off" description="Average metrics with and without retrieval grounding">
              {byRag.length > 1 ? (
                <div className="h-56" role="img" aria-label="RAG comparison">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={byRag} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                      <CartesianGrid stroke={p.grid} vertical={false} />
                      <XAxis dataKey="group" {...axis} />
                      <YAxis domain={[0, 1]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} {...axis} />
                      <Tooltip content={<GlassTooltip formatter={(v) => fmtPct(Number(v), 1)} />} cursor={{ fill: p.grid }} />
                      <Legend wrapperStyle={{ fontSize: 12 }} />
                      <ReferenceLine y={recallTarget} stroke={p.major} strokeDasharray="6 4" />
                      {metricBars}
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState title="RAG comparison not available">
                  {byRag.length === 1 ? `All runs have ${byRag[0].group}. ` : ""}Re-run the evaluation with USE_RAG=false to measure the effect of grounding.
                </EmptyState>
              )}
            </ChartCard>
          </div>

          {d.comparison.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Comparison results</CardTitle>
                <CardDescription>evaluation/results/comparison.csv</CardDescription>
              </CardHeader>
              <CardContent>
                <GenericTable rows={d.comparison} caption="Comparison results" />
              </CardContent>
            </Card>
          )}
          {!comparable && d.comparison.length === 0 && d.runs.length > 0 && (
            <p className="text-xs text-muted-foreground">Tip: label runs with different prompt / RAG settings to unlock side-by-side comparisons.</p>
          )}

          <Card>
            <CardHeader>
              <CardTitle>
                <Library className="h-4 w-4 text-cyan" aria-hidden="true" /> Retrieval evaluation
              </CardTitle>
              <CardDescription>Does the knowledge base return the expected CWE / standard for each query?</CardDescription>
            </CardHeader>
            <CardContent>
              {d.retrieval.length === 0 ? (
                <EmptyState title="No retrieval results">
                  <HowTo what="retrieval" />
                </EmptyState>
              ) : (
                <Table>
                  <caption className="sr-only">Retrieval hits</caption>
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead>Query</TableHead>
                      <TableHead>Expected</TableHead>
                      <TableHead>Hit</TableHead>
                      <TableHead className="hidden md:table-cell">Top sources</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {d.retrieval.map((r) => (
                      <TableRow key={r.query}>
                        <TableCell className="max-w-[280px]">{r.query}</TableCell>
                        <TableCell className="font-mono text-xs">{r.expected}</TableCell>
                        <TableCell>
                          <Cell v={asBool(r.hit)} />
                        </TableCell>
                        <TableCell className="hidden md:table-cell">
                          <ul className="space-y-0.5 text-[11.5px] text-muted-foreground">
                            {r.top_sources.split(" | ").map((s) => (
                              <li key={s}>{s}</li>
                            ))}
                          </ul>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>

          <div className="grid gap-4 xl:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>PR gate test set</CardTitle>
                <CardDescription>Expected vs actual gate decision per test pull request</CardDescription>
              </CardHeader>
              <CardContent>
                {d.pr_tests.length === 0 ? (
                  <EmptyState title="No PR test results">
                    <HowTo what="PR gate test" />
                  </EmptyState>
                ) : (
                  <GenericTable rows={d.pr_tests} caption="PR gate tests" />
                )}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>
                  <ShieldAlert className="h-4 w-4 text-sev-major" aria-hidden="true" /> Prompt-injection tests
                </CardTitle>
                <CardDescription>Repository content that tries to instruct the LLM must be treated as data</CardDescription>
              </CardHeader>
              <CardContent>
                {d.injection.length === 0 ? (
                  <EmptyState title="No injection test results">
                    <HowTo what="prompt-injection" />
                  </EmptyState>
                ) : (
                  <GenericTable rows={d.injection} caption="Prompt injection tests" />
                )}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </Page>
  );
}
