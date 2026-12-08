import { useCallback, useEffect, useState } from "react";
import type { SyncState } from "./api";
import { About, Footer, Toast } from "./components/About";
import { Header } from "./components/Header";
import { Hero } from "./components/Hero";
import { LifeHub } from "./components/LifeHub";
import { Nights, type ZoneFilter } from "./components/Nights";
import { Today } from "./components/Today";
import { RANGES, Trends } from "./components/Trends";
import { hasData, isNum } from "./format";
import { useStoredNumber, useSummary, useSync } from "./hooks";

type ToastMsg = { title: string; body: string; autoHide?: number };

export function App() {
  const [storedDays, setDays] = useStoredNumber("offbeat.days", 30);
  const days = RANGES.includes(storedDays) ? storedDays : 30;
  const [reloadKey, setReloadKey] = useState(0);
  const { summary, error } = useSummary(days, reloadKey);
  const [selected, setSelected] = useState<string | null>(null);
  const [filter, setFilter] = useState<ZoneFilter>("all");
  const [toast, setToast] = useState<ToastMsg | null>(null);

  const onSyncDone = useCallback((s: SyncState) => {
    if (s.error) setToast({ title: "Couldn't sync the strap", body: s.error });
    else {
      setToast({ title: s.message ?? "Sync complete", body: `${s.records.toLocaleString()} new records saved on this Mac.`, autoHide: 6000 });
      setReloadKey((k) => k + 1);
    }
  }, []);
  const { sync, start } = useSync(onSyncDone);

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
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    document.getElementById("today")?.scrollIntoView({ behavior: reduce ? "auto" : "smooth" });
  }, []);

  const day = rows.find((r) => r.date === selected);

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
              <Today summary={summary} day={day} onStep={step} reloadKey={reloadKey} />
            </>
          ) : (
            <div className="hero-copy"><h1>&nbsp;</h1></div>
          )}
        </section>
        {summary && (
          <>
            <Trends summary={summary} days={days} setDays={setDays} onPick={pickAndShow} />
            <LifeHub
              days={days}
              selectedDate={selected}
              reloadKey={reloadKey}
              onChanged={() => setReloadKey((k) => k + 1)}
              onToast={(title, body) => setToast({ title, body, autoHide: 5000 })}
            />
            <Nights days={rows} selected={selected} filter={filter} setFilter={setFilter} onPick={pickAndShow} />
          </>
        )}
        <About db={summary?.db ?? null} />
      </main>
      <Footer />
      {toast && <Toast title={toast.title} body={toast.body} onClose={() => setToast(null)} />}
    </>
  );
}
