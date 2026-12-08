import type { StrapOp, SyncState } from "../api";
import { busyNote } from "./Strap";
import { Mark } from "./Window";

export function Header({ demo, sync, busy, onSync }: { demo: boolean; sync: SyncState | null; busy: StrapOp | null; onSync: () => void }) {
  const running = !!sync?.running;
  const blocked = busyNote(busy, "sync");
  const label = demo
    ? "Demo data"
    : running
      ? sync!.chunks ? `Syncing · ${sync!.chunks} chunks` : `${sync!.message ?? "Syncing"}…`
      : "Sync strap";
  const cls = ["pill", "pill-dark", running && "is-syncing", !running && sync?.error && "is-error", demo && "is-demo"]
    .filter(Boolean).join(" ");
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
        <button className={cls} type="button" onClick={onSync} disabled={demo || running || !!blocked}
          title={demo ? "Sync is off in demo mode" : blocked ?? undefined} aria-describedby={sync?.error && !running ? "sync-error-hint" : undefined}>
          <span className="sync-dot" aria-hidden="true" />
          <span>{label}</span>
        </button>
        {sync?.error && !running && <span id="sync-error-hint" className="visually-hidden">The last sync failed. See Your strap for what to do.</span>}
      </div>
    </header>
  );
}
