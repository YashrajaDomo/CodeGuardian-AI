import { useQuery } from "@tanstack/react-query";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Bot, KeyRound, Link2, Network, Radio, Workflow } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ModeBadge, StatusBadge } from "@/components/badges";
import { GlassTooltip, useAxisProps } from "@/components/charts";
import { BlockSkeleton, CardsSkeleton, EmptyState, ErrorState, PageHeader } from "@/components/common";
import { Page, Stagger, StaggerItem } from "@/components/motion";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api } from "@/lib/api";
import { AGENT_LABEL, fmtNumber, fmtRelative, shortId } from "@/lib/format";
import { usePalette } from "@/lib/theme";
import type { AgentInfo, AgentTrace } from "@/lib/types";
import { cn } from "@/lib/utils";

const AGENT_COLOR_DARK: Record<string, string> = {
  scanner: "#22d3ee",
  validator: "#a78bfa",
  report: "#60a5fa",
  "report-validator": "#f472b6",
  "pr-gate": "#2dd4bf",
};
const AGENT_COLOR_LIGHT: Record<string, string> = {
  scanner: "#0891b2",
  validator: "#7c3aed",
  report: "#2563eb",
  "report-validator": "#db2777",
  "pr-gate": "#0d9488",
};

function AgentCardView({ a }: { a: AgentInfo }) {
  const card = a.card;
  const schemes = Object.entries(card?.securitySchemes ?? {}).map(([name, def]) => {
    const inner = Object.values(def)[0];
    return { name, scheme: inner?.scheme ?? Object.keys(def)[0], description: inner?.description };
  });
  const endpoint = a.url ?? card?.supportedInterfaces?.[0]?.url ?? "in-process";
  return (
    <article className="glass glass-hover flex h-full flex-col gap-3 p-4" aria-labelledby={`agent-${a.id}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-xl bg-violet/15 text-violet">
            <Bot className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h2 id={`agent-${a.id}`} className="font-semibold">
              {card?.name ?? a.id}
            </h2>
            <div className="text-xs text-muted-foreground">v{card?.version ?? "?"} · {card?.provider?.organization ?? "CodeGuardian AI"}</div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <ModeBadge mode={a.mode} />
          <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold" title={a.healthy ? "Healthy" : "Unhealthy"}>
            <span className={cn("relative flex h-2.5 w-2.5")}>
              {a.healthy && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-sev-ok opacity-60" aria-hidden="true" />}
              <span className={cn("relative inline-flex h-2.5 w-2.5 rounded-full", a.healthy ? "bg-sev-ok" : "bg-sev-critical")} aria-hidden="true" />
            </span>
            <span className={a.healthy ? "text-sev-ok" : "text-sev-critical"}>{a.healthy ? "healthy" : "down"}</span>
          </span>
        </div>
      </div>
      {card?.description && <p className="text-sm text-muted-foreground">{card.description}</p>}
      {a.error && <p className="rounded-md border border-sev-critical/40 bg-sev-critical/10 p-2 text-xs text-sev-critical">{a.error}</p>}
      <div className="space-y-2">
        <div className="eyebrow">Skills</div>
        <ul className="space-y-1.5">
          {(card?.skills ?? []).map((s) => (
            <li key={s.id} className="rounded-lg border border-glass-b p-2">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-medium">{s.name}</span>
                <code className="text-[11px] text-muted-foreground">{s.id}</code>
              </div>
              {s.description && <p className="text-xs text-muted-foreground">{s.description}</p>}
              {s.tags && s.tags.length > 0 && (
                <div className="mt-1 flex flex-wrap gap-1">
                  {s.tags.map((t) => (
                    <span key={t} className="rounded-full border border-cyan/30 bg-cyan/10 px-1.5 text-[10.5px] text-cyan">
                      #{t}
                    </span>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ul>
      </div>
      <dl className="mt-auto grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 border-t border-glass-b pt-3 text-xs">
        <dt className="flex items-center gap-1 text-muted-foreground">
          <Link2 className="h-3 w-3" aria-hidden="true" /> Endpoint
        </dt>
        <dd className="truncate font-mono" title={endpoint}>
          {endpoint}
        </dd>
        <dt className="flex items-center gap-1 text-muted-foreground">
          <KeyRound className="h-3 w-3" aria-hidden="true" /> Auth
        </dt>
        <dd title={schemes.map((s) => s.description).join("; ")}>{schemes.length ? schemes.map((s) => `${s.name} (${s.scheme})`).join(", ") : "none"}</dd>
        <dt className="flex items-center gap-1 text-muted-foreground">
          <Radio className="h-3 w-3" aria-hidden="true" /> Protocol
        </dt>
        <dd>
          {card?.supportedInterfaces?.[0]?.protocolBinding ?? "JSONRPC"} {card?.supportedInterfaces?.[0]?.protocolVersion ?? ""} · streaming{" "}
          {card?.capabilities?.streaming ? "yes" : "no"}
        </dd>
      </dl>
    </article>
  );
}

interface Row {
  key: string;
  label: string;
  agent: string;
  skill: string;
  offset: number;
  duration: number;
  tokens: number;
  status: string;
  mode: string;
  task: string;
}

function toRows(trace: AgentTrace): Row[] {
  const hops = trace.trace.map((h, i) => {
    const end = h.t ?? (h.started_at ? new Date(h.started_at).getTime() / 1000 : i);
    return { h, start: end - (h.duration_s ?? 0) };
  });
  const t0 = Math.min(...hops.map((x) => x.start));
  const counter: Record<string, number> = {};
  return hops
    .sort((a, b) => a.start - b.start)
    .map(({ h, start }, i) => {
      counter[h.agent] = (counter[h.agent] ?? 0) + 1;
      return {
        key: `${h.task_id}-${i}`,
        label: `${AGENT_LABEL[h.agent] ?? h.agent} · ${h.skill}`,
        agent: h.agent,
        skill: h.skill,
        offset: Math.max(0, +(start - t0).toFixed(3)),
        duration: +(h.duration_s ?? 0).toFixed(3),
        tokens: h.tokens ?? h.usage?.total_tokens ?? 0,
        status: h.status,
        mode: h.mode,
        task: h.task_id,
      };
    });
}

function Waterfall({ trace }: { trace: AgentTrace }) {
  const p = usePalette();
  const axis = useAxisProps();
  const reduce = useReducedMotion();
  const colors = p.ink === "#e6edf7" ? AGENT_COLOR_DARK : AGENT_COLOR_LIGHT;
  const rows = useMemo(() => toRows(trace), [trace]);
  const total = rows.reduce((m, r) => Math.max(m, r.offset + r.duration), 0);
  const agents = Array.from(new Set(rows.map((r) => r.agent)));

  return (
    <div className="space-y-5">
      {/* hop sequence */}
      <div className="overflow-x-auto pb-2">
        <ol className="flex min-w-max items-center gap-1.5" aria-label="A2A hop sequence">
          <li className="rounded-xl border border-violet/50 bg-violet/10 px-3 py-2 text-xs font-semibold text-violet">Orchestrator</li>
          {rows.map((r, i) => (
            <motion.li
              key={r.key}
              className="flex items-center gap-1.5"
              initial={reduce ? false : { opacity: 0, x: -10 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ delay: reduce ? 0 : 0.08 * i }}
            >
              <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
              <span
                className="rounded-xl border px-2.5 py-1.5 text-xs"
                style={{ borderColor: `${colors[r.agent] ?? p.muted}80`, background: `${colors[r.agent] ?? p.muted}14` }}
              >
                <span className="font-semibold">{AGENT_LABEL[r.agent] ?? r.agent}</span>
                <span className="block font-mono text-[10.5px] text-muted-foreground">
                  {r.skill} · {Math.round(r.duration * 1000)} ms
                </span>
              </span>
            </motion.li>
          ))}
        </ol>
      </div>

      <div>
        <div className="mb-2 flex flex-wrap items-center gap-3 text-xs" aria-label="Legend">
          {agents.map((a) => (
            <span key={a} className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm" style={{ background: colors[a] ?? p.muted }} aria-hidden="true" />
              {AGENT_LABEL[a] ?? a}
            </span>
          ))}
          <span className="ml-auto text-muted-foreground">total span {total.toFixed(2)} s</span>
        </div>
        <div style={{ height: Math.max(160, rows.length * 34 + 40) }} role="img" aria-label="Waterfall chart of agent hops over time">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 4 }} barCategoryGap={6}>
              <CartesianGrid stroke={p.grid} horizontal={false} />
              <XAxis type="number" domain={[0, Math.max(0.01, total)]} tickFormatter={(v: number) => `${v.toFixed(v < 1 ? 2 : 1)}s`} {...axis} />
              <YAxis type="category" dataKey="label" width={190} {...axis} tick={{ ...axis.tick, fontSize: 11 }} interval={0} />
              <Tooltip
                cursor={{ fill: p.grid }}
                content={
                  <GlassTooltip
                    formatter={(v, name) => (name === "Duration" ? `${(Number(v) * 1000).toFixed(0)} ms` : String(v))}
                    labelFormatter={(l, payload) => {
                      const row = payload?.[0]?.payload as Row | undefined;
                      return (
                        <span>
                          {String(l)}
                          {row && (
                            <span className="block font-normal text-muted-foreground">
                              start +{row.offset.toFixed(3)} s · {row.mode} · {fmtNumber(row.tokens)} tokens · {row.status}
                            </span>
                          )}
                        </span>
                      );
                    }}
                  />
                }
              />
              <Bar dataKey="offset" stackId="w" fill="transparent" isAnimationActive={false} />
              <Bar dataKey="duration" name="Duration" stackId="w" radius={[4, 4, 4, 4]} minPointSize={3} animationDuration={reduce ? 0 : 900}>
                {rows.map((r) => (
                  <Cell key={r.key} fill={r.status === "completed" ? (colors[r.agent] ?? p.muted) : p.critical} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <details className="rounded-xl border border-glass-b p-3 text-xs">
        <summary className="cursor-pointer font-semibold">Hop table ({rows.length})</summary>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-left">
            <thead className="text-muted-foreground">
              <tr>
                <th scope="col" className="py-1 pr-3">Agent</th>
                <th scope="col" className="py-1 pr-3">Skill</th>
                <th scope="col" className="py-1 pr-3">Task</th>
                <th scope="col" className="py-1 pr-3">Start</th>
                <th scope="col" className="py-1 pr-3">Duration</th>
                <th scope="col" className="py-1 pr-3">Tokens</th>
                <th scope="col" className="py-1">Status</th>
              </tr>
            </thead>
            <tbody className="font-mono">
              {rows.map((r) => (
                <tr key={r.key} className="border-t border-glass-b">
                  <td className="py-1 pr-3 font-sans">{AGENT_LABEL[r.agent] ?? r.agent}</td>
                  <td className="py-1 pr-3">{r.skill}</td>
                  <td className="py-1 pr-3">{r.task}</td>
                  <td className="py-1 pr-3">+{r.offset.toFixed(3)}s</td>
                  <td className="py-1 pr-3">{Math.round(r.duration * 1000)} ms</td>
                  <td className="py-1 pr-3">{fmtNumber(r.tokens)}</td>
                  <td className={cn("py-1", r.status === "completed" ? "text-sev-ok" : "text-sev-critical")}>{r.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

export function AgentsPage() {
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents, refetchInterval: 30_000 });
  const traces = useQuery({ queryKey: ["traces"], queryFn: () => api.traces(30) });
  const [selected, setSelected] = useState<string>("");
  const current = traces.data?.find((t) => t.scan_id === selected) ?? traces.data?.[0];

  return (
    <Page title="Agents">
      <PageHeader title="A2A agents" description="Agent cards discovered by the orchestrator and per-scan hop traces" icon={<Network className="h-5 w-5" />} />

      {agents.isPending && <CardsSkeleton count={5} className="xl:grid-cols-3" />}
      {agents.isError && <ErrorState error={agents.error} onRetry={() => agents.refetch()} />}
      {agents.data && (
        <Stagger className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {agents.data.map((a) => (
            <StaggerItem key={a.id}>
              <AgentCardView a={a} />
            </StaggerItem>
          ))}
        </Stagger>
      )}

      <Card>
        <CardHeader className="gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div className="space-y-1">
            <CardTitle>
              <Workflow className="h-4 w-4 text-cyan" aria-hidden="true" /> Trace
            </CardTitle>
            <CardDescription>
              Orchestrator → scanner (× groups) → validator → report → report-validator → pr-gate, all sharing one correlation id (the scan id)
            </CardDescription>
          </div>
          {traces.data && traces.data.length > 0 && (
            <div className="grid gap-1.5 sm:w-80">
              <Label htmlFor="trace-pick">Scan</Label>
              <Select value={current?.scan_id ?? ""} onValueChange={setSelected}>
                <SelectTrigger id="trace-pick">
                  <SelectValue placeholder="Pick a scan" />
                </SelectTrigger>
                <SelectContent>
                  {traces.data.map((t) => (
                    <SelectItem key={t.scan_id} value={t.scan_id}>
                      {shortId(t.scan_id)} · {t.repo} · {t.mode} · {fmtRelative(t.created_at)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
        </CardHeader>
        <CardContent>
          {traces.isPending && <BlockSkeleton lines={6} className="border-0 shadow-none" />}
          {traces.isError && <ErrorState error={traces.error} onRetry={() => traces.refetch()} />}
          {traces.data && traces.data.length === 0 && (
            <EmptyState title="No traces yet">
              Traces are recorded for every scan. <Link to="/scan">Start a scan</Link> to see the A2A hops.
            </EmptyState>
          )}
          {current && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="rounded-md border border-cyan/40 bg-cyan/10 px-2 py-0.5 font-mono text-cyan">correlation id {current.scan_id}</span>
                <StatusBadge status={current.status} />
                <span className="text-muted-foreground">
                  {current.repo} · {current.mode} · {current.trace.length} hops
                </span>
                <Link to={`/scans/${current.scan_id}/live`} className="ml-auto">
                  Open timeline →
                </Link>
              </div>
              <Waterfall key={current.scan_id} trace={current} />
            </div>
          )}
        </CardContent>
      </Card>
    </Page>
  );
}
