import type { ReactNode } from "react";
import type { Day, NormalDay, NormalMetric, RecoveryModelInfo, Summary } from "../api";
import { fmtH, fmtLong, fmtNum, hm, isNum, zone, ZONE_NAME, type Zone } from "../format";
import { HeartRateChart } from "./HeartRateChart";
import { SleepStagesChart } from "./SleepStagesChart";
import { Chevron, Window } from "./Window";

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

function Stat({ label, value, sub, subTitle, dot, badge }: {
  label: string;
  value: ReactNode;
  sub?: string;
  subTitle?: string;
  dot?: Zone | null;
  badge?: ReactNode;
}) {
  return (
    <div className="stat">
      <div className="label">{dot && <i className={`zone-dot zone-${dot}`} />}{label}{badge}</div>
      <div className="value">{value}</div>
      <div className="sub mono" title={subTitle}>{sub || " "}</div>
    </div>
  );
}

function Mini({ label, value, unit, badge }: { label: string; value: string; unit?: string; badge?: ReactNode }) {
  return (
    <div className="mini">
      <div className="label">{label}{badge}</div>
      <div className="v">{value}{value !== "–" && unit && <small>{unit}</small>}</div>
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
  const m = normal?.metrics ?? {};
  const rec = recoverySub(d, z, recoveryModel);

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

  return (
    <div className="backdrop backdrop-sky">
      <Window title={day ? fmtLong(day.date) : "Today"} left={nav}
        right={day?.source === "whoop"
          ? <span className="source-tag mono" title="WHOOP's own scores, from your imported export">from WHOOP export</span>
          : day?.source === "strap" ? <span className="source-tag mono" title="Computed on this Mac from the strap's records">from strap</span> : undefined}>
        <div className="window-body">
          {normal && normal.flags.length > 0 && (
            <div className="normal-banner" role="status">
              <span className="normal-banner-tag mono">Body strain</span>
              <span>{normal.flags.map((f) => f.text).join(" ")} Observations against your 28-day normal — not a medical diagnosis.</span>
            </div>
          )}
          <div className="stats-main">
            <Stat label="Recovery" dot={z}
              value={isNum(d.recovery) ? <>{d.recovery}<small>%</small></> : "–"}
              sub={rec.text} subTitle={rec.title} />
            <Stat label="Strain" value={fmtNum(d.strain, 1)} sub={avg(b.strain, "", 1)}
              badge={<NormalArrow m={m.strain} digits={1} />} />
            <Stat label="Sleep"
              value={sl ? <>{sl[0]}<small>h</small> {String(sl[1]).padStart(2, "0")}<small>m</small></> : "–"}
              sub={d.sleep_start ? `${d.sleep_start}–${d.sleep_end}${isNum(d.sleep_perf) ? ` · ${d.sleep_perf}% of need` : ""}` : ""}
              badge={<NormalArrow m={m.asleep_h} unit=" h" digits={1} />} />
            <Stat label="HRV" value={isNum(d.hrv_ms) ? <>{fmtNum(d.hrv_ms)}<small>ms</small></> : "–"}
              sub={avg(b.hrv_ms, " ms")}
              badge={<NormalArrow m={m.hrv_ms} unit=" ms" digits={0} />} />
          </div>
          <div className="stats-minor">
            <Mini label="Resting HR" value={fmtNum(d.resting_hr)} unit="bpm"
              badge={<NormalArrow m={m.resting_hr} unit=" bpm" digits={1} />} />
            <Mini label="Sleep need" value={isNum(d.sleep_need_h) ? fmtH(d.sleep_need_h) : "–"} />
            <Mini label="Steps" value={d.source === "whoop" ? "–" : fmtNum(d.steps)}
              badge={d.source === "whoop" ? undefined : <NormalArrow m={m.steps} digits={0} />} />
            <Mini label="Max HR" value={fmtNum(d.max_hr)} unit="bpm" />
            <Mini label="Skin temp" value={fmtNum(d.skin_temp_c, 1)} unit="°C"
              badge={<NormalArrow m={m.skin_temp_c} unit=" °C" digits={1} />} />
            <Mini label="SpO₂" value={fmtNum(d.spo2_pct)} unit="%"
              badge={<NormalArrow m={m.spo2_pct} unit="%" digits={1} />} />
          </div>
          <div className="chart-block">
            <div className="chart-head">
              <span className="label">Heart rate</span>
              <span className="legend mono"><i className="swatch swatch-sleep" />asleep</span>
            </div>
            <HeartRateChart date={day?.date ?? null} reloadKey={reloadKey} imported={day?.source === "whoop"} />
          </div>
          <SleepStagesChart day={day} reloadKey={reloadKey} demo={summary.demo} />
        </div>
      </Window>
    </div>
  );
}
