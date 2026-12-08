import type { ReactNode } from "react";
import type { Day, Summary, SyncState } from "../api";
import { fmtClock, fmtH, fmtLong, fmtNum, hm, isNum, zone, ZONE_NAME, type Zone } from "../format";
import { HeartRateChart } from "./HeartRateChart";
import { PairingGuide } from "./PairingGuide";
import { Chevron, Window } from "./Window";

function Stat({ label, value, sub, dot }: { label: string; value: ReactNode; sub?: string; dot?: Zone | null }) {
  return (
    <div className="stat">
      <div className="label">{dot && <i className={`zone-dot zone-${dot}`} />}{label}</div>
      <div className="value">{value}</div>
      <div className="sub mono">{sub || "\u00a0"}</div>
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

export function Today({ summary, day, sync, onStep, reloadKey }: {
  summary: Summary;
  day: Day | undefined;
  sync?: SyncState | null;
  onStep: (dir: -1 | 1) => void;
  reloadKey: number;
}) {
  const rows = summary.days;
  const i = day ? rows.findIndex((r) => r.date === day.date) : -1;
  const b = summary.baseline;
  const d: Partial<Day> = day ?? {};
  const z = zone(d.recovery);
  const sl = hm(d.asleep_h);

  const sourceBadge = d.source === "whoop" ? (
    <span className="source-tag mono" title="WHOOP's own scores, from your imported export">From WHOOP export</span>
  ) : d.source === "strap" ? (
    <span className="source-tag source-strap mono" title="Computed locally from your strap's raw records">From strap</span>
  ) : undefined;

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
      <Window title={day ? fmtLong(day.date) : "Today"} left={nav} right={sourceBadge}>
        <div className="window-body">
          {sync?.running && (
            <div className="inline-progress mono" role="status" aria-live="polite">
              <span className="sync-dot" aria-hidden="true" />
              <span>
                {sync.message ?? "Syncing strap"}
                {sync.chunks > 0 ? ` · ${sync.chunks} chunks · ${sync.records.toLocaleString()} new records` : ""}
                {sync.newest ? ` · up to ${fmtClock(sync.newest)}` : ""}
              </span>
            </div>
          )}
          {sync?.error && !sync.running && sync.pairing_help && (
            <div className="inline-alert" role="alert">
              <p>{sync.error}</p>
              <PairingGuide errorKind={sync.error_kind} />
            </div>
          )}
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
        </div>
      </Window>
    </div>
  );
}
