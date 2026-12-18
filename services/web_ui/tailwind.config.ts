import type { Config } from "tailwindcss";
import animate from "tailwindcss-animate";

const v = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

export default {
  darkMode: ["class"],
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    container: { center: true, padding: "1.25rem", screens: { "2xl": "1400px" } },
    extend: {
      colors: {
        // report.html.j2 :root tokens
        bg: v("bg"),
        bg2: v("bg2"),
        ink: v("ink"),
        cyan: v("cyan"),
        violet: v("violet"),
        code: v("code"),
        glass: "var(--glass)",
        "glass-b": "var(--glass-b)",
        sev: {
          critical: v("crit"),
          major: v("major"),
          minor: v("minor"),
          info: v("info"),
          ok: v("ok"),
        },
        // shadcn semantic tokens
        border: "var(--glass-b)",
        input: "var(--glass-b)",
        ring: v("cyan"),
        background: v("bg"),
        foreground: v("ink"),
        primary: { DEFAULT: v("cyan"), foreground: v("bg") },
        secondary: { DEFAULT: v("violet"), foreground: v("bg") },
        destructive: { DEFAULT: v("crit"), foreground: "#ffffff" },
        muted: { DEFAULT: "var(--glass)", foreground: v("muted") },
        accent: { DEFAULT: "var(--glass-strong)", foreground: v("ink") },
        popover: { DEFAULT: v("popover"), foreground: v("ink") },
        card: { DEFAULT: "var(--glass)", foreground: v("ink") },
      },
      borderRadius: { lg: "18px", md: "12px", sm: "8px" },
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      boxShadow: {
        glass: "var(--shadow)",
        glow: "0 0 0 1px rgb(var(--cyan) / .45), 0 0 24px rgb(var(--cyan) / .25)",
        "glow-violet": "0 0 0 1px rgb(var(--violet) / .45), 0 0 24px rgb(var(--violet) / .25)",
      },
      keyframes: {
        "accordion-down": { from: { height: "0" }, to: { height: "var(--radix-collapsible-content-height)" } },
        "accordion-up": { from: { height: "var(--radix-collapsible-content-height)" }, to: { height: "0" } },
        shimmer: { "100%": { transform: "translateX(100%)" } },
        drift: { "0%": { transform: "translate3d(0,0,0)" }, "100%": { transform: "translate3d(-48px,-48px,0)" } },
        float: { "0%,100%": { transform: "translate3d(0,0,0) scale(1)" }, "50%": { transform: "translate3d(4%,3%,0) scale(1.08)" } },
      },
      animation: {
        "accordion-down": "accordion-down .2s ease-out",
        "accordion-up": "accordion-up .2s ease-out",
        shimmer: "shimmer 1.6s infinite",
        drift: "drift 18s linear infinite",
        float: "float 22s ease-in-out infinite",
      },
    },
  },
  plugins: [animate],
} satisfies Config;
