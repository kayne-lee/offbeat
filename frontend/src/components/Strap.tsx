import type { Info, LiveReading, LiveState, StatusState, StrapOp, SyncState } from "../api";
import { ago, fmtBytes, fmtClock, fmtDateTime, fmtDuration, isNum, niceTicks } from "../format";
import { useElapsed, useWidth } from "../hooks";
import { IS_STATIC_DEMO } from "../staticDemo";
import { PairingHelp } from "./PairingHelp";
import { Panel } from "./Panel";

const OP_LABEL: Record<StrapOp, string> = { sync: "a sync", status: "a strap check", live: "live heart rate", alarm: "the haptic alarm" };

export function busyNote(busy: StrapOp | null, self: StrapOp) {
  return busy && busy !== self ? `The strap is busy with ${OP_LABEL[busy]}.` : null;
}

function Kv({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="kv">
      <dt className="label">{label}</dt>
      <dd>
        <span className="v">{value}</span>
        {sub && <span className="sub mono">{sub}</span>}
      </dd>
    </div>
  );
}

/** Sync progress: a phase, counts, and (when a recent status check says how much is waiting) a rough percentage. */
export function SyncProgress({ sync, status }: { sync: SyncState; status: StatusState | null }) {
  const elapsed = useElapsed(sync.started_at, sync.running);
  const unsynced = status?.ok && status.strap?.unsynced_h && status.checked_at
    && sync.started_at && sync.started_at - status.checked_at < 3600 ? status.strap.unsynced_h : null;
  let pct: number | null = null;
  if (sync.running && unsynced && unsynced > 0.5 && sync.newest && status?.checked_at) {
    const from = status.checked_at - unsynced * 3600;
    pct = Math.max(2, Math.min(99, Math.round(((sync.newest - from) / (unsynced * 3600)) * 100)));
  }
  if (!sync.running && sync.complete) pct = 100;
  const phase = sync.running
    ? sync.phase === "downloading" ? "Downloading history" : sync.message ?? "Working"
    : sync.error ? "Sync failed" : sync.message ?? "Sync finished";
  return (
    <div className="sync-progress" aria-live="polite">
      <div className="sync-line">
        <span>{phase}{sync.running && "…"}</span>
        <span className="mono muted">{pct !== null && sync.running ? `about ${pct}%` : sync.running ? fmtDuration(elapsed) : ""}</span>
      </div>
      {(sync.running || pct === 100) && (
        <div className={`bar-track${pct === null ? " indeterminate" : ""}`} role="progressbar" aria-label="Sync progress"
          aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined}>
          <div className="bar-fill" style={pct === null ? undefined : { width: `${pct}%` }} />
        </div>
      )}
      {!!sync.newest && (
        <p className="mono muted small">
          Synced up to {fmtDateTime(sync.newest)} · {sync.records.toLocaleString()} new records
          {sync.running && pct !== null ? ` · ${fmtDuration(elapsed)}` : ""}
        </p>
      )}
    </div>
  );
}

function StrapPanel({ demo, info, status, statusError, busy, onCheck, sync, onSync }: {
  demo: boolean;
  info: Info | null;
  status: StatusState | null;
  statusError: string | null;
  busy: StrapOp | null;
  onCheck: () => void;
  sync: SyncState | null;
  onSync: () => void;
}) {
  const s = status?.ok ? status.strap : null;
  const checking = !!status?.running;
  const conn = checking
    ? { cls: "is-busy", text: "Connecting…" }
    : status?.ok
      ? { cls: "is-ok", text: `Reached ${ago(status.checked_at)}` }
      : status?.error
        ? { cls: "is-error", text: "Couldn't connect" }
        : { cls: "", text: "Not connected yet" };
  // Sync and the check disable each other's buttons and show their own progress; only live needs a note.
  const busyMsg = busy === "live" ? busyNote(busy, "status") : null;
  const lastSync = info?.last_sync ?? null;
  const freshSync = !demo && !!lastSync && Date.now() / 1000 - lastSync < 6 * 3600 && !(isNum(s?.unsynced_h) && s!.unsynced_h >= 1);
  const syncBadge = sync?.running
    ? { cls: "is-busy", text: "Syncing…" }
    : sync?.error
      ? { cls: "is-error", text: "Sync failed" }
      : demo
        ? { cls: "", text: "Demo mode" }
        : !lastSync
          ? { cls: "is-warn", text: "Not synced yet" }
          : freshSync
            ? { cls: "is-ok", text: `Synced ${ago(lastSync)}` }
            : { cls: "is-warn", text: `Last synced ${ago(lastSync)}` };
  return (
    <Panel title={s?.name ?? "Strap"} className="tool"
      right={demo ? <span className="source-tag mono" title="Demo mode: no strap is contacted">simulated</span> : undefined}>
      <div className="tool-body">
        <div className="conn-row">
          <span className={`conn ${conn.cls}`} aria-live="polite"><i aria-hidden="true" />{conn.text}</span>
          <span className={`conn ${syncBadge.cls}`} aria-live="polite"><i aria-hidden="true" />{syncBadge.text}</span>
        </div>
        <dl className="kv-grid">
          <Kv label="Battery" value={isNum(s?.battery_pct) ? `${s!.battery_pct}%` : "-"} />
          <Kv label="Firmware" value={s?.firmware ?? "-"} />
          <Kv label="Unsynced" value={isNum(s?.unsynced_h) ? `${s!.unsynced_h} h` : "-"}
            sub={isNum(s?.memory_days) ? `holds ~${s!.memory_days} days` : undefined} />
          <Kv label="Last sync" value={info ? ago(info.last_sync) : "-"}
            sub={info?.last_sync_records != null && info.last_sync ? `${info.last_sync_records.toLocaleString()} records` : undefined} />
          <Kv label="Database" value={demo ? "demo" : fmtBytes(info?.db_bytes)}
            sub={info?.imported_days ? `${info.imported_days.toLocaleString()} imported days` : undefined} />
        </dl>
        <div className="actions">
          {/* One button: a sync also reads battery, firmware and unsynced hours. Demo mode can't sync, so it checks. */}
          {demo ? (
            <button type="button" className="btn btn-dark" onClick={onCheck} disabled={checking || !!busyMsg}>
              {checking ? "Checking…" : "Check strap"}
            </button>
          ) : (
            <button type="button" className="btn btn-dark" onClick={onSync} disabled={!!sync?.running || checking || !!busyMsg}>
              {sync?.running ? "Syncing…" : freshSync ? "Sync again" : "Sync now"}
            </button>
          )}
        </div>
        {busyMsg && <p className="muted small">{busyMsg} Stop it to sync.</p>}
        {demo && <p className="muted small">Demo mode: the strap check is simulated and sync is off.</p>}
        {statusError && <p className="error-text small" role="alert">{statusError}</p>}
        {sync && (sync.running || (sync.finished_at && !sync.error)) && <SyncProgress sync={sync} status={status} />}
        {sync?.error && !sync.running && (
          <PairingHelp kind={sync.error_kind} message={sync.error} again="Sync now" />
        )}
        {status?.error && !checking && (
          <PairingHelp kind={status.error_kind} message={status.error} again={demo ? "Check strap" : "Sync now"} />
        )}
      </div>
    </Panel>
  );
}

const LL = 30, LR = 4, LT = 8, LB = 22;

function LiveChart({ readings }: { readings: LiveReading[] }) {
  const [ref, W] = useWidth<HTMLDivElement>();
  const H = 150;
  if (readings.length < 2) {
    return <div className="chart" ref={ref}><div className="empty live-empty">The last two minutes appear here.</div></div>;
  }
  const t1 = readings[readings.length - 1].t, t0 = t1 - 120;
  const hrs = readings.map((r) => r.hr);
  const lo = Math.max(30, Math.floor((Math.min(...hrs) - 5) / 5) * 5);
  const hi = Math.ceil((Math.max(...hrs) + 5) / 5) * 5;
  const x = (t: number) => LL + ((t - t0) / (t1 - t0)) * (W - LL - LR);
  const y = (v: number) => LT + (1 - (v - lo) / (hi - lo)) * (H - LT - LB);
  const d = readings.map((r, i) => `${i ? "L" : "M"}${x(r.t).toFixed(1)},${y(r.hr).toFixed(1)}`).join("");
  return (
    <div className="chart" ref={ref}>
      {W > 0 && (
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img"
          aria-label={`Heart rate over the last two minutes, ${Math.min(...hrs)} to ${Math.max(...hrs)} bpm`}>
          <g className="axis">
            {niceTicks(lo, hi, 3).map((v) => (
              <g key={v}><line x1={LL} x2={W - LR} y1={y(v)} y2={y(v)} /><text x={0} y={y(v) + 4}>{v}</text></g>
            ))}
            <text x={LL} y={H - 4}>{fmtClock(t0)}</text>
            <text x={W - LR} y={H - 4} textAnchor="end">now</text>
          </g>
          <path className="series series-accent" d={d} />
          <circle className="live-dot" cx={x(t1)} cy={y(readings[readings.length - 1].hr)} r={4} />
        </svg>
      )}
    </div>
  );
}

function LivePanel({ demo, state, readings, error, busy, onStart, onStop }: {
  demo: boolean;
  state: LiveState | null;
  readings: LiveReading[];
  error: string | null;
  busy: StrapOp | null;
  onStart: () => void;
  onStop: () => void;
}) {
  const running = !!state?.running;
  const last = running ? readings[readings.length - 1] : undefined;
  const elapsed = useElapsed(state?.started_at, running);
  const phase = !state || state.phase === "idle" ? "Off"
    : state.phase === "connecting" ? "Connecting to the strap…"
      : state.phase === "streaming" ? `Streaming from ${state.name ?? "the strap"} · ${fmtDuration(elapsed)}`
        : state.phase === "failed" ? "Couldn't start" : "Stopped";
  const busyMsg = busyNote(busy, "live");
  const beat = last ? 60 / Math.max(30, last.hr) : 1;
  return (
    <Panel title="Live heart rate" className="tool"
      right={(demo || state?.simulated) ? <span className="source-tag mono" title="Demo mode: readings are made up">simulated</span> : undefined}>
      <div className="tool-body">
        <div className="live-head">
          <div className="live-bpm" aria-hidden={!last}>
            <svg className={`heart${last ? " beating" : ""}`} viewBox="0 0 24 24" aria-hidden="true"
              style={{ animationDuration: `${beat}s` }}>
              <path d="M12 20.5s-7.5-4.6-9.3-9.2C1.4 8 3.3 4.5 6.8 4.5c2.1 0 3.6 1.2 5.2 3 1.6-1.8 3.1-3 5.2-3 3.5 0 5.4 3.5 4.1 6.8-1.8 4.6-9.3 9.2-9.3 9.2Z" />
            </svg>
            <span className="value">{last ? last.hr : "-"}<small>bpm</small></span>
          </div>
          <div className="live-meta">
            <span className="muted small" role="status">{phase}</span>
            {last && last.rr.length > 0 && <span className="mono muted small">R-R {last.rr.join(" ")} ms</span>}
          </div>
        </div>
        <LiveChart readings={running ? readings : []} />
        <div className="actions">
          {running ? (
            <button type="button" className="btn btn-dark" onClick={onStop}>Stop</button>
          ) : (
            <button type="button" className="btn btn-dark" onClick={onStart} disabled={IS_STATIC_DEMO || !!busyMsg}>
              Start live heart rate
            </button>
          )}
        </div>
        {busyMsg && !running && <p className="muted small">{busyMsg} Live heart rate can start when it finishes.</p>}
        {IS_STATIC_DEMO ? (
          <p className="muted small">Live heart rate requires running <span className="mono">offbeat web</span> locally on your Mac.</p>
        ) : demo ? (
          <p className="muted small">Demo mode: these readings are made up; no strap is contacted.</p>
        ) : null}
        {!demo && !running && <p className="muted small">Stops on its own after 15 minutes, or when you leave the page.</p>}
        {state?.warning && <div className="notice notice-warn" role="status">{state.warning}</div>}
        {error && <p className="error-text small" role="alert">{error}</p>}
        {state?.phase === "failed" && state.error && <PairingHelp kind={state.error_kind} message={state.error} again="Start" />}
      </div>
    </Panel>
  );
}

export function Strap(props: {
  demo: boolean;
  info: Info | null;
  status: StatusState | null;
  statusError: string | null;
  busy: StrapOp | null;
  onCheck: () => void;
  sync: SyncState | null;
  onSync: () => void;
  live: { state: LiveState | null; readings: LiveReading[]; error: string | null; start: () => void; stop: () => void };
}) {
  const { live, ...rest } = props;
  return (
    <section id="strap" className="wrap section">
      <div className="section-head">
        <div>
          <h2>Your strap</h2>
          <p className="lede">
            Battery, firmware and how much is waiting to sync, or your heart rate as it happens. The strap talks to one
            thing at a time, so these take turns.
          </p>
        </div>
      </div>
      <div className="tools-grid">
        <StrapPanel {...rest} />
        <LivePanel demo={props.demo} state={live.state} readings={live.readings} error={live.error} busy={props.busy}
          onStart={live.start} onStop={live.stop} />
      </div>
    </section>
  );
}
