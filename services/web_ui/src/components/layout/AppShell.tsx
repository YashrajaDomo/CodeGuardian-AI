import { AnimatePresence, motion } from "framer-motion";
import { Cloud, Cpu, FlaskRound, Menu, Moon, Settings, Sun } from "lucide-react";
import { useState } from "react";
import { NavLink, useLocation, useOutlet } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { SettingsDialog } from "@/components/SettingsDialog";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { pageVariants } from "@/components/motion";
import { api } from "@/lib/api";
import { useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";
import { Background } from "./Background";
import { Logo } from "./Logo";
import { NAV } from "./nav";

function NavItems({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <ul className="flex flex-col gap-1">
      {NAV.map(({ to, label, icon: Icon, end }) => (
        <li key={to}>
          <NavLink
            to={to}
            end={end}
            onClick={onNavigate}
            className={({ isActive }) =>
              cn(
                "group relative flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium text-muted-foreground no-underline transition-colors hover:bg-accent hover:text-ink focus-visible:shadow-glow",
                isActive && "text-ink",
              )
            }
          >
            {({ isActive }) => (
              <>
                {isActive && (
                  <motion.span
                    layoutId="nav-active"
                    className="absolute inset-0 rounded-xl border border-cyan/40 bg-cyan/10 shadow-[0_0_20px_rgb(var(--cyan)/.15)]"
                    transition={{ type: "spring", stiffness: 380, damping: 32 }}
                    aria-hidden="true"
                  />
                )}
                <Icon className={cn("relative h-4 w-4", isActive ? "text-cyan" : "group-hover:text-cyan")} aria-hidden="true" />
                <span className="relative">{label}</span>
              </>
            )}
          </NavLink>
        </li>
      ))}
    </ul>
  );
}

function ConfigBadges() {
  const { data, isError } = useQuery({ queryKey: ["config"], queryFn: api.config, staleTime: 60_000, retry: 1 });
  if (isError)
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-sev-critical/50 bg-sev-critical/10 px-2.5 py-1 text-[11px] font-semibold text-sev-critical">
        <span className="h-1.5 w-1.5 rounded-full bg-sev-critical" aria-hidden="true" /> API offline
      </span>
    );
  if (!data) return <span className="h-6 w-28 animate-pulse rounded-full bg-ink/10" aria-hidden="true" />;
  return (
    <div className="flex items-center gap-2">
      <Tooltip>
        <TooltipTrigger asChild>
          <span
            tabIndex={0}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold",
              data.use_mocks ? "border-sev-minor/50 bg-sev-minor/10 text-sev-minor" : "border-cyan/50 bg-cyan/10 text-cyan",
            )}
          >
            {data.use_mocks ? <FlaskRound className="h-3 w-3" aria-hidden="true" /> : <Cloud className="h-3 w-3" aria-hidden="true" />}
            {data.use_mocks ? "Mock mode" : "Azure"}
          </span>
        </TooltipTrigger>
        <TooltipContent>
          Prompt {data.prompt_version} · RAG {data.use_rag ? "on" : "off"}
          {data.foundry_validator ? " · Foundry validator" : ""}
        </TooltipContent>
      </Tooltip>
      <span className="hidden items-center gap-1.5 rounded-full border border-glass-b px-2.5 py-1 font-mono text-[11px] text-muted-foreground md:inline-flex">
        <Cpu className="h-3 w-3" aria-hidden="true" />
        <span className="sr-only">Model:</span>
        {data.model}
      </span>
    </div>
  );
}

export function AppShell() {
  const location = useLocation();
  const outlet = useOutlet();
  const { theme, toggle } = useTheme();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);

  return (
    <div className="relative min-h-screen">
      <Background />
      <a
        href="#main"
        className="sr-only z-[60] rounded-md bg-cyan px-3 py-2 text-bg focus:not-sr-only focus:fixed focus:left-3 focus:top-3"
      >
        Skip to content
      </a>

      <aside className="glass fixed inset-y-3 left-3 z-40 hidden w-60 flex-col gap-6 rounded-[22px] p-4 lg:flex" aria-label="Primary">
        <Logo />
        <nav aria-label="Main navigation" className="flex-1">
          <NavItems />
        </nav>
        <p className="px-2 text-[11px] text-muted-foreground">Agentic code review · LangGraph · A2A · MCP</p>
      </aside>

      <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
        <SheetContent side="left" className="flex flex-col gap-6">
          <SheetTitle className="sr-only">Navigation</SheetTitle>
          <SheetDescription className="sr-only">Main navigation</SheetDescription>
          <Logo />
          <nav aria-label="Main navigation">
            <NavItems onNavigate={() => setMobileOpen(false)} />
          </nav>
        </SheetContent>
      </Sheet>

      <div className="lg:pl-[264px]">
        <header className="sticky top-0 z-30 px-3 pt-3 sm:px-5">
          <div className="glass flex h-14 items-center justify-between gap-3 rounded-[18px] px-3 sm:px-4">
            <div className="flex items-center gap-2">
              <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setMobileOpen(true)} aria-label="Open navigation">
                <Menu />
              </Button>
              <div className="lg:hidden">
                <Logo compact />
              </div>
              <ConfigBadges />
            </div>
            <div className="flex items-center gap-1">
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button variant="ghost" size="icon" onClick={toggle} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}>
                    <AnimatePresence mode="wait" initial={false}>
                      <motion.span
                        key={theme}
                        initial={{ rotate: -90, opacity: 0 }}
                        animate={{ rotate: 0, opacity: 1 }}
                        exit={{ rotate: 90, opacity: 0 }}
                        transition={{ duration: 0.2 }}
                        className="grid place-items-center"
                      >
                        {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
                      </motion.span>
                    </AnimatePresence>
                  </Button>
                </TooltipTrigger>
                <TooltipContent>{theme === "dark" ? "Light theme" : "Dark theme"}</TooltipContent>
              </Tooltip>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button variant="ghost" size="icon" onClick={() => setSettingsOpen(true)} aria-label="Settings">
                    <Settings />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>Settings (API key, base URL)</TooltipContent>
              </Tooltip>
            </div>
          </div>
        </header>

        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[1400px] px-3 pb-12 pt-5 outline-none sm:px-5">
          <ErrorBoundary resetKey={location.pathname}>
            <AnimatePresence mode="wait" initial={false}>
              <motion.div key={location.pathname} variants={pageVariants} initial="initial" animate="animate" exit="exit">
                {outlet}
              </motion.div>
            </AnimatePresence>
          </ErrorBoundary>
        </main>
      </div>
      <SettingsDialog open={settingsOpen} onOpenChange={setSettingsOpen} />
    </div>
  );
}
