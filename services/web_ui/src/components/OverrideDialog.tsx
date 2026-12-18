import { useEffect, useId, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck, ShieldX } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api, errorMessage } from "@/lib/api";
import { saveSettings, useSettings } from "@/lib/settings";
import type { RunRecord, ScanDetail } from "@/lib/types";

export type ReviewAction = "override" | "reject";

/** Human review of a blocked PR: override (approve) or reject. Reason is mandatory (≥ 10 chars). */
export function OverrideDialog({
  run,
  action,
  open,
  onOpenChange,
  onDone,
}: {
  run: Pick<RunRecord, "scan_id" | "pr" | "repo">;
  action: ReviewAction;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onDone?: (result: ScanDetail) => void;
}) {
  const settings = useSettings();
  const qc = useQueryClient();
  const [user, setUser] = useState(settings.reviewer);
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const ids = { user: useId(), reason: useId(), err: useId(), confirm: useId() };

  useEffect(() => {
    if (open) {
      setUser(settings.reviewer);
      setReason("");
      setTouched(false);
      setConfirmed(false);
    }
  }, [open, settings.reviewer]);

  const userErr = user.trim().length === 0 ? "Reviewer name is required" : null;
  const reasonErr = reason.trim().length < 10 ? `Reason must be at least 10 characters (${reason.trim().length}/10)` : null;
  const valid = !userErr && !reasonErr && confirmed;

  const m = useMutation({
    mutationFn: () =>
      action === "override" ? api.override(run.scan_id, user.trim(), reason.trim()) : api.reject(run.scan_id, user.trim(), reason.trim()),
    onSuccess: (res) => {
      saveSettings({ reviewer: user.trim() });
      toast.success(action === "override" ? "Override recorded · PR approved" : "PR rejected", {
        description: `${run.pr ? `${run.pr.owner}/${run.pr.repo}#${run.pr.number}` : run.scan_id} · by ${user.trim()}`,
      });
      qc.invalidateQueries({ queryKey: ["prs"] });
      qc.invalidateQueries({ queryKey: ["scan", run.scan_id] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["overrides"] });
      onOpenChange(false);
      onDone?.(res);
    },
    onError: (e) => toast.error(action === "override" ? "Override failed" : "Reject failed", { description: errorMessage(e) }),
  });

  const isOverride = action === "override";
  return (
    <Dialog open={open} onOpenChange={(o) => !m.isPending && onOpenChange(o)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {isOverride ? <ShieldCheck className="h-5 w-5 text-sev-ok" aria-hidden="true" /> : <ShieldX className="h-5 w-5 text-sev-critical" aria-hidden="true" />}
            {isOverride ? "Override the block" : "Reject the pull request"}
          </DialogTitle>
          <DialogDescription>
            {run.pr ? `${run.pr.owner}/${run.pr.repo}#${run.pr.number}${run.pr.title ? ` · ${run.pr.title}` : ""}` : run.repo}. This resumes the paused
            LangGraph run; your name and reason are recorded in the audit log{isOverride ? " and posted to GitHub" : ""}.
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            if (valid) m.mutate();
          }}
        >
          <div className="grid gap-1.5">
            <Label htmlFor={ids.user}>Reviewer</Label>
            <Input
              id={ids.user}
              value={user}
              onChange={(e) => setUser(e.target.value)}
              autoComplete="username"
              aria-invalid={touched && !!userErr}
              aria-describedby={touched && userErr ? `${ids.err}-u` : undefined}
              required
            />
            {touched && userErr && (
              <p id={`${ids.err}-u`} className="text-xs text-sev-critical">
                {userErr}
              </p>
            )}
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={ids.reason}>Reason (mandatory, min. 10 characters)</Label>
            <Textarea
              id={ids.reason}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder={isOverride ? "e.g. False positive: the query input is a constant enum, verified by security team" : "e.g. SQL injection must be fixed before merge"}
              aria-invalid={touched && !!reasonErr}
              aria-describedby={`${ids.err}-r`}
              maxLength={2000}
              required
            />
            <p id={`${ids.err}-r`} className={touched && reasonErr ? "text-xs text-sev-critical" : "text-xs text-muted-foreground"}>
              {reasonErr ?? `${reason.trim().length} characters ✓`}
            </p>
          </div>
          <label htmlFor={ids.confirm} className="flex cursor-pointer items-start gap-2 text-sm">
            <input
              id={ids.confirm}
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
              className="mt-0.5 h-4 w-4 accent-[rgb(var(--cyan))]"
            />
            <span>
              {isOverride
                ? "I take responsibility for merging despite the blocking findings."
                : "I confirm this PR must not be merged in its current state."}
            </span>
          </label>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={m.isPending}>
              Cancel
            </Button>
            <Button type="submit" variant={isOverride ? "success" : "destructive"} disabled={m.isPending || (touched && !valid) || !confirmed}>
              {m.isPending ? "Resuming run…" : isOverride ? "Confirm override" : "Confirm reject"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
