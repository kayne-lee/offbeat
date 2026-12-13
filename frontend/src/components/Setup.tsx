import { useState, type ReactNode } from "react";
import type { Info, StatusState, StrapOp, SyncState } from "../api";
import { ago } from "../format";
import { useStoredFlag } from "../hooks";
import { ImportDrop } from "./DataTools";
import { PairingHelp } from "./PairingHelp";
import { SyncProgress } from "./Strap";
import { Window } from "./Window";

type Step = { key: string; title: string; done: boolean; doneText?: string; undo?: () => void; body: ReactNode; action?: ReactNode };

/** First run: free the strap, pairing mode, pair, first sync, optional import. Steps the server can see are
 *  checked against it (a strap check, the sync log, imported days); the rest are the user's word. */
export function Setup({ demo, info, status, statusError, busy, onCheck, sync, onSync, onImported, onClose }: {
  demo: boolean;
  info: Info | null;
  status: StatusState | null;
  statusError: string | null;
  busy: StrapOp | null;
  onCheck: () => void;
  sync: SyncState | null;
  onSync: () => void;
  onImported: () => void;
  onClose: () => void;
}) {
  const [phone, setPhone] = useStoredFlag("offbeat.setup.phone");
  const [blue, setBlue] = useStoredFlag("offbeat.setup.blue");
  const [skipImport, setSkipImport] = useStoredFlag("offbeat.setup.skipImport");
  const [importOpen, setImportOpen] = useState(false);
  const synced = !!info?.last_sync;
  const paired = !!status?.ok || synced;
  const checking = !!status?.running;
  const strapBusy = busy === "live";

  const steps: Step[] = [
    {
      key: "phone", title: "Free the strap from your phone", done: phone, undo: () => setPhone(false),
      body: <>The strap talks to one device at a time. Turn off Bluetooth on your phone, or quit the WHOOP app (and NOOP).
        Deleting the app isn't enough: the strap still remembers the phone.</>,
      action: <button type="button" className="btn btn-ghost" onClick={() => setPhone(true)}>Done</button>,
    },
    {
      key: "blue", title: "Put it on the charger until it flashes blue", done: blue, undo: () => setBlue(false),
      body: <>Take the strap off, wait for the green lights underneath to go out, and put it on its charger. It's ready
        when it <span className="blue-flash" aria-hidden="true" />flashes <b>blue</b>. If it doesn't, tap the top a few times.</>,
      action: <button type="button" className="btn btn-ghost" onClick={() => setBlue(true)}>It's flashing blue</button>,
    },
    {
      key: "pair", title: "Pair with this Mac", done: paired,
      doneText: status?.ok && status.strap
        ? `Reached ${status.strap.name ?? "the strap"}${status.strap.battery_pct != null ? `, battery ${status.strap.battery_pct}%` : ""}${status.simulated ? " (simulated)" : ""}.`
        : synced ? "Paired: this Mac has synced with it." : undefined,
      body: <>While it flashes blue, check the connection. macOS pairs in the background without a prompt; Offbeat keeps
        trying for 45 seconds.</>,
      action: (
        <button type="button" className="btn btn-dark" onClick={onCheck} disabled={checking || !!sync?.running || strapBusy}>
          {checking ? "Connecting…" : paired ? "Check again" : "Check connection"}
        </button>
      ),
    },
    {
      key: "sync", title: "First sync", done: synced,
      doneText: synced ? `Last synced ${ago(info!.last_sync)}${demo ? " (demo)" : ""}.` : undefined,
      body: <>Downloads what the strap has stored, up to about three weeks. The first one can take several minutes; keep
        the strap close.</>,
      action: (
        <button type="button" className="btn btn-dark" onClick={onSync} disabled={demo || !!sync?.running || checking || strapBusy}>
          {sync?.running ? "Syncing…" : "Sync now"}
        </button>
      ),
    },
    {
      key: "import", title: "Bring in your WHOOP history (optional)", done: !!info?.imported_days || skipImport,
      undo: !info?.imported_days && skipImport ? () => setSkipImport(false) : undefined,
      doneText: info?.imported_days ? `${info.imported_days.toLocaleString()} days imported.` : "Skipped. You can import later under Your data.",
      body: <>If you asked WHOOP for a data export before your membership ended, drop the my_whoop_data_….zip here. Its
        nights also seed your recovery baseline, so recovery is meaningful from the first synced night.</>,
      action: (
        <>
          <ImportDrop demo={demo} maxUpload={info?.max_upload} onImported={onImported} compact />
          <button type="button" className="btn btn-ghost" onClick={() => setSkipImport(true)}>Skip</button>
        </>
      ),
    },
  ];
  const current = steps.findIndex((s) => !s.done);
  const allDone = current === -1;

  return (
    <section id="setup" className="wrap setup-section" aria-labelledby="setup-title">
      <div className="backdrop">
        <Window title="Set up your strap" className="tool setup"
          right={<button type="button" className="btn btn-ghost btn-small" onClick={onClose}>{allDone ? "Finish" : "Close"}</button>}>
          <div className="tool-body">
            <h2 id="setup-title" className="setup-title" tabIndex={-1}>{allDone ? "You're set up." : "Five steps, about five minutes."}</h2>
            <p className="tool-lede">
              {allDone
                ? "Sync once a day, or once a week: the strap holds about three weeks, so nothing is lost in between."
                : "Steps this Mac can see (pairing, syncing, importing) are checked for real; tick off the others yourself."}
              {demo && <> <b>Demo mode:</b> the strap check is simulated and sync is off.</>}
            </p>
            <ol className="steps">
              {steps.map((s, i) => {
                const canExpandImport = s.key === "import" && !s.done && i !== current;
                const showActions = i === current || (canExpandImport && importOpen);
                return (
                <li key={s.key} className={`step${s.done ? " is-done" : ""}${i === current ? " is-current" : ""}${canExpandImport ? " is-available" : ""}`}
                  aria-current={i === current ? "step" : undefined}>
                  <span className="step-num" aria-hidden="true">
                    {s.done ? <svg viewBox="0 0 16 16"><path d="m3.5 8.5 3 3 6-7" /></svg> : i + 1}
                  </span>
                  <div className="step-main">
                    <h3>{s.title}<span className="visually-hidden">{s.done ? " (done)" : i === current ? " (current step)" : ""}</span></h3>
                    {s.done && s.doneText ? <p className="step-done">{s.doneText}</p> : <p>{s.body}</p>}
                    {canExpandImport && (
                      <div className="actions">
                        <button type="button" className="btn btn-ghost btn-small" aria-expanded={importOpen}
                          onClick={() => setImportOpen((v) => !v)}>
                          {importOpen ? "Hide import" : "Import WHOOP export now"}
                        </button>
                      </div>
                    )}
                    {showActions && <div className="actions">{s.action}</div>}
                    {s.done && s.undo && (
                      <div className="actions">
                        <button type="button" className="btn btn-ghost btn-small" onClick={s.undo}>Undo</button>
                      </div>
                    )}
                    {s.key === "pair" && i === current && status?.error && !checking && (
                      <PairingHelp kind={status.error_kind} message={status.error} again="Check connection" />
                    )}
                    {s.key === "pair" && i === current && statusError && <p className="error-text small" role="alert">{statusError}</p>}
                    {s.key === "sync" && sync && (sync.running || (sync.finished_at && !sync.error)) && (
                      <SyncProgress sync={sync} status={status} />
                    )}
                    {s.key === "sync" && i === current && sync?.error && !sync.running && (
                      <PairingHelp kind={sync.error_kind} message={sync.error} again="Sync now" />
                    )}
                    {s.key === "sync" && i === current && demo && <p className="muted small">Sync is off in demo mode.</p>}
                  </div>
                </li>
                );
              })}
            </ol>
          </div>
        </Window>
      </div>
    </section>
  );
}
