import { useMutation, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { Activity, FolderGit2, GitPullRequest, Loader2, Radar, Rocket } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { PageHeader } from "@/components/common";
import { Page } from "@/components/motion";
import { StatusBadge } from "@/components/badges";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { api, errorMessage } from "@/lib/api";
import { fmtRelative, repoLabel, shortId } from "@/lib/format";
import type { ScanMode, ScanRequest } from "@/lib/types";
import { cn } from "@/lib/utils";

const PRESETS = [
  { value: "local:seeded_repo", label: "Seeded demo repo", hint: "local:seeded_repo · 25 planted issues" },
  { value: "local:pr", label: "Demo PR repo", hint: "local:pr · used by PR mode demo/shop" },
];

export function NewScanPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const cfg = useQuery({ queryKey: ["config"], queryFn: api.config, staleTime: 60_000 });
  const running = useQuery({ queryKey: ["scans", "running"], queryFn: () => api.scans(30), refetchInterval: 5_000 });

  const [repo, setRepo] = useState("local:seeded_repo");
  const [ref, setRef] = useState("");
  const [mode, setMode] = useState<ScanMode>("full");
  const [owner, setOwner] = useState("demo");
  const [prRepo, setPrRepo] = useState("shop");
  const [prNumber, setPrNumber] = useState("1");
  const [useRag, setUseRag] = useState<boolean | null>(null);
  const [prompt, setPrompt] = useState<"default" | "v1" | "v2">("default");
  const [baseline, setBaseline] = useState(false);
  const [groups, setGroups] = useState("");
  const [touched, setTouched] = useState(false);

  const ragOn = useRag ?? cfg.data?.use_rag ?? true;
  const repoErr = repo.trim() === "" ? "Repository is required" : !/^(local:|https?:\/\/)/.test(repo.trim()) ? "Use https://… or local:<folder>" : null;
  const prErr =
    mode === "pr" && (!owner.trim() || !prRepo.trim() || !/^\d+$/.test(prNumber) || Number(prNumber) < 1) ? "Owner, repo and a positive PR number are required" : null;
  const groupsErr = groups !== "" && (!/^\d+$/.test(groups) || Number(groups) < 1 || Number(groups) > 16) ? "1–16" : null;

  const m = useMutation({
    mutationFn: (body: ScanRequest) => api.startScan(body),
    onSuccess: (res) => {
      toast.success("Scan started", { description: res.scan_id });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      navigate(`/scans/${res.scan_id}/live`);
    },
    onError: (e) => toast.error("Could not start scan", { description: errorMessage(e) }),
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (repoErr || prErr || groupsErr) return;
    const options: ScanRequest["options"] = {};
    if (useRag !== null) options.use_rag = useRag;
    if (prompt !== "default") options.prompt_version = prompt;
    if (baseline) options.baseline = true;
    if (groups) options.groups = Number(groups);
    const body: ScanRequest = { repo_url: repo.trim(), mode, options };
    if (ref.trim()) body.ref = ref.trim();
    if (mode === "pr") body.pr = { owner: owner.trim(), repo: prRepo.trim(), number: Number(prNumber) };
    m.mutate(body);
  };

  const active = (running.data ?? []).filter((r) => r.status === "running");

  return (
    <Page title="New scan">
      <PageHeader title="New scan" description="Run the LangGraph pipeline on a repository or a pull request" icon={<Radar className="h-5 w-5" />} />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Target</CardTitle>
            <CardDescription>Full repository scan or PR gate (diff only, posts to GitHub)</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={submit} noValidate className="grid gap-5">
              <fieldset className="grid gap-2">
                <legend className="mb-1 text-xs font-medium text-muted-foreground">Mode</legend>
                <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="Scan mode">
                  {(
                    [
                      { v: "full", label: "Full repository", icon: FolderGit2, desc: "All files, baseline vs. memory" },
                      { v: "pr", label: "Pull request", icon: GitPullRequest, desc: "Diff scan + gate decision" },
                    ] as const
                  ).map((o) => (
                    <button
                      key={o.v}
                      type="button"
                      role="radio"
                      aria-checked={mode === o.v}
                      onClick={() => {
                        setMode(o.v);
                        if (o.v === "pr" && repo === "local:seeded_repo") setRepo("local:pr");
                        if (o.v === "full" && repo === "local:pr") setRepo("local:seeded_repo");
                      }}
                      className={cn(
                        "glass-hover relative flex items-start gap-3 rounded-xl border p-3 text-left transition-colors focus-visible:shadow-glow",
                        mode === o.v ? "border-cyan/60 bg-cyan/10" : "border-glass-b bg-glass",
                      )}
                    >
                      <o.icon className={cn("mt-0.5 h-5 w-5", mode === o.v ? "text-cyan" : "text-muted-foreground")} aria-hidden="true" />
                      <span>
                        <span className="block text-sm font-semibold">{o.label}</span>
                        <span className="block text-xs text-muted-foreground">{o.desc}</span>
                      </span>
                      {mode === o.v && <motion.span layoutId="mode-dot" className="absolute right-3 top-3 h-2 w-2 rounded-full bg-cyan shadow-glow" aria-hidden="true" />}
                    </button>
                  ))}
                </div>
              </fieldset>

              <div className="grid gap-2">
                <Label htmlFor="repo">Repository</Label>
                <Input
                  id="repo"
                  value={repo}
                  onChange={(e) => setRepo(e.target.value)}
                  placeholder="https://github.com/owner/repo or local:seeded_repo"
                  aria-invalid={touched && !!repoErr}
                  aria-describedby="repo-help"
                />
                <div id="repo-help" className="flex flex-wrap items-center gap-2">
                  {touched && repoErr ? <span className="text-xs text-sev-critical">{repoErr}</span> : <span className="text-xs text-muted-foreground">Presets:</span>}
                  {PRESETS.map((p) => (
                    <button
                      key={p.value}
                      type="button"
                      onClick={() => setRepo(p.value)}
                      title={p.hint}
                      aria-pressed={repo === p.value}
                      className={cn(
                        "rounded-full border px-2.5 py-0.5 text-xs transition-colors focus-visible:shadow-glow",
                        repo === p.value ? "border-cyan bg-cyan/10 text-cyan" : "border-glass-b hover:border-cyan/50",
                      )}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid gap-2 sm:grid-cols-2">
                <div className="grid gap-2">
                  <Label htmlFor="ref">Ref (branch, tag or commit) · optional</Label>
                  <Input id="ref" value={ref} onChange={(e) => setRef(e.target.value)} placeholder="main" />
                </div>
                <div className="grid gap-2">
                  <Label htmlFor="groups">Parallel scan groups · optional</Label>
                  <Input id="groups" inputMode="numeric" value={groups} onChange={(e) => setGroups(e.target.value)} placeholder="auto (4)" aria-invalid={touched && !!groupsErr} />
                  {touched && groupsErr && <span className="text-xs text-sev-critical">Groups must be {groupsErr}</span>}
                </div>
              </div>

              {mode === "pr" && (
                <motion.fieldset initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} className="grid gap-2 overflow-hidden">
                  <legend className="mb-1 text-xs font-medium text-muted-foreground">Pull request</legend>
                  <div className="grid grid-cols-[1fr_1fr_100px] gap-2">
                    <div className="grid gap-1.5">
                      <Label htmlFor="pr-owner">Owner</Label>
                      <Input id="pr-owner" value={owner} onChange={(e) => setOwner(e.target.value)} aria-invalid={touched && !!prErr} />
                    </div>
                    <div className="grid gap-1.5">
                      <Label htmlFor="pr-repo">Repo</Label>
                      <Input id="pr-repo" value={prRepo} onChange={(e) => setPrRepo(e.target.value)} aria-invalid={touched && !!prErr} />
                    </div>
                    <div className="grid gap-1.5">
                      <Label htmlFor="pr-number">Number</Label>
                      <Input id="pr-number" inputMode="numeric" value={prNumber} onChange={(e) => setPrNumber(e.target.value)} aria-invalid={touched && !!prErr} />
                    </div>
                  </div>
                  {touched && prErr ? (
                    <p className="text-xs text-sev-critical">{prErr}</p>
                  ) : (
                    <p className="text-xs text-muted-foreground">Mock GitHub: PR #1 is blocked (pauses for human review), PR #2 is approved.</p>
                  )}
                </motion.fieldset>
              )}

              <fieldset className="grid gap-3 rounded-xl border border-glass-b p-3">
                <legend className="px-1 text-xs font-medium text-muted-foreground">Options</legend>
                <div className="flex items-center justify-between gap-3">
                  <Label htmlFor="opt-rag" className="text-sm text-ink">
                    RAG grounding
                    <span className="block text-xs font-normal text-muted-foreground">Retrieve OWASP / CWE / org standards for the LLM</span>
                  </Label>
                  <Switch id="opt-rag" checked={ragOn} onCheckedChange={(v) => setUseRag(v)} />
                </div>
                <div className="flex items-center justify-between gap-3">
                  <Label htmlFor="opt-baseline" className="text-sm text-ink">
                    Baseline (skip validation)
                    <span className="block text-xs font-normal text-muted-foreground">Accept scanner output unvalidated, for evaluation</span>
                  </Label>
                  <Switch id="opt-baseline" checked={baseline} onCheckedChange={setBaseline} />
                </div>
                <div className="flex items-center justify-between gap-3">
                  <Label htmlFor="opt-prompt" className="text-sm text-ink">
                    Prompt version
                    <span className="block text-xs font-normal text-muted-foreground">Server default: {cfg.data?.prompt_version ?? "…"}</span>
                  </Label>
                  <Select value={prompt} onValueChange={(v) => setPrompt(v as typeof prompt)}>
                    <SelectTrigger id="opt-prompt" className="w-36">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="default">Default</SelectItem>
                      <SelectItem value="v1">v1</SelectItem>
                      <SelectItem value="v2">v2</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
              </fieldset>

              <div className="flex justify-end">
                <Button type="submit" size="lg" disabled={m.isPending}>
                  {m.isPending ? <Loader2 className="animate-spin" /> : <Rocket />}
                  {m.isPending ? "Starting…" : "Start scan"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>

        <div className="flex flex-col gap-4">
          <Card>
            <CardHeader>
              <CardTitle>
                <Activity className="h-4 w-4 text-cyan" aria-hidden="true" /> Running now
              </CardTitle>
              <CardDescription>Open the live timeline of any running scan</CardDescription>
            </CardHeader>
            <CardContent>
              {active.length === 0 ? (
                <p className="text-sm text-muted-foreground">No scans running.</p>
              ) : (
                <ul className="space-y-2">
                  {active.map((r) => (
                    <li key={r.scan_id}>
                      <Link to={`/scans/${r.scan_id}/live`} className="flex items-center justify-between gap-2 rounded-lg border border-glass-b p-2 text-ink no-underline hover:border-cyan/50">
                        <span className="min-w-0">
                          <span className="block truncate text-sm">{repoLabel(r)}</span>
                          <span className="font-mono text-[11px] text-muted-foreground">{shortId(r.scan_id)} · {fmtRelative(r.created_at)}</span>
                        </span>
                        <StatusBadge status="running" />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Pipeline</CardTitle>
            </CardHeader>
            <CardContent>
              <ol className="space-y-1.5 text-xs text-muted-foreground">
                {[
                  "prepare_repo · clone / inventory, split into groups",
                  "scan · parallel groups (Scanner agent via A2A)",
                  "validate_findings · Validator agent",
                  "build_report · Report agent",
                  "validate_report · may loop to build_report (≤ 2)",
                  "decide_pr · PR gate (PR mode)",
                  "publish · HTML / PDF / JSON + GitHub",
                  "human_review · blocked PRs pause here",
                ].map((s, i) => (
                  <li key={s} className="flex gap-2">
                    <span className="num font-semibold text-cyan">{i + 1}</span>
                    <span>{s}</span>
                  </li>
                ))}
              </ol>
            </CardContent>
          </Card>
        </div>
      </div>
    </Page>
  );
}
