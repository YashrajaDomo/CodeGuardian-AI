import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Theme = "dark" | "light";
const KEY = "cg.theme";

function initialTheme(): Theme {
  try {
    const t = localStorage.getItem(KEY);
    if (t === "dark" || t === "light") return t;
  } catch {
    /* ignore */
  }
  return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

interface ThemeCtx {
  theme: Theme;
  toggle: () => void;
  setTheme: (t: Theme) => void;
}

const Ctx = createContext<ThemeCtx | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(initialTheme);

  useEffect(() => {
    const el = document.documentElement;
    el.dataset.theme = theme;
    el.classList.toggle("dark", theme === "dark");
  }, [theme]);

  // Follow the OS preference until the user picks a theme explicitly.
  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-color-scheme: light)");
    if (!mq) return;
    const onChange = (e: MediaQueryListEvent) => {
      if (!localStorage.getItem(KEY)) setThemeState(e.matches ? "light" : "dark");
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const setTheme = useCallback((t: Theme) => {
    try {
      localStorage.setItem(KEY, t);
    } catch {
      /* ignore */
    }
    setThemeState(t);
  }, []);
  const toggle = useCallback(() => setTheme(theme === "dark" ? "light" : "dark"), [theme, setTheme]);
  const value = useMemo(() => ({ theme, toggle, setTheme }), [theme, toggle, setTheme]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useTheme(): ThemeCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useTheme outside ThemeProvider");
  return c;
}

/** Concrete colours for SVG charts (Recharts needs real values, not CSS variables). Mirrors index.css. */
export interface Palette {
  ink: string;
  muted: string;
  grid: string;
  cyan: string;
  violet: string;
  critical: string;
  major: string;
  minor: string;
  info: string;
  ok: string;
  tooltipBg: string;
  tooltipBorder: string;
}

const DARK: Palette = {
  ink: "#e6edf7",
  muted: "#94a3b8",
  grid: "rgba(148,163,184,.14)",
  cyan: "#22d3ee",
  violet: "#a78bfa",
  critical: "#ff4d6d",
  major: "#ff9f1c",
  minor: "#ffd60a",
  info: "#4cc9f0",
  ok: "#34d399",
  tooltipBg: "rgba(11,16,36,.92)",
  tooltipBorder: "rgba(255,255,255,.14)",
};

const LIGHT: Palette = {
  ...DARK,
  ink: "#0f172a",
  muted: "#475569",
  grid: "rgba(15,23,42,.08)",
  cyan: "#0891b2",
  violet: "#7c3aed",
  minor: "#ca8a04",
  tooltipBg: "rgba(255,255,255,.96)",
  tooltipBorder: "rgba(15,23,42,.12)",
};

export function usePalette(): Palette {
  return useTheme().theme === "dark" ? DARK : LIGHT;
}
