import type { ReactNode } from "react";
import type { Day, Summary } from "../api";
import { fmtH, fmtLong, fmtNum, hm, isNum, zone, ZONE_NAME, type Zone } from "../format";
import { HeartRateChart } from "./HeartRateChart";
import { Chevron, Window } from "./Window";

function Stat({ label, value, sub, dot }: { label: string; value: ReactNode; sub?: string; dot?: Zone | null }) {
  return (
    <div className="stat">
      <div className="label">{dot && <i className={`zone-dot zone-${dot}`} />}{label}</div>
      <div className="value">{value}</div>
      <div className="sub mono">{sub || " "}</div>
    </div>
  );
}

function Mini({ label, value, unit }: { label: string; value: string; unit?: string }) {
  return (
    <div className="mini">
      <div className="label">{label}</div>
      <div className="v">{value}{value !== "–" && unit && <small>{unit}</small>}</div>
    </div>
  );
}

const avg = (v: number | null | undefined, unit: string, digits = 0) => (isNum(v) ? `avg ${fmtNum(v, digits)}${unit}` : "");

export function Today({ summary, day, onStep, reloadKey }: {
  summary: Summary;
  day: Day | undefined;
  onStep: (dir: -1 | 1) => void;
  reloadKey: number;
}) {
  const rows = summary.days;
  const i = day ? rows.findIndex((r) => r.date === day.date) : -1;
  const b = summary.baseline;
  const d: Partial<Day> = day ?? {};
  const z = zone(d.recovery);
  const sl = hm(d.asleep_h);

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
          <div className="stats-main">
            <Stat label="Recovery" dot={z}
              value={isNum(d.recovery) ? <>{d.recovery}<small>%</small></> : "–"}
              sub={z ? ZONE_NAME[z] : d.source === "whoop" ? "" : "needs ~a week of nights"} />
            <Stat label="Strain" value={fmtNum(d.strain, 1)} sub={avg(b.strain, "", 1)} />
            <Stat label="Sleep"
              value={sl ? <>{sl[0]}<small>h</small> {String(sl[1]).padStart(2, "0")}<small>m</small></> : "–"}
              sub={d.sleep_start ? `${d.sleep_start}–${d.sleep_end}${isNum(d.sleep_perf) ? ` · ${d.sleep_perf}% of need` : ""}` : ""} />
            <Stat label="HRV" value={isNum(d.hrv_ms) ? <>{fmtNum(d.hrv_ms)}<small>ms</small></> : "–"}
              sub={avg(b.hrv_ms, " ms")} />
          </div>
          <div className="stats-minor">
            <Mini label="Resting HR" value={fmtNum(d.resting_hr)} unit="bpm" />
            <Mini label="Sleep need" value={isNum(d.sleep_need_h) ? fmtH(d.sleep_need_h) : "–"} />
            <Mini label="Steps" value={d.source === "whoop" ? "–" : fmtNum(d.steps)} />
            <Mini label="Max HR" value={fmtNum(d.max_hr)} unit="bpm" />
            <Mini label="Skin temp" value={fmtNum(d.skin_temp_c, 1)} unit="°C" />
            <Mini label="SpO₂" value={fmtNum(d.spo2_pct)} unit="%" />
          </div>
          <div className="chart-block">
            <div className="chart-head">
              <span className="label">Heart rate</span>
              <span className="legend mono"><i className="swatch swatch-sleep" />asleep</span>
            </div>
            <HeartRateChart date={day?.date ?? null} reloadKey={reloadKey} imported={day?.source === "whoop"} />
          </div>
          {/* A hypnogram (sleep stages) and "vs your normal" markers go below the heart rate once the personal models land. */}
        </div>
      </Window>
    </div>
  );
}
