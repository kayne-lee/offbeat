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

export type SleepConsistency = {
  onset_avg: string | null;
  offset_avg: string | null;
  onset_sd_min: number | null;
  offset_sd_min: number | null;
  consistency_pct: number | null;
  nights: number;
};

export type Summary = {
  demo: boolean;
  db: string | null;
  db_size_bytes: number | null;
  version: string;
  ml_available: boolean;
  last_sync: number | null;
  range: [number, number] | null;
  days: Day[];
  baseline: Partial<Record<BaselineKey, number | null>>;
  sleep_consistency?: SleepConsistency;
};

export type Minute = { t: number; hr: number | null; state: "SLEEP" | "WAKE" };

export type SyncState = {
  running: boolean;
  phase?: string;
  message: string | null;
  error: string | null;
  error_kind?: string | null;
  pairing_help?: boolean;
  strap_name?: string | null;
  chunks: number;
  records: number;
  newest: number | null;
  pages_behind?: number | null;
  unsynced_hours?: number | null;
  complete?: boolean | null;
  started_at?: number | null;
  finished_at: number | null;
  busy?: boolean;
  operation?: string | null;
};

export type StrapInfo = {
  connected: boolean;
  name: string | null;
  battery_tenths?: number | null;
  battery_pct: number | null;
  firmware: string | null;
  pages_behind: number | null;
  total_pages?: number | null;
  unsynced_hours: number | null;
  memory_days: number | null;
};

export type StrapStatus = {
  demo: boolean;
  busy: boolean;
  operation: string | null;
  strap: StrapInfo | null;
  error: string | null;
  error_kind: string | null;
  pairing_help: boolean;
  checked_at: number | null;
  db_path: string | null;
  db_size_bytes: number | null;
  last_sync: number | null;
  last_sync_chunks: number | null;
  last_sync_records: number | null;
  range: [number, number] | null;
};

export type ImportResult = {
  ok: boolean;
  counts: Record<string, number>;
  first: string | null;
  last: string | null;
};

export type LiveSample = {
  t: number;
  hr: number;
  rr: number[];
};

export type LiveState = {
  running: boolean;
  phase: string;
  message: string | null;
  error: string | null;
  error_kind: string | null;
  pairing_help: boolean;
  unsupported_firmware: boolean;
  strap_name: string | null;
  hr: number | null;
  rr: number[];
  last_sample_at: number | null;
  samples_count: number;
  started_at: number | null;
  finished_at: number | null;
  busy: boolean;
  operation: string | null;
};

export type SummarizeState = {
  running: boolean;
  phase: string;
  message: string | null;
  error: string | null;
  ml_available: boolean;
  model: string;
  days: number;
  text: string | null;
  started_at: number | null;
  finished_at: number | null;
};

export type SettingsInfo = {
  version: string;
  demo: boolean;
  db_path: string | null;
  db_size_bytes: number | null;
  ml_available: boolean;
  default_model: string;
  ranges: number[];
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  const body = await r.json().catch(() => ({}));
  // 409 carries structured state ("busy", "already running", "demo mode", "ml extra missing").
  if (!r.ok && r.status !== 409) throw new Error(body.error || `${r.status} ${r.statusText}`);
  return body as T;
}

async function callStrict<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || `${r.status} ${r.statusText}`);
  return body as T;
}

export const api = {
  summary: (days: number) => call<Summary>(`/api/summary?days=${days}`),
  day: (date: string) => call<{ date: string; minutes: Minute[] }>(`/api/day?date=${date}`),
  syncState: () => call<SyncState>("/api/sync"),
  startSync: () => call<SyncState & { error?: string }>("/api/sync", { method: "POST" }),
  strapStatus: () => call<StrapStatus>("/api/strap/status"),
  checkStrapStatus: () => call<StrapStatus & { error?: string }>("/api/strap/status", { method: "POST" }),
  importZip: (file: File) =>
    callStrict<ImportResult>("/api/import", {
      method: "POST",
      headers: { "Content-Type": file.type || "application/zip" },
      body: file,
    }),
  exportUrl: (kind: "daily" | "seconds", days: number) => `/api/export/${kind}.csv?days=${days}`,
  liveState: () => call<LiveState>("/api/live"),
  startLive: () => call<LiveState & { error?: string }>("/api/live/start", { method: "POST" }),
  stopLive: () => call<LiveState>("/api/live/stop", { method: "POST" }),
  summarizeState: () => call<SummarizeState>("/api/summarize"),
  startSummarize: (days: number) =>
    call<SummarizeState & { error?: string }>("/api/summarize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ days }),
    }),
  settings: () => call<SettingsInfo>("/api/settings"),
};
