import { Bot, Brain, FileText, FlaskConical, GitPullRequest, LayoutDashboard, Radar } from "lucide-react";

export const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/scan", label: "New scan", icon: Radar, end: false },
  { to: "/reports", label: "Reports", icon: FileText, end: false },
  { to: "/prs", label: "Pull requests", icon: GitPullRequest, end: false },
  { to: "/agents", label: "Agents", icon: Bot, end: false },
  { to: "/memory", label: "Memory", icon: Brain, end: false },
  { to: "/evaluation", label: "Evaluation", icon: FlaskConical, end: false },
] as const;
