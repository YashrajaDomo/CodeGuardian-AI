import type { ReactNode } from "react";
import { CountUp } from "@/components/CountUp";
import { cn } from "@/lib/utils";

export function KpiCard({
  label,
  value,
  format,
  icon,
  hint,
  tone = "cyan",
}: {
  label: string;
  value: number;
  format?: (n: number) => string;
  icon: ReactNode;
  hint?: ReactNode;
  tone?: "cyan" | "violet" | "critical" | "major" | "ok";
}) {
  const toneCls = {
    cyan: "text-cyan bg-cyan/10",
    violet: "text-violet bg-violet/10",
    critical: "text-sev-critical bg-sev-critical/10",
    major: "text-sev-major bg-sev-major/10",
    ok: "text-sev-ok bg-sev-ok/10",
  }[tone];
  return (
    <div className="glass glass-hover relative h-full overflow-hidden p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="eyebrow">{label}</div>
        <div className={cn("grid h-8 w-8 place-items-center rounded-lg", toneCls)} aria-hidden="true">
          {icon}
        </div>
      </div>
      <div className="mt-1 text-[28px] font-bold leading-tight tracking-tight">
        <CountUp value={value} format={format} />
      </div>
      {hint && <div className="mt-1 text-xs text-muted-foreground">{hint}</div>}
    </div>
  );
}
