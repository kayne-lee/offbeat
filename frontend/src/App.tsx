import { useCallback, useEffect, useMemo, useState } from "react";
import type { NormalDay, StrapOp, SyncState } from "./api";
import { About, Footer, Toast } from "./components/About";
import { DataTools } from "./components/DataTools";
import { Header, type ViewId } from "./components/Header";
import { Hero } from "./components/Hero";
import { LifeHub } from "./components/LifeHub";
import { Nights, type ZoneFilter } from "./components/Nights";
import { PulseLoader } from "./components/PulseLoader";
import { Setup } from "./components/Setup";
import { Strap } from "./components/Strap";
import { Today } from "./components/Today";
import { RANGES, Trends } from "./components/Trends";
import { hasData, isNum } from "./format";
import {
  useInfo, useLive, useNormals, useRecoveryModel, useStoredFlag, useStoredNumber, useStrap, useSummary, useSync,
} from "./hooks";

type ToastMsg = { title: string; body: string; autoHide?: number; link?: { href: string; text: string } };

const KIND_TITLE: Record<string, string> = {
  not_paired: "This Mac isn't paired with the strap",
  not_found: "Couldn't find the strap",
  bluetooth: "Bluetooth is off or not allowed",
};

function parseHash(raw: string): { view: ViewId; openSetup?: boolean } {
  const key = raw.replace(/^#/, "").toLowerCase();
  if (key === "trends") return { view: "trends" };
  if (key === "life") return { view: "life" };
  if (key === "nights") return { view: "nights" };
  if (key === "data" || key === "strap" || key === "about") return { view: "data" };
  if (key === "setup") return { view: "today", openSetup: true };
  return { view: "today" };
}

export function App() {
  const initialHash = useMemo(() => parseHash(window.location.hash), []);
  const [view, setView] = useState<ViewId>(initialHash.view);

  // The default range is a setting; picking another range in Trends lasts for this visit.
  const [storedDays, setStoredDays] = useStoredNumber("offbeat.days", 30);
  const defaultDays = RANGES.includes(storedDays) ? storedDays : 30;
  const [days, setDays] = useState(defaultDays);
  const setDefaultDays = useCallback((n: number) => { setStoredDays(n); setDays(n); }, [setStoredDays]);
  const [reloadKey, setReloadKey] = useState(0);
  const reload = useCallback(() => setReloadKey((k) => k + 1), []);
  const { summary, error } = useSummary(days, reloadKey);
  const { info, staleServer } = useInfo(reloadKey);
  const normals = useNormals(days, reloadKey);
  const recoveryModel = useRecoveryModel(reloadKey);
  const normalsMap = useMemo(() => {
    const m = new Map<string, NormalDay>();
    for (const d of normals?.days ?? []) m.set(d.date, d);
    return m;
  }, [normals]);
  const strap = useStrap();
  const live = useLive();
  const [selected, setSelected] = useState<string | null>(null);
  const [filter, setFilter] = useState<ZoneFilter>("all");
  const [toast, setToast] = useState<ToastMsg | null>(null);
  const [setupDismissed, setSetupDismissed] = useStoredFlag("offbeat.setup.dismissed");
  const [setupOpen, setSetupOpen] = useState(!!initialHash.openSetup);

  useEffect(() => {
    const onHash = () => {
      if (window.location.hash.toLowerCase() === "#main") return;
      const parsed = parseHash(window.location.hash);
      setView(parsed.view);
      if (parsed.openSetup) setSetupOpen(true);
      window.scrollTo({ top: 0, behavior: "auto" });
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const navigate = useCallback((next: ViewId) => {
    setView(next);
    if (window.location.hash !== `#${next}`) {
      window.location.hash = `#${next}`;
    }
    window.scrollTo({ top: 0, behavior: "auto" });
  }, []);

  const onSyncDone = useCallback((s: SyncState) => {
    if (s.error) {
      const guided = s.error_kind && KIND_TITLE[s.error_kind];
      setToast(guided
        ? { title: KIND_TITLE[s.error_kind!], body: "", link: { href: "#strap", text: "See what to do" } }
        : { title: "Couldn't sync the strap", body: s.error });
    } else {
      setToast({ title: s.message ?? "Sync complete", body: `${s.records.toLocaleString()} new records saved on this Mac.`, autoHide: 6000 });
    }
    reload();
  }, [reload]);
  const { sync, start } = useSync(onSyncDone);

  const demo = !!summary?.demo;
  // One strap operation at a time: the server enforces it, the page reflects it.
  const busy: StrapOp | null = sync?.running ? "sync" : strap.status?.running ? "status" : live.state?.running ? "live" : strap.busy;

  useEffect(() => {
    if (sync?.running === false || live.state?.running === false) strap.reload();
  }, [sync?.running, live.state?.running, strap.reload]);

  // First run: show setup when nothing has been synced or imported (or when asked for from Settings).
  const empty = !!info && !info.demo && !info.last_sync && !info.imported_days;
  const showSetup = setupOpen || (empty && !setupDismissed);

  // Default to the most recent night with sleep, and keep the selection valid when the range changes.
  const rows = summary?.days ?? [];
  useEffect(() => {
    if (!summary) return;
    if (selected && rows.some((r) => r.date === selected)) return;
    const rev = [...rows].reverse();
    const pick = rev.find((r) => isNum(r.asleep_h)) ?? rev.find(hasData) ?? rows[rows.length - 1];
    setSelected(pick?.date ?? null);
  }, [summary]);

  useEffect(() => {
    if (!toast?.autoHide) return;
    const t = setTimeout(() => setToast(null), toast.autoHide);
    return () => clearTimeout(t);
  }, [toast]);

  const step = useCallback((dir: -1 | 1) => {
    const i = rows.findIndex((r) => r.date === selected);
    const next = rows[i + dir];
    if (i >= 0 && next) setSelected(next.date);
  }, [rows, selected]);

  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      const t = ev.target as HTMLElement;
      if (t.closest("input, textarea, select, [contenteditable]") || ev.metaKey || ev.ctrlKey || ev.altKey) return;
      if (ev.key === "ArrowLeft") step(-1);
      if (ev.key === "ArrowRight") step(1);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [step]);

  const pickAndShow = useCallback((date: string) => {
    setSelected(date);
    navigate("today");
  }, [navigate]);

  const openSetup = useCallback(() => {
    setSetupOpen(true);
    window.scrollTo({ top: 0, behavior: "auto" });
    requestAnimationFrame(() => {
      document.getElementById("setup-title")?.focus({ preventScroll: true });
    });
  }, []);
  const closeSetup = useCallback(() => {
    setSetupOpen(false);
    setSetupDismissed(true);
    if (window.location.hash.toLowerCase() === "#setup") {
      history.replaceState(null, "", "#today");
    }
  }, [setSetupDismissed]);

  const syncNow = useCallback(() => { setToast(null); start(); }, [start]);
  const onImported = useCallback(() => reload(), [reload]);
  const day = rows.find((r) => r.date === selected);

  return (
    <>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>
        Skip to content
      </a>
      <Header
        view={view}
        onNavigate={navigate}
        demo={demo}
        sync={sync}
        busy={busy}
        lastSync={info?.last_sync ?? summary?.last_sync ?? null}
        unsyncedH={strap.status?.ok ? strap.status.strap?.unsynced_h ?? null : null}
        onSync={syncNow}
      />
      <main id="main" tabIndex={-1}>
        {staleServer && (
          <div className="wrap stale-banner" role="alert">
            <span className="normal-banner-tag mono">Restart required</span>
            <span>
              This browser loaded a newer Offbeat UI than the running server, so newer buttons will return 404.
              Press <span className="mono">Ctrl-C</span> in the terminal running <span className="mono">offbeat web</span> and start it again.
            </span>
          </div>
        )}
        {showSetup && (
          <Setup demo={demo} info={info} status={strap.status} statusError={strap.error} busy={busy} onCheck={strap.check}
            sync={sync} onSync={syncNow} onImported={onImported} onClose={closeSetup} />
        )}

        {view === "today" && (
          <section id="today" className="wrap hero">
            {error ? (
              <div className="hero-copy">
                <h1>Couldn't load your data.</h1>
                <p className="lede">{error}</p>
              </div>
            ) : summary ? (
              <>
                <Hero summary={summary} day={day} />
                <Today summary={summary} day={day} normal={day ? normalsMap.get(day.date) : undefined}
                  recoveryModel={recoveryModel} onStep={step} reloadKey={reloadKey} />
              </>
            ) : (
              <div className="today-skeleton" aria-busy="true" role="status" aria-label="Loading your data">
                <div className="hero-copy">
                  <div className="skel skel-h1" />
                  <div className="skel skel-lede" />
                  <div className="skel skel-meta" />
                </div>
                <div className="panel today-panel">
                  <div className="panel-head">
                    <span className="skel skel-title" />
                  </div>
                  <div className="panel-body">
                    <div className="score-rings">
                      <div className="score-rings-grid">
                        {[0, 1, 2].map((k) => (
                          <div key={k} className="ring-stat">
                            <div className="skel skel-ring" />
                            <div className="skel skel-line-sm" />
                            <div className="skel skel-line-md" />
                          </div>
                        ))}
                      </div>
                    </div>
                    <div className="stats-minor">
                      {[0, 1, 2, 3, 4, 5].map((k) => (
                        <div key={k} className="mini">
                          <div className="skel skel-line-sm" />
                          <div className="skel skel-mini-val" />
                        </div>
                      ))}
                    </div>
                    <div className="chart-block">
                      <div className="skel skel-chart" />
                    </div>
                  </div>
                </div>
              </div>
            )}
          </section>
        )}

        {view === "trends" && (
          error ? (
            <section className="wrap hero">
              <div className="hero-copy">
                <h1>Couldn't load your data.</h1>
                <p className="lede">{error}</p>
              </div>
            </section>
          ) : summary ? (
            <Trends summary={summary} days={days} setDays={setDays} onPick={pickAndShow} />
          ) : (
            <section className="wrap section">
              <div className="panel"><div className="panel-body"><PulseLoader label="Loading trends…" /></div></div>
            </section>
          )
        )}

        {view === "life" && (
          error ? (
            <section className="wrap hero">
              <div className="hero-copy">
                <h1>Couldn't load your data.</h1>
                <p className="lede">{error}</p>
              </div>
            </section>
          ) : summary ? (
            <LifeHub
              days={days}
              selectedDate={selected}
              reloadKey={reloadKey}
              onChanged={() => setReloadKey((k) => k + 1)}
              onToast={(title, body) => setToast({ title, body, autoHide: 5000 })}
            />
          ) : (
            <section className="wrap section">
              <div className="panel"><div className="panel-body"><PulseLoader label="Loading Offbeat Life…" /></div></div>
            </section>
          )
        )}

        {view === "nights" && (
          error ? (
            <section className="wrap hero">
              <div className="hero-copy">
                <h1>Couldn't load your data.</h1>
                <p className="lede">{error}</p>
              </div>
            </section>
          ) : summary ? (
            <Nights days={rows} normals={normalsMap} selected={selected} filter={filter} setFilter={setFilter} onPick={pickAndShow} />
          ) : (
            <section className="wrap section">
              <div className="panel"><div className="panel-body"><PulseLoader label="Loading nights…" /></div></div>
            </section>
          )
        )}

        {view === "data" && (
          <>
            <Strap demo={demo} info={info} status={strap.status} statusError={strap.error} busy={busy} onCheck={strap.check}
              sync={sync} onSync={syncNow} live={live} />
            <DataTools demo={demo} info={info} recoveryModel={recoveryModel} onImported={onImported} defaultDays={defaultDays}
              setDefaultDays={setDefaultDays} onSetup={openSetup} />
            <About db={summary?.db ?? null} />
          </>
        )}
      </main>
      <Footer />
      {toast && <Toast title={toast.title} body={toast.body} link={toast.link} onClose={() => setToast(null)} />}
    </>
  );
}
