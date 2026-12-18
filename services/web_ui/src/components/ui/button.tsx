import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-0 focus-visible:shadow-glow disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default:
          "bg-gradient-to-r from-cyan to-violet text-bg font-semibold shadow-[0_0_20px_rgb(var(--cyan)/.25)] hover:-translate-y-px hover:shadow-[0_0_28px_rgb(var(--cyan)/.4)]",
        destructive: "bg-sev-critical text-white hover:-translate-y-px hover:shadow-[0_0_24px_rgb(var(--crit)/.4)]",
        success: "bg-sev-ok text-bg font-semibold hover:-translate-y-px hover:shadow-[0_0_24px_rgb(var(--ok)/.4)]",
        outline: "border border-glass-b bg-glass text-ink backdrop-blur hover:-translate-y-px hover:border-cyan/60",
        secondary: "bg-violet/15 text-violet border border-violet/30 hover:bg-violet/25",
        ghost: "text-ink hover:bg-accent",
        link: "text-cyan underline-offset-4 hover:underline",
      },
      size: {
        default: "h-9 px-4 py-2",
        sm: "h-8 rounded-md px-3 text-xs",
        lg: "h-10 rounded-md px-6",
        icon: "h-9 w-9",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return <Comp className={cn(buttonVariants({ variant, size, className }))} ref={ref} {...props} />;
  },
);
Button.displayName = "Button";

// eslint-disable-next-line react-refresh/only-export-components
export { Button, buttonVariants };
