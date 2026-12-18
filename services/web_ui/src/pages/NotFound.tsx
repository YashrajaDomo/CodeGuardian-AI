import { ShieldQuestion } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { Page } from "@/components/motion";
import { Button } from "@/components/ui/button";

export function NotFoundPage() {
  const { pathname } = useLocation();
  return (
    <Page title="Not found">
      <div className="glass mx-auto mt-10 flex max-w-lg flex-col items-center gap-4 p-10 text-center">
        <ShieldQuestion className="h-14 w-14 text-violet" aria-hidden="true" />
        <div>
          <p className="text-gradient text-5xl font-black">404</p>
          <h1 className="mt-2 text-lg font-semibold">This route is not guarded by anything</h1>
          <p className="mt-1 font-mono text-xs text-muted-foreground">{pathname}</p>
        </div>
        <div className="flex gap-2">
          <Button asChild>
            <Link to="/">Back to dashboard</Link>
          </Button>
          <Button asChild variant="outline">
            <Link to="/scan">Start a scan</Link>
          </Button>
        </div>
      </div>
    </Page>
  );
}
