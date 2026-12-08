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

/** Why a strap operation failed, so the page can show the right steps. */
export type ErrorKind = "not_paired" | "not_found" | "bluetooth" | "error";
/** The strap operation currently holding the Bluetooth link, if any. */
export type StrapOp = "sync" | "status" | "live";

export type SyncState = {
  running: boolean;
  phase?: "connecting" | "connected" | "downloading" | "done" | "failed" | null;
  message: string | null;
  error: string | null;
  error_kind?: ErrorKind | null;
  chunks: number;
  records: number;
  newest: number | null;
  started_at?: number | null;
  finished_at: number | null;
  complete?: boolean | null;
  busy?: StrapOp | null;
  demo?: boolean;
};

export type StrapInfo = {
  name: string | null;
  battery_pct: number | null;
  firmware: string | null;
  unsynced_h: number | null;
  memory_days: number | null;
};

export type StatusState = {
  running: boolean;
  ok: boolean | null;
  strap: StrapInfo | null;
  error: string | null;
  error_kind: ErrorKind | null;
  checked_at: number | null;
  simulated: boolean;
};

export type LiveReading = { t: number; hr: number; rr: number[] };

export type LiveState = {
  running: boolean;
  phase: "idle" | "connecting" | "streaming" | "stopped" | "failed";
  name: string | null;
  started_at: number | null;
  error: string | null;
  error_kind: ErrorKind | null;
  warning: string | null;
  simulated: boolean;
  last: LiveReading | null;
};

export type LiveEvent = ({ type: "state" } & LiveState) | ({ type: "hr" } & LiveReading);

export type StrapSnapshot = { busy: StrapOp | null; demo: boolean; status: StatusState; live: LiveState };

export type Info = {
  version: string;
  demo: boolean;
  ml_available: boolean;
  max_upload: number;
  busy: StrapOp | null;
  db: string | null;
  db_bytes: number | null;
  last_sync: number | null;
  last_sync_records: number | null;
  range: [number, number] | null;
  imported_days: number;
};

export type SummaryJob = {
  available: boolean;
  running: boolean;
  message: string | null;
  text: string | null;
  error: string | null;
  days: number | null;
  model: string;
  started_at: number | null;
  finished_at: number | null;
};

export type ImportResult = {
  counts: Partial<Record<"cycles" | "sleeps" | "workouts" | "journal", number>>;
  first: string | null;
  last: string | null;
  saved: boolean;
  demo: boolean;
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  const body = await r.json().catch(() => ({}));
  // 409 means "already syncing" or "demo mode": the body still describes the state.
  if (!r.ok && r.status !== 409) throw new Error(body.error || `${r.status} ${r.statusText}`);
  return body as T;
}

const post = (body?: unknown): RequestInit => ({
  method: "POST",
  headers: body === undefined ? undefined : { "Content-Type": "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

/** Uploads a WHOOP export. Errors carry the server's explanation. */
async function uploadExport(file: File): Promise<ImportResult> {
  const r = await fetch("/api/import", {
    method: "POST",
    headers: { "Content-Type": file.type || "application/zip", "X-Filename": encodeURIComponent(file.name) },
    body: file,
  });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || `${r.status} ${r.statusText}`);
  return body as ImportResult;
}

export const api = {
  summary: (days: number) => call<Summary>(`/api/summary?days=${days}`),
  day: (date: string) => call<{ date: string; minutes: Minute[] }>(`/api/day?date=${date}`),
  syncState: () => call<SyncState>("/api/sync"),
  startSync: () => call<SyncState & { error?: string }>("/api/sync", { method: "POST" }),
  info: () => call<Info>("/api/info"),
  strap: () => call<StrapSnapshot>("/api/strap"),
  checkStrap: () => call<StatusState & { busy?: StrapOp }>("/api/strap/status", post()),
  startLive: () => call<LiveState & { busy?: StrapOp }>("/api/live", post()),
  stopLive: () => call<LiveState>("/api/live/stop", post()),
  summaryJob: () => call<SummaryJob>("/api/summarize"),
  startSummary: (days: number) => call<SummaryJob>("/api/summarize", post({ days })),
  uploadExport,
  exportUrl: (kind: "daily" | "seconds", start: string, end: string) =>
    `/api/export?kind=${kind}&start=${start}&end=${end}`,
};
