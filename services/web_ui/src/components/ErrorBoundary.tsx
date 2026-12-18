import { Component, type ErrorInfo, type ReactNode } from "react";
import { ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";

interface State {
  error: Error | null;
}

export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("UI error", error, info.componentStack);
  }

  componentDidUpdate(prev: { resetKey?: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" className="glass mx-auto my-10 flex max-w-xl flex-col items-center gap-4 p-8 text-center">
        <ShieldAlert className="h-10 w-10 text-sev-critical" aria-hidden="true" />
        <div>
          <h2 className="text-lg font-semibold">Something went wrong in this view</h2>
          <p className="mt-1 break-words font-mono text-xs text-muted-foreground">{this.state.error.message}</p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => this.setState({ error: null })}>
            Try again
          </Button>
          <Button onClick={() => window.location.assign("/")}>Go to dashboard</Button>
        </div>
      </div>
    );
  }
}
