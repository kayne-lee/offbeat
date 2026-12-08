import { useState, type MouseEvent } from "react";
import type { Day } from "../api";
import { fmtDate, fmtH, fmtShortDay, isNum, niceTicks } from "../format";
import { useWidth } from "../hooks";
import { Tip } from "./Tip";

export type TrendSpec = {
  key: "recovery" | "hrv_ms" | "resting_hr" | "asleep_h" | "strain";
  title: string;
  unit: string;
  kind: "bar" | "line";
  domain?: [number, number];
  barClass?: (v: number) => string;
  fmt: (v: number) => string;
  need?: "sleep_need_h";
  accent?: boolean;
  wide?: boolean;
};

const L = 30, R = 4, T = 8, B = 26;

export function TrendChart({ rows, spec, avg, onPick }: {
  rows: Day[];
  spec: TrendSpec;
  avg: number | null | undefined;
  onPick: (date: string) => void;
}) {
  const [ref, W] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const vals = rows.map((r) => r[spec.key]);
  const present = vals.filter(isNum);

  if (!present.length) return <div className="chart" ref={ref}><div className="empty">No data in this range yet.</div></div>;

  const n = rows.length;
  const H = spec.wide ? 190 : 180;
  let lo: number, hi: number;
  if (spec.domain) [lo, hi] = spec.domain;
  else if (spec.kind === "bar") {
    lo = 0;
    const needs = spec.need ? rows.map((r) => r[spec.need!]).filter(isNum) : [];
    hi = Math.max(...present, ...needs) * 1.1;
  } else {
    const pad = Math.max(2, (Math.max(...present) - Math.min(...present)) * 0.25);
    lo = Math.floor(Math.min(...present) - pad);
    hi = Math.ceil(Math.max(...present) + pad);
  }
  const band = (W - L - R) / n;
  const x = (i: number) => L + band * (i + 0.5);
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const barW = Math.max(2, Math.min(28, band * 0.62));

  const indexAt = (ev: MouseEvent<SVGRectElement>) => {
    const box = ev.currentTarget.ownerSVGElement!.getBoundingClientRect();
    return Math.max(0, Math.min(n - 1, Math.floor((ev.clientX - box.left - L) / band)));
  };

  let line = "";
  if (spec.kind === "line") {
    let gap = true;
    vals.forEach((v, i) => {
      if (!isNum(v)) { gap = true; return; }
      line += `${gap ? "M" : "L"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      gap = false;
    });
  }

  const labelIdx = [...new Set([0, Math.floor((n - 1) / 2), n - 1])];
  const hv = hover !== null ? vals[hover] : null;
  let tip = "";
  if (hover !== null) {
    const r = rows[hover];
    const unit = spec.unit && spec.fmt !== fmtH ? ` ${spec.unit}` : "";
    const need = spec.need && isNum(r[spec.need]) ? ` of ${fmtH(r[spec.need])} needed` : "";
    tip = `${fmtShortDay(r.date)} · ${isNum(hv) ? spec.fmt(hv) + unit + need : "no data"}${isNum(hv) && r.source === "whoop" ? " · WHOOP" : ""}`;
  }

  return (
    <div className="chart" ref={ref}>
      {W > 0 && (
        <>
          <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${spec.title} over ${n} days`}>
            <g className="axis">
              {niceTicks(lo, hi, 3).map((v) => (
                <g key={v}>
                  <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} />
                  <text x={0} y={y(v) + 4}>{spec.fmt === fmtH ? `${v}h` : v}</text>
                </g>
              ))}
              {labelIdx.map((i) => (
                <text key={i} x={x(i)} y={H - 6} textAnchor={i === 0 ? "start" : i === n - 1 ? "end" : "middle"}>
                  {fmtDate(rows[i].date)}
                </text>
              ))}
            </g>
            {isNum(avg) && <line className="avg-line" x1={L} x2={W - R} y1={y(avg)} y2={y(avg)} />}
            {spec.kind === "bar" && vals.map((v, i) => {
              if (!isNum(v)) return null;
              const need = spec.need ? rows[i][spec.need] : null;
              const dim = hover !== null && hover !== i ? " dim" : "";
              return (
                <g key={rows[i].date}>
                  <rect className={`bar ${spec.barClass?.(v) ?? ""}${rows[i].source === "whoop" ? " from-whoop" : ""}${dim}`} x={x(i) - barW / 2} y={y(Math.max(v, lo))}
                    width={barW} height={Math.max(1.5, y(lo) - y(v))} rx={Math.min(4, barW / 3)} />
                  {isNum(need) && (
                    <line className="need-tick" x1={x(i) - barW / 2 - 2} x2={x(i) + barW / 2 + 2} y1={y(need)} y2={y(need)} />
                  )}
                </g>
              );
            })}
            {spec.kind === "line" && <path className={`series${spec.accent ? " series-accent" : ""}`} d={line} />}
            {spec.kind === "line" && vals.map((v, i) => isNum(v) && rows[i].source === "whoop" && n <= 120 ? (
              <circle key={rows[i].date} className="whoop-dot" cx={x(i)} cy={y(v)} r={2.5} />
            ) : null)}
            {hover !== null && (
              <g className="cursor">
                <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} />
                {spec.kind === "line" && isNum(hv) && <circle cx={x(hover)} cy={y(hv)} r={4} />}
              </g>
            )}
            <rect x={L} y={0} width={Math.max(0, W - L - R)} height={H} fill="transparent" style={{ cursor: "pointer" }}
              onPointerMove={(ev) => setHover(indexAt(ev))} onPointerLeave={() => setHover(null)}
              onClick={(ev) => { setHover(null); onPick(rows[indexAt(ev)].date); }} />
          </svg>
          {hover !== null && <Tip x={x(hover)} y={isNum(hv) ? y(hv) : y(lo)} width={W}>{tip}</Tip>}
        </>
      )}
    </div>
  );
}
