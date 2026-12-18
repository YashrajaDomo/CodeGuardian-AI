import { useSyncExternalStore } from "react";

/** Client settings persisted in localStorage: API key and API base URL. */
export interface ClientSettings {
  apiKey: string;
  apiBase: string;
  reviewer: string;
}

const KEY = "cg.settings";
export const DEFAULT_API_BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) || "/api";

function read(): ClientSettings {
  try {
    const raw = localStorage.getItem(KEY);
    const parsed = raw ? (JSON.parse(raw) as Partial<ClientSettings>) : {};
    return {
      apiKey: parsed.apiKey ?? "",
      apiBase: parsed.apiBase || DEFAULT_API_BASE,
      reviewer: parsed.reviewer ?? "",
    };
  } catch {
    return { apiKey: "", apiBase: DEFAULT_API_BASE, reviewer: "" };
  }
}

let current = read();
const listeners = new Set<() => void>();

export function getSettings(): ClientSettings {
  return current;
}

export function saveSettings(patch: Partial<ClientSettings>): void {
  current = { ...current, ...patch };
  if (!current.apiBase) current.apiBase = DEFAULT_API_BASE;
  try {
    localStorage.setItem(KEY, JSON.stringify(current));
  } catch {
    /* storage unavailable (private mode): keep in memory */
  }
  listeners.forEach((l) => l());
}

export function useSettings(): ClientSettings {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => current,
  );
}
