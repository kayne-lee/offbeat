import type { Summary } from "../api";
import { fmtH, fmtNum, hasData, isNum, zone } from "../format";
import { useReveal } from "../hooks";
import { SleepScheduleCard } from "./SleepScheduleCard";
import { SummaryCard } from "./SummaryCard";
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
  const any = summary.days.some(hasData);
  return (
    <section id="trends" className="wrap section">
      <div className="section-head">
        <div>
          <h2>Trends</h2>
          <p className="lede">
            {days === 365 ? "The last year" : `The last ${days} days`} against your average for
            the same stretch.
          </p>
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
        <SleepScheduleCard rows={summary.days} consistency={summary.sleep_consistency} onPick={onPick} />
        <SummaryCard mlAvailable={summary.ml_available} days={days} hasAnyData={any} />
      </div>
    </section>
  );
}
