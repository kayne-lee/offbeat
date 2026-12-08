import { useRef, useState, type DragEvent } from "react";
import {
  api,
  type ImportResult,
  type LiveSample,
  type SettingsInfo,
  type StrapStatus,
  type SyncState,
} from "../api";
import { ago, fmtBytes, fmtClock, fmtNum, niceTicks } from "../format";
import { useLiveHr, useWidth } from "../hooks";
import { PairingGuide } from "./PairingGuide";
import { RANGES } from "./Trends";
import { Window } from "./Window";

const EXPORT_RANGES = [7, 14, 30, 90, 365];

function LiveSparkline({ samples, active, demo }: { samples: LiveSample[]; active: boolean; demo: boolean }) {
  const [ref, W] = useWidth<HTMLDivElement>();
  const H = 132;
  const L = 32, R = 8, T = 10, B = 22;

  if (!samples.length) {
    return (
      <div className="chart" ref={ref}>
        <div className="empty live-empty">
          {active
            ? "Waiting for heart rate beats…"
            : demo
              ? "Press Simulate live HR to preview streaming."
              : "Press Start live HR to stream beats from the strap."}
        </div>
      </div>
    );
  }

  const hrs = samples.map((s) => s.hr);
  const lo = Math.max(35, Math.floor((Math.min(...hrs) - 6) / 5) * 5);
  const hi = Math.ceil((Math.max(...hrs) + 6) / 5) * 5;
  const span = Math.max(1, samples.length - 1);
  const x = (i: number) => L + (i / span) * Math.max(1, W - L - R);
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const path = samples.map((s, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(s.hr).toFixed(1)}`).join("");
  const last = samples[samples.length - 1];

  return (
    <div className="chart" ref={ref}>
      {W > 0 && (
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Live heart rate stream">
          <g className="axis">
            {niceTicks(lo, hi, 3).map((v) => (
              <g key={v}>
                <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} />
                <text x={0} y={y(v) + 4}>{v}</text>
              </g>
            ))}
          </g>
          <path className="series series-accent" d={path} />
          <circle cx={x(samples.length - 1)} cy={y(last.hr)} r={4} className="live-dot" />
        </svg>
      )}
    </div>
  );
}

export function StrapAndData({
  demo,
  strapStatus,
  checkingStrap,
  sync,
  settings,
  defaultDays,
  onSetDefaultDays,
  onCheckStrap,
  onSync,
  onDataChanged,
  onOpenGuide,
}: {
  demo: boolean;
  strapStatus: StrapStatus | null;
  checkingStrap: boolean;
  sync: SyncState | null;
  settings: SettingsInfo | null;
  defaultDays: number;
  onSetDefaultDays: (n: number) => void;
  onCheckStrap: () => void;
  onSync: () => void;
  onDataChanged: () => void;
  onOpenGuide: () => void;
}) {
  const { live, samples, simulating, start: startLive, stop: stopLive, startDemoSim } = useLiveHr(demo);
  const [liveActionError, setLiveActionError] = useState<string | null>(null);
  const [exportDays, setExportDays] = useState<number>(30);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [importResult, setImportResult] = useState<ImportResult | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const busyOp = strapStatus?.busy
    ? strapStatus.operation
    : sync?.running
      ? "sync"
      : live?.running
        ? "live"
        : null;

  const strap = strapStatus?.strap;
  const liveActive = demo ? simulating : !!live?.running;
  const latestSample = samples[samples.length - 1];
  const liveHr = liveActive ? (latestSample?.hr ?? live?.hr ?? null) : null;
  const liveRr = liveActive ? (latestSample?.rr ?? live?.rr ?? []) : [];

  const handleStartLive = async () => {
    setLiveActionError(null);
    try {
      await startLive();
    } catch (e) {
      setLiveActionError((e as Error).message);
    }
  };

  const handleImport = async (file: File | undefined) => {
    if (!file || demo) return;
    setImportError(null);
    setImportResult(null);
    setImporting(true);
    try {
      const res = await api.importZip(file);
      setImportResult(res);
      onDataChanged();
    } catch (e) {
      setImportError((e as Error).message);
    } finally {
      setImporting(false);
    }
  };

  const onDrop = (ev: DragEvent<HTMLDivElement>) => {
    ev.preventDefault();
    setDragging(false);
    if (!demo) handleImport(ev.dataTransfer.files?.[0]);
  };

  return (
    <section id="strap" className="wrap section">
      <div className="section-head">
        <div>
          <h2>Strap & data</h2>
          <p className="lede">
            Everything the terminal does—strap status, live heart rate, WHOOP export import, CSV downloads, and settings.
          </p>
        </div>
      </div>

      <div className="backdrop backdrop-sky">
        <Window
          title="Strap & Live Heart Rate"
          right={
            demo ? (
              <span className="source-tag mono">Demo mode</span>
            ) : busyOp ? (
              <span className="source-tag mono">Strap busy · {busyOp}</span>
            ) : strap?.connected ? (
              <span className="source-tag mono">{strap.name ?? "Connected"}</span>
            ) : undefined
          }
        >
          <div className="window-body tool-grid">
            {/* Strap Status & Sync */}
            <div className="tool-pane">
              <div className="pane-head">
                <div>
                  <div className="label">Strap status</div>
                  <div className="pane-title">
                    {demo
                      ? "Disabled in demo mode"
                      : checkingStrap
                        ? "Checking strap…"
                        : strap?.connected
                          ? strap.name ?? "WHOOP strap"
                          : "Not checked yet"}
                  </div>
                </div>
                <div className="pane-actions">
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={demo || checkingStrap || (!!busyOp && busyOp !== "status")}
                    onClick={onCheckStrap}
                  >
                    {checkingStrap ? "Checking…" : "Check strap"}
                  </button>
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={demo || !!sync?.running || (!!busyOp && busyOp !== "sync")}
                    onClick={onSync}
                  >
                    {sync?.running ? "Syncing…" : "Sync strap"}
                  </button>
                </div>
              </div>

              <div className="mini-grid">
                <div className="mini">
                  <div className="label">Battery</div>
                  <div className="v">{demo ? "84" : fmtNum(strap?.battery_pct)}<small>%</small></div>
                </div>
                <div className="mini">
                  <div className="label">Firmware</div>
                  <div className="v mono">{demo ? "5.0.0.0" : strap?.firmware ?? "–"}</div>
                </div>
                <div className="mini">
                  <div className="label">Unsynced</div>
                  <div className="v">
                    {demo ? "0.0" : strap?.unsynced_hours !== null && strap?.unsynced_hours !== undefined ? strap.unsynced_hours : "–"}
                    {(demo || strap?.unsynced_hours !== null && strap?.unsynced_hours !== undefined) && <small>h</small>}
                  </div>
                </div>
                <div className="mini">
                  <div className="label">Memory</div>
                  <div className="v">
                    {demo ? "21" : fmtNum(strap?.memory_days)}
                    {(demo || isValidNum(strap?.memory_days)) && <small>d</small>}
                  </div>
                </div>
                <div className="mini">
                  <div className="label">Last sync</div>
                  <div className="v">{ago(strapStatus?.last_sync)}</div>
                </div>
                <div className="mini">
                  <div className="label">Database</div>
                  <div className="v">{demo ? "demo" : fmtBytes(strapStatus?.db_size_bytes)}</div>
                </div>
              </div>

              {demo && (
                <p className="hint mono">
                  Sample values shown for preview. Real Bluetooth strap actions are off in <span className="mono">--demo</span> mode.
                </p>
              )}

              {!demo && (
                <div className="pane-foot">
                  <button type="button" className="btn-link" onClick={onOpenGuide}>
                    Open pairing & setup guide
                  </button>
                  {strapStatus?.checked_at && (
                    <span className="meta mono">Checked {ago(strapStatus.checked_at)}</span>
                  )}
                </div>
              )}

              {sync?.running && (
                <div className="inline-progress mono" role="status" aria-live="polite">
                  <span className="sync-dot" aria-hidden="true" />
                  <span>
                    {sync.message ?? "Syncing"}
                    {sync.chunks > 0 ? ` · ${sync.chunks} chunks · ${sync.records.toLocaleString()} records` : ""}
                    {sync.newest ? ` · up to ${fmtClock(sync.newest)}` : ""}
                  </span>
                </div>
              )}

              {(strapStatus?.error || (sync?.error && !sync.running)) && (
                <div className="inline-alert" role="alert">
                  <p>{strapStatus?.error ?? sync?.error}</p>
                  {(strapStatus?.pairing_help || sync?.pairing_help) && (
                    <PairingGuide errorKind={strapStatus?.error_kind ?? sync?.error_kind} />
                  )}
                </div>
              )}
            </div>

            {/* Live Heart Rate */}
            <div className="tool-pane">
              <div className="pane-head">
                <div>
                  <div className="label">
                    Live heart rate {demo && simulating && <span className="badge mono">simulated</span>}
                  </div>
                  <div className="live-readout">
                    <span className="live-bpm">{liveHr !== null ? liveHr : "–"}</span>
                    <small>bpm</small>
                    {liveRr.length > 0 && (
                      <span className="live-rr mono">R-R {liveRr.join(" · ")} ms</span>
                    )}
                  </div>
                </div>
                <div className="pane-actions">
                  {demo ? (
                    simulating ? (
                      <button type="button" className="btn-secondary" onClick={stopLive}>
                        Stop simulation
                      </button>
                    ) : (
                      <button type="button" className="btn-secondary" onClick={startDemoSim}>
                        Simulate live HR
                      </button>
                    )
                  ) : live?.running ? (
                    <button type="button" className="btn-secondary" onClick={stopLive}>
                      Stop stream
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn-primary"
                      disabled={!!busyOp && busyOp !== "live"}
                      onClick={handleStartLive}
                    >
                      Start live HR
                    </button>
                  )}
                </div>
              </div>

              <LiveSparkline samples={samples} active={liveActive} demo={demo} />

              <div className="pane-foot">
                <span className="meta mono" role="status" aria-live="polite">
                  {demo
                    ? simulating
                      ? "Simulated demo stream (no strap connected)"
                      : "Real strap streaming is off in demo mode."
                    : live?.running
                      ? `${live.message ?? "Streaming"} · ${samples.length} samples`
                      : live?.phase === "stopped"
                        ? "Stream stopped."
                        : "Streams live beats over Server-Sent Events."}
                </span>
              </div>

              {(liveActionError || (live?.error && !live.running)) && (
                <div className="inline-alert" role="alert">
                  <p>{liveActionError ?? live?.error}</p>
                  {live?.pairing_help && <PairingGuide errorKind={live.error_kind} />}
                </div>
              )}
            </div>
          </div>
        </Window>
      </div>

      <div className="backdrop backdrop-dusk">
        <Window title="Import, Export & Settings">
          <div className="window-body tool-grid-3">
            {/* Import */}
            <div className="tool-pane">
              <div className="label">Import WHOOP export</div>
              <p className="pane-desc">
                Load <span className="mono">my_whoop_data_*.zip</span> to add historical cycles, sleeps, workouts and journal entries.
              </p>
              <div
                className={`dropzone${dragging ? " is-dragging" : ""}${demo ? " is-disabled" : ""}`}
                onDragOver={(e) => { e.preventDefault(); if (!demo) setDragging(true); }}
                onDragLeave={() => setDragging(false)}
                onDrop={onDrop}
              >
                <input
                  ref={fileRef}
                  type="file"
                  accept=".zip,application/zip"
                  className="sr-only"
                  aria-label="Choose WHOOP export zip file"
                  disabled={demo || importing}
                  onChange={(e) => { handleImport(e.target.files?.[0]); e.target.value = ""; }}
                />
                <span>
                  {demo
                    ? "Import is off in demo mode."
                    : importing
                      ? "Uploading and importing…"
                      : "Drop .zip here, or"}
                </span>
                {!demo && (
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={importing}
                    onClick={() => fileRef.current?.click()}
                  >
                    Choose .zip file
                  </button>
                )}
              </div>
              {importResult && (
                <p className="step-success mono" role="status">
                  Imported {importResult.counts.cycles ?? 0} days ({importResult.first} .. {importResult.last}),{" "}
                  {importResult.counts.sleeps ?? 0} sleeps, {importResult.counts.workouts ?? 0} workouts.
                </p>
              )}
              {importError && <p className="inline-error" role="alert">{importError}</p>}
            </div>

            {/* Export */}
            <div className="tool-pane">
              <div className="label">Export CSV</div>
              <p className="pane-desc">
                Download <span className="mono">daily.csv</span> and <span className="mono">seconds.csv</span> for pandas, R, or Hugging Face datasets.
              </p>
              <div className="export-controls">
                <label className="field-label" htmlFor="export-range">Range</label>
                <div id="export-range" className="segmented segmented-sm" role="radiogroup" aria-label="Export range">
                  {EXPORT_RANGES.map((n) => (
                    <button
                      key={n}
                      type="button"
                      role="radio"
                      aria-checked={exportDays === n}
                      onClick={() => setExportDays(n)}
                    >
                      {n === 365 ? "1y" : `${n}d`}
                    </button>
                  ))}
                </div>
              </div>
              <div className="pane-actions">
                <a className="btn-secondary btn-link-btn" href={api.exportUrl("daily", exportDays)} download="daily.csv">
                  Download daily.csv
                </a>
                <a
                  className={`btn-secondary btn-link-btn${demo ? " is-muted" : ""}`}
                  href={api.exportUrl("seconds", exportDays)}
                  download="seconds.csv"
                >
                  Download seconds.csv
                </a>
              </div>
              {demo && (
                <p className="hint mono">In demo mode, daily.csv exports demo days; seconds.csv has headers only.</p>
              )}
            </div>

            {/* Settings */}
            <div className="tool-pane">
              <div className="label">Settings</div>
              <div className="settings-list">
                <div className="setting-row">
                  <span className="setting-k">Default range</span>
                  <div className="segmented segmented-sm" role="radiogroup" aria-label="Default dashboard range">
                    {RANGES.map((n) => (
                      <button
                        key={n}
                        type="button"
                        role="radio"
                        aria-checked={defaultDays === n}
                        onClick={() => onSetDefaultDays(n)}
                      >
                        {n === 365 ? "1y" : `${n}d`}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="setting-row">
                  <span className="setting-k">Database</span>
                  <span className="setting-v mono" title={settings?.db_path ?? undefined}>
                    {demo ? "Demo (in-memory)" : settings?.db_path ?? "–"}
                  </span>
                </div>
                <div className="setting-row">
                  <span className="setting-k">Database size</span>
                  <span className="setting-v mono">
                    {demo ? "–" : fmtBytes(settings?.db_size_bytes)}
                  </span>
                </div>
                <div className="setting-row">
                  <span className="setting-k">Version</span>
                  <span className="setting-v mono">offbeat {settings?.version ?? "0.1.0"}</span>
                </div>
              </div>
            </div>
          </div>
        </Window>
      </div>
    </section>
  );
}

function isValidNum(v: unknown): v is number {
  return typeof v === "number" && !Number.isNaN(v);
}
