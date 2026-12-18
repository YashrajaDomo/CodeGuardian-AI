import * as React from "react";
import { cn } from "@/lib/utils";

const Textarea = React.forwardRef<HTMLTextAreaElement, React.ComponentProps<"textarea">>(({ className, ...props }, ref) => (
  <textarea
    className={cn(
      "flex min-h-[84px] w-full rounded-md border border-input bg-glass px-3 py-2 text-sm text-ink shadow-sm backdrop-blur placeholder:text-muted-foreground focus-visible:border-cyan focus-visible:outline-none focus-visible:shadow-glow disabled:cursor-not-allowed disabled:opacity-50 aria-[invalid=true]:border-sev-critical",
      className,
    )}
    ref={ref}
    {...props}
  />
));
Textarea.displayName = "Textarea";

export { Textarea };
