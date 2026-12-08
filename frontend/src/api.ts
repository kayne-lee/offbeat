export type Day = {
  date: string;
  sleep_start: string | null;
  sleep_end: string | null;
  asleep_h: number | null;
  hrv_ms: number | null;
  resting_hr: number | null;
  skin_temp_c: number | null;
  spo2_pct: number | null;
  sleep_need_h: number | null;
  sleep_perf: number | null;
  recovery: number | null;
  strain: number | null;
  steps: number | null;
  max_hr: number | null;
  coverage_h: number | null;
  /** "strap": estimated by offbeat; "whoop": WHOOP's own score from an imported export. */
  source: "strap" | "whoop" | null;
};

export type BaselineKey = "hrv_ms" | "resting_hr" | "asleep_h" | "strain" | "recovery";

export type Summary = {
  demo: boolean;
  db: string | null;
  last_sync: number | null;
  range: [number, number] | null;
  days: Day[];
  baseline: Partial<Record<BaselineKey, number | null>>;
};

export type Minute = { t: number; hr: number | null; state: "SLEEP" | "WAKE" };

export type SyncState = {
  running: boolean;
  message: string | null;
  error: string | null;
  chunks: number;
  records: number;
  newest: number | null;
  finished_at: number | null;
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  const body = await r.json().catch(() => ({}));
  // 409 means "already syncing" or "demo mode": the body still describes the state.
  if (!r.ok && r.status !== 409) throw new Error(body.error || `${r.status} ${r.statusText}`);
  return body as T;
}

export const api = {
  summary: (days: number) => call<Summary>(`/api/summary?days=${days}`),
  day: (date: string) => call<{ date: string; minutes: Minute[] }>(`/api/day?date=${date}`),
  syncState: () => call<SyncState>("/api/sync"),
  startSync: () => call<SyncState & { error?: string }>("/api/sync", { method: "POST" }),
};
