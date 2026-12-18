import { MotionConfig } from "framer-motion";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ApiError } from "@/lib/api";
import { ThemeProvider } from "@/lib/theme";
import { DashboardPage } from "@/pages/Dashboard";
import { NewScanPage } from "@/pages/NewScan";
import { LiveScanPage } from "@/pages/LiveScan";
import { ReportsIndexPage } from "@/pages/ReportsIndex";
import { ReportPage } from "@/pages/Report";
import { PrsPage } from "@/pages/Prs";
import { AgentsPage } from "@/pages/Agents";
import { MemoryPage } from "@/pages/Memory";
import { EvaluationPage } from "@/pages/Evaluation";
import { NotFoundPage } from "@/pages/NotFound";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: false,
      retry: (count, err) => !(err instanceof ApiError && [400, 401, 403, 404].includes(err.status)) && count < 2,
    },
  },
});

const router = createBrowserRouter([
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <DashboardPage /> },
      { path: "scan", element: <NewScanPage /> },
      { path: "scans/:scanId/live", element: <LiveScanPage /> },
      { path: "reports", element: <ReportsIndexPage /> },
      { path: "reports/:scanId", element: <ReportPage /> },
      { path: "prs", element: <PrsPage /> },
      { path: "agents", element: <AgentsPage /> },
      { path: "memory", element: <MemoryPage /> },
      { path: "evaluation", element: <EvaluationPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);

export function App() {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <MotionConfig reducedMotion="user">
          <TooltipProvider delayDuration={250}>
            <RouterProvider router={router} />
            <Toaster />
          </TooltipProvider>
        </MotionConfig>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
