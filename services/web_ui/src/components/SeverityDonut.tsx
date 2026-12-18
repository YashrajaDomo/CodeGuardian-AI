import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import { GlassTooltip, severityColor } from "@/components/charts";
import { EmptyState } from "@/components/common";
import { SEVERITY_LABEL } from "@/lib/format";
import { usePalette } from "@/lib/theme";
import type { Severity } from "@/lib/types";

export function SeverityDonut({ data }: { data: Array<{ severity: Severity; count: number }> }) {
  const p = usePalette();
  const total = data.reduce((a, b) => a + b.count, 0);
  if (total === 0) return <EmptyState title="No findings" />;
  return (
    <div className="flex flex-col items-center gap-3">
      <div className="relative h-48 w-full" role="img" aria-label={`Donut chart: ${data.map((d) => `${d.count} ${d.severity}`).join(", ")}`}>
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie data={data.filter((d) => d.count > 0)} dataKey="count" nameKey="severity" innerRadius="62%" outerRadius="88%" paddingAngle={2} stroke="none" cornerRadius={4}>
              {data
                .filter((d) => d.count > 0)
                .map((d) => (
                  <Cell key={d.severity} fill={severityColor(p, d.severity)} />
                ))}
            </Pie>
            <Tooltip content={<GlassTooltip />} />
          </PieChart>
        </ResponsiveContainer>
        <div className="pointer-events-none absolute inset-0 grid place-items-center">
          <div className="text-center">
            <div className="num text-2xl font-bold">{total}</div>
            <div className="text-[11px] text-muted-foreground">findings</div>
          </div>
        </div>
      </div>
      <ul className="grid w-full grid-cols-2 gap-x-4 gap-y-1 text-xs">
        {data.map((d) => (
          <li key={d.severity} className="flex items-center gap-2">
            <span className="h-2.5 w-2.5 rounded-sm" style={{ background: severityColor(p, d.severity) }} aria-hidden="true" />
            <span>{SEVERITY_LABEL[d.severity]}</span>
            <span className="num ml-auto font-semibold">{d.count}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
