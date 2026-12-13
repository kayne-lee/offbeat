import { useCallback, useEffect, useRef, useState } from "react";
import {
  api, EXPECTED_API_VERSION, type DayDetail, type DetectedActivity, type Info, type LiveEvent, type LiveReading,
  type LiveState, type Minute, type NormalsResponse, type RecoveryModelInfo, type StagesResponse, type StrapSnapshot,
  type Summary, type SummaryJob, type SyncState,
} from "./api";

/** Width of an element in CSS pixels, kept current with a ResizeObserver. Charts draw at this width. */
export function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

export function useSummary(days: number, reloadKey: number) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.summary(days).then(
      (s) => live && (setSummary(s), setError(null)),
      (e: Error) => live && setError(e.message),
    );
    return () => {
      live = false;
    };
  }, [days, reloadKey]);
  return { summary, error };
}

const dayCache = new Map<string, DayDetail>();

export function useDayMinutes(date: string | null, reloadKey: number) {
  const [nonce, setNonce] = useState(0);
  const [state, setState] = useState<{
    date: string | null;
    minutes: Minute[] | null;
    activities: DetectedActivity[];
    sportCatalog: string[];
    error: string | null;
  }>({
    date: null, minutes: null, activities: [], sportCatalog: [], error: null,
  });
  const refresh = useCallback(() => {
    if (date) dayCache.delete(`${reloadKey}:${date}`);
    setNonce((n) => n + 1);
  }, [date, reloadKey]);

  useEffect(() => {
    if (!date) return;
    const key = `${reloadKey}:${date}`;
    const hit = dayCache.get(key);
    if (hit) {
      setState({
        date,
        minutes: hit.minutes,
        activities: hit.activities ?? [],
        sportCatalog: hit.sport_catalog ?? [],
        error: null,
      });
      return;
    }
    let live = true;
    api.day(date).then(
      (r) => {
        dayCache.set(key, r);
        if (live) {
          setState({
            date,
            minutes: r.minutes,
            activities: r.activities ?? [],
            sportCatalog: r.sport_catalog ?? [],
            error: null,
          });
        }
      },
      (e: Error) => live && setState({ date, minutes: null, activities: [], sportCatalog: [], error: e.message }),
    );
    return () => {
      live = false;
    };
  }, [date, reloadKey, nonce]);
  return state.date === date
    ? { ...state, refresh }
    : { date, minutes: null, activities: [] as DetectedActivity[], sportCatalog: [] as string[], error: null, refresh };
}

const stagesCache = new Map<string, StagesResponse>();

export function useStages(date: string | null, reloadKey: number) {
  const [state, setState] = useState<{ date: string | null; stages: StagesResponse | null }>({
    date: null, stages: null,
  });
  useEffect(() => {
    if (!date) return;
    const key = `${reloadKey}:${date}`;
    const hit = stagesCache.get(key);
    if (hit) {
      setState({ date, stages: hit });
      return;
    }
    let live = true;
    api.stages(date).then(
      (r) => {
        stagesCache.set(key, r);
        if (live) setState({ date, stages: r });
      },
      () => live && setState({ date, stages: null }),
    );
    return () => {
      live = false;
    };
  }, [date, reloadKey]);
  return state.date === date ? state : { date, stages: null };
}

export function useNormals(days: number, reloadKey: number) {
  const [normals, setNormals] = useState<NormalsResponse | null>(null);
  useEffect(() => {
    let live = true;
    api.normals(days).then((r) => live && setNormals(r), () => live && setNormals(null));
    return () => {
      live = false;
    };
  }, [days, reloadKey]);
  return normals;
}

export function useRecoveryModel(reloadKey: number) {
  const [model, setModel] = useState<RecoveryModelInfo | null>(null);
  useEffect(() => {
    let live = true;
    api.recoveryModel().then((r) => live && setModel(r), () => live && setModel(null));
    return () => {
      live = false;
    };
  }, [reloadKey]);
  return model;
}

/** Starts a strap sync on the server and polls it until it finishes. */
export function useSync(onFinished: (s: SyncState) => void) {
  const [sync, setSync] = useState<SyncState | null>(null);
  const watching = useRef(false);
  const finished = useRef(onFinished);
  finished.current = onFinished;

  useEffect(() => {
    api.syncState().then(setSync, () => {});
  }, []);

  useEffect(() => {
    if (!sync?.running) {
      if (sync && watching.current) {
        watching.current = false;
        finished.current(sync);
      }
      return;
    }
    watching.current = true;
    const t = setTimeout(() => api.syncState().then(setSync, () => {}), 1000);
    return () => clearTimeout(t);
  }, [sync]);

  const start = useCallback(async () => {
    try {
      const s = await api.startSync();
      if (s.error && !s.running) throw new Error(s.error);
      setSync(s);
    } catch (e) {
      const s: SyncState = { running: false, message: null, error: (e as Error).message, chunks: 0, records: 0,
        newest: null, finished_at: Date.now() / 1000 };
      setSync(s);
      finished.current(s);
    }
  }, []);

  return { sync, start };
}

/** Adds the "in" class once the element scrolls into view. */
export function useReveal<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    // Anything already on screen shows at once; only content further down fades in as you scroll to it.
    if (!("IntersectionObserver" in window) || el.getBoundingClientRect().top < window.innerHeight) {
      el.classList.add("in");
      return;
    }
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting) {
        el.classList.add("in");
        io.disconnect();
      }
    }, { rootMargin: "0px 0px -8% 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return ref;
}

export function useStoredNumber(key: string, fallback: number) {
  const [value, setValue] = useState(() => {
    try {
      return Number(localStorage.getItem(key)) || fallback;
    } catch {
      return fallback;
    }
  });
  const set = useCallback((v: number) => {
    setValue(v);
    try {
      localStorage.setItem(key, String(v));
    } catch {
      /* private mode: keep it for this visit only */
    }
  }, [key]);
  return [value, set] as const;
}

/** Server facts for settings and first-run checks: database, version, last sync, imported days. */
export function useInfo(reloadKey: number) {
  const [info, setInfo] = useState<Info | null>(null);
  const [staleServer, setStaleServer] = useState(false);
  const [n, setN] = useState(0);
  useEffect(() => {
    let live = true;
    api.info().then(
      (i) => {
        if (!live) return;
        setInfo(i);
        setStaleServer((i.api_version ?? 0) < EXPECTED_API_VERSION);
      },
      (e: Error) => {
        if (!live) return;
        if (e.message.includes("404") || e.message.toLowerCase().includes("not found")) setStaleServer(true);
      },
    );
    return () => {
      live = false;
    };
  }, [reloadKey, n]);
  const refresh = useCallback(() => setN((x) => x + 1), []);
  return { info, staleServer, refresh };
}

/** The strap's status check (`offbeat status`), polled while it runs. */
export function useStrap() {
  const [snap, setSnap] = useState<StrapSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => api.strap().then((s) => (setSnap(s), s), () => null), []);
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    if (!snap?.status.running && !snap?.busy) return;
    const t = setTimeout(load, snap.status.running ? 700 : 2000);
    return () => clearTimeout(t);
  }, [snap, load]);
  const check = useCallback(async () => {
    setError(null);
    try {
      const r = await api.checkStrap();
      if (r.busy) setError(r.error ?? "The strap is busy.");
    } catch (e) {
      setError((e as Error).message);
    }
    load();
  }, [load]);
  return { snap, status: snap?.status ?? null, busy: snap?.busy ?? null, check, reload: load, error };
}

const LIVE_WINDOW_S = 120;

/** Live heart rate streamed from the server with Server-Sent Events. */
export function useLive() {
  const [state, setState] = useState<LiveState | null>(null);
  const [readings, setReadings] = useState<LiveReading[]>([]);
  const [error, setError] = useState<string | null>(null);
  const source = useRef<EventSource | null>(null);

  const listen = useCallback(() => {
    source.current?.close();
    const es = new EventSource("/api/live/events");
    source.current = es;
    es.onmessage = (m) => {
      const ev = JSON.parse(m.data) as LiveEvent;
      if (ev.type === "hr") {
        const r = { t: ev.t, hr: ev.hr, rr: ev.rr };
        setReadings((rs) => [...rs.filter((x) => x.t > r.t - LIVE_WINDOW_S && x.t < r.t), r]);
      } else {
        const { type: _t, ...st } = ev;
        setState(st);
        if (!st.running) {
          es.close();
          if (source.current === es) source.current = null;
        }
      }
    };
    es.onerror = () => {
      // The browser reconnects on its own; if the server is gone, say so once it gives up.
      if (es.readyState === EventSource.CLOSED) setError("Lost the connection to the dashboard server.");
    };
  }, []);

  // Pick up a session that is already running (another tab, or a reload).
  useEffect(() => {
    api.strap().then((s) => {
      setState(s.live);
      if (s.live.running) listen();
    }, () => {});
    return () => source.current?.close();
  }, [listen]);

  const start = useCallback(async () => {
    setError(null);
    setReadings([]);
    try {
      const r = await api.startLive();
      if (r.busy) {
        setError(r.error ?? "The strap is busy.");
        return;
      }
      setState(r);
      if (r.error || !r.running) {
        if (r.error) setError(r.error);
        return;
      }
      listen();
    } catch (e) {
      setError((e as Error).message);
    }
  }, [listen]);

  const stop = useCallback(async () => {
    try {
      setState(await api.stopLive());
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  return { state, readings, error, start, stop };
}

/** The written summary (`offbeat summarize`), run on the server in the background. */
export function useSummaryJob() {
  const [job, setJob] = useState<SummaryJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => api.summaryJob().then(setJob, (e: Error) => setError(e.message)), []);
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    if (!job?.running) return;
    const t = setTimeout(load, 1000);
    return () => clearTimeout(t);
  }, [job, load]);
  const start = useCallback(async (days: number) => {
    setError(null);
    try {
      setJob(await api.startSummary(days));
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  return { job, error, start };
}

/** Seconds since `since`, ticking once a second while `on`. */
export function useElapsed(since: number | null | undefined, on: boolean) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, [on]);
  return since ? Math.max(0, Math.round(now - since)) : 0;
}

export function useStoredFlag(key: string) {
  const [value, setValue] = useState(() => {
    try {
      return localStorage.getItem(key) === "1";
    } catch {
      return false;
    }
  });
  const set = useCallback((v: boolean) => {
    setValue(v);
    try {
      if (v) localStorage.setItem(key, "1");
      else localStorage.removeItem(key);
    } catch {
      /* private mode */
    }
  }, [key]);
  return [value, set] as const;
}

export type ThemePref = "system" | "light" | "dark";

const THEME_KEY = "offbeat.theme";

function readThemePref(): ThemePref {
  try {
    const v = localStorage.getItem(THEME_KEY);
    if (v === "light" || v === "dark") return v;
  } catch {
    /* private mode */
  }
  return "system";
}

/** Persisted color theme ("light" | "dark" | "system") synced to `document.documentElement[data-theme]`. */
export function useTheme() {
  const [pref, setPref] = useState<ThemePref>(readThemePref);
  const [systemDark, setSystemDark] = useState(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-color-scheme: dark)").matches
      : false,
  );

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = (ev: MediaQueryListEvent) => setSystemDark(ev.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    if (pref === "light" || pref === "dark") root.setAttribute("data-theme", pref);
    else root.removeAttribute("data-theme");
    try {
      if (pref === "system") localStorage.removeItem(THEME_KEY);
      else localStorage.setItem(THEME_KEY, pref);
    } catch {
      /* private mode */
    }
  }, [pref]);

  const resolved: "light" | "dark" = pref === "system" ? (systemDark ? "dark" : "light") : pref;
  // First click from "system" always flips the visible theme; next click selects the other explicit mode; third returns to "system".
  const nextPref: ThemePref = pref === "system"
    ? (systemDark ? "light" : "dark")
    : pref === (systemDark ? "light" : "dark")
      ? (systemDark ? "dark" : "light")
      : "system";
  const cycle = useCallback(() => setPref(nextPref), [nextPref]);

  return { pref, resolved, nextPref, cycle };
}
