import type { StrapOp, SyncState } from "../api";
import { IS_STATIC_DEMO } from "../staticDemo";
import { ago, fmtDateTime, isNum } from "../format";
import { busyNote } from "./Strap";
import { Mark } from "./Window";

const FRESH_SYNC_S = 6 * 3600;

export function Header({ demo, sync, busy, lastSync, unsyncedH, onSync }: {
  demo: boolean;
  sync: SyncState | null;
  busy: StrapOp | null;
  lastSync: number | null;
  unsyncedH: number | null;
  onSync: () => void;
}) {
  const running = !!sync?.running;
  const blocked = busyNote(busy, "sync");
  const ageS = lastSync ? Math.max(0, Date.now() / 1000 - lastSync) : null;
  const hasWaiting = isNum(unsyncedH) && unsyncedH >= 1;
  const fresh = !demo && !running && !sync?.error && ageS !== null && ageS < FRESH_SYNC_S && !hasWaiting;
  const neverSynced = !demo && !running && !sync?.error && !lastSync;
  const stale = !demo && !running && !sync?.error && !fresh && !neverSynced;

  let label: string;
  let tip: string | undefined;
  if (demo) {
    label = "Demo · sync off";
    tip = "Sync is off in demo mode";
  } else if (running) {
    label = sync!.newest ? `Syncing · up to ${fmtDateTime(sync!.newest)}` : `${sync!.message ?? "Syncing"}…`;
    tip = "Downloading history from the strap";
  } else if (sync?.error) {
    label = "Not synced · Retry";
    tip = `Last sync failed: ${sync.error}. Click to retry.`;
  } else if (neverSynced) {
    label = "Not synced · Sync strap";
    tip = "No strap sync yet. Click to sync your strap.";
  } else if (hasWaiting) {
    label = `Sync strap · ~${Math.round(unsyncedH!)}h waiting`;
    tip = `About ${unsyncedH!.toFixed(1)} hours waiting on the strap (last synced ${ago(lastSync)}). Click to sync.`;
  } else if (fresh) {
    label = `Synced · ${ago(lastSync)}`;
    tip = `Strap synced ${ago(lastSync)}. Click to sync again.`;
  } else {
    label = `Sync strap · ${ago(lastSync)}`;
    tip = `Last synced ${ago(lastSync)}. Click to sync now.`;
  }

  const cls = [
    "pill",
    "pill-dark",
    running && "is-syncing",
    !running && sync?.error && "is-error",
    fresh && "is-synced",
    (neverSynced || stale) && "is-unsynced",
    demo && "is-demo",
  ].filter(Boolean).join(" ");

  return (
    <header className="site-header">
      <div className="headerbar wrap">
        <div className="glass" aria-hidden="true" />
        <a className="brand" href="#top" aria-label="Offbeat home">
          <Mark />
          <span>Offbeat</span>
          {demo && <span className="badge mono">demo</span>}
        </a>
        <nav aria-label="Sections">
          <a href="#today">Today</a>
          <a href="#trends">Trends</a>
          <a href="#life">Life</a>
          <a href="#nights">Nights</a>
          <a href="#strap">Strap</a>
          <a href="#data">Data</a>
        </nav>
        {demo ? (
          IS_STATIC_DEMO ? (
            <a className="pill pill-dark" href="https://github.com/kayne-lee/offbeat" title="Install Offbeat locally to connect your strap">
              <span>Get Offbeat</span>
            </a>
          ) : (
            <a className="pill pill-dark" href="#strap" title="Try simulated strap status & live heart rate in demo mode">
              <span className="sync-dot" aria-hidden="true" />
              <span>Demo · Try strap</span>
            </a>
          )
        ) : (
          <button className={cls} type="button" onClick={onSync} disabled={running || !!blocked}
            title={blocked ?? tip} aria-describedby={sync?.error && !running ? "sync-error-hint" : undefined}>
            <span className="sync-dot" aria-hidden="true" />
            <span>{label}</span>
          </button>
        )}
        {sync?.error && !running && <span id="sync-error-hint" className="visually-hidden">The last sync failed. See Your strap for what to do.</span>}
      </div>
    </header>
  );
}
