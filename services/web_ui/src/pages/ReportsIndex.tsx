import { useQuery } from "@tanstack/react-query";
import { FileText, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { BlockSkeleton, EmptyState, ErrorState, PageHeader } from "@/components/common";
import { Page } from "@/components/motion";
import { RunsTable } from "@/components/RunsTable";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import { repoLabel } from "@/lib/format";

export function ReportsIndexPage() {
  const [mode, setMode] = useState<"all" | "full" | "pr">("all");
  const [q, setQ] = useState("");
  const scans = useQuery({
    queryKey: ["scans", "all"],
    queryFn: () => api.scans(200),
    refetchInterval: (query) => (query.state.data?.some((r) => r.status === "running") ? 5000 : 30_000),
  });
  const rows = useMemo(
    () =>
      (scans.data ?? []).filter(
        (r) => (mode === "all" || r.mode === mode) && (!q || `${r.scan_id} ${repoLabel(r)} ${r.status}`.toLowerCase().includes(q.toLowerCase())),
      ),
    [scans.data, mode, q],
  );
  return (
    <Page title="Reports">
      <PageHeader title="Scans & reports" description="Every scan run with its status, findings and published report" icon={<FileText className="h-5 w-5" />} />
      <Card>
        <CardContent className="space-y-3 pt-5">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <Tabs value={mode} onValueChange={(v) => setMode(v as typeof mode)}>
              <TabsList>
                <TabsTrigger value="all">All</TabsTrigger>
                <TabsTrigger value="full">Full scans</TabsTrigger>
                <TabsTrigger value="pr">PR scans</TabsTrigger>
              </TabsList>
            </Tabs>
            <div className="relative sm:w-72">
              <Label htmlFor="rep-q" className="sr-only">
                Search scans
              </Label>
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" aria-hidden="true" />
              <Input id="rep-q" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search repo, scan id, status…" className="pl-8" />
            </div>
          </div>
          {scans.isPending && <BlockSkeleton lines={8} className="border-0 shadow-none" />}
          {scans.isError && <ErrorState error={scans.error} onRetry={() => scans.refetch()} />}
          {scans.data && (rows.length === 0 ? <EmptyState title="No scans match" /> : <RunsTable runs={rows} caption="All scans" />)}
        </CardContent>
      </Card>
    </Page>
  );
}
