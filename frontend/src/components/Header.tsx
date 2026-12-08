import type { SyncState } from "../api";
import { Mark } from "./Window";

export function Header({ demo, sync, onSync }: { demo: boolean; sync: SyncState | null; onSync: () => void }) {
  const running = !!sync?.running;
  const label = demo
    ? "Demo data"
    : running
      ? sync!.chunks
        ? `${sync!.chunks} chunks · ${sync!.records.toLocaleString()} rec`
        : `${sync!.message ?? "Syncing"}…`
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
          <a href="#nights">Nights</a>
          <a href="#strap">Strap</a>
          <a href="#about">About</a>
        </nav>
        <button className={cls} type="button" onClick={onSync} disabled={demo || running}>
          <span className="sync-dot" aria-hidden="true" />
          <span>{label}</span>
        </button>
      </div>
    </header>
  );
}
