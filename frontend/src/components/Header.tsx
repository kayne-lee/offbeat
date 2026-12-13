import type { MouseEvent } from "react";
import type { StrapOp, SyncState } from "../api";
import { IS_STATIC_DEMO } from "../staticDemo";
import { ago, fmtDateTime, isNum } from "../format";
import { useTheme, type ThemePref } from "../hooks";
import { Mark } from "./Panel";
import { busyNote } from "./Strap";

const FRESH_SYNC_S = 6 * 3600;

export const NAV_VIEWS = [
  { id: "today", label: "Today" },
  { id: "trends", label: "Trends" },
  { id: "life", label: "Life" },
  { id: "nights", label: "Nights" },
  { id: "data", label: "Strap & Data" },
] as const;

export type ViewId = (typeof NAV_VIEWS)[number]["id"];

const THEME_LABEL: Record<ThemePref, string> = {
  system: "Auto",
  light: "Light",
  dark: "Dark",
};

function ThemeIcon({ pref }: { pref: ThemePref }) {
  if (pref === "light") {
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="4.5" />
        <path d="M12 2.5v2.2M12 19.3v2.2M4.7 4.7l1.6 1.6M17.7 17.7l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.7 19.3l1.6-1.6M17.7 6.3l1.6-1.6" />
      </svg>
    );
  }
  if (pref === "dark") {
    return (
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M20.2 14.8A8.5 8.5 0 0 1 9.2 3.8a8.5 8.5 0 1 0 11 11Z" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 3.5v17a8.5 8.5 0 0 0 0-17Z" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function Header({ view, onNavigate, demo, sync, busy, lastSync, unsyncedH, onSync }: {
  view: ViewId;
  onNavigate: (view: ViewId) => void;
  demo: boolean;
  sync: SyncState | null;
  busy: StrapOp | null;
  lastSync: number | null;
  unsyncedH: number | null;
  onSync: () => void;
}) {
  const { pref, nextPref, cycle } = useTheme();
  const running = !!sync?.running;
  const blocked = busyNote(busy, "sync");
  const ageS = lastSync ? Math.max(0, Date.now() / 1000 - lastSync) : null;
  const hasWaiting = isNum(unsyncedH) && unsyncedH >= 1;
  const fresh = !demo && !running && !sync?.error && ageS !== null && ageS < FRESH_SYNC_S && !hasWaiting;
  const neverSynced = !demo && !running && !sync?.error && !lastSync;
  const stale = !demo && !running && !sync?.error && !fresh && !neverSynced;

  let label: string;
  let shortLabel: string;
  let tip: string | undefined;
  if (demo) {
    label = "Demo · sync off";
    shortLabel = "Demo";
    tip = "Sync is off in demo mode";
  } else if (running) {
    label = sync!.newest ? `Syncing · up to ${fmtDateTime(sync!.newest)}` : `${sync!.message ?? "Syncing"}…`;
    shortLabel = "Syncing…";
    tip = "Downloading history from the strap";
  } else if (sync?.error) {
    label = "Not synced · Retry";
    shortLabel = "Retry";
    tip = `Last sync failed: ${sync.error}. Click to retry.`;
  } else if (neverSynced) {
    label = "Not synced · Sync strap";
    shortLabel = "Sync";
    tip = "No strap sync yet. Click to sync your strap.";
  } else if (hasWaiting) {
    label = `Sync strap · ~${Math.round(unsyncedH!)}h waiting`;
    shortLabel = `Sync · ${Math.round(unsyncedH!)}h`;
    tip = `About ${unsyncedH!.toFixed(1)} hours waiting on the strap (last synced ${ago(lastSync)}). Click to sync.`;
  } else if (fresh) {
    label = `Synced · ${ago(lastSync)}`;
    shortLabel = "Synced";
    tip = `Strap synced ${ago(lastSync)}. Click to sync again.`;
  } else {
    label = `Sync strap · ${ago(lastSync)}`;
    shortLabel = "Sync";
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

  const themeTitle = `Theme: ${THEME_LABEL[pref]} (switch to ${THEME_LABEL[nextPref]})`;
  const navClick = (next: ViewId) => (e: MouseEvent<HTMLAnchorElement>) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
    e.preventDefault();
    onNavigate(next);
  };

  return (
    <header className="site-header">
      <div className="headerbar wrap">
        <div className="glass" aria-hidden="true" />
        <a className="brand" href="#today" onClick={navClick("today")} aria-label="Offbeat home">
          <Mark />
          <span>Offbeat</span>
          {demo && <span className="badge mono">demo</span>}
        </a>
        <nav className="nav-desktop" aria-label="Primary">
          {NAV_VIEWS.map((s) => (
            <a
              key={s.id}
              href={`#${s.id}`}
              className={view === s.id ? "is-active" : undefined}
              aria-current={view === s.id ? "page" : undefined}
              onClick={navClick(s.id)}
            >
              {s.label}
            </a>
          ))}
        </nav>
        <div className="header-actions">
          <button className="theme-btn" type="button" onClick={cycle} aria-label={themeTitle} title={themeTitle}>
            <ThemeIcon pref={pref} />
          </button>
          {demo ? (
            IS_STATIC_DEMO ? (
              <a className="pill pill-dark" href="https://github.com/kayne-lee/offbeat" aria-label="Get Offbeat" title="Install Offbeat locally to connect your strap">
                <span className="sync-label-full">Get Offbeat</span>
                <span className="sync-label-short" aria-hidden="true">Install</span>
              </a>
            ) : (
              <a className="pill pill-dark" href="#data" onClick={navClick("data")} aria-label="Demo · Try strap" title="Try simulated strap status & live heart rate in demo mode">
                <span className="sync-dot" aria-hidden="true" />
                <span className="sync-label-full">Demo · Try strap</span>
                <span className="sync-label-short" aria-hidden="true">Try strap</span>
              </a>
            )
          ) : (
            <button className={cls} type="button" onClick={onSync} disabled={running || !!blocked}
              aria-label={label} title={blocked ?? tip} aria-describedby={sync?.error && !running ? "sync-error-hint" : undefined}>
              <span className="sync-dot" aria-hidden="true" />
              <span className="sync-label-full">{label}</span>
              <span className="sync-label-short" aria-hidden="true">{shortLabel}</span>
            </button>
          )}
        </div>
        {sync?.error && !running && <span id="sync-error-hint" className="visually-hidden">The last sync failed. See Strap &amp; Data for what to do.</span>}
      </div>
      <nav className="mobile-nav wrap" aria-label="Primary">
        {NAV_VIEWS.map((s) => (
          <a
            key={s.id}
            href={`#${s.id}`}
            className={view === s.id ? "is-active" : undefined}
            aria-current={view === s.id ? "page" : undefined}
            onClick={navClick(s.id)}
          >
            {s.label}
          </a>
        ))}
      </nav>
    </header>
  );
}
