import { useEffect, useMemo, useState, type FormEvent, type PointerEvent } from "react";
import { api, type AlarmState, type LifeOverview, type PeriodReport, type StressPoint, type UserProfile } from "../api";
import { IS_STATIC_DEMO } from "../staticDemo";
import { fmtClock, fmtDate, fmtH, isNum, niceTicks } from "../format";
import { useReveal, useWidth } from "../hooks";
import { PulseLoader } from "./PulseLoader";
import { Tip } from "./Tip";
import { Window } from "./Window";
import { UndoDismiss, type DismissedWorkout } from "./UndoDismiss";

type Tab = "coach" | "longevity" | "activity" | "journal" | "reports" | "profile";

const TABS: { id: Tab; label: string }[] = [
  { id: "coach", label: "Health & Coach" },
  { id: "longevity", label: "Longevity" },
  { id: "activity", label: "Stress & Workouts" },
  { id: "journal", label: "Journal" },
  { id: "reports", label: "Reports" },
  { id: "profile", label: "Profile & Cycle" },
];

function MethodNote({ method, disclaimer }: { method?: string; disclaimer: string }) {
  return (
    <details className="life-method">
      <summary>How it's computed · estimate, not medical advice</summary>
      {method && <p>{method}</p>}
      <p className="life-disclaimer">{disclaimer}</p>
    </details>
  );
}

function StressChart({ points }: { points: StressPoint[] }) {
  const hasScored = useMemo(() => points.some((p) => p.score !== null), [points]);
  if (!hasScored) return <div className="life-empty">No quiet waking windows recorded on this day.</div>;
  return <StressPlot points={points} />;
}

function StressPlot({ points }: { points: StressPoint[] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);

  const tMin = points[0].t;
  const tMax = Math.max(tMin + 3600, points[points.length - 1].t);
  const H = width > 0 && width < 500 ? 150 : 170;
  const L = 28, R = 10, T = 12, B = 24;
  const plotW = Math.max(1, width - L - R);

  const bands = useMemo(() => {
    const out: { zone: "sleep" | "activity"; t0: number; t1: number }[] = [];
    for (let i = 0; i < points.length; i++) {
      const p = points[i];
      if (p.zone !== "sleep" && p.zone !== "activity") continue;
      const step = i + 1 < points.length ? Math.min(900, Math.max(60, points[i + 1].t - p.t)) : 300;
      const last = out[out.length - 1];
      if (last && last.zone === p.zone && p.t - last.t1 <= step) last.t1 = p.t + step;
      else out.push({ zone: p.zone, t0: p.t, t1: p.t + step });
    }
    return out;
  }, [points]);

  const ticks = useMemo(() => {
    const count = width < 500 ? 3 : 5;
    const out: number[] = [];
    for (let i = 0; i <= count; i++) out.push(tMin + ((tMax - tMin) * i) / count);
    return out;
  }, [tMin, tMax, width]);

  const x = (t: number) => L + ((t - tMin) / (tMax - tMin)) * plotW;
  const y = (s: number) => T + (1 - Math.max(0, Math.min(3, s)) / 3) * (H - T - B);

  const segments: string[] = [];
  let cur: string[] = [];
  for (let i = 0; i < points.length; i++) {
    const p = points[i];
    if (p.score === null) {
      if (cur.length > 1) segments.push(`M${cur.join(" L")}`);
      cur = [];
    } else {
      cur.push(`${x(p.t).toFixed(1)},${y(p.score).toFixed(1)}`);
    }
  }
  if (cur.length > 1) segments.push(`M${cur.join(" L")}`);

  const onMove = (ev: PointerEvent<SVGRectElement>) => {
    const box = ev.currentTarget.ownerSVGElement!.getBoundingClientRect();
    const t = tMin + ((ev.clientX - box.left - L) / plotW) * (tMax - tMin);
    let a = 0, b = points.length - 1;
    while (b - a > 1) {
      const c = (a + b) >> 1;
      if (points[c].t < t) a = c; else b = c;
    }
    setHover(Math.abs(points[a].t - t) < Math.abs(points[b].t - t) ? a : b);
  };

  const h = hover !== null ? points[hover] : null;
  const hasSleep = bands.some((b) => b.zone === "sleep");
  const hasAct = bands.some((b) => b.zone === "activity");

  return (
    <div className="life-chart-wrap">
      <div className="life-chart-legend mono">
        <span><i className="swatch swatch-accent" />stress</span>
        {hasSleep && <span><i className="swatch swatch-sleep" />sleep</span>}
        {hasAct && <span><i className="swatch swatch-activity" />activity</span>}
      </div>
      <div className="chart" ref={ref}>
        {width > 0 && (
          <>
            <svg width={width} height={H} viewBox={`0 0 ${width} ${H}`} role="img" aria-label="Intraday stress 0 to 3 scale">
              {bands.map((b, i) => (
                <rect
                  key={i}
                  x={x(b.t0)}
                  y={T}
                  width={Math.max(2, x(b.t1) - x(b.t0))}
                  height={H - T - B}
                  rx={3}
                  className={b.zone === "sleep" ? "sleep-band" : "life-act-band"}
                />
              ))}
              <g className="axis">
                {[0, 1, 2, 3].map((v) => (
                  <g key={v}>
                    <line x1={L} x2={width - R} y1={y(v)} y2={y(v)} />
                    <text x={L - 6} y={y(v) + 4} textAnchor="end">{v}</text>
                  </g>
                ))}
                {ticks.map((t, idx) => (
                  <text key={idx} x={x(t)} y={H - 5} textAnchor={idx === 0 ? "start" : idx === ticks.length - 1 ? "end" : "middle"}>
                    {fmtClock(t)}
                  </text>
                ))}
              </g>
              {segments.map((d, i) => (
                <path key={i} d={d} className="series series-accent" />
              ))}
              {h && (
                <g className="cursor">
                  <line x1={x(h.t)} x2={x(h.t)} y1={T} y2={H - B} />
                  {h.score !== null && <circle cx={x(h.t)} cy={y(h.score)} r={3.5} />}
                </g>
              )}
              <rect x={L} y={0} width={plotW} height={H} fill="transparent"
                onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
            </svg>
            {h && (
              <Tip x={x(h.t)} y={h.score !== null ? y(h.score) : T + 18} width={width}>
                {h.score !== null
                  ? `${fmtClock(h.t)} · ${h.score.toFixed(1)} (${h.zone})${isNum(h.hr) ? ` · ${Math.round(h.hr)} bpm` : ""}`
                  : `${fmtClock(h.t)} · ${h.zone === "sleep" ? "asleep" : h.zone === "activity" ? "activity" : "no reading"}${isNum(h.hr) ? ` · ${Math.round(h.hr)} bpm` : ""}`}
              </Tip>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function Vo2Sparkline({ series }: { series: { date: string; vo2_max: number | null }[] }) {
  const pts = useMemo(
    () => series.filter((p) => p.vo2_max !== null) as { date: string; vo2_max: number }[],
    [series],
  );
  if (pts.length < 2) return null;
  return <Vo2Plot pts={pts} />;
}

function Vo2Plot({ pts }: { pts: { date: string; vo2_max: number }[] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);

  const H = 112;
  const L = 32, R = 8, T = 10, B = 24;
  const plotW = Math.max(1, width - L - R);
  const vals = pts.map((p) => p.vo2_max);
  const lo = Math.floor(Math.min(...vals) - 1);
  const hi = Math.ceil(Math.max(...vals) + 1);
  const x = (i: number) => L + (i / (pts.length - 1)) * plotW;
  const y = (v: number) => T + (1 - (v - lo) / Math.max(1, hi - lo)) * (H - T - B);
  const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(p.vo2_max).toFixed(1)}`).join(" ");

  const yTicks = niceTicks(lo, hi, 2);
  const xTickIdx = Array.from(new Set(
    width < 360 || pts.length < 3
      ? [0, pts.length - 1]
      : [0, Math.floor((pts.length - 1) / 2), pts.length - 1],
  ));

  const onMove = (ev: PointerEvent<SVGRectElement>) => {
    const box = ev.currentTarget.ownerSVGElement!.getBoundingClientRect();
    const ratio = (ev.clientX - box.left - L) / plotW;
    const idx = Math.max(0, Math.min(pts.length - 1, Math.round(ratio * (pts.length - 1))));
    setHover(idx);
  };
  const h = hover !== null ? pts[hover] : null;

  return (
    <div className="life-chart-wrap">
      <div className="life-chart-legend mono">
        <span><i className="swatch swatch-accent" />VO2 max (mL/kg/min)</span>
        <span>{pts.length}d</span>
      </div>
      <div className="chart" ref={ref}>
        {width > 0 && (
          <>
            <svg width={width} height={H} viewBox={`0 0 ${width} ${H}`} role="img" aria-label="VO2 max trend">
              <g className="axis">
                {yTicks.map((v) => (
                  <g key={v}>
                    <line x1={L} x2={width - R} y1={y(v)} y2={y(v)} />
                    <text x={L - 6} y={y(v) + 4} textAnchor="end">{v}</text>
                  </g>
                ))}
                {xTickIdx.map((idx, k) => (
                  <text key={idx} x={x(idx)} y={H - 5} textAnchor={k === 0 ? "start" : k === xTickIdx.length - 1 ? "end" : "middle"}>
                    {fmtDate(pts[idx].date)}
                  </text>
                ))}
              </g>
              <path d={d} className="series series-accent" />
              {h && hover !== null && (
                <g className="cursor">
                  <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} />
                  <circle cx={x(hover)} cy={y(h.vo2_max)} r={3.5} />
                </g>
              )}
              <rect x={L} y={0} width={plotW} height={H} fill="transparent"
                onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
            </svg>
            {h && hover !== null && (
              <Tip x={x(hover)} y={y(h.vo2_max)} width={width}>
                {`${fmtDate(h.date)} · ${h.vo2_max.toFixed(1)} mL/kg/min`}
              </Tip>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function PeriodTable({ report }: { report: PeriodReport }) {
  const rows: [string, string, string][] = [
    ["Recovery", "recovery", "%"],
    ["HRV", "hrv_ms", " ms"],
    ["Resting HR", "resting_hr", " bpm"],
    ["Sleep duration", "asleep_h", " h"],
    ["Sleep performance", "sleep_perf", "%"],
    ["Sleep consistency", "sleep_consistency", "%"],
    ["Daily strain", "strain", ""],
    ["Daily steps", "steps", ""],
    ["Daily calories", "calories_kcal", " kcal"],
    ["VO2 max (est.)", "vo2_max", " mL/kg/min"],
    ["Workouts", "workouts_count", ""],
    ["Workout time", "workout_minutes", " min"],
  ];
  return (
    <div className="table-wrap">
      <table className="list">
        <thead>
          <tr>
            <th>Metric</th>
            <th className="num">Current ({report.span_days}d)</th>
            <th className="num">Previous ({report.span_days}d)</th>
            <th className="num">Change</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, key, unit]) => {
            const m = report.metrics[key];
            if (!m) return null;
            const d = m.delta;
            const cls = d === null || d === 0 ? "" : d > 0 ? "up" : "down";
            return (
              <tr key={key}>
                <td>{label}</td>
                <td className="num">{m.current !== null ? `${m.current}${unit}` : "-"}</td>
                <td className="num">{m.previous !== null ? `${m.previous}${unit}` : "-"}</td>
                <td className={`num ${cls}`}>{d !== null ? `${d > 0 ? "+" : ""}${d}${unit}` : "-"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function LifeHub({
  days,
  selectedDate,
  reloadKey,
  onChanged,
  onToast,
}: {
  days: number;
  selectedDate: string | null;
  reloadKey: number;
  onChanged: () => void;
  onToast: (title: string, body: string) => void;
}) {
  const ref = useReveal<HTMLElement>();
  const [tab, setTab] = useState<Tab>("coach");
  const [life, setLife] = useState<LifeOverview | null>(null);
  const [fetching, setFetching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [wakeInput, setWakeInput] = useState<string>("");
  const [repPeriod, setRepPeriod] = useState<"weekly" | "monthly">("weekly");
  const [localReload, setLocalReload] = useState(0);

  // Workout inline label editor
  const [editingWid, setEditingWid] = useState<string | null>(null);
  const [dismissedW, setDismissedW] = useState<DismissedWorkout | null>(null);
  const [editLabel, setEditLabel] = useState("");
  const [stravaConnected, setStravaConnected] = useState(false);
  const [uploadingWid, setUploadingWid] = useState<string | null>(null);

  // Journal custom behavior
  const [customHabit, setCustomHabit] = useState("");

  // Cycle date form
  const [periodDate, setPeriodDate] = useState("");

  // Profile form state
  const [form, setForm] = useState<Record<string, string | boolean>>({});

  // Strap haptic alarm state
  const [alarm, setAlarm] = useState<AlarmState | null>(null);

  useEffect(() => {
    let active = true;
    api.alarmState().then((s) => active && setAlarm(s), () => {});
    return () => { active = false; };
  }, [reloadKey]);

  useEffect(() => {
    if (!alarm?.running) return;
    const id = window.setInterval(() => {
      api.alarmState().then((s) => {
        setAlarm(s);
        if (!s.running) {
          if (s.error) onToast("Haptic alarm error", s.error);
          else if (s.action === "set" && s.alarm_time) onToast("Haptic alarm set", `Strap alarm set for ${s.alarm_time}.`);
          else if (s.action === "off") onToast("Haptic alarm off", "Strap alarm disabled.");
        }
      }, () => {});
    }, 600);
    return () => window.clearInterval(id);
  }, [alarm?.running, onToast]);

  async function runAlarm(kind: "set" | "show" | "off") {
    try {
      const target = wakeInput || life?.sleep_coach.wake_time || "07:00";
      const res = kind === "set" ? await api.setAlarm(target) : kind === "off" ? await api.disableAlarm() : await api.checkAlarm();
      setAlarm(res);
      if (res.error) onToast("Haptic alarm", res.error);
    } catch (e) {
      onToast("Haptic alarm error", (e as Error).message);
    }
  }

  useEffect(() => {
    let active = true;
    setFetching(true);
    api.life(days, selectedDate, wakeInput || null).then(
      (res) => {
        if (!active) return;
        setLife(res);
        setError(null);
        setFetching(false);
        const p: UserProfile = res.profile;
        setForm({
          birth_year: p.birth_year !== null ? String(p.birth_year) : "",
          age: p.age !== null ? String(p.age) : "",
          sex: p.sex ?? "",
          height_cm: p.height_cm !== null ? String(p.height_cm) : "",
          weight_kg: p.weight_kg !== null ? String(p.weight_kg) : "",
          max_hr: p.max_hr !== null ? String(p.max_hr) : "",
          sleep_baseline_h: p.sleep_baseline_h !== null ? String(p.sleep_baseline_h) : "",
          wake_time: p.wake_time ?? "",
          cycle_tracking: p.cycle_tracking,
        });
      },
      (e: Error) => {
        if (!active) return;
        setError(e.message);
        setFetching(false);
      },
    );
    return () => {
      active = false;
    };
  }, [days, selectedDate, wakeInput, reloadKey, localReload]);

  useEffect(() => {
    api.stravaStatus().then((s) => setStravaConnected(!s.demo && s.connected), () => setStravaConnected(false));
  }, [reloadKey, localReload]);

  async function handleSendToStrava(wid: string) {
    setUploadingWid(wid);
    try {
      const res = await api.stravaUpload(wid);
      if (res.error) throw new Error(res.error);
      onToast("Sent to Strava", `Uploaded ${wid} as TCX.`);
      refresh();
    } catch (e) {
      onToast("Strava upload failed", (e as Error).message);
    } finally {
      setUploadingWid(null);
    }
  }

  const refresh = () => {
    setLocalReload((k) => k + 1);
    onChanged();
  };

  async function handleSaveProfile(ev: FormEvent) {
    ev.preventDefault();
    const patch: Record<string, unknown> = {
      birth_year: form.birth_year === "" ? null : Number(form.birth_year),
      age: form.age === "" ? null : Number(form.age),
      sex: form.sex === "" ? null : form.sex,
      height_cm: form.height_cm === "" ? null : Number(form.height_cm),
      weight_kg: form.weight_kg === "" ? null : Number(form.weight_kg),
      max_hr: form.max_hr === "" ? null : Number(form.max_hr),
      sleep_baseline_h: form.sleep_baseline_h === "" ? null : Number(form.sleep_baseline_h),
      wake_time: form.wake_time === "" ? null : form.wake_time,
      cycle_tracking: Boolean(form.cycle_tracking),
    };
    try {
      const res = await api.saveProfile(patch);
      if (res.error) throw new Error(res.error);
      onToast("Profile saved", "Estimates updated locally on this Mac.");
      refresh();
    } catch (e) {
      onToast("Couldn't save profile", (e as Error).message);
    }
  }

  async function handleJournal(behavior: string, value: boolean) {
    if (!life) return;
    try {
      const res = await api.logJournal(life.date, behavior, value);
      if (res.error) throw new Error(res.error);
      refresh();
    } catch (e) {
      onToast("Couldn't save journal entry", (e as Error).message);
    }
  }

  async function handleSaveWorkoutLabel(wid: string) {
    if (!editLabel.trim()) return;
    try {
      const res = await api.labelWorkout(wid, editLabel.trim());
      if (res.error) throw new Error(res.error);
      setEditingWid(null);
      refresh();
    } catch (e) {
      onToast("Couldn't update workout label", (e as Error).message);
    }
  }

  async function handleLogPeriod(ev: FormEvent) {
    ev.preventDefault();
    if (!periodDate) return;
    try {
      const res = await api.logCycle(periodDate);
      if (res.error) throw new Error(res.error);
      setPeriodDate("");
      onToast("Period start logged", `Saved ${periodDate} locally.`);
      refresh();
    } catch (e) {
      onToast("Couldn't log period start", (e as Error).message);
    }
  }

  const demo = !!life?.demo;
  const todayEntries = new Map<string, boolean>();
  if (life) {
    for (const e of life.journal.entries) {
      if (e.date === life.date) todayEntries.set(e.behavior, e.value);
    }
  }

  return (
    <section id="life" className="wrap section reveal" ref={ref}>
      <div className="section-head">
        <div>
          <h2>Offbeat Life</h2>
          <p className="lede">
            Health monitor, VO2 max, Offbeat Age, HR zones, calories, stress, sleep planner, workouts, journal and reports,
            computed locally from published methods.
          </p>
        </div>
        <div className="segmented life-tabs" role="tablist" aria-label="Offbeat Life views">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <div className="backdrop backdrop-dusk">
        <Window
          title={life ? `Offbeat Life · ${life.date}` : "Offbeat Life"}
          right={
            (life && fetching) || demo ? (
              <div className="today-head-right">
                {life && fetching && (
                  <span className="life-refetch mono" role="status" aria-live="polite">
                    <i className="sync-dot" />Updating…
                  </span>
                )}
                {demo && <span className="source-tag mono">demo data</span>}
              </div>
            ) : undefined
          }
        >
          <div className="window-body">
            {error && <p className="life-empty">{error}</p>}
            {!life && !error && <PulseLoader label="Loading estimates..." />}

            {life && tab === "coach" && (
              <div className="life-grid">
                {/* Health Monitor */}
                <div className="life-card life-wide">
                  <div className="life-card-head">
                    <h3>Health Monitor</h3>
                    <span className="mono life-pill">{life.health_monitor.status_summary}</span>
                  </div>
                  <div className="life-vitals">
                    {life.health_monitor.vitals.map((v) => (
                      <div key={v.key} className="life-vital">
                        <div className="label">
                          <i className={`zone-dot ${v.status === "in_range" ? "zone-green" : v.status === "elevated" || v.status === "low" ? "zone-red" : "tag-all"}`} />
                          {v.label}
                        </div>
                        <div className="life-vital-val mono">
                          {v.value !== null ? `${v.value}${v.unit ? ` ${v.unit}` : ""}` : "-"}
                        </div>
                        <div className="sub mono">
                          {v.baseline !== null ? `normal ${v.baseline} · z ${v.z}` : v.note}
                        </div>
                      </div>
                    ))}
                  </div>
                  {life.health_monitor.flags.map((f) => (
                    <div key={f.id} className="life-alert">! {f.text}</div>
                  ))}
                  <MethodNote method={life.health_monitor.method} disclaimer={life.health_monitor.disclaimer} />
                </div>

                {/* Strain Coach */}
                <div className="life-card">
                  <div className="life-card-head">
                    <h3>Strain Coach</h3>
                    {life.strain_target.label && <span className="mono life-pill">{life.strain_target.label}</span>}
                  </div>
                  {life.strain_target.available ? (
                    <>
                      <div className="life-big mono">
                        {life.strain_target.target_min}-{life.strain_target.target_max}
                        <small>target strain</small>
                      </div>
                      <p className="life-note">{life.strain_target.guidance}</p>
                      {life.strain_target.current_strain !== null && life.strain_target.current_strain !== undefined && (
                        <p className="sub mono">Current: {life.strain_target.current_strain} ({life.strain_target.status?.replace("_", " ")})</p>
                      )}
                    </>
                  ) : (
                    <p className="life-note">{life.strain_target.guidance}</p>
                  )}
                  <MethodNote method={life.strain_target.method} disclaimer={life.strain_target.disclaimer} />
                </div>

                {/* Calories & HR Zones */}
                <div className="life-card">
                  <div className="life-card-head">
                    <h3>Calories &amp; HR Zones</h3>
                    {life.hr_zones.boundaries && (
                      <span className="mono life-pill">HRmax {life.hr_zones.boundaries.hr_max}</span>
                    )}
                  </div>
                  {life.calories.available ? (
                    <div className="life-big mono">
                      {life.calories.total_kcal?.toLocaleString()}<small>kcal</small>
                      <div className="sub mono">
                        BMR {life.calories.bmr_kcal ?? "-"} · active {life.calories.active_kcal ?? "-"}
                      </div>
                    </div>
                  ) : (
                    <p className="life-note">{life.calories.reason}</p>
                  )}
                  {life.hr_zones.day?.available && (
                    <div className="life-zones">
                      {([1, 2, 3, 4, 5] as const).map((z) => {
                        const m = life.hr_zones.day?.zones[`z${z}`] ?? 0;
                        const tot = Math.max(1, life.hr_zones.day?.total_active_min ?? 1);
                        return (
                          <div key={z} className="life-zone-row mono">
                            <span>Z{z}</span>
                            <div className="life-bar-bg">
                              <div className={`life-bar-fill z-${z}`} style={{ width: `${Math.min(100, (m / tot) * 100)}%` }} />
                            </div>
                            <span>{m}m</span>
                          </div>
                        );
                      })}
                    </div>
                  )}
                  <MethodNote
                    method={[life.calories.method, life.hr_zones.boundaries?.method_note].filter(Boolean).join(" ")}
                    disclaimer={life.calories.disclaimer}
                  />
                </div>

                {/* Sleep Planner & Need / Debt / Consistency */}
                <div className="life-card life-wide">
                  <div className="life-card-head">
                    <h3>Sleep Need, Debt &amp; Planner</h3>
                    <label className="life-inline-input mono">
                      Wake at
                      <input
                        type="time"
                        value={wakeInput || life.sleep_coach.wake_time}
                        onChange={(e) => setWakeInput(e.target.value)}
                      />
                    </label>
                  </div>
                  <div className="life-sleep-top">
                    <div>
                      <div className="label">Tonight's need</div>
                      <div className="life-big mono">{fmtH(life.sleep_coach.tonight_need_h)}</div>
                      <div className="sub mono">
                        base {life.sleep_coach.baseline_h}h + strain {life.sleep_coach.strain_add_h}h + debt {life.sleep_coach.debt_add_h}h
                      </div>
                    </div>
                    <div>
                      <div className="label">Rolling sleep debt</div>
                      <div className="life-big mono">{life.sleep_coach.debt_h}<small>h</small></div>
                      <div className="sub mono">7-night decayed deficit</div>
                    </div>
                    <div>
                      <div className="label">Sleep consistency</div>
                      <div className="life-big mono">
                        {life.sleep_coach.consistency.score !== null ? `${life.sleep_coach.consistency.score}%` : "-"}
                      </div>
                      <div className="sub mono">
                        {life.sleep_coach.consistency.bedtime_sd_min !== null
                          ? `±${life.sleep_coach.consistency.bedtime_sd_min}m bed / ±${life.sleep_coach.consistency.wake_sd_min}m wake`
                          : "needs 3+ nights"}
                      </div>
                    </div>
                    <div>
                      <div className="label">Respiratory rate</div>
                      <div className="life-big mono">
                        {life.respiratory_rate.latest !== null ? life.respiratory_rate.latest : "-"}<small>rpm</small>
                      </div>
                      <div className="sub mono">{life.respiratory_rate.source === "strap_rsa" ? "strap RSA" : life.respiratory_rate.source ?? "-"}</div>
                    </div>
                  </div>
                  <div className="life-plans">
                    {life.sleep_coach.plans.map((p) => (
                      <div key={p.goal} className="life-plan">
                        <div className="label">{p.label}</div>
                        <div className="life-plan-time mono">Bed {p.bedtime}</div>
                        <div className="sub mono">{p.sleep_h}h sleep · {p.in_bed_h}h in bed</div>
                      </div>
                    ))}
                  </div>
                  <div className="life-alarm-bar" style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", alignItems: "center", marginTop: "0.75rem" }}>
                    <span className="label" style={{ marginRight: "0.25rem" }}>Strap haptic alarm:</span>
                    <span className="sub mono">
                      {alarm?.running
                        ? "Talking to strap..."
                        : alarm?.enabled && alarm.alarm_time
                          ? `Set for ${alarm.alarm_time}${alarm.simulated ? " (demo)" : ""}`
                          : alarm?.enabled === false
                            ? `Off${alarm.simulated ? " (demo)" : ""}`
                            : "Not checked"}
                    </span>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={IS_STATIC_DEMO || !!alarm?.running}
                      onClick={() => runAlarm("set")}
                    >
                      Set for {wakeInput || life.sleep_coach.wake_time}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={IS_STATIC_DEMO || !!alarm?.running}
                      onClick={() => runAlarm("show")}
                    >
                      Check
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={IS_STATIC_DEMO || !!alarm?.running}
                      onClick={() => runAlarm("off")}
                    >
                      Disable
                    </button>
                    {alarm?.error && <span className="sub" style={{ color: "var(--red, #e5534b)" }}>{alarm.error}</span>}
                  </div>
                  <MethodNote
                    method={`${life.sleep_coach.method} ${life.respiratory_rate.method}`}
                    disclaimer={life.sleep_coach.disclaimer}
                  />
                </div>
              </div>
            )}

            {life && tab === "longevity" && (
              <div className="life-grid">
                {/* VO2 Max */}
                <div className="life-card">
                  <div className="life-card-head">
                    <h3>VO2 Max (est.)</h3>
                    {life.vo2_max.category && <span className="mono life-pill">{life.vo2_max.category.label}</span>}
                  </div>
                  {life.vo2_max.available ? (
                    <>
                      <div className="life-big mono">
                        {life.vo2_max.value}<small>mL/kg/min</small>
                      </div>
                      <div className="sub mono">
                        {life.vo2_max.delta_30d !== null && life.vo2_max.delta_30d !== undefined
                          ? `${life.vo2_max.delta_30d >= 0 ? "+" : ""}${life.vo2_max.delta_30d} vs 30d · `
                          : ""}
                        {life.vo2_max.nes_2011 !== null && `HUNT ${life.vo2_max.nes_2011} · `}
                        {life.vo2_max.uth_2004 !== null && `Uth ${life.vo2_max.uth_2004}`}
                      </div>
                      <Vo2Sparkline series={life.vo2_max.series} />
                    </>
                  ) : (
                    <p className="life-note">{life.vo2_max.reason}</p>
                  )}
                  <MethodNote method={life.vo2_max.method_note} disclaimer={life.vo2_max.disclaimer} />
                </div>

                {/* Healthspan: Offbeat Age & Pace of Aging */}
                <div className="life-card">
                  <div className="life-card-head">
                    <h3>Offbeat Age &amp; Pace of Aging</h3>
                    {life.healthspan.pace_of_aging !== null && life.healthspan.pace_of_aging !== undefined && (
                      <span className="mono life-pill">Pace {life.healthspan.pace_of_aging.toFixed(2)}×</span>
                    )}
                  </div>
                  {life.healthspan.available ? (
                    <>
                      <div className="life-big mono">
                        {life.healthspan.offbeat_age !== null && life.healthspan.offbeat_age !== undefined ? (
                          <>{life.healthspan.offbeat_age}<small>yrs</small></>
                        ) : (
                          <>{(life.healthspan.age_offset_years ?? 0) > 0 ? "+" : ""}{life.healthspan.age_offset_years}<small>yr offset</small></>
                        )}
                      </div>
                      <div className="sub mono">
                        {life.healthspan.chronological_age !== null && life.healthspan.chronological_age !== undefined
                          ? `Chronological ${life.healthspan.chronological_age} · offset ${(life.healthspan.age_offset_years ?? 0) >= 0 ? "+" : ""}${life.healthspan.age_offset_years} yr`
                          : life.healthspan.profile_hint}
                      </div>
                      {life.healthspan.pace_note && <p className="life-note">{life.healthspan.pace_note}</p>}
                    </>
                  ) : (
                    <p className="life-note">{life.healthspan.reason}</p>
                  )}
                  <MethodNote method={life.healthspan.combining_rule} disclaimer={life.healthspan.disclaimer} />
                </div>

                {/* Healthspan factor breakdown */}
                {life.healthspan.available && life.healthspan.factors && (
                  <div className="life-card life-wide">
                    <div className="life-card-head">
                      <h3>Healthspan Factors ({life.healthspan.factors_used}/{life.healthspan.factors_possible})</h3>
                    </div>
                    <div className="table-wrap">
                      <table className="list">
                        <thead>
                          <tr>
                            <th>Input</th>
                            <th className="num">Current</th>
                            <th>Reference</th>
                            <th className="num">Offset</th>
                            <th>Published source</th>
                          </tr>
                        </thead>
                        <tbody>
                          {life.healthspan.factors.map((f) => (
                            <tr key={f.key}>
                              <td>{f.label}</td>
                              <td className="num">{f.value} {f.unit}</td>
                              <td className="mono">{f.target}</td>
                              <td className={`num ${f.years_impact <= 0 ? "up" : "down"}`}>
                                {f.years_impact > 0 ? "+" : ""}{f.years_impact.toFixed(2)} yr
                              </td>
                              <td className="src">{f.citation}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            )}

            {life && tab === "activity" && (
              <div className="life-grid">
                {/* Stress Monitor */}
                <div className="life-card life-wide">
                  <div className="life-card-head">
                    <h3>Stress Monitor (0-3 scale)</h3>
                    {life.stress.available && (
                      <span className="mono life-pill">
                        avg {life.stress.avg_score} · peak {life.stress.peak_score}
                      </span>
                    )}
                  </div>
                  <StressChart points={life.stress.points} />
                  {life.stress.available && (
                    <div className="sub mono">
                      Low {life.stress.low_min}m · Medium {life.stress.medium_min}m · High {life.stress.high_min}m · Activity excluded {life.stress.activity_min}m
                    </div>
                  )}
                  <MethodNote method={life.stress.method} disclaimer={life.stress.disclaimer} />
                </div>

                {/* Workouts */}
                <div className="life-card life-wide">
                  <div className="life-card-head">
                    <h3>Workouts ({life.workouts.length})</h3>
                    <span className="sub mono">Auto-detected from HR + motion &amp; WHOOP import</span>
                  </div>
                  <UndoDismiss
                    item={dismissedW}
                    onUndo={async () => {
                      if (!dismissedW) return;
                      await api.workoutFeedback({ action: "restore", workout_id: dismissedW.id });
                      setDismissedW(null);
                      onChanged();
                    }}
                    onClose={() => setDismissedW(null)}
                  />
                  {life.workouts.length === 0 ? (
                    <p className="life-empty">No workouts detected or imported in this window.</p>
                  ) : (
                    <div className="table-wrap">
                      <table className="list">
                        <thead>
                          <tr>
                            <th>Date</th>
                            <th>Time</th>
                            <th>Activity</th>
                            <th className="num">Dur</th>
                            <th className="num">Avg / Max HR</th>
                            <th className="num">Strain</th>
                            <th className="num">Kcal</th>
                            <th>Edit</th>
                          </tr>
                        </thead>
                        <tbody>
                          {life.workouts.map((w) => (
                            <tr key={w.id}>
                              <td className="t">{w.date}</td>
                              <td className="t">{w.start ?? "-"}-{w.end ?? "-"}</td>
                              <td>
                                {editingWid === w.id ? (
                                  <span className="life-edit-inline">
                                    <input
                                      type="text"
                                      autoFocus
                                      value={editLabel}
                                      onChange={(e) => setEditLabel(e.target.value)}
                                      onKeyDown={(e) => {
                                        if (e.key === "Enter") {
                                          e.preventDefault();
                                          handleSaveWorkoutLabel(w.id);
                                        } else if (e.key === "Escape") {
                                          e.preventDefault();
                                          setEditingWid(null);
                                        }
                                      }}
                                      aria-label="Workout label"
                                    />
                                    <button type="button" className="life-btn-sm" onClick={() => handleSaveWorkoutLabel(w.id)}>Save</button>
                                    <button type="button" className="life-btn-sm" onClick={() => setEditingWid(null)}>Cancel</button>
                                  </span>
                                ) : (
                                  <span>{w.label}</span>
                                )}
                              </td>
                              <td className="num">{w.duration_min}m</td>
                              <td className="num">{w.avg_hr ?? "-"} / {w.max_hr ?? "-"}</td>
                              <td className="num">{w.strain ?? "-"}</td>
                              <td className="num">{w.calories_kcal ?? "-"}</td>
                              <td style={{ display: "flex", gap: 6 }}>
                                <button
                                  type="button"
                                  className="life-btn-sm"
                                  disabled={demo && !IS_STATIC_DEMO}
                                  onClick={() => { setEditingWid(w.id); setEditLabel(w.label); }}
                                >
                                  Rename
                                </button>
                                {w.source === "strap" && w.strava_uploaded && (
                                  w.strava_activity_id ? (
                                    <a className="life-btn-sm" href={`https://www.strava.com/activities/${w.strava_activity_id}`}
                                      target="_blank" rel="noreferrer">
                                      Sent
                                    </a>
                                  ) : (
                                    <span className="life-btn-sm">Sent</span>
                                  )
                                )}
                                {w.source === "strap" && !w.strava_uploaded && stravaConnected && (
                                  <button
                                    type="button"
                                    className="life-btn-sm"
                                    disabled={uploadingWid === w.id || (demo && !IS_STATIC_DEMO)}
                                    onClick={() => handleSendToStrava(w.id)}
                                  >
                                    {uploadingWid === w.id ? "Sending…" : "Send to Strava"}
                                  </button>
                                )}
                                {w.source === "strap" && (
                                  <button
                                    type="button"
                                    className="life-btn-sm"
                                    disabled={demo && !IS_STATIC_DEMO}
                                    onClick={async () => {
                                      await api.workoutFeedback({ action: "dismiss", workout_id: w.id });
                                      setDismissedW({ id: w.id, label: w.label, start: w.start ?? null, end: w.end ?? null, date: w.date });
                                      onChanged();
                                    }}
                                  >
                                    Dismiss
                                  </button>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>
            )}

            {life && tab === "journal" && (
              <div className="life-grid">
                <div className="life-card life-wide">
                  <div className="life-card-head">
                    <h3>Daily Journal · {life.date}</h3>
                    {demo && (
                      <span className="sub mono">
                        {IS_STATIC_DEMO ? "Demo · changes aren't saved" : "Editing disabled in demo mode"}
                      </span>
                    )}
                  </div>
                  <div className="life-habits">
                    {life.journal.impact.catalog.map((b) => {
                      const val = todayEntries.get(b.key);
                      return (
                        <div key={b.key} className="life-habit">
                          <span>{b.label}</span>
                          <div className="life-habit-btns">
                            <button
                              type="button"
                              disabled={demo && !IS_STATIC_DEMO}
                              className={`life-btn-sm ${val === true ? "is-yes" : ""}`}
                              onClick={() => handleJournal(b.key, true)}
                            >
                              Yes
                            </button>
                            <button
                              type="button"
                              disabled={demo && !IS_STATIC_DEMO}
                              className={`life-btn-sm ${val === false ? "is-no" : ""}`}
                              onClick={() => handleJournal(b.key, false)}
                            >
                              No
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                  <form
                    className="life-custom-habit"
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (!customHabit.trim()) return;
                      handleJournal(customHabit.trim(), true);
                      setCustomHabit("");
                    }}
                  >
                    <input
                      type="text"
                      placeholder="Log custom behavior (e.g. creatine, stretching)…"
                      value={customHabit}
                      onChange={(e) => setCustomHabit(e.target.value)}
                      disabled={demo && !IS_STATIC_DEMO}
                    />
                    <button type="submit" className="life-btn-sm" disabled={(demo && !IS_STATIC_DEMO) || !customHabit.trim()}>
                      Log Yes
                    </button>
                  </form>
                </div>

                <div className="life-card life-wide">
                  <div className="life-card-head">
                    <h3>Estimated Behavior Impact</h3>
                    <span className="sub mono">Next-day regression with 95% CI</span>
                  </div>
                  {life.journal.impact.behaviors.length === 0 ? (
                    <p className="life-empty">Log behaviors daily to see their estimated effect on recovery, HRV, and sleep.</p>
                  ) : (
                    <div className="table-wrap">
                      <table className="list">
                        <thead>
                          <tr>
                            <th>Behavior</th>
                            <th className="num">Yes / No</th>
                            <th className="num">Recovery</th>
                            <th className="num">HRV</th>
                            <th className="num">Sleep</th>
                          </tr>
                        </thead>
                        <tbody>
                          {life.journal.impact.behaviors.map((b) => {
                            const fmtO = (key: string) => {
                              const o = b.outcomes[key];
                              if (!o || o.status !== "ok" || o.effect === null) return "needs more data";
                              return `${o.effect > 0 ? "+" : ""}${o.effect}${o.unit} [${o.ci_low}, ${o.ci_high}]${o.significant ? "*" : ""}`;
                            };
                            return (
                              <tr key={b.behavior}>
                                <td>{b.label}</td>
                                <td className="num">{b.n_yes} / {b.n_no}</td>
                                <td className="num">{fmtO("recovery")}</td>
                                <td className="num">{fmtO("hrv_ms")}</td>
                                <td className="num">{fmtO("asleep_h")}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                  <MethodNote method={life.journal.impact.method} disclaimer={life.journal.impact.disclaimer} />
                </div>
              </div>
            )}

            {life && tab === "reports" && (
              <div className="life-grid">
                <div className="life-card life-wide">
                  <div className="life-card-head">
                    <div>
                      <h3>{repPeriod === "weekly" ? "Weekly" : "Monthly"} Performance Report</h3>
                      <div className="sub mono">
                        {life.reports[repPeriod].start_date} - {life.reports[repPeriod].end_date}
                        {" · "}
                        Green {life.reports[repPeriod].recovery_zones.green} / Yellow {life.reports[repPeriod].recovery_zones.yellow} / Red {life.reports[repPeriod].recovery_zones.red}
                      </div>
                    </div>
                    <div className="segmented" role="radiogroup" aria-label="Report period">
                      <button type="button" role="radio" aria-checked={repPeriod === "weekly"} onClick={() => setRepPeriod("weekly")}>Weekly</button>
                      <button type="button" role="radio" aria-checked={repPeriod === "monthly"} onClick={() => setRepPeriod("monthly")}>Monthly</button>
                    </div>
                  </div>
                  <PeriodTable report={life.reports[repPeriod]} />
                  <MethodNote method={life.reports[repPeriod].method} disclaimer={life.reports[repPeriod].disclaimer} />
                </div>
              </div>
            )}

            {life && tab === "profile" && (
              <div className="life-grid">
                <form className="life-card life-wide" onSubmit={handleSaveProfile}>
                  <div className="life-card-head">
                    <h3>Your Profile (local SQLite only)</h3>
                    {demo && <span className="sub mono">Editing disabled in demo mode</span>}
                  </div>
                  <div className="life-form-grid">
                    <label>
                      <span>Birth year</span>
                      <input type="number" min={1900} max={2016} value={String(form.birth_year ?? "")}
                        onChange={(e) => setForm({ ...form, birth_year: e.target.value })} disabled={demo} />
                    </label>
                    <label>
                      <span>Sex</span>
                      <select value={String(form.sex ?? "")}
                        onChange={(e) => setForm({ ...form, sex: e.target.value })} disabled={demo}>
                        <option value="">Prefer not to set</option>
                        <option value="female">Female</option>
                        <option value="male">Male</option>
                        <option value="other">Other</option>
                      </select>
                    </label>
                    <label>
                      <span>Height (cm)</span>
                      <input type="number" step="0.5" min={100} max={250} value={String(form.height_cm ?? "")}
                        onChange={(e) => setForm({ ...form, height_cm: e.target.value })} disabled={demo} />
                    </label>
                    <label>
                      <span>Weight (kg)</span>
                      <input type="number" step="0.5" min={30} max={250} value={String(form.weight_kg ?? "")}
                        onChange={(e) => setForm({ ...form, weight_kg: e.target.value })} disabled={demo} />
                    </label>
                    <label>
                      <span>Max HR override (bpm)</span>
                      <input type="number" min={120} max={230} placeholder="Auto" value={String(form.max_hr ?? "")}
                        onChange={(e) => setForm({ ...form, max_hr: e.target.value })} disabled={demo} />
                    </label>
                    <label>
                      <span>Sleep baseline (h)</span>
                      <input type="number" step="0.1" min={5} max={11} placeholder="8.0" value={String(form.sleep_baseline_h ?? "")}
                        onChange={(e) => setForm({ ...form, sleep_baseline_h: e.target.value })} disabled={demo} />
                    </label>
                    <label>
                      <span>Default wake time</span>
                      <input type="time" value={String(form.wake_time ?? "")}
                        onChange={(e) => setForm({ ...form, wake_time: e.target.value })} disabled={demo} />
                    </label>
                    <label className="life-checkbox">
                      <input type="checkbox" checked={Boolean(form.cycle_tracking)}
                        onChange={(e) => setForm({ ...form, cycle_tracking: e.target.checked })} disabled={demo} />
                      <span>Enable Cycle Insights (opt-in)</span>
                    </label>
                  </div>
                  <div className="life-form-foot">
                    <span className="sub mono">
                      {life.profile.bmi !== null ? `BMI ${life.profile.bmi} · ` : ""}
                      {life.profile.bmr_kcal !== null ? `BMR ${life.profile.bmr_kcal} kcal/day` : "All fields optional; nothing leaves your Mac."}
                    </span>
                    <button type="submit" className="pill pill-dark life-save-btn" disabled={demo}>Save profile</button>
                  </div>
                </form>

                {/* Opt-in Cycle Insights */}
                <div className="life-card life-wide">
                  <div className="life-card-head">
                    <h3>Cycle Insights (opt-in)</h3>
                    {life.cycle.available && life.cycle.phase && (
                      <span className="mono life-pill">Day {life.cycle.cycle_day} · {life.cycle.phase}</span>
                    )}
                  </div>
                  {!life.cycle.enabled ? (
                    <p className="life-note">{life.cycle.reason}</p>
                  ) : !life.cycle.available ? (
                    <p className="life-note">{life.cycle.reason}</p>
                  ) : (
                    <>
                      <p className="life-note">{life.cycle.phase_note}</p>
                      <div className="sub mono">
                        Last period: {life.cycle.last_period_start} · Avg length: {life.cycle.avg_cycle_length}d · Predicted next: {life.cycle.predicted_next_period}
                        {life.cycle.temp_shift_date ? ` · Temp shift: ${life.cycle.temp_shift_date}` : ""}
                      </div>
                    </>
                  )}
                  {life.cycle.enabled && (
                    <form className="life-custom-habit" onSubmit={handleLogPeriod}>
                      <input
                        type="date"
                        value={periodDate}
                        onChange={(e) => setPeriodDate(e.target.value)}
                        aria-label="Period start date"
                        disabled={demo}
                      />
                      <button type="submit" className="life-btn-sm" disabled={demo || !periodDate}>
                        Log period start
                      </button>
                    </form>
                  )}
                  <MethodNote method={life.cycle.method} disclaimer={life.cycle.disclaimer} />
                </div>
              </div>
            )}
          </div>
        </Window>
      </div>
    </section>
  );
}
