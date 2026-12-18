import { useEffect, useId, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api, errorMessage } from "@/lib/api";
import { saveSettings, useSettings } from "@/lib/settings";
import type { FeedbackDecision, Finding } from "@/lib/types";

export const FEEDBACK_LABEL: Record<FeedbackDecision, string> = {
  false_positive: "False positive",
  accepted_risk: "Accepted risk",
  fixed: "Fixed",
};

export function FeedbackDialog({
  finding,
  repo,
  decision,
  onOpenChange,
  onDone,
}: {
  finding: Finding | null;
  repo: string;
  decision: FeedbackDecision | null;
  onOpenChange: (o: boolean) => void;
  onDone?: (fingerprint: string, decision: FeedbackDecision) => void;
}) {
  const settings = useSettings();
  const qc = useQueryClient();
  const [user, setUser] = useState(settings.reviewer);
  const [reason, setReason] = useState("");
  const [touched, setTouched] = useState(false);
  const id = useId();
  const open = finding !== null && decision !== null;

  useEffect(() => {
    if (open) {
      setUser(settings.reviewer);
      setReason("");
      setTouched(false);
    }
  }, [open, settings.reviewer]);

  const userErr = !user.trim() ? "Your name is required" : null;
  const reasonErr = reason.trim().length < 3 ? "Give a short reason (min. 3 characters)" : null;

  const m = useMutation({
    mutationFn: () =>
      api.addFeedback({
        repo,
        fingerprint: finding!.fingerprint,
        decision: decision!,
        reason: reason.trim(),
        user: user.trim(),
        finding_id: finding!.id,
        rule_id: finding!.rule_id,
        file_path: finding!.file_path,
        title: finding!.title,
        concept: finding!.concept,
      }),
    onSuccess: () => {
      saveSettings({ reviewer: user.trim() });
      toast.success(`Marked as ${FEEDBACK_LABEL[decision!].toLowerCase()}`, {
        description: `${finding!.id} · applied to future scans of this repository`,
      });
      qc.invalidateQueries({ queryKey: ["feedback"] });
      onDone?.(finding!.fingerprint, decision!);
      onOpenChange(false);
    },
    onError: (e) => toast.error("Feedback not saved", { description: errorMessage(e) }),
  });

  return (
    <Dialog open={open} onOpenChange={(o) => !m.isPending && onOpenChange(o)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{decision ? FEEDBACK_LABEL[decision] : ""}</DialogTitle>
          <DialogDescription>
            {finding?.id} · {finding?.title} ({finding?.file_path}:{finding?.start_line}). The decision is stored in memory and used by the validator on future scans.
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            if (!userErr && !reasonErr) m.mutate();
          }}
        >
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-u`}>Your name</Label>
            <Input id={`${id}-u`} value={user} onChange={(e) => setUser(e.target.value)} aria-invalid={touched && !!userErr} autoComplete="username" />
            {touched && userErr && <p className="text-xs text-sev-critical">{userErr}</p>}
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-r`}>Reason</Label>
            <Textarea
              id={`${id}-r`}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              aria-invalid={touched && !!reasonErr}
              maxLength={1000}
              placeholder={decision === "false_positive" ? "Why is this not a real issue?" : decision === "accepted_risk" ? "Why is the risk acceptable?" : "Which change fixed it?"}
            />
            {touched && reasonErr && <p className="text-xs text-sev-critical">{reasonErr}</p>}
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={m.isPending}>
              Cancel
            </Button>
            <Button type="submit" disabled={m.isPending}>
              {m.isPending ? "Saving…" : "Submit feedback"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
