import type {
  AlarmState,
  DayDetail,
  ImportResult,
  Info,
  LifeOverview,
  LiveState,
  Minute,
  NormalsResponse,
  RecoveryModelInfo,
  StagesResponse,
  StatusState,
  StrapOp,
  StrapSnapshot,
  StravaPullResult,
  StravaStatus,
  StravaUploadResult,
  Summary,
  SummaryJob,
  SyncState,
  UserProfile,
} from "./api";

type StaticBundle = {
  summary: Summary;
  normals: NormalsResponse;
  life: LifeOverview;
  info: Info;
  recovery_model: RecoveryModelInfo;
  sync: SyncState;
  strap: StrapSnapshot;
  summarize: SummaryJob;
  days_detail: Record<string, { date: string; minutes: Minute[] }>;
  stages: Record<string, StagesResponse>;
};

let bundlePromise: Promise<StaticBundle> | null = null;

async function loadBundle(): Promise<StaticBundle> {
  if (!bundlePromise) {
    bundlePromise = fetch(`${import.meta.env.BASE_URL}demo-data.json`).then((r) => {
      if (!r.ok) throw new Error(`Failed to load demo data (${r.status})`);
      return r.json() as Promise<StaticBundle>;
    });
  }
  return bundlePromise;
}

export const IS_STATIC_DEMO = import.meta.env.VITE_STATIC_DEMO === "1";

function normalizeStatus(raw: StatusState | Record<string, unknown>): StatusState {
  if (raw && typeof raw === "object" && "strap" in raw && raw.strap) {
    return raw as StatusState;
  }
  const s = raw as Record<string, unknown>;
  return {
    running: false,
    ok: true,
    simulated: true,
    checked_at: (typeof s.checked_at === "number" ? s.checked_at : null) ?? Math.floor(Date.now() / 1000) - 300,
    error: null,
    error_kind: null,
    strap: {
      name: (typeof s.name === "string" ? s.name : null) ?? "WHOOP 5.0 (demo)",
      battery_pct: typeof s.battery_pct === "number" ? s.battery_pct : null,
      firmware: typeof s.firmware === "string" ? s.firmware : null,
      unsynced_h: typeof s.unsynced_h === "number"
        ? s.unsynced_h
        : typeof s.unsynced_hours === "number"
          ? s.unsynced_hours
          : null,
      memory_days: typeof s.memory_days === "number" ? s.memory_days : null,
    },
  };
}

export const staticDemoApi = {
  async summary(days: number): Promise<Summary> {
    const b = await loadBundle();
    const slice = b.summary.days.slice(-Math.max(1, days));
    return { ...b.summary, days: slice };
  },
  async day(date: string): Promise<DayDetail> {
    const b = await loadBundle();
    if (b.days_detail[date]) return b.days_detail[date];
    const keys = Object.keys(b.days_detail);
    return keys.length ? { date, minutes: b.days_detail[keys[keys.length - 1]].minutes } : { date, minutes: [] };
  },
  async syncState(): Promise<SyncState> {
    return (await loadBundle()).sync;
  },
  async startSync(): Promise<SyncState & { error?: string }> {
    const b = await loadBundle();
    return { ...b.sync, error: "Run Offbeat locally on your Mac (`offbeat web`) to sync a real strap." };
  },
  async life(): Promise<LifeOverview> {
    const b = await loadBundle();
    return structuredClone(b.life);
  },
  async normals(days: number): Promise<NormalsResponse> {
    const b = await loadBundle();
    return { ...b.normals, days: b.normals.days.slice(-Math.max(1, days)) };
  },
  async stages(date: string): Promise<StagesResponse> {
    const b = await loadBundle();
    if (b.stages[date]) return b.stages[date];
    return { date, available: false, personalized: false, model: null, epoch_seconds: 30, totals_min: null, epochs: [] };
  },
  async recoveryModel(): Promise<RecoveryModelInfo> {
    return (await loadBundle()).recovery_model;
  },
  async saveProfile(patch: Record<string, unknown>): Promise<UserProfile & { error?: string }> {
    const b = await loadBundle();
    Object.assign(b.life.profile, patch);
    return { ...b.life.profile };
  },
  async logJournal(date: string, behavior: string, value: boolean, notes?: string): Promise<{ error?: string }> {
    const b = await loadBundle();
    const key = behavior.trim().toLowerCase().replace(/\s+/g, "_");
    const idx = b.life.journal.entries.findIndex((e) => e.date === date && e.behavior === key);
    const entry = { date, behavior: key, label: behavior, value, notes: notes ?? null, source: "demo" };
    if (idx >= 0) b.life.journal.entries[idx] = entry;
    else b.life.journal.entries.push(entry);
    return {};
  },
  async labelWorkout(workout_id: string, label: string): Promise<{ error?: string }> {
    const b = await loadBundle();
    const w = b.life.workouts.find((x) => x.id === workout_id);
    if (w) w.label = label;
    return {};
  },
  async workoutFeedback(): Promise<{ error?: string }> {
    return {};
  },
  async logCycle(start_date: string): Promise<{ error?: string }> {
    const b = await loadBundle();
    b.life.cycle.last_period_start = start_date;
    return {};
  },
  async info(): Promise<Info> {
    return (await loadBundle()).info;
  },
  async strap(): Promise<StrapSnapshot> {
    const b = await loadBundle();
    return { ...b.strap, status: normalizeStatus(b.strap.status) };
  },
  async checkStrap(): Promise<StatusState & { busy?: StrapOp }> {
    return normalizeStatus((await loadBundle()).strap.status);
  },
  async alarmState(): Promise<AlarmState> {
    return {
      running: false, action: null, ok: null, enabled: null, alarm_unix_s: null, alarm_time: null,
      alarm_iso: null, error: null, error_kind: null, updated_at: null, simulated: true,
    };
  },
  async setAlarm(time: string): Promise<AlarmState> {
    return {
      running: false, action: "set", ok: false, enabled: null, alarm_unix_s: null, alarm_time: time,
      alarm_iso: null, error: "Run `offbeat web` locally to set the strap haptic alarm.", error_kind: "error",
      updated_at: Date.now() / 1000, simulated: true,
    };
  },
  async checkAlarm(): Promise<AlarmState> {
    return {
      running: false, action: "show", ok: false, enabled: null, alarm_unix_s: null, alarm_time: null,
      alarm_iso: null, error: "Run `offbeat web` locally to read the strap haptic alarm.", error_kind: "error",
      updated_at: Date.now() / 1000, simulated: true,
    };
  },
  async disableAlarm(): Promise<AlarmState> {
    return {
      running: false, action: "off", ok: false, enabled: null, alarm_unix_s: null, alarm_time: null,
      alarm_iso: null, error: "Run `offbeat web` locally to disable the strap haptic alarm.", error_kind: "error",
      updated_at: Date.now() / 1000, simulated: true,
    };
  },
  async startLive(): Promise<LiveState & { busy?: StrapOp }> {
    return {
      ...(await loadBundle()).strap.live,
      running: false,
      phase: "failed",
      error: "Live heart rate requires running `offbeat web` locally.",
    };
  },
  async stopLive(): Promise<LiveState> {
    return (await loadBundle()).strap.live;
  },
  async summaryJob(): Promise<SummaryJob> {
    return (await loadBundle()).summarize;
  },
  async startSummary(): Promise<SummaryJob> {
    return { ...(await loadBundle()).summarize, error: "Local LLM summaries require running `offbeat web` on your Mac." };
  },
  async stravaStatus(): Promise<StravaStatus> {
    return { demo: true, connected: false, configured: false, client_id: null, athlete_id: null, athlete_name: null, scope: null, expires_at: null, uploaded_count: 0 };
  },
  async stravaStartAuth(): Promise<{ authorize_url: string; redirect_uri: string; status: StravaStatus; error?: string }> {
    throw new Error("Strava integration requires running `offbeat web` locally on your Mac.");
  },
  async stravaDisconnect(): Promise<StravaStatus & { disconnected?: boolean }> {
    return { demo: true, connected: false, configured: false, client_id: null, athlete_id: null, athlete_name: null, scope: null, expires_at: null, uploaded_count: 0 };
  },
  async stravaUpload(): Promise<StravaUploadResult> {
    throw new Error("Strava upload requires running `offbeat web` locally on your Mac.");
  },
  async stravaPullLabels(): Promise<StravaPullResult> {
    throw new Error("Strava label sync requires running `offbeat web` locally on your Mac.");
  },
  async uploadExport(): Promise<ImportResult> {
    throw new Error("WHOOP export import runs locally on your Mac (`offbeat web` or `offbeat import`).");
  },
  exportUrl: () => "#data",
};
