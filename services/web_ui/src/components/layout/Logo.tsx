import { ShieldCheck } from "lucide-react";

export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <div className="logo-tile grid h-10 w-10 shrink-0 place-items-center rounded-xl">
        <ShieldCheck className="h-6 w-6 text-bg" strokeWidth={2.4} aria-hidden="true" />
      </div>
      {!compact && (
        <div className="leading-tight">
          <div className="text-[15px] font-bold tracking-tight">
            CodeGuardian <span className="text-gradient">AI</span>
          </div>
          <div className="text-[11px] text-muted-foreground">PR security gate</div>
        </div>
      )}
    </div>
  );
}
