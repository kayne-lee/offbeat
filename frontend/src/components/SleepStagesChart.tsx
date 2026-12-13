import { useMemo, useState, type PointerEvent } from "react";
import type { Day, StageEpoch, StagesResponse } from "../api";
import { fmtClock, fmtLong, isNum } from "../format";
import { useStages, useWidth } from "../hooks";
import { Tip } from "./Tip";

type StageKey = "wake" | "rem" | "light" | "deep";

const ORDER: StageKey[] = ["wake", "rem", "light", "deep"];
const LABELS: Record<StageKey, string> = { wake: "Wake", rem: "REM", light: "Light", deep: "Deep" };
const ROW_INDEX: Record<StageKey, number> = { wake: 0, rem: 1, light: 2, deep: 3 };

function fmtMin(m: number | null | undefined): string {
  if (!isNum(m) || m < 0) return "-";
  const total = Math.round(m);
  const h = Math.floor(total / 60);
  const r = total % 60;
  return h > 0 ? `${h}h ${String(r).padStart(2, "0")}m` : `${r}m`;
}

type Run = { stage: StageKey; t0: number; t1: number; startIdx: number; endIdx: number };

function groupRuns(epochs: StageEpoch[], epochS: number): Run[] {
  const runs: Run[] = [];
  for (let i = 0; i < epochs.length; i++) {
    const e = epochs[i];
    const last = runs[runs.length - 1];
    if (last && last.stage === e.stage && e.t - last.t1 <= epochS) {
      last.t1 = e.t + epochS;
      last.endIdx = i;
    } else {
      runs.push({ stage: e.stage, t0: e.t, t1: e.t + epochS, startIdx: i, endIdx: i });
    }
  }
  return runs;
}

function StageTotals({ totals }: { totals: Record<StageKey, number> }) {
  const sum = ORDER.reduce((a, k) => a + (totals[k] || 0), 0);
  if (sum <= 0) return null;
  return (
    <div className="stages-summary">
      <div className="stages-bar" role="img" aria-label="Sleep stage proportions">
        {ORDER.map((k) => {
          const pct = (totals[k] / sum) * 100;
          if (pct <= 0.2) return null;
          return (
            <span
              key={k}
              className={`stage-seg stage-${k}`}
              style={{ width: `${pct.toFixed(2)}%` }}
              title={`${LABELS[k]}: ${fmtMin(totals[k])} (${Math.round(pct)}%)`}
            />
          );
        })}
      </div>
      <div className="stages-totals">
        {ORDER.map((k) => {
          const pct = Math.round((totals[k] / sum) * 100);
          return (
            <div key={k} className="stage-stat">
              <span className="label"><i className={`swatch stage-${k}`} />{LABELS[k]}</span>
              <span className="mono stage-val">{fmtMin(totals[k])} <small>{pct}%</small></span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

const L = 40, R = 6, T = 10, B = 24;

function Hypnogram({ data, date, W }: { data: StagesResponse; date: string; W: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const epochs = data.epochs;
  const epochS = data.epoch_seconds || 30;
  const t0 = data.sleep_start ?? epochs[0].t;
  const t1 = data.sleep_end ?? (epochs[epochs.length - 1].t + epochS);
  const span = Math.max(1, t1 - t0);
  const H = 132;
  const plotW = Math.max(1, W - L - R);
  const plotH = H - T - B;
  const rowH = plotH / 4;
  const barH = Math.max(8, rowH - 8);

  const x = (t: number) => L + ((t - t0) / span) * plotW;
  const y = (s: StageKey) => T + ROW_INDEX[s] * rowH + (rowH - barH) / 2;

  const runs = useMemo(() => groupRuns(epochs, epochS), [epochs, epochS]);

  const ticks = useMemo(() => {
    const count = W < 500 ? 3 : 5;
    const out: number[] = [];
    for (let i = 0; i <= count; i++) out.push(t0 + (span * i) / count);
    return out;
  }, [t0, span, W]);

  const onMove = (ev: PointerEvent<SVGRectElement>) => {
    const box = ev.currentTarget.ownerSVGElement!.getBoundingClientRect();
    const t = t0 + ((ev.clientX - box.left - L) / plotW) * span;
    let a = 0, b = epochs.length - 1;
    while (b - a > 1) {
      const c = (a + b) >> 1;
      if (epochs[c].t < t) a = c; else b = c;
    }
    setHover(Math.abs(epochs[a].t - t) < Math.abs(epochs[b].t - t) ? a : b);
  };

  const h = hover !== null ? epochs[hover] : null;
  const hProb = h ? Math.round((h.probs[h.stage] ?? 0) * 100) : 0;

  return (
    <div className="chart stages-chart">
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img"
        aria-label={`Estimated sleep stages on ${fmtLong(date)}`}>
        <g className="axis">
          {ORDER.map((s) => {
            const cy = T + ROW_INDEX[s] * rowH + rowH / 2;
            return (
              <g key={s}>
                <line x1={L} x2={W - R} y1={cy} y2={cy} />
                <text x={0} y={cy + 4}>{LABELS[s]}</text>
              </g>
            );
          })}
          {ticks.map((t, idx) => (
            <text key={idx} x={x(t)} y={H - 5} textAnchor={idx === 0 ? "start" : idx === ticks.length - 1 ? "end" : "middle"}>
              {fmtClock(t)}
            </text>
          ))}
        </g>
        {runs.map((r) => (
          <rect
            key={r.startIdx}
            className={`stage-bar stage-${r.stage}`}
            x={x(r.t0)}
            y={y(r.stage)}
            width={Math.max(1.5, x(r.t1) - x(r.t0))}
            height={barH}
            rx={3}
          />
        ))}
        {h && (
          <g className="cursor">
            <line x1={x(h.t)} x2={x(h.t)} y1={T} y2={H - B} />
            <circle cx={x(h.t)} cy={y(h.stage) + barH / 2} r={3.5} />
          </g>
        )}
        <rect x={L} y={0} width={plotW} height={H} fill="transparent"
          onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
      </svg>
      {h && (
        <Tip x={x(h.t)} y={y(h.stage) + barH / 2} width={W}>
          {`${fmtClock(h.t)} · ${LABELS[h.stage]}${hProb ? ` (${hProb}%)` : ""}`}
        </Tip>
      )}
    </div>
  );
}

export function SleepStagesChart({ day, reloadKey, demo, stages: stagesProp }: {
  day: Day | undefined;
  reloadKey: number;
  demo: boolean;
  stages?: StagesResponse | null;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const shouldFetch = stagesProp === undefined && !!day && (demo || day.source === "strap");
  const { stages: fetchedStages } = useStages(shouldFetch ? day!.date : null, reloadKey);
  const stages = stagesProp !== undefined ? stagesProp : fetchedStages;

  const hasEpochStages = !!day && !!stages?.available && stages.epochs.length > 0 && !!stages.totals_min;
  const hasWhoopTotals =
    !!day &&
    day.stages_model === "whoop" &&
    (isNum(day.wake_min) || isNum(day.light_min) || isNum(day.deep_min) || isNum(day.rem_min));
  const loadingStages = !!day && (demo || day.source === "strap") && !stages && !hasWhoopTotals && (demo || isNum(day.asleep_h));
  const showMissing = !!day && !hasEpochStages && !hasWhoopTotals && day.source === "strap" && isNum(day.asleep_h) && !!stages && !stages.available;

  const totals: Record<StageKey, number> | null = hasEpochStages
    ? stages!.totals_min!
    : hasWhoopTotals
      ? {
          wake: day!.wake_min ?? 0,
          light: day!.light_min ?? 0,
          deep: day!.deep_min ?? 0,
          rem: day!.rem_min ?? 0,
        }
      : null;

  const badge = hasEpochStages
    ? demo
      ? "demo hypnogram"
      : stages!.personalized
        ? `personalised (${stages!.personal_nights ?? 0} WHOOP nights)`
        : "open model estimate"
    : "WHOOP export totals";

  return (
    <div className={totals || showMissing || loadingStages ? "chart-block stages-block" : "stages-placeholder"} ref={ref}>
      {totals ? (
        <>
          <div className="chart-head">
            <span className="label">Sleep stages</span>
            <span className="legend mono" title="Estimated from heart rate and wrist motion (Walch et al. 2019); not clinical PSG">
              {badge}
            </span>
          </div>
          {hasEpochStages && width > 0 && <Hypnogram data={stages!} date={day!.date} W={width} />}
          <StageTotals totals={totals} />
          {!hasEpochStages && hasWhoopTotals && (
            <p className="muted small stages-note">WHOOP's export includes nightly stage totals without a 30-second hypnogram.</p>
          )}
        </>
      ) : loadingStages ? (
        <div className="stages-skeleton" aria-busy="true" aria-label="Loading sleep stages">
          <div className="chart-head">
            <span className="label">Sleep stages</span>
            <span className="skel skel-pill" />
          </div>
          <div className="skel skel-hypno" />
          <div className="stages-summary">
            <div className="skel skel-bar" />
            <div className="stages-totals">
              {ORDER.map((k) => (
                <div key={k} className="stage-stat">
                  <span className="skel skel-line-sm" />
                  <span className="skel skel-line-md" />
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : showMissing ? (
        <>
          <div className="chart-head">
            <span className="label">Sleep stages</span>
          </div>
          <p className="muted small">Not enough R-R or motion data to estimate sleep stages for this night.</p>
        </>
      ) : null}
    </div>
  );
}
