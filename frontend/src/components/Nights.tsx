import type { Day } from "../api";
import { fmtH, fmtNum, fmtShortDay, hasData, isNum, zone, type Zone } from "../format";
import { Window } from "./Window";

export type ZoneFilter = Zone | "all";

const TAGS: { zone: ZoneFilter; label: string }[] = [
  { zone: "all", label: "All nights" },
  { zone: "green", label: "Recovered" },
  { zone: "yellow", label: "Steady" },
  { zone: "red", label: "Run down" },
];

export function Nights({ days, selected, filter, setFilter, onPick }: {
  days: Day[];
  selected: string | null;
  filter: ZoneFilter;
  setFilter: (z: ZoneFilter) => void;
  onPick: (date: string) => void;
}) {
  const rows = [...days].reverse().filter(hasData);
  const shown = rows.filter((r) => filter === "all" || zone(r.recovery) === filter);

  return (
    <section id="nights" className="wrap section">
      <div className="section-head">
        <div>
          <h2>Every night</h2>
          <p className="lede">Pick a night to open it above. Tags filter by recovery.</p>
        </div>
      </div>
      <div className="backdrop backdrop-dusk">
        <Window title="Nights" className="finder" right={<span className="count mono">{shown.length} of {rows.length}</span>}>
          <div className="finder-body">
            <aside className="sidebar" aria-label="Filters">
              <p className="side-head">Favorites</p>
              <a href="#today" className="side-item">Today</a>
              <a href="#trends" className="side-item">Trends</a>
              <a href="#strap" className="side-item">Strap & data</a>
              <p className="side-head">Tags</p>
              {TAGS.map((t) => (
                <button key={t.zone} type="button" className="side-item" aria-pressed={filter === t.zone}
                  onClick={() => setFilter(t.zone)}>
                  <i className={`tag-dot ${t.zone === "all" ? "tag-all" : `zone-${t.zone}`}`} />{t.label}
                </button>
              ))}
            </aside>
            <div className="table-wrap">
              <table className="list">
                <thead>
                  <tr>
                    <th>Date</th><th>Bed</th><th>Wake</th><th className="num">Slept</th><th className="num">Sleep</th>
                    <th className="num">HRV</th><th className="num">RHR</th><th className="num">Recovery</th>
                    <th className="num">Strain</th><th className="num">Steps</th><th>From</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.length === 0 && (
                    <tr className="none">
                      <td colSpan={11}>{rows.length ? "No nights with that tag in this range." : "Nothing synced yet."}</td>
                    </tr>
                  )}
                  {shown.map((r) => {
                    const z = zone(r.recovery);
                    const pick = () => onPick(r.date);
                    return (
                      <tr key={r.date} className={r.date === selected ? "selected" : ""} tabIndex={0} onClick={pick}
                        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } }}>
                        <td>{fmtShortDay(r.date)}</td>
                        <td className="t">{r.sleep_start ?? "–"}</td>
                        <td className="t">{r.sleep_end ?? "–"}</td>
                        <td className="num">{isNum(r.asleep_h) ? fmtH(r.asleep_h) : "–"}</td>
                        <td className="num">{isNum(r.sleep_perf) ? `${r.sleep_perf}%` : "–"}</td>
                        <td className="num">{fmtNum(r.hrv_ms)}</td>
                        <td className="num">{fmtNum(r.resting_hr)}</td>
                        <td className="num">
                          <span className="rec">{z && <i className={`zone-dot zone-${z}`} />}{isNum(r.recovery) ? `${r.recovery}%` : "–"}</span>
                        </td>
                        <td className="num">{fmtNum(r.strain, 1)}</td>
                        <td className="num">{fmtNum(r.steps)}</td>
                        <td className="src">
                          {r.source ? (
                            <span className={`source-pill mono ${r.source === "whoop" ? "is-whoop" : "is-strap"}`}>
                              {r.source === "whoop" ? "WHOOP" : "Strap"}
                            </span>
                          ) : "–"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </Window>
      </div>
    </section>
  );
}
