import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Eye, EyeOff, KeyRound, Server } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, errorMessage } from "@/lib/api";
import { DEFAULT_API_BASE, saveSettings, useSettings } from "@/lib/settings";

export function SettingsDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const settings = useSettings();
  const qc = useQueryClient();
  const [apiKey, setApiKey] = useState(settings.apiKey);
  const [apiBase, setApiBase] = useState(settings.apiBase);
  const [reviewer, setReviewer] = useState(settings.reviewer);
  const [show, setShow] = useState(false);
  const [testing, setTesting] = useState(false);

  useEffect(() => {
    if (open) {
      setApiKey(settings.apiKey);
      setApiBase(settings.apiBase);
      setReviewer(settings.reviewer);
    }
  }, [open, settings]);

  const save = async () => {
    saveSettings({ apiKey: apiKey.trim(), apiBase: apiBase.trim() || DEFAULT_API_BASE, reviewer: reviewer.trim() });
    setTesting(true);
    try {
      const cfg = await api.config();
      toast.success("Settings saved", { description: `Connected · ${cfg.use_mocks ? "mock" : "Azure"} mode · ${cfg.model}` });
      onOpenChange(false);
    } catch (e) {
      toast.error("Saved, but the API check failed", { description: errorMessage(e) });
    } finally {
      setTesting(false);
      qc.invalidateQueries();
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Settings</DialogTitle>
          <DialogDescription>Stored in this browser only (localStorage).</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          <div className="grid gap-1.5">
            <Label htmlFor="set-base" className="flex items-center gap-1.5">
              <Server className="h-3.5 w-3.5" aria-hidden="true" /> API base URL
            </Label>
            <Input id="set-base" value={apiBase} onChange={(e) => setApiBase(e.target.value)} placeholder={DEFAULT_API_BASE} aria-describedby="set-base-help" />
            <p id="set-base-help" className="text-[11px] text-muted-foreground">
              Default <code>{DEFAULT_API_BASE}</code> (proxied to the orchestrator). Use a full URL to talk to another orchestrator.
            </p>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="set-key" className="flex items-center gap-1.5">
              <KeyRound className="h-3.5 w-3.5" aria-hidden="true" /> API key
            </Label>
            <div className="flex gap-2">
              <Input
                id="set-key"
                type={show ? "text" : "password"}
                autoComplete="off"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder="empty = no auth"
                aria-describedby="set-key-help"
              />
              <Button type="button" variant="outline" size="icon" onClick={() => setShow((s) => !s)} aria-label={show ? "Hide API key" : "Show API key"}>
                {show ? <EyeOff /> : <Eye />}
              </Button>
            </div>
            <p id="set-key-help" className="text-[11px] text-muted-foreground">
              Sent as <code>X-API-Key</code>, and as <code>?key=</code> for live streams and downloads.
            </p>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="set-reviewer">Default reviewer / user name</Label>
            <Input id="set-reviewer" value={reviewer} onChange={(e) => setReviewer(e.target.value)} placeholder="e.g. alice" />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={testing}>
              {testing ? "Checking…" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
