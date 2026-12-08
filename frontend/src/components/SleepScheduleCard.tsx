import { useState, type MouseEvent } from "react";
import type { Day, SleepConsistency } from "../api";
import { fmtDate, fmtH, fmtShortDay, hmToMinutes, isNum } from "../format";
import { useReveal, useWidth } from "../hooks";
import { Tip } from "./Tip";

const L = 40, R = 8, T = 8, B = 26;

/** Shift a clock time onto a continuous evening-to-afternoon axis (hours since 00:00, >=15 stays same day, <15 +24). */
function axisHour(hmStr: string | null | undefined): number | null {
  const m = hmToMinutes(hmStr);
  if (m === null) return null;
  const h = m / 60;
  return h < 15 ? h + 24 : h;
}

function fmtAxisHour(h: number): string {
  const hh = ((Math.round(h) % 24) + 24) % 24;
  return `${String(hh).padStart(2, "0")}:00`;
}

export function SleepScheduleCard({
  rows,
  consistency,
  onPick,
}: {
  rows: Day[];
  consistency?: SleepConsistency;
  onPick: (date: string) => void;
}) {
  const ref = useReveal<HTMLElement>();
  const [chartRef, W] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);

  const windows = rows.map((r) => {
    const a = axisHour(r.sleep_start);
    const b = axisHour(r.sleep_end);
    if (a === null || b === null || b <= a) return null;
    return [a, b] as const;
  });
  const present = windows.filter((w): w is readonly [number, number] => w !== null);

  const n = rows.length;
  const H = 180;
  let lo = 21, hi = 33;
  if (present.length) {
    lo = Math.floor(Math.min(...present.map((w) => w[0])) - 0.5);
    hi = Math.ceil(Math.max(...present.map((w) => w[1])) + 0.5);
    if (hi - lo < 4) hi = lo + 4;
  }

  const band = (W - L - R) / Math.max(1, n);
  const x = (i: number) => L + band * (i + 0.5);
  const y = (h: number) => T + ((h - lo) / (hi - lo)) * (H - T - B);
  const barW = Math.max(2, Math.min(20, band * 0.56));

  const ticks: number[] = [];
  const step = hi - lo > 10 ? 4 : 3;
  for (let h = Math.ceil(lo / step) * step; h <= hi; h += step) ticks.push(h);

  const onsetAvg = axisHour(consistency?.onset_avg);
  const offsetAvg = axisHour(consistency?.offset_avg);
  const labelIdx = [...new Set([0, Math.floor((n - 1) / 2), Math.max(0, n - 1)])];

  const indexAt = (ev: MouseEvent<SVGRectElement>) => {
    const box = ev.currentTarget.ownerSVGElement!.getBoundingClientRect();
    return Math.max(0, Math.min(n - 1, Math.floor((ev.clientX - box.left - L) / band)));
  };

  let tip = "";
  let tipY = T;
  if (hover !== null && rows[hover]) {
    const r = rows[hover];
    const w = windows[hover];
    if (w) {
      tip = `${fmtShortDay(r.date)} · ${r.sleep_start}–${r.sleep_end}${isNum(r.asleep_h) ? ` (${fmtH(r.asleep_h)})` : ""}`;
      tipY = y(w[0]);
    } else {
      tip = `${fmtShortDay(r.date)} · no sleep recorded`;
      tipY = y((lo + hi) / 2);
    }
  }

  return (
    <article ref={ref} className="card wide reveal">
      <div className="card-head">
        <div>
          <div className="label">Sleep timing & consistency</div>
          <div className="big">
            {isNum(consistency?.consistency_pct) ? <>{consistency!.consistency_pct}<small>%</small></> : "–"}
          </div>
        </div>
        <div className="aside mono">
          {consistency?.onset_avg ? (
            <>
              bed {consistency.onset_avg}
              {isNum(consistency.onset_sd_min) ? ` ±${consistency.onset_sd_min}m` : ""}
            </>
          ) : "bed –"}
          <br />
          {consistency?.offset_avg ? (
            <>
              wake {consistency.offset_avg}
              {isNum(consistency.offset_sd_min) ? ` ±${consistency.offset_sd_min}m` : ""}
            </>
          ) : "wake –"}
        </div>
      </div>
      <div className="chart" ref={chartRef}>
        {!present.length ? (
          <div className="empty">No sleep timing data in this range yet.</div>
        ) : (
          W > 0 && (
            <>
              <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Sleep schedule over ${n} days`}>
                <g className="axis">
                  {ticks.map((h) => (
                    <g key={h}>
                      <line x1={L} x2={W - R} y1={y(h)} y2={y(h)} />
                      <text x={0} y={y(h) + 4}>{fmtAxisHour(h)}</text>
                    </g>
                  ))}
                  {labelIdx.map((i) => rows[i] && (
                    <text key={i} x={x(i)} y={H - 6} textAnchor={i === 0 ? "start" : i === n - 1 ? "end" : "middle"}>
                      {fmtDate(rows[i].date)}
                    </text>
                  ))}
                </g>
                {onsetAvg !== null && onsetAvg >= lo && onsetAvg <= hi && (
                  <line className="avg-line" x1={L} x2={W - R} y1={y(onsetAvg)} y2={y(onsetAvg)} />
                )}
                {offsetAvg !== null && offsetAvg >= lo && offsetAvg <= hi && (
                  <line className="avg-line" x1={L} x2={W - R} y1={y(offsetAvg)} y2={y(offsetAvg)} />
                )}
                {windows.map((w, i) => {
                  if (!w) return null;
                  const dim = hover !== null && hover !== i ? " dim" : "";
                  return (
                    <rect
                      key={rows[i].date}
                      className={`bar accent${dim}`}
                      x={x(i) - barW / 2}
                      y={y(w[0])}
                      width={barW}
                      height={Math.max(3, y(w[1]) - y(w[0]))}
                      rx={Math.min(4, barW / 2)}
                    />
                  );
                })}
                {hover !== null && (
                  <g className="cursor">
                    <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} />
                  </g>
                )}
                <rect
                  x={L}
                  y={0}
                  width={Math.max(0, W - L - R)}
                  height={H}
                  fill="transparent"
                  style={{ cursor: "pointer" }}
                  onPointerMove={(ev) => setHover(indexAt(ev))}
                  onPointerLeave={() => setHover(null)}
                  onClick={(ev) => { setHover(null); onPick(rows[indexAt(ev)].date); }}
                />
              </svg>
              {hover !== null && <Tip x={x(hover)} y={tipY} width={W}>{tip}</Tip>}
            </>
          )
        )}
      </div>
    </article>
  );
}
