import { useEffect, useRef, useState } from "react";
import { apiUrl } from "./api";
import { useSettings } from "./settings";
import type { ScanEvent, ScanEventType } from "./types";

const EVENT_TYPES: ScanEventType[] = [
  "run_started",
  "node_started",
  "node_completed",
  "node_failed",
  "node_paused",
  "a2a",
  "decision",
  "review_submitted",
  "run_finished",
];

const TERMINAL = new Set(["completed", "failed", "awaiting_review", "overridden", "rejected"]);

export type StreamState = "idle" | "connecting" | "open" | "reconnecting" | "closed" | "error";

export interface ScanEventsResult {
  events: ScanEvent[];
  state: StreamState;
  finished: boolean;
  finalStatus?: string;
  /** Re-open the stream (e.g. after a human review resumed the run). */
  restart: () => void;
}

/**
 * Subscribe to GET /scans/{id}/events (SSE). Events are de-duplicated by seq and the stream
 * resumes with ?since=<next seq> after network errors (exponential backoff, max 10 s).
 * The backend closes the stream after run_finished; we stop there instead of letting
 * EventSource auto-reconnect.
 */
export function useScanEvents(scanId: string | undefined): ScanEventsResult {
  const { apiBase, apiKey } = useSettings();
  const [events, setEvents] = useState<ScanEvent[]>([]);
  const [state, setState] = useState<StreamState>("idle");
  const [finalStatus, setFinalStatus] = useState<string | undefined>();
  const [nonce, setNonce] = useState(0);
  const nextSeq = useRef(0);
  const seen = useRef(new Set<number>());

  // Reset when the scan changes.
  useEffect(() => {
    setEvents([]);
    setFinalStatus(undefined);
    nextSeq.current = 0;
    seen.current = new Set();
  }, [scanId]);

  useEffect(() => {
    if (!scanId) return;
    let es: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;
    let stopped = false;
    setFinalStatus(undefined);

    const open = () => {
      if (stopped) return;
      setState(attempt === 0 ? "connecting" : "reconnecting");
      es = new EventSource(apiUrl(`/scans/${encodeURIComponent(scanId)}/events`, { since: nextSeq.current }, true));
      es.onopen = () => {
        attempt = 0;
        setState("open");
      };
      const onEvent = (msg: MessageEvent<string>) => {
        let ev: ScanEvent;
        try {
          ev = JSON.parse(msg.data) as ScanEvent;
        } catch {
          return;
        }
        if (typeof ev.seq === "number") {
          if (seen.current.has(ev.seq)) return;
          seen.current.add(ev.seq);
          nextSeq.current = Math.max(nextSeq.current, ev.seq + 1);
        }
        setEvents((prev) => [...prev, ev]);
        if (ev.type === "run_finished" && ev.status === "awaiting_review" && typeof ev.seq === "number") {
          // The log may continue after a human review resumed the run (override / reject).
          // Re-open from the next seq: if nothing newer exists the backend answers with a
          // synthetic run_finished (no seq) and we stop below.
          es?.close();
          setFinalStatus(ev.status);
          timer = setTimeout(open, 50);
          return;
        }
        if (ev.type === "run_finished" && (!ev.status || TERMINAL.has(ev.status))) {
          setFinalStatus(ev.status);
          stopped = true;
          es?.close();
          setState("closed");
        }
      };
      for (const t of EVENT_TYPES) es.addEventListener(t, onEvent as EventListener);
      es.onmessage = onEvent;
      es.onerror = () => {
        es?.close();
        if (stopped) return;
        attempt += 1;
        setState(attempt > 6 ? "error" : "reconnecting");
        timer = setTimeout(open, Math.min(10_000, 500 * 2 ** Math.min(attempt, 5)));
      };
    };
    open();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      es?.close();
    };
  }, [scanId, apiBase, apiKey, nonce]);

  return {
    events,
    state,
    finished: finalStatus !== undefined,
    finalStatus,
    restart: () => setNonce((n) => n + 1),
  };
}
