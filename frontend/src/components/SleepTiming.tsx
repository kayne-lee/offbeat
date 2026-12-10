import { useState, type MouseEvent } from "react";
import type { Day } from "../api";
import { fmtDate, fmtNightMinutes, fmtShortDay, nightMinutes, spread } from "../format";
import { useReveal, useWidth } from "../hooks";
import { Tip } from "./Tip";

const L = 42, R = 4, T = 8, B = 26;

/** How steady bedtime and wake time are: SD in minutes, in words. */
export function consistencyWord(sd: number): string {
  return sd <= 30 ? "steady" : sd <= 60 ? "fairly regular" : "irregular";
}

/** One bar per night from sleep onset to wake, so drifting bedtimes are easy to see; WHOOP-export nights are faded. */
export function SleepTiming({ rows, onPick }: { rows: Day[]; onPick: (d: string) => void }) {
  const ref = useReveal<HTMLElement>();
  const [cref, W] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const nights = rows.map((r) => ({ r, a: nightMinutes(r.sleep_start), b: nightMinutes(r.sleep_end) }));
  const valid = nights.filter((n) => n.a !== null && n.b !== null && n.b > n.a) as { r: Day; a: number; b: number }[];
  const bed = spread(valid.map((n) => n.a));
  const wake = spread(valid.map((n) => n.b));

  const n = rows.length;
  const H = 200;
  const lo = valid.length ? Math.floor((Math.min(...valid.map((v) => v.a)) - 30) / 60) * 60 : -120;
  const hi = valid.length ? Math.ceil((Math.max(...valid.map((v) => v.b)) + 30) / 60) * 60 : 480;
  const band = (W - L - R) / Math.max(1, n);
  const x = (i: number) => L + band * (i + 0.5);
  const y = (m: number) => T + ((m - lo) / (hi - lo)) * (H - T - B);
  const barW = Math.max(2, Math.min(18, band * 0.5));
  const step = hi - lo > 12 * 60 ? 240 : hi - lo > 6 * 60 ? 120 : 60;
  const ticks: number[] = [];
  for (let m = Math.ceil(lo / step) * step; m <= hi; m += step) ticks.push(m);
  const labelIdx = [...new Set([0, Math.floor((n - 1) / 2), n - 1])];

  const indexAt = (ev: MouseEvent<SVGRectElement>) => {
    const box = ev.currentTarget.ownerSVGElement!.getBoundingClientRect();
    return Math.max(0, Math.min(n - 1, Math.floor((ev.clientX - box.left - L) / band)));
  };
  const h = hover !== null ? nights[hover] : null;
  const tip = h ? `${fmtShortDay(h.r.date)} · ${h.r.sleep_start && h.r.sleep_end ? `${h.r.sleep_start}-${h.r.sleep_end}` : "no sleep"}${h.r.source === "whoop" ? " · WHOOP" : ""}` : "";

  return (
    <article ref={ref} className="card reveal wide">
      <div className="card-head">
        <div>
          <div className="label">Sleep timing</div>
          <div className="big">
            {bed && wake ? <>{fmtNightMinutes(bed.mean)}<small>to</small> {fmtNightMinutes(wake.mean)}</> : "-"}
          </div>
        </div>
        <div className="aside mono">
          {bed && wake ? (
            <>
              bedtime ±{Math.round(bed.sd)}m, {consistencyWord(bed.sd)}
              <br />
              wake ±{Math.round(wake.sd)}m, {consistencyWord(wake.sd)}
            </>
          ) : <>needs two nights<br /> </>}
        </div>
      </div>
      <div className="chart" ref={cref}>
        {!valid.length ? <div className="empty">No nights in this range yet.</div> : W > 0 && (
          <>
            <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img"
              aria-label={bed && wake ? `Sleep timing over ${n} days: bedtime averages ${fmtNightMinutes(bed.mean)}, varying by about ${Math.round(bed.sd)} minutes; wake time averages ${fmtNightMinutes(wake.mean)}, varying by about ${Math.round(wake.sd)} minutes.` : `Sleep timing over ${n} days`}>
              <g className="axis">
                {ticks.map((m) => (
                  <g key={m}><line x1={L} x2={W - R} y1={y(m)} y2={y(m)} /><text x={0} y={y(m) + 4}>{fmtNightMinutes(m)}</text></g>
                ))}
                {labelIdx.map((i) => (
                  <text key={i} x={x(i)} y={H - 6} textAnchor={i === 0 ? "start" : i === n - 1 ? "end" : "middle"}>{fmtDate(rows[i].date)}</text>
                ))}
              </g>
              {bed && <line className="avg-line" x1={L} x2={W - R} y1={y(bed.mean)} y2={y(bed.mean)} />}
              {wake && <line className="avg-line" x1={L} x2={W - R} y1={y(wake.mean)} y2={y(wake.mean)} />}
              {nights.map((v, i) => v.a === null || v.b === null || v.b <= v.a ? null : (
                <rect key={v.r.date} className={`bar accent${v.r.source === "whoop" ? " from-whoop" : ""}${hover !== null && hover !== i ? " dim" : ""}`}
                  x={x(i) - barW / 2} y={y(v.a)} width={barW} height={Math.max(2, y(v.b) - y(v.a))} rx={Math.min(4, barW / 3)} />
              ))}
              {hover !== null && <g className="cursor"><line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} /></g>}
              <rect x={L} y={0} width={Math.max(0, W - L - R)} height={H} fill="transparent" style={{ cursor: "pointer" }}
                onPointerMove={(ev) => setHover(indexAt(ev))} onPointerLeave={() => setHover(null)}
                onClick={(ev) => { setHover(null); onPick(rows[indexAt(ev)].date); }} />
            </svg>
            {h && <Tip x={x(hover!)} y={h.a !== null ? y(h.a) : T} width={W}>{tip}</Tip>}
          </>
        )}
      </div>
    </article>
  );
}
