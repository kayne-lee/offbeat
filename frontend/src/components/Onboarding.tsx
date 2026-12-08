import { useRef, useState, type DragEvent } from "react";
import { api, type ImportResult, type StrapStatus, type Summary, type SyncState } from "../api";
import { fmtClock, hasData } from "../format";
import { PairingGuide } from "./PairingGuide";
import { Window } from "./Window";

export function Onboarding({
  summary,
  strapStatus,
  checkingStrap,
  sync,
  onCheckStrap,
  onSync,
  onImported,
  onDismiss,
  dismissable,
}: {
  summary: Summary;
  strapStatus: StrapStatus | null;
  checkingStrap: boolean;
  sync: SyncState | null;
  onCheckStrap: () => void;
  onSync: () => void;
  onImported: () => void;
  onDismiss?: () => void;
  dismissable?: boolean;
}) {
  const [phoneFreed, setPhoneFreed] = useState(false);
  const [blueFlashing, setBlueFlashing] = useState(false);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [importResult, setImportResult] = useState<ImportResult | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const connected = !!strapStatus?.strap?.connected;
  const hasSynced = !!summary.last_sync || summary.days.some((d) => d.source === "strap" && hasData(d));
  const hasImported = !!importResult || summary.days.some((d) => d.source === "whoop");
  const step1Done = phoneFreed || connected || hasSynced;
  const step2Done = blueFlashing || connected || hasSynced;
  const step3Done = connected || hasSynced;
  const step4Done = hasSynced;

  const busyOp = strapStatus?.busy ? strapStatus.operation : sync?.running ? "sync" : null;

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    setImportError(null);
    setImporting(true);
    try {
      const res = await api.importZip(file);
      setImportResult(res);
      onImported();
    } catch (e) {
      setImportError((e as Error).message);
    } finally {
      setImporting(false);
    }
  };

  const onDrop = (ev: DragEvent<HTMLDivElement>) => {
    ev.preventDefault();
    setDragging(false);
    handleFile(ev.dataTransfer.files?.[0]);
  };

  return (
    <div className="backdrop backdrop-sky">
      <Window
        title="First-run setup"
        right={
          dismissable && onDismiss ? (
            <button type="button" className="btn-ghost" onClick={onDismiss}>
              Close guide
            </button>
          ) : undefined
        }
      >
        <div className="window-body onboard-body">
          <div className="onboard-head">
            <p className="lede">
              Connect your WHOOP 5.0 / MG strap to this Mac in a few steps, or drop in a WHOOP export to start with history right away.
            </p>
          </div>

          <ol className="steps-list">
            <li className={`step-card${step1Done ? " is-done" : ""}`}>
              <div className="step-num mono" aria-hidden="true">{step1Done ? "✓" : "1"}</div>
              <div className="step-content">
                <div className="step-title">Free the strap from your phone</div>
                <p className="step-desc">
                  Turn off Bluetooth on your phone, or quit the WHOOP app (and NOOP). The strap only shares data with one device at a time.
                </p>
                {!step1Done && (
                  <button type="button" className="btn-secondary" onClick={() => setPhoneFreed(true)}>
                    Phone Bluetooth is off
                  </button>
                )}
              </div>
            </li>

            <li className={`step-card${step2Done ? " is-done" : ""}`}>
              <div className="step-num mono" aria-hidden="true">{step2Done ? "✓" : "2"}</div>
              <div className="step-content">
                <div className="step-title">Put the strap on its charger until it flashes blue</div>
                <p className="step-desc">
                  Take the strap off, wait for the green lights underneath to go out, and put it on its charger. Tap the top a few times if it doesn't flash blue.
                </p>
                {!step2Done && (
                  <button type="button" className="btn-secondary" onClick={() => setBlueFlashing(true)}>
                    It's flashing blue
                  </button>
                )}
              </div>
            </li>

            <li className={`step-card${step3Done ? " is-done" : ""}`}>
              <div className="step-num mono" aria-hidden="true">{step3Done ? "✓" : "3"}</div>
              <div className="step-content">
                <div className="step-title">Pair & verify connection</div>
                <p className="step-desc">
                  Checks Bluetooth pairing, battery, firmware, and unsynced hours via the local server. Accept the macOS pairing prompt if one appears.
                </p>
                <div className="step-actions">
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={checkingStrap || (!!busyOp && busyOp !== "status")}
                    onClick={onCheckStrap}
                  >
                    {checkingStrap ? "Checking strap…" : connected ? "Re-check strap" : "Check strap"}
                  </button>
                  {strapStatus?.strap && (
                    <span className="status-chip mono">
                      {strapStatus.strap.name ?? "Strap"} · {strapStatus.strap.battery_pct ?? "–"}% · fw {strapStatus.strap.firmware ?? "–"}
                      {strapStatus.strap.unsynced_hours !== null ? ` · ~${strapStatus.strap.unsynced_hours}h unsynced` : ""}
                    </span>
                  )}
                </div>
                {strapStatus?.error && (
                  <div className="inline-alert" role="alert">
                    <p>{strapStatus.error}</p>
                    {strapStatus.pairing_help && <PairingGuide errorKind={strapStatus.error_kind} />}
                  </div>
                )}
              </div>
            </li>

            <li className={`step-card${step4Done ? " is-done" : ""}`}>
              <div className="step-num mono" aria-hidden="true">{step4Done ? "✓" : "4"}</div>
              <div className="step-content">
                <div className="step-title">Run your first sync</div>
                <p className="step-desc">
                  Downloads stored history into your local SQLite database. Unacknowledged chunks stay safe on the strap until saved.
                </p>
                <div className="step-actions">
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={!!sync?.running || (!!busyOp && busyOp !== "sync")}
                    onClick={onSync}
                  >
                    {sync?.running ? "Syncing…" : hasSynced ? "Sync again" : "Sync strap"}
                  </button>
                  {sync?.running && (
                    <span className="status-chip mono">
                      {sync.message ?? "Working"}
                      {sync.chunks > 0 ? ` · ${sync.chunks} chunks · ${sync.records.toLocaleString()} records` : ""}
                      {sync.newest ? ` · up to ${fmtClock(sync.newest)}` : ""}
                    </span>
                  )}
                </div>
                {sync?.error && !sync.running && (
                  <div className="inline-alert" role="alert">
                    <p>{sync.error}</p>
                    {sync.pairing_help && <PairingGuide errorKind={sync.error_kind} />}
                  </div>
                )}
              </div>
            </li>

            <li className={`step-card${hasImported ? " is-done" : ""}`}>
              <div className="step-num mono" aria-hidden="true">{hasImported ? "✓" : "5"}</div>
              <div className="step-content">
                <div className="step-title">Optional: Import your WHOOP export</div>
                <p className="step-desc">
                  Have <span className="mono">my_whoop_data_*.zip</span>? Drop it here to backfill older nights and seed your recovery baseline immediately.
                </p>
                <div
                  className={`dropzone${dragging ? " is-dragging" : ""}`}
                  onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={onDrop}
                >
                  <input
                    ref={fileRef}
                    type="file"
                    accept=".zip,application/zip"
                    className="sr-only"
                    aria-label="Choose WHOOP export zip file"
                    onChange={(e) => { handleFile(e.target.files?.[0]); e.target.value = ""; }}
                  />
                  <span>{importing ? "Importing export…" : "Drop my_whoop_data_*.zip here, or"}</span>
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={importing}
                    onClick={() => fileRef.current?.click()}
                  >
                    Choose .zip file
                  </button>
                </div>
                {importResult && (
                  <p className="step-success mono" role="status">
                    Imported {importResult.counts.cycles ?? 0} days ({importResult.first} .. {importResult.last}),{" "}
                    {importResult.counts.sleeps ?? 0} sleeps, {importResult.counts.workouts ?? 0} workouts.
                  </p>
                )}
                {importError && (
                  <p className="inline-error" role="alert">{importError}</p>
                )}
              </div>
            </li>
          </ol>
        </div>
      </Window>
    </div>
  );
}
