import type { ReactNode } from "react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { usePalette } from "@/lib/theme";
import { cn } from "@/lib/utils";

export function ChartCard({ title, description, children, className, icon, action }: { title: string; description?: string; children: ReactNode; className?: string; icon?: ReactNode; action?: ReactNode }) {
  return (
    <Card className={cn("glass-hover flex flex-col", className)}>
      <CardHeader className="flex-row items-start justify-between gap-2 space-y-0">
        <div className="flex flex-col gap-1">
          <CardTitle>
            {icon && <span className="text-cyan">{icon}</span>}
            {title}
          </CardTitle>
          {description && <CardDescription>{description}</CardDescription>}
        </div>
        {action}
      </CardHeader>
      <CardContent className="flex-1">{children}</CardContent>
    </Card>
  );
}

interface TipPayload {
  name?: string | number;
  value?: number | string | Array<number | string>;
  color?: string;
  dataKey?: string | number;
  payload?: Record<string, unknown>;
}

/** Glass tooltip for Recharts. */
export function GlassTooltip({
  active,
  payload,
  label,
  formatter,
  labelFormatter,
}: {
  active?: boolean;
  payload?: TipPayload[];
  label?: string | number;
  formatter?: (v: number | string, name: string) => string;
  labelFormatter?: (l: string | number, payload?: TipPayload[]) => ReactNode;
}) {
  const p = usePalette();
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border px-3 py-2 text-xs shadow-glass backdrop-blur-xl" style={{ background: p.tooltipBg, borderColor: p.tooltipBorder, color: p.ink }}>
      {label !== undefined && label !== "" && <div className="mb-1 font-semibold">{labelFormatter ? labelFormatter(label, payload) : label}</div>}
      <ul className="space-y-0.5">
        {payload
          .filter((x) => x.dataKey !== "offset")
          .map((x, i) => (
            <li key={i} className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full" style={{ background: x.color }} aria-hidden="true" />
              <span className="text-muted-foreground">{String(x.name)}</span>
              <span className="num ml-auto font-semibold">
                {formatter ? formatter(x.value as number | string, String(x.name)) : String(x.value)}
              </span>
            </li>
          ))}
      </ul>
    </div>
  );
}

export function useAxisProps() {
  const p = usePalette();
  return {
    tick: { fill: p.muted, fontSize: 11 },
    axisLine: { stroke: p.grid },
    tickLine: false as const,
  };
}

export function severityColor(p: ReturnType<typeof usePalette>, s: string): string {
  return (p as unknown as Record<string, string>)[s] ?? p.muted;
}
