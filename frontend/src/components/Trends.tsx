import type { Summary } from "../api";
import { fmtH, fmtNum, isNum, zone } from "../format";
import { useReveal } from "../hooks";
import { SleepTiming } from "./SleepTiming";
import { TrendChart, type TrendSpec } from "./TrendChart";

export const RANGES = [7, 30, 90, 365];

const SPECS: TrendSpec[] = [
  { key: "recovery", title: "Recovery", unit: "%", kind: "bar", domain: [0, 100], barClass: (v) => `zone-${zone(v)}`,
    fmt: (v) => fmtNum(v), wide: true },
  { key: "hrv_ms", title: "HRV", unit: "ms", kind: "line", accent: true, fmt: (v) => fmtNum(v) },
  { key: "resting_hr", title: "Resting heart rate", unit: "bpm", kind: "line", fmt: (v) => fmtNum(v) },
  { key: "asleep_h", title: "Sleep", unit: "", kind: "bar", need: "sleep_need_h", barClass: () => "accent", fmt: fmtH },
  { key: "strain", title: "Strain", unit: "", kind: "bar", domain: [0, 21], fmt: (v) => fmtNum(v, 1) },
];

function Card({ spec, summary, onPick }: { spec: TrendSpec; summary: Summary; onPick: (d: string) => void }) {
  const ref = useReveal<HTMLElement>();
  const rows = summary.days;
  const vals = rows.map((r) => r[spec.key]).filter(isNum);
  const last = [...rows].reverse().find((r) => isNum(r[spec.key]));
  const avg = summary.baseline[spec.key];
  const unit = spec.unit && spec.fmt !== fmtH ? ` ${spec.unit}` : "";
  return (
    <article ref={ref} className={`card reveal${spec.wide ? " wide" : ""}`}>
      <div className="card-head">
        <div>
          <div className="label">{spec.title}</div>
          <div className="big">
            {last ? <>{spec.fmt(last[spec.key]!)}{spec.unit && <small>{spec.unit}</small>}</> : "–"}
          </div>
        </div>
        <div className="aside mono">
          {isNum(avg) && <>avg {spec.fmt(avg)}{unit}</>}
          <br />
          {vals.length > 1 && <>range {spec.fmt(Math.min(...vals))}–{spec.fmt(Math.max(...vals))}</>}
        </div>
      </div>
      <TrendChart rows={rows} spec={spec} avg={avg} onPick={onPick} />
    </article>
  );
}

export function Trends({ summary, days, setDays, onPick }: {
  summary: Summary;
  days: number;
  setDays: (n: number) => void;
  onPick: (date: string) => void;
}) {
  const fromStrap = summary.days.filter((r) => r.source === "strap").length;
  const fromWhoop = summary.days.filter((r) => r.source === "whoop").length;
  return (
    <section id="trends" className="wrap section">
      <div className="section-head">
        <div>
          <h2>Trends</h2>
          <p className="lede">
            {summary.days.length === 365 ? "The last year" : `The last ${summary.days.length} days`} against your average for
            the same stretch.
          </p>
          {fromWhoop > 0 && (
            <p className="source-legend mono" aria-label={`${fromStrap} days computed from the strap, ${fromWhoop} days from your WHOOP export`}>
              <span><i className="swatch swatch-strap" />strap · {fromStrap} {fromStrap === 1 ? "day" : "days"}, computed on this Mac</span>
              <span><i className="swatch swatch-whoop" />WHOOP export · {fromWhoop} {fromWhoop === 1 ? "day" : "days"}, WHOOP's own scores</span>
            </p>
          )}
        </div>
        <div className="segmented" role="radiogroup" aria-label="Range">
          {RANGES.map((n) => (
            <button key={n} type="button" role="radio" aria-checked={n === days} onClick={() => setDays(n)}>
              {n === 365 ? "1 year" : `${n} days`}
            </button>
          ))}
        </div>
      </div>
      <div className="trend-grid">
        {SPECS.map((s) => <Card key={s.key} spec={s} summary={summary} onPick={onPick} />)}
        <SleepTiming rows={summary.days} onPick={onPick} />
        {/* Personal-model cards (sleep stages, "vs your normal") slot in here once their endpoints exist. */}
      </div>
    </section>
  );
}
