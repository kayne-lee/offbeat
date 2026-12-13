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
  recovery_model?: "personal" | "default" | "whoop" | null;
  wake_min?: number | null;
  light_min?: number | null;
  deep_min?: number | null;
  rem_min?: number | null;
  stages_model?: "default" | "personalized" | "whoop" | null;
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

export type ActivityCandidate = { sport: string; confidence: number; source: "personal" | "model" };

export type DetectedActivity = {
  id: string;
  date: string;
  start: string | null;
  end: string | null;
  start_ts: number | null;
  end_ts: number | null;
  duration_min: number;
  label: string;
  auto_label: string;
  custom_label: boolean;
  feedback_status?: "confirmed" | "unconfirmed";
  confidence?: "high" | "medium" | "low";
  confidence_score?: number;
  candidates?: ActivityCandidate[];
  reason?: string;
  features?: Record<string, unknown> | null;
  avg_hr: number | null;
  max_hr: number | null;
  strain: number | null;
  calories_kcal: number | null;
  source: "strap" | "whoop";
  strava_uploaded?: boolean;
  strava_activity_id?: number | null;
};

export type DayDetail = {
  date: string;
  minutes: Minute[];
  activities?: DetectedActivity[];
  sport_catalog?: string[];
};

/** Why a strap operation failed, so the page can show the right steps. */
export type ErrorKind = "not_paired" | "not_found" | "bluetooth" | "error";
/** The strap operation currently holding the Bluetooth link, if any. */
export type StrapOp = "sync" | "status" | "live" | "alarm";

export type AlarmState = {
  running: boolean;
  action: "set" | "show" | "off" | null;
  ok: boolean | null;
  enabled: boolean | null;
  alarm_unix_s: number | null;
  alarm_time: string | null;
  alarm_iso: string | null;
  error: string | null;
  error_kind: ErrorKind | null;
  updated_at: number | null;
  simulated: boolean;
  busy?: StrapOp | null;
};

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

export const EXPECTED_API_VERSION = 2;

export type Info = {
  version: string;
  api_version?: number;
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

const STALE_404_MSG =
  "This dashboard server is missing a newer API route (404). Stop `offbeat web` (Ctrl-C) and start `offbeat web` again.";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init);
  const body = await r.json().catch(() => ({}));
  // 409 means "already syncing" or "demo mode": the body still describes the state.
  if (!r.ok && r.status !== 409) {
    if (r.status === 404) throw new Error(body.error || STALE_404_MSG);
    throw new Error(body.error || `${r.status} ${r.statusText}`);
  }
  return body as T;
}

export type UserProfile = {
  birth_year: number | null;
  age: number | null;
  effective_age: number | null;
  sex: "male" | "female" | "other" | null;
  height_cm: number | null;
  weight_kg: number | null;
  max_hr: number | null;
  sleep_baseline_h: number | null;
  wake_time: string | null;
  cycle_tracking: boolean;
  bmi: number | null;
  bmr_kcal: number | null;
  empty: boolean;
};

export type HealthVital = {
  key: string;
  label: string;
  unit: string;
  value: number | null;
  baseline: number | null;
  delta: number | null;
  z: number | null;
  n?: number;
  status: "in_range" | "elevated" | "low" | "building_baseline" | "missing";
  note: string;
  source?: string | null;
};

export type StressPoint = {
  t: number;
  score: number | null;
  zone: "low" | "medium" | "high" | "sleep" | "activity";
  hr: number | null;
  hrv_ms: number | null;
  state: string;
};

export type WorkoutItem = {
  id: string;
  date: string;
  start: string | null;
  end: string | null;
  duration_min: number;
  label: string;
  auto_label: string;
  custom_label: boolean;
  notes: string | null;
  avg_hr: number | null;
  max_hr: number | null;
  strain: number | null;
  calories_kcal: number | null;
  zones: Record<string, number>;
  z1_3_min: number;
  z4_5_min: number;
  source: "strap" | "whoop";
  strava_uploaded?: boolean;
  strava_activity_id?: number | null;
};

export type JournalOutcome = {
  label: string;
  unit: string;
  status: "ok" | "insufficient_data";
  n_yes: number;
  n_no: number;
  effect: number | null;
  se: number | null;
  ci_low: number | null;
  ci_high: number | null;
  significant: boolean;
};

export type PeriodMetric = {
  current: number | null;
  previous: number | null;
  delta: number | null;
  pct_change: number | null;
};

export type PeriodReport = {
  period: "weekly" | "monthly";
  span_days: number;
  start_date: string | null;
  end_date: string | null;
  previous_start: string | null;
  previous_end: string | null;
  days_with_data: number;
  recovery_zones: { green: number; yellow: number; red: number };
  metrics: Record<string, PeriodMetric>;
  method: string;
  disclaimer: string;
};

export type LifeOverview = {
  demo: boolean;
  date: string;
  profile: UserProfile;
  health_monitor: {
    available: boolean;
    date: string | null;
    in_range_count: number;
    out_of_range_count: number;
    status_summary: string;
    vitals: HealthVital[];
    flags: { id: string; signals: string[]; text: string }[];
    method?: string;
    disclaimer: string;
  };
  vo2_max: {
    available: boolean;
    value: number | null;
    unit: string;
    method?: string;
    method_note?: string;
    reason?: string;
    uth_2004?: number | null;
    nes_2011?: number | null;
    rhr_norm?: number | null;
    max_hr_info?: { max_hr: number | null; source: string | null; method: string };
    category?: { label: string; reference_good: number };
    delta_30d?: number | null;
    series: { date: string; vo2_max: number | null }[];
    disclaimer: string;
  };
  healthspan: {
    available: boolean;
    reason?: string;
    chronological_age?: number | null;
    offbeat_age?: number | null;
    age_offset_years?: number | null;
    pace_of_aging?: number | null;
    pace_note?: string;
    factors_used?: number;
    factors_possible?: number;
    factors?: {
      key: string;
      label: string;
      value: number;
      unit: string;
      target: string;
      years_impact: number;
      citation: string;
    }[];
    combining_rule?: string;
    profile_hint?: string | null;
    disclaimer: string;
  };
  hr_zones: {
    boundaries: {
      method: string;
      method_note: string;
      hr_max: number;
      rhr: number | null;
      zones: { zone: number; name: string; pct_min: number; pct_max: number; bpm_min: number; bpm_max: number }[];
    } | null;
    day: {
      available: boolean;
      zones: Record<string, number>;
      z1_3_min?: number;
      z4_5_min?: number;
      total_active_min: number;
    } | null;
    weekly_z1_3_min: number | null;
    weekly_z4_5_min: number | null;
    disclaimer: string;
  };
  calories: {
    available: boolean;
    total_kcal: number | null;
    bmr_kcal: number | null;
    active_kcal: number | null;
    partial?: boolean;
    source?: string;
    method?: string;
    reason?: string;
    disclaimer: string;
  };
  stress: {
    available: boolean;
    date: string;
    avg_score: number | null;
    peak_score: number | null;
    low_min: number;
    medium_min: number;
    high_min: number;
    activity_min: number;
    points: StressPoint[];
    method: string;
    disclaimer: string;
  };
  sleep_coach: {
    available: boolean;
    baseline_h: number;
    strain_add_h: number;
    debt_h: number;
    debt_add_h: number;
    tonight_need_h: number;
    wake_time: string;
    plans: { goal: string; label: string; sleep_h: number; in_bed_h: number; bedtime: string }[];
    consistency: { available: boolean; score: number | null; bedtime_sd_min: number | null; wake_sd_min: number | null; method: string };
    method: string;
    disclaimer: string;
  };
  strain_target: {
    available: boolean;
    recovery?: number;
    zone: "green" | "yellow" | "red" | null;
    label?: string;
    target_min: number | null;
    target_max: number | null;
    current_strain?: number | null;
    status?: string | null;
    guidance: string;
    method?: string;
    disclaimer: string;
  };
  workouts: WorkoutItem[];
  respiratory_rate: {
    latest: number | null;
    unit: string;
    source: string | null;
    series: { date: string; rpm: number; source: string }[];
    method: string;
    disclaimer: string;
  };
  journal: {
    entries: { date: string; behavior: string; label: string; value: boolean; notes: string | null; source: string }[];
    impact: {
      behaviors: {
        behavior: string;
        label: string;
        n_yes: number;
        n_no: number;
        status: "ok" | "insufficient_data";
        outcomes: Record<string, JournalOutcome>;
      }[];
      catalog: { key: string; label: string }[];
      min_group_n: number;
      min_total_n: number;
      method: string;
      disclaimer: string;
    };
  };
  reports: {
    weekly: PeriodReport;
    monthly: PeriodReport;
  };
  cycle: {
    enabled: boolean;
    available: boolean;
    reason?: string;
    cycle_day?: number;
    avg_cycle_length?: number;
    last_period_start?: string;
    predicted_next_period?: string;
    phase?: string;
    phase_note?: string;
    temp_shift_date?: string | null;
    follicular_temp_c?: number | null;
    latest_temp_c?: number | null;
    temp_delta_c?: number | null;
    logged_starts?: { start_date: string; notes: string | null }[];
    method?: string;
    disclaimer: string;
  };
};

export type NormalMetric = {
  value: number | null;
  baseline: number | null;
  spread?: number | null;
  diff: number | null;
  z: number | null;
  n: number;
  unusual?: "high" | "low" | null;
};

export type NormalDay = {
  date: string;
  source: "strap" | "whoop" | null;
  metrics: Record<string, NormalMetric>;
  flags: { id: string; signals: string[]; text: string }[];
};

export type NormalsResponse = {
  demo: boolean;
  window_days: number;
  min_days: number;
  threshold_z: number;
  days: NormalDay[];
};

export type RecoveryModelInfo = {
  demo: boolean;
  active: boolean;
  model: "personal" | "default";
  reason?: string;
  trained_at?: number;
  n_total?: number;
  n_train?: number;
  n_val?: number;
  val_mae_personal?: number;
  val_mae_default?: number;
  val_corr_personal?: number | null;
  val_corr_default?: number | null;
  rhr_offset?: number;
  rhr_offset_source?: string;
};

export type StageEpoch = {
  t: number;
  stage: "wake" | "light" | "deep" | "rem";
  probs: Record<"wake" | "light" | "deep" | "rem", number>;
};

export type StagesResponse = {
  date: string;
  available: boolean;
  personalized: boolean;
  model: "default" | "personalized" | null;
  epoch_seconds: number;
  sleep_start?: number;
  sleep_end?: number;
  totals_min: Record<"wake" | "light" | "deep" | "rem", number> | null;
  priors?: Record<"wake" | "light" | "deep" | "rem", number>;
  personal_nights?: number;
  epochs: StageEpoch[];
};

export type StravaStatus = {
  demo?: boolean;
  connected: boolean;
  configured: boolean;
  client_id: string | null;
  athlete_id: number | null;
  athlete_name: string | null;
  scope: string | null;
  expires_at: number | null;
  uploaded_count: number;
  error?: string;
};

export type StravaUploadResult = {
  workout_id: string;
  strava_upload_id: string | null;
  strava_activity_id: number | null;
  sport: string | null;
  uploaded_at: number;
  status: string;
  error?: string;
};

export type StravaPullResult = {
  days: number;
  strava_activities: number;
  offbeat_workouts: number;
  matched: number;
  updated: number;
  dry_run: boolean;
  error?: string;
};

import { IS_STATIC_DEMO, staticDemoApi } from "./staticDemo";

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
  if (!r.ok) {
    if (r.status === 404) throw new Error(body.error || STALE_404_MSG);
    throw new Error(body.error || `${r.status} ${r.statusText}`);
  }
  return body as ImportResult;
}

const liveApi = {
  summary: (days: number) => call<Summary>(`/api/summary?days=${days}`),
  day: (date: string) => call<DayDetail>(`/api/day?date=${date}`),
  syncState: () => call<SyncState>("/api/sync"),
  startSync: () => call<SyncState & { error?: string }>("/api/sync", { method: "POST" }),
  life: (days: number, date?: string | null, wake?: string | null) => {
    const qs = new URLSearchParams({ days: String(days) });
    if (date) qs.set("date", date);
    if (wake) qs.set("wake", wake);
    return call<LifeOverview>(`/api/life?${qs.toString()}`);
  },
  normals: (days: number) => call<NormalsResponse>(`/api/normals?days=${days}`),
  stages: (date: string) => call<StagesResponse>(`/api/stages?date=${encodeURIComponent(date)}`),
  recoveryModel: () => call<RecoveryModelInfo>("/api/recovery-model"),
  saveProfile: (patch: Record<string, unknown>) =>
    call<UserProfile & { error?: string }>("/api/profile", post(patch)),
  logJournal: (date: string, behavior: string, value: boolean, notes?: string) =>
    call<{ error?: string }>("/api/journal", post({ date, behavior, value, notes })),
  labelWorkout: (workout_id: string, label: string) =>
    call<{ error?: string }>("/api/workouts/label", post({ workout_id, label })),
  workoutFeedback: (payload: {
    action: "confirm" | "relabel" | "dismiss" | "restore" | "merge";
    workout_id?: string;
    workout_ids?: string[];
    label?: string;
    start_ts?: number | null;
    end_ts?: number | null;
    features?: Record<string, unknown> | null;
  }) => call<{ error?: string }>("/api/workouts/feedback", post(payload)),
  logCycle: (start_date: string, notes?: string) =>
    call<{ error?: string }>("/api/cycle", post({ start_date, notes })),
  info: () => call<Info>("/api/info"),
  strap: () => call<StrapSnapshot>("/api/strap"),
  checkStrap: () => call<StatusState & { busy?: StrapOp }>("/api/strap/status", post()),
  alarmState: () => call<AlarmState>("/api/alarm"),
  setAlarm: (time: string) => call<AlarmState>("/api/alarm", post({ action: "set", time })),
  checkAlarm: () => call<AlarmState>("/api/alarm", post({ action: "show" })),
  disableAlarm: () => call<AlarmState>("/api/alarm", post({ action: "off" })),
  startLive: () => call<LiveState & { busy?: StrapOp }>("/api/live", post()),
  stopLive: () => call<LiveState>("/api/live/stop", post()),
  summaryJob: () => call<SummaryJob>("/api/summarize"),
  startSummary: (days: number) => call<SummaryJob>("/api/summarize", post({ days })),
  stravaStatus: () => call<StravaStatus>("/api/strava/status"),
  stravaStartAuth: (client_id: string, client_secret: string) =>
    call<{ authorize_url: string; redirect_uri: string; status: StravaStatus; error?: string }>(
      "/api/strava/config",
      post({ client_id, client_secret }),
    ),
  stravaDisconnect: () => call<StravaStatus & { disconnected?: boolean }>("/api/strava/disconnect", post()),
  stravaUpload: (workout_id: string) => call<StravaUploadResult>("/api/strava/upload", post({ workout_id })),
  stravaPullLabels: (days = 30) => call<StravaPullResult>("/api/strava/pull-labels", post({ days })),
  uploadExport,
  exportUrl: (kind: "daily" | "seconds", start: string, end: string) =>
    `/api/export?kind=${kind}&start=${start}&end=${end}`,
};

export const api = IS_STATIC_DEMO ? staticDemoApi : liveApi;
