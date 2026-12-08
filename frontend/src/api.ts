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

export const api = {
  summary: (days: number) => call<Summary>(`/api/summary?days=${days}`),
  day: (date: string) => call<{ date: string; minutes: Minute[] }>(`/api/day?date=${date}`),
  syncState: () => call<SyncState>("/api/sync"),
  startSync: () => call<SyncState & { error?: string }>("/api/sync", { method: "POST" }),
  life: (days: number, date?: string | null, wake?: string | null) => {
    const qs = new URLSearchParams({ days: String(days) });
    if (date) qs.set("date", date);
    if (wake) qs.set("wake", wake);
    return call<LifeOverview>(`/api/life?${qs.toString()}`);
  },
  saveProfile: (patch: Record<string, unknown>) =>
    call<UserProfile & { error?: string }>("/api/profile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }),
  logJournal: (date: string, behavior: string, value: boolean, notes?: string) =>
    call<{ error?: string }>("/api/journal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ date, behavior, value, notes }),
    }),
  labelWorkout: (workout_id: string, label: string) =>
    call<{ error?: string }>("/api/workouts/label", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ workout_id, label }),
    }),
  logCycle: (start_date: string, notes?: string) =>
    call<{ error?: string }>("/api/cycle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ start_date, notes }),
    }),
};
