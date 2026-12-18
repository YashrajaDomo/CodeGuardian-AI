import { Activity, FileText } from "lucide-react";
import { Link } from "react-router-dom";
import { SeverityBadge, StatusBadge, VerdictBadge } from "@/components/badges";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { fmtDuration, fmtRelative, repoLabel, SEVERITIES, shortId, verdictOf } from "@/lib/format";
import type { RunRecord } from "@/lib/types";

export function RunsTable({ runs, caption }: { runs: RunRecord[]; caption?: string }) {
  return (
    <Table>
      {caption && <caption className="sr-only">{caption}</caption>}
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead>Scan</TableHead>
          <TableHead>Repository</TableHead>
          <TableHead>Status</TableHead>
          <TableHead className="hidden md:table-cell">Findings</TableHead>
          <TableHead className="hidden sm:table-cell">Duration</TableHead>
          <TableHead className="hidden lg:table-cell">When</TableHead>
          <TableHead className="text-right">Open</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {runs.map((r) => {
          const hasReport = Boolean(r.urls?.json);
          return (
            <TableRow key={r.scan_id}>
              <TableCell className="font-mono text-xs">
                <span title={r.scan_id}>{shortId(r.scan_id)}</span>
                <div className="text-[10.5px] uppercase text-muted-foreground">{r.mode}</div>
              </TableCell>
              <TableCell className="max-w-[220px] truncate" title={repoLabel(r)}>
                {repoLabel(r)}
              </TableCell>
              <TableCell>
                <div className="flex flex-wrap gap-1">
                  {r.mode === "pr" && r.status !== "running" ? <VerdictBadge verdict={verdictOf(r)} /> : <StatusBadge status={r.status} />}
                </div>
              </TableCell>
              <TableCell className="hidden md:table-cell">
                {r.summary ? (
                  <div className="flex flex-wrap gap-1">
                    {SEVERITIES.filter((s) => (r.summary?.by_severity?.[s] ?? 0) > 0).map((s) => (
                      <SeverityBadge key={s} severity={s} count={r.summary?.by_severity?.[s]} />
                    ))}
                    {r.summary.total === 0 && <span className="text-xs text-muted-foreground">none</span>}
                  </div>
                ) : (
                  <span className="text-xs text-muted-foreground">–</span>
                )}
              </TableCell>
              <TableCell className="num hidden sm:table-cell">{fmtDuration(r.duration_s)}</TableCell>
              <TableCell className="hidden text-xs text-muted-foreground lg:table-cell">{fmtRelative(r.created_at)}</TableCell>
              <TableCell className="text-right">
                <div className="flex justify-end gap-1">
                  <Button asChild size="sm" variant="ghost" aria-label={`Live view of ${r.scan_id}`}>
                    <Link to={`/scans/${r.scan_id}/live`}>
                      <Activity /> <span className="hidden xl:inline">Live</span>
                    </Link>
                  </Button>
                  {hasReport && (
                    <Button asChild size="sm" variant="outline" aria-label={`Report for ${r.scan_id}`}>
                      <Link to={`/reports/${r.scan_id}`}>
                        <FileText /> <span className="hidden xl:inline">Report</span>
                      </Link>
                    </Button>
                  )}
                </div>
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
