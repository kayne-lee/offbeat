import { useMemo, useState, type PointerEvent } from "react";
import type { DetectedActivity } from "../api";
import { fmtClock, fmtLong, isNum, niceTicks, parseDate } from "../format";
import { useDayMinutes, useWidth } from "../hooks";
import { PulseLoader } from "./PulseLoader";
import { Tip } from "./Tip";

const L = 30, R = 4, T = 10, B = 26;

export function HeartRateChart({ date, reloadKey, imported, activities: activitiesProp }: {
  date: string | null;
  reloadKey: number;
  imported?: boolean;
  activities?: DetectedActivity[];
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const { minutes, activities: dayActivities, error } = useDayMinutes(date, reloadKey);
  const activities = activitiesProp ?? dayActivities;
  const mins = useMemo(() => (minutes ?? []).filter((m) => isNum(m.hr)) as { t: number; hr: number; state: string }[],
    [minutes]);
  const [hover, setHover] = useState<number | null>(null);

  let body;
  if (!date) body = <div className="empty">Nothing synced yet.</div>;
  else if (error) body = <div className="empty">{error}</div>;
  else if (!minutes) body = <PulseLoader label="Loading heart rate..." compact />;
  else if (!mins.length) {
    body = <div className="empty">{imported
      ? "WHOOP's export has no minute-by-minute heart rate, so this day has none."
      : "No heart rate recorded for this day."}</div>;
  }
  else if (width) body = <Plot date={date} mins={mins} activities={activities} W={width} hover={hover} setHover={setHover} />;

  return <div className="chart" ref={ref}>{body}</div>;
}

function Plot({ date, mins, activities, W, hover, setHover }: {
  date: string;
  mins: { t: number; hr: number; state: string }[];
  activities: DetectedActivity[];
  W: number;
  hover: number | null;
  setHover: (i: number | null) => void;
}) {
  const H = W < 600 ? 200 : 230;
  const day = parseDate(date);
  const t0 = new Date(day.getFullYear(), day.getMonth(), day.getDate() - 1, 20).getTime() / 1000;
  const t1 = new Date(day.getFullYear(), day.getMonth(), day.getDate() + 1, 0).getTime() / 1000;
  const hrs = mins.map((m) => m.hr);
  const lo = Math.max(30, Math.floor((Math.min(...hrs) - 6) / 10) * 10);
  const hi = Math.ceil((Math.max(...hrs) + 6) / 10) * 10;
  const x = (t: number) => L + ((t - t0) / (t1 - t0)) * (W - L - R);
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);

  const { path, spans } = useMemo(() => {
    let path = "";
    let prev: number | null = null;
    const spans: [number, number][] = [];
    for (const m of mins) {
      path += `${prev !== null && m.t - prev <= 180 ? "L" : "M"}${x(m.t).toFixed(1)},${y(m.hr).toFixed(1)}`;
      prev = m.t;
      if (m.state === "SLEEP") {
        const last = spans[spans.length - 1];
        if (last && m.t - last[1] <= 900) last[1] = m.t + 60;
        else spans.push([m.t, m.t + 60]);
      }
    }
    return { path, spans };
  }, [mins, W]);

  const hourStep = (W < 600 ? 8 : 4) * 3600;
  const ticks: number[] = [];
  for (let t = t0; t <= t1; t += hourStep) ticks.push(t);

  const onMove = (ev: PointerEvent<SVGRectElement>) => {
    const box = ev.currentTarget.ownerSVGElement!.getBoundingClientRect();
    const t = t0 + ((ev.clientX - box.left - L) / (W - L - R)) * (t1 - t0);
    let a = 0, b = mins.length - 1;
    while (b - a > 1) {
      const c = (a + b) >> 1;
      if (mins[c].t < t) a = c; else b = c;
    }
    setHover(Math.abs(mins[a].t - t) < Math.abs(mins[b].t - t) ? a : b);
  };
  const h = hover !== null ? mins[hover] : null;
  const actSpans = useMemo(
    () => activities.filter((a) => isNum(a.start_ts) && isNum(a.end_ts)) as (DetectedActivity & { start_ts: number; end_ts: number })[],
    [activities],
  );
  const hoverAct = h ? actSpans.find((a) => h.t >= a.start_ts && h.t < a.end_ts) : undefined;

  return (
    <>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Heart rate on ${fmtLong(date)}`}>
        {spans.map(([a, b]) => (
          <rect key={`s-${a}`} className="sleep-band" x={x(a)} y={T} width={Math.max(1, x(b) - x(a))} height={H - T - B} rx={4} />
        ))}
        {actSpans.map((a) => {
          const x1 = Math.max(L, x(a.start_ts));
          const x2 = Math.min(W - R, x(a.end_ts));
          return x2 > x1 ? (
            <rect key={a.id} className="activity-band" x={x1} y={T} width={Math.max(2, x2 - x1)} height={H - T - B} rx={4}>
              <title>{`${a.label} (${a.start ?? ""}-${a.end ?? ""})`}</title>
            </rect>
          ) : null;
        })}
        <g className="axis">
          {niceTicks(lo, hi, 3).map((v) => (
            <g key={v}>
              <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} />
              <text x={0} y={y(v) + 4}>{v}</text>
            </g>
          ))}
          {ticks.map((t) => (
            <text key={t} x={x(t)} y={H - 6} textAnchor={t === t0 ? "start" : t >= t1 ? "end" : "middle"}>
              {fmtClock(t)}
            </text>
          ))}
        </g>
        <path className="series" d={path} />
        {h && (
          <g className="cursor">
            <line x1={x(h.t)} x2={x(h.t)} y1={T} y2={H - B} />
            <circle cx={x(h.t)} cy={y(h.hr)} r={4} />
          </g>
        )}
        <rect x={L} y={0} width={W - L - R} height={H} fill="transparent"
          onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
      </svg>
      {h && (
        <Tip x={x(h.t)} y={y(h.hr)} width={W}>
          {`${fmtClock(h.t)} · ${h.hr} bpm${h.state === "SLEEP" ? " · asleep" : hoverAct ? ` · ${hoverAct.label}` : ""}`}
        </Tip>
      )}
    </>
  );
}
