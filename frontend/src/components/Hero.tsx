import type { Day, Summary } from "../api";
import { ago, fmtH, fmtLong, fmtNum, hasData, isNum } from "../format";

function headline(d: Day | undefined): string {
  if (isNum(d?.recovery) && isNum(d?.asleep_h)) return `${d!.recovery}% recovered after ${fmtH(d!.asleep_h)} of sleep.`;
  if (isNum(d?.asleep_h)) return `${fmtH(d!.asleep_h)} of sleep.`;
  if (isNum(d?.strain)) return `Strain ${fmtNum(d!.strain, 1)} so far.`;
  return "Nothing recorded for this day.";
}

function lede(d: Day, baseHrv: number | null | undefined): string {
  let out = `${fmtLong(d.date)}.`;
  const hrv = isNum(d.hrv_ms) ? `HRV ${fmtNum(d.hrv_ms)} ms` : null;
  if (hrv && isNum(baseHrv)) {
    const pct = Math.round((d.hrv_ms! / baseHrv - 1) * 100);
    out += ` ${hrv}, ${pct === 0 ? "right on" : `${Math.abs(pct)}% ${pct > 0 ? "above" : "below"}`} your average`;
  } else if (hrv) out += ` ${hrv}`;
  if (isNum(d.resting_hr)) out += `${hrv ? ", and resting" : " Resting"} heart rate ${fmtNum(d.resting_hr)} bpm.`;
  else if (hrv) out += ".";
  return out;
}

export function Hero({ summary, day }: { summary: Summary; day: Day | undefined }) {
  const rows = summary.days;
  const any = rows.some(hasData);
  const nights = rows.filter((r) => isNum(r.asleep_h)).length;
  const fromWhoop = rows.filter((r) => r.source === "whoop" && isNum(r.asleep_h)).length;
  const nightsText = `${nights} ${nights === 1 ? "night" : "nights"} in the last ${rows.length} days`
    + (fromWhoop ? ` (${fromWhoop} from your WHOOP export)` : "");
  const meta = summary.demo
    ? ["Demo data, made up", `${nights} nights in the last ${rows.length} days`]
    : any
      ? [`Last synced ${ago(summary.last_sync)}`, nightsText]
      : [`Last synced ${ago(summary.last_sync)}`];

  return (
    <div className="hero-copy">
      {any && day ? (
        <>
          <h1>{headline(day)}</h1>
          <p className="lede">
            {lede(day, summary.baseline.hrv_ms)}
            {day.source === "whoop" && " Scored by WHOOP, from your export."}
            {day.source === "strap" && " Estimated from your strap."}
          </p>
        </>
      ) : (
        <>
          <h1>No data on this Mac yet.</h1>
          <p className="lede">
            Follow the setup steps below to pair and sync your strap, or drop in your{" "}
            <span className="mono">my_whoop_data_*.zip</span> export.
          </p>
        </>
      )}
      <p className="meta mono">{meta.join("  ·  ")}</p>
    </div>
  );
}
