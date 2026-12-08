import { useCallback, useEffect, useState } from "react";
import type { SyncState } from "./api";
import { About, Footer, Toast } from "./components/About";
import { Header } from "./components/Header";
import { Hero } from "./components/Hero";
import { Nights, type ZoneFilter } from "./components/Nights";
import { Onboarding } from "./components/Onboarding";
import { StrapAndData } from "./components/StrapAndData";
import { Today } from "./components/Today";
import { RANGES, Trends } from "./components/Trends";
import { hasData, isNum } from "./format";
import { useSettings, useStoredNumber, useStrapStatus, useSummary, useSync } from "./hooks";

type ToastMsg = { title: string; body: string; autoHide?: number };

export function App() {
  const [storedDefault, setStoredDefault] = useStoredNumber("offbeat.defaultDays", 30);
  const defaultDays = RANGES.includes(storedDefault) ? storedDefault : 30;
  const [storedDays, setDays] = useStoredNumber("offbeat.days", defaultDays);
  const days = RANGES.includes(storedDays) ? storedDays : defaultDays;
  const [reloadKey, setReloadKey] = useState(0);
  const { summary, error } = useSummary(days, reloadKey);
  const { status: strapStatus, checking: checkingStrap, check: checkStrap, refreshPassive } = useStrapStatus(reloadKey);
  const settings = useSettings(reloadKey);
  const [selected, setSelected] = useState<string | null>(null);
  const [filter, setFilter] = useState<ZoneFilter>("all");
  const [toast, setToast] = useState<ToastMsg | null>(null);
  const [showGuide, setShowGuide] = useState(false);
  const [guideDismissed, setGuideDismissed] = useState(false);

  const triggerReload = useCallback(() => {
    setReloadKey((k) => k + 1);
    refreshPassive();
  }, [refreshPassive]);

  const onSyncDone = useCallback((s: SyncState) => {
    refreshPassive();
    if (s.error) {
      setToast({
        title: "Couldn't sync the strap",
        body: s.error,
        autoHide: s.pairing_help ? undefined : 8000,
      });
    } else {
      setToast({
        title: s.message ?? "Sync complete",
        body: `${s.records.toLocaleString()} new records saved on this Mac.`,
        autoHide: 6000,
      });
      setReloadKey((k) => k + 1);
    }
  }, [refreshPassive]);
  const { sync, start } = useSync(onSyncDone);

  const handleSetDefaultDays = useCallback((n: number) => {
    setStoredDefault(n);
    setDays(n);
    setToast({ title: "Default range updated", body: `Dashboard will open on ${n === 365 ? "1 year" : `${n} days`}.`, autoHide: 3500 });
  }, [setStoredDefault, setDays]);

  const rows = summary?.days ?? [];
  const anyData = rows.some(hasData);

  // Default to the most recent night with sleep, and keep the selection valid when the range changes.
  useEffect(() => {
    if (!summary) return;
    if (selected && rows.some((r) => r.date === selected)) return;
    const rev = [...rows].reverse();
    const pick = rev.find((r) => isNum(r.asleep_h)) ?? rev.find(hasData) ?? rows[rows.length - 1];
    setSelected(pick?.date ?? null);
  }, [summary, rows, selected]);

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
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    document.getElementById("today")?.scrollIntoView({ behavior: reduce ? "auto" : "smooth" });
  }, []);

  const day = rows.find((r) => r.date === selected);
  const onboardingVisible = !!summary && !summary.demo && (showGuide || (!anyData && !guideDismissed));

  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <Header demo={!!summary?.demo} sync={sync} onSync={() => { setToast(null); start(); }} />
      <main id="main">
        <span id="top" />
        <section id="today" className="wrap hero">
          {error ? (
            <div className="hero-copy">
              <h1>Couldn't load your data.</h1>
              <p className="lede">{error}</p>
            </div>
          ) : summary ? (
            <>
              <Hero summary={summary} day={day} />
              {onboardingVisible ? (
                <Onboarding
                  summary={summary}
                  strapStatus={strapStatus}
                  checkingStrap={checkingStrap}
                  sync={sync}
                  onCheckStrap={checkStrap}
                  onSync={() => { setToast(null); start(); }}
                  onImported={triggerReload}
                  dismissable={showGuide || anyData}
                  onDismiss={() => { setShowGuide(false); setGuideDismissed(true); }}
                />
              ) : (
                <Today summary={summary} day={day} sync={sync} onStep={step} reloadKey={reloadKey} />
              )}
            </>
          ) : (
            <div className="hero-copy"><h1>&nbsp;</h1></div>
          )}
        </section>
        {summary && (
          <>
            <Trends summary={summary} days={days} setDays={setDays} onPick={pickAndShow} />
            <Nights days={rows} selected={selected} filter={filter} setFilter={setFilter} onPick={pickAndShow} />
            <StrapAndData
              demo={summary.demo}
              strapStatus={strapStatus}
              checkingStrap={checkingStrap}
              sync={sync}
              settings={settings}
              defaultDays={defaultDays}
              onSetDefaultDays={handleSetDefaultDays}
              onCheckStrap={checkStrap}
              onSync={() => { setToast(null); start(); }}
              onDataChanged={triggerReload}
              onOpenGuide={() => {
                setShowGuide(true);
                setGuideDismissed(false);
                const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
                document.getElementById("today")?.scrollIntoView({ behavior: reduce ? "auto" : "smooth" });
              }}
            />
          </>
        )}
        <About db={summary?.db ?? null} />
      </main>
      <Footer />
      {toast && <Toast title={toast.title} body={toast.body} onClose={() => setToast(null)} />}
    </>
  );
}
