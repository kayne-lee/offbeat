import { useEffect, useState, type ReactNode } from "react";
import { api, type Day, type DetectedActivity, type NormalDay, type NormalMetric, type RecoveryModelInfo, type Summary } from "../api";
import { fmtH, fmtLong, fmtNum, hasData, hm, isNum, zone, ZONE_NAME, type Zone } from "../format";
import { useDayMinutes, useStages } from "../hooks";
import { exportShareCard } from "../shareCard";
import { HeartRateChart } from "./HeartRateChart";
import { SleepStagesChart } from "./SleepStagesChart";
import { UndoDismiss, type DismissedWorkout } from "./UndoDismiss";
import { Chevron, Panel } from "./Panel";

/** Single-metric arrow threshold in MAD spreads (stricter than 2.0 to avoid noisy day-to-day arrows). */
const ARROW_Z = 2.5;

function NormalArrow({ m, unit = "", digits = 1 }: { m?: NormalMetric; unit?: string; digits?: number }) {
  if (!m || !isNum(m.z) || Math.abs(m.z) < ARROW_Z) return null;
  const up = m.z > 0;
  const base = isNum(m.baseline) ? `${fmtNum(m.baseline, digits)}${unit}` : "your normal";
  const tip = `${up ? "Higher" : "Lower"} than your 28-day normal (${base}; ${Math.abs(m.z).toFixed(1)}× typical spread)`;
  return (
    <span className={`normal-arrow ${up ? "is-up" : "is-down"}`} title={tip} aria-label={tip}>
      {up ? "↑" : "↓"}
    </span>
  );
}

function Ring({ label, value, max, text, sub, subTitle, color, badge }: {
  label: string;
  value: number | null | undefined;
  max: number;
  text: string;
  sub?: string;
  subTitle?: string;
  color: string;
  badge?: ReactNode;
}) {
  const fraction = isNum(value) ? Math.min(Math.max(value / max, 0), 1) : null;
  return (
    <div className="ring-stat">
      <div className="ring" role="img" aria-label={`${label}: ${text}${sub ? `, ${sub}` : ""}`}>
        <svg viewBox="0 0 100 100" aria-hidden="true">
          <circle className="ring-track" cx="50" cy="50" r="44" />
          {fraction !== null && (
            <circle className="ring-value" cx="50" cy="50" r="44" pathLength={1}
              stroke={color} strokeDasharray={`${fraction} 1`} transform="rotate(-90 50 50)" />
          )}
        </svg>
        <span className="ring-number">{text}</span>
      </div>
      <div className="label">{label}{badge}</div>
      <div className="sub mono" title={subTitle}>{sub || " "}</div>
    </div>
  );
}

function Mini({ label, value, unit, badge }: { label: string; value: string; unit?: string; badge?: ReactNode }) {
  return (
    <div className="mini">
      <div className="label">{label}{badge}</div>
      <div className="v">{value}{value !== "-" && unit && <small>{unit}</small>}</div>
    </div>
  );
}

const avg = (v: number | null | undefined, unit: string, digits = 0) => (isNum(v) ? `avg ${fmtNum(v, digits)}${unit}` : "");

function recoverySub(d: Partial<Day>, z: Zone | null, rm: RecoveryModelInfo | null): { text: string; title?: string } {
  if (!z) return { text: d.source === "whoop" ? "" : "needs ~a week of nights" };
  const base = ZONE_NAME[z];
  if (d.recovery_model === "personal") {
    const mae = isNum(rm?.val_mae_personal) && isNum(rm?.val_mae_default)
      ? `Personal recovery model (held-out MAE ${rm!.val_mae_personal!.toFixed(1)} vs default ${rm!.val_mae_default!.toFixed(1)} pts)`
      : "Personal recovery model fitted to your WHOOP export";
    return { text: `${base} · personal`, title: mae };
  }
  if (d.recovery_model === "default") {
    const tip = rm?.reason ? `Default recovery formula (${rm.reason}). Run 'offbeat calibrate' after importing a WHOOP export.` : "Default recovery formula";
    return { text: `${base} · default`, title: tip };
  }
  return { text: base };
}

export function Today({ summary, day, normal, recoveryModel, onStep, reloadKey }: {
  summary: Summary;
  day: Day | undefined;
  normal: NormalDay | undefined;
  recoveryModel: RecoveryModelInfo | null;
  onStep: (dir: -1 | 1) => void;
  reloadKey: number;
}) {
  const rows = summary.days;
  const i = day ? rows.findIndex((r) => r.date === day.date) : -1;
  const b = summary.baseline;
  const d: Partial<Day> = day ?? {};
  const z = zone(d.recovery);
  const sl = hm(d.asleep_h);
  const sleepPerf = isNum(d.sleep_perf)
    ? d.sleep_perf
    : isNum(d.asleep_h) && isNum(d.sleep_need_h) && d.sleep_need_h > 0
      ? Math.min(100, (d.asleep_h / d.sleep_need_h) * 100)
      : null;
  const m = normal?.metrics ?? {};
  const rec = recoverySub(d, z, recoveryModel);
  const { activities, sportCatalog, refresh: refreshDay } = useDayMinutes(day?.date ?? null, reloadKey);
  const shouldFetchStages = !!day && (summary.demo || day.source === "strap");
  const { stages } = useStages(shouldFetchStages ? day!.date : null, reloadKey);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [dismissed, setDismissed] = useState<DismissedWorkout | null>(null);
  const [undoBusy, setUndoBusy] = useState(false);
  const [stravaConnected, setStravaConnected] = useState(false);
  const [stravaError, setStravaError] = useState<string | null>(null);
  const [shareState, setShareState] = useState<"idle" | "saving" | "saved">("idle");

  useEffect(() => {
    if (summary.demo) return;
    api.stravaStatus().then((s) => setStravaConnected(s.connected), () => setStravaConnected(false));
  }, [summary.demo, reloadKey]);

  const sendToStrava = async (act: DetectedActivity) => {
    if (summary.demo) return;
    setBusyId(act.id);
    setStravaError(null);
    try {
      const res = await api.stravaUpload(act.id);
      if (res.error) throw new Error(res.error);
      refreshDay();
    } catch (e) {
      setStravaError((e as Error).message);
    } finally {
      setBusyId(null);
    }
  };

  const handleShareCard = async () => {
    if (!day || shareState === "saving") return;
    setShareState("saving");
    try {
      await exportShareCard(day, stages);
      setShareState("saved");
      setTimeout(() => setShareState("idle"), 2000);
    } catch {
      setShareState("idle");
    }
  };

  const undoDismiss = async () => {
    if (!dismissed) return;
    setUndoBusy(true);
    try {
      await api.workoutFeedback({ action: "restore", workout_id: dismissed.id });
      setDismissed(null);
      refreshDay();
    } finally {
      setUndoBusy(false);
    }
  };

  const sendFeedback = async (
    act: DetectedActivity,
    action: "confirm" | "relabel" | "dismiss",
    label?: string,
  ) => {
    if (summary.demo) return;
    setBusyId(act.id);
    try {
      await api.workoutFeedback({
        action,
        workout_id: act.id,
        label: label ?? act.label,
        start_ts: act.start_ts,
        end_ts: act.end_ts,
        features: act.features ?? null,
      });
      setDismissed(action === "dismiss" ? { id: act.id, label: act.label, start: act.start, end: act.end } : null);
      refreshDay();
    } finally {
      setBusyId(null);
    }
  };

  const nav = (
    <div className="day-nav">
      <button className="icon-btn" type="button" aria-label="Previous day" disabled={i <= 0} onClick={() => onStep(-1)}>
        <Chevron dir="left" />
      </button>
      <button className="icon-btn" type="button" aria-label="Next day" disabled={i < 0 || i >= rows.length - 1}
        onClick={() => onStep(1)}>
        <Chevron dir="right" />
      </button>
    </div>
  );

  const sourceTag = day?.source === "whoop"
    ? <span className="source-tag mono" title="WHOOP's own scores, from your imported export">from WHOOP export</span>
    : day?.source === "strap"
      ? <span className="source-tag mono" title="Computed on this Mac from the strap's records">from strap</span>
      : null;

  const right = (day && hasData(day)) || sourceTag ? (
    <div className="today-head-right">
      {day && hasData(day) && (
        <button
          type="button"
          className="share-btn mono"
          onClick={handleShareCard}
          disabled={shareState === "saving"}
          title="Download a privacy-safe PNG summary card"
        >
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M8 2v8M5 5l3-3 3 3M3 10.5V13a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-2.5" />
          </svg>
          {shareState === "saving" ? "Saving…" : shareState === "saved" ? "Saved" : "Share card"}
        </button>
      )}
      {sourceTag}
    </div>
  ) : undefined;

  return (
    <Panel title={day ? fmtLong(day.date) : "Today"} left={nav} right={right} className="today-panel">
      <div className="panel-body">
          {normal && normal.flags.length > 0 && (
            <div className="normal-banner" role="status">
              <span className="normal-banner-tag mono">Body strain</span>
              <span>{normal.flags.map((f) => f.text).join(" ")} Observations against your 28-day normal, not a medical diagnosis.</span>
            </div>
          )}
          <div className="score-rings">
            <div className="score-rings-grid">
            <Ring label="Sleep" value={sleepPerf} max={100}
              text={isNum(sleepPerf) ? `${Math.round(sleepPerf)}%` : "-"}
              sub={sl ? `${sl[0]}h ${String(sl[1]).padStart(2, "0")}m` : ""}
              subTitle={d.sleep_start ? `${d.sleep_start}-${d.sleep_end}` : undefined}
              color="var(--ring-sleep)"
              badge={<NormalArrow m={m.asleep_h} unit=" h" digits={1} />} />
            <Ring label="Recovery" value={d.recovery} max={100}
              text={isNum(d.recovery) ? `${Math.round(d.recovery)}%` : "-"}
              sub={rec.text} subTitle={rec.title}
              color={z ? `var(--${z})` : "var(--muted)"} />
            <Ring label="Strain" value={d.strain} max={21}
              text={fmtNum(d.strain, 1)} sub={avg(b.strain, "", 1)}
              color="var(--accent)"
              badge={<NormalArrow m={m.strain} digits={1} />} />
            </div>
          </div>
          <div className="stats-minor">
            <Mini label="HRV" value={isNum(d.hrv_ms) ? fmtNum(d.hrv_ms) : "-"} unit="ms"
              badge={<NormalArrow m={m.hrv_ms} unit=" ms" digits={0} />} />
            <Mini label="Resting HR" value={fmtNum(d.resting_hr)} unit="bpm"
              badge={<NormalArrow m={m.resting_hr} unit=" bpm" digits={1} />} />
            <Mini label="Sleep need" value={isNum(d.sleep_need_h) ? fmtH(d.sleep_need_h) : "-"} />
            <Mini label="Steps" value={d.source === "whoop" ? "-" : fmtNum(d.steps)}
              badge={d.source === "whoop" ? undefined : <NormalArrow m={m.steps} digits={0} />} />
            <Mini label="Skin temp" value={fmtNum(d.skin_temp_c, 1)} unit="°C"
              badge={<NormalArrow m={m.skin_temp_c} unit=" °C" digits={1} />} />
            <Mini label="SpO₂" value={fmtNum(d.spo2_pct)} unit="%"
              badge={<NormalArrow m={m.spo2_pct} unit="%" digits={1} />} />
          </div>
          <div className="chart-block">
            <div className="chart-head">
              <span className="label">Heart rate</span>
              <span className="legend mono">
                <i className="swatch swatch-sleep" />asleep
                {activities.length > 0 && <><i className="swatch swatch-activity" style={{ marginLeft: 10 }} />activity</>}
              </span>
            </div>
            <HeartRateChart date={day?.date ?? null} reloadKey={reloadKey} imported={day?.source === "whoop"} activities={activities} />
            <UndoDismiss item={dismissed} busy={undoBusy} onUndo={undoDismiss} onClose={() => setDismissed(null)} />
            {stravaError && <p className="error-text small" role="alert">{stravaError}</p>}
            {activities.length > 0 && (
              <div className="today-activities">
                {activities.map((a) => {
                  const confirmed = a.feedback_status === "confirmed";
                  const alts = (a.candidates ?? []).filter((c) => c.sport !== a.label).slice(0, 2);
                  return (
                    <div key={a.id} className="activity-card">
                      <div className="activity-meta">
                        <div className="activity-title">
                          <span>{a.label}</span>
                          <span className="mono activity-sub">
                            {a.start}-{a.end} · {a.duration_min}m · avg {a.avg_hr ?? "-"} bpm
                            {isNum(a.strain) ? ` · strain ${a.strain.toFixed(1)}` : ""}
                          </span>
                        </div>
                        {a.reason && <div className="activity-sub">{a.reason}</div>}
                      </div>
                      {!summary.demo && (
                        <div className="activity-actions">
                          {!confirmed && (
                            <button type="button" className="activity-pill is-primary" disabled={busyId === a.id}
                              onClick={() => sendFeedback(a, "confirm")}>
                              Confirm
                            </button>
                          )}
                          {alts.map((c) => (
                            <button key={c.sport} type="button" className="activity-pill" disabled={busyId === a.id}
                              onClick={() => sendFeedback(a, "relabel", c.sport)}>
                              {c.sport}
                            </button>
                          ))}
                          {sportCatalog.length > 0 && (
                            <select className="activity-select" aria-label={`Change sport for ${a.label}`}
                              value={sportCatalog.includes(a.label) ? a.label : ""}
                              disabled={busyId === a.id}
                              onChange={(ev) => ev.target.value && sendFeedback(a, "relabel", ev.target.value)}>
                              <option value="" disabled>Switch sport…</option>
                              {sportCatalog.map((s) => <option key={s} value={s}>{s}</option>)}
                            </select>
                          )}
                          {a.source === "strap" && a.strava_uploaded && (
                            a.strava_activity_id ? (
                              <a className="activity-pill" href={`https://www.strava.com/activities/${a.strava_activity_id}`}
                                target="_blank" rel="noreferrer">
                                Sent to Strava
                              </a>
                            ) : (
                              <span className="activity-pill">Sent to Strava</span>
                            )
                          )}
                          {a.source === "strap" && !a.strava_uploaded && stravaConnected && (
                            <button type="button" className="activity-pill" disabled={busyId === a.id}
                              onClick={() => sendToStrava(a)}>
                              Send to Strava
                            </button>
                          )}
                          <button type="button" className="activity-pill" disabled={busyId === a.id}
                            onClick={() => sendFeedback(a, "dismiss")} title="Hide false positive">
                            Dismiss
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        <SleepStagesChart day={day} reloadKey={reloadKey} demo={summary.demo} stages={stages} />
      </div>
    </Panel>
  );
}
