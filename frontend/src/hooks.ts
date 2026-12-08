import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type LiveSample,
  type LiveState,
  type Minute,
  type SettingsInfo,
  type StrapStatus,
  type SummarizeState,
  type Summary,
  type SyncState,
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

const dayCache = new Map<string, Minute[]>();

export function useDayMinutes(date: string | null, reloadKey: number) {
  const [state, setState] = useState<{ date: string | null; minutes: Minute[] | null; error: string | null }>({
    date: null, minutes: null, error: null,
  });
  useEffect(() => {
    if (!date) return;
    const key = `${reloadKey}:${date}`;
    const hit = dayCache.get(key);
    if (hit) {
      setState({ date, minutes: hit, error: null });
      return;
    }
    let live = true;
    api.day(date).then(
      (r) => {
        dayCache.set(key, r.minutes);
        if (live) setState({ date, minutes: r.minutes, error: null });
      },
      (e: Error) => live && setState({ date, minutes: null, error: e.message }),
    );
    return () => {
      live = false;
    };
  }, [date, reloadKey]);
  return state.date === date ? state : { date, minutes: null, error: null };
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
    const t = setTimeout(() => api.syncState().then(setSync, () => {}), 800);
    return () => clearTimeout(t);
  }, [sync]);

  const start = useCallback(async () => {
    try {
      const s = await api.startSync();
      if (s.error && !s.running) throw new Error(s.error);
      setSync(s);
    } catch (e) {
      finished.current({
        running: false,
        phase: "error",
        message: null,
        error: (e as Error).message,
        chunks: 0,
        records: 0,
        newest: null,
        finished_at: null,
      });
    }
  }, []);

  return { sync, start };
}

/** Loads passive strap/DB status and runs on-demand BLE status probes. */
export function useStrapStatus(reloadKey: number) {
  const [status, setStatus] = useState<StrapStatus | null>(null);
  const [checking, setChecking] = useState(false);

  const refreshPassive = useCallback(() => {
    api.strapStatus().then(setStatus, () => {});
  }, []);

  useEffect(() => {
    refreshPassive();
  }, [reloadKey, refreshPassive]);

  const check = useCallback(async (): Promise<StrapStatus | null> => {
    setChecking(true);
    try {
      const res = await api.checkStrapStatus();
      if (res.busy && !res.strap && res.error) {
        setStatus((prev) => prev ? { ...prev, busy: true, operation: res.operation ?? prev.operation, error: res.error } : res);
        return res;
      }
      setStatus(res);
      return res;
    } catch (e) {
      const msg = (e as Error).message;
      setStatus((prev) => prev ? { ...prev, error: msg } : null);
      return null;
    } finally {
      setChecking(false);
    }
  }, []);

  return { status, checking, check, refreshPassive };
}

/** Manages live heart-rate streaming over Server-Sent Events (or a clearly-labelled demo simulation). */
export function useLiveHr(demo: boolean) {
  const [live, setLive] = useState<LiveState | null>(null);
  const [samples, setSamples] = useState<LiveSample[]>([]);
  const [simulating, setSimulating] = useState(false);
  const esRef = useRef<EventSource | null>(null);
  const simTimerRef = useRef<number | null>(null);

  const closeStream = useCallback(() => {
    if (esRef.current) {
      esRef.current.close();
      esRef.current = null;
    }
  }, []);

  const openStream = useCallback(() => {
    closeStream();
    const es = new EventSource("/api/live/stream");
    esRef.current = es;
    es.addEventListener("status", (ev) => {
      try {
        setLive(JSON.parse((ev as MessageEvent).data));
      } catch { /* ignore */ }
    });
    es.addEventListener("hr", (ev) => {
      try {
        const s = JSON.parse((ev as MessageEvent).data) as LiveSample;
        setSamples((prev) => [...prev.slice(-119), s]);
        setLive((prev) => prev ? {
          ...prev,
          hr: s.hr,
          rr: s.rr,
          last_sample_at: s.t,
          samples_count: prev.samples_count + 1,
        } : prev);
      } catch { /* ignore */ }
    });
    es.addEventListener("error", (ev) => {
      if ((ev as MessageEvent).data) {
        try {
          setLive(JSON.parse((ev as MessageEvent).data));
        } catch { /* ignore */ }
      }
    });
    es.addEventListener("done", (ev) => {
      try {
        setLive(JSON.parse((ev as MessageEvent).data));
      } catch { /* ignore */ }
      closeStream();
    });
    es.onerror = () => {
      api.liveState().then((s) => {
        setLive(s);
        if (!s.running) closeStream();
      }, () => closeStream());
    };
  }, [closeStream]);

  useEffect(() => {
    api.liveState().then((s) => {
      setLive(s);
      if (s.running) openStream();
    }, () => {});
    return () => {
      closeStream();
      if (simTimerRef.current !== null) window.clearInterval(simTimerRef.current);
    };
  }, [openStream, closeStream]);

  const start = useCallback(async () => {
    if (demo) return;
    setSamples([]);
    const res = await api.startLive();
    setLive(res);
    if (res.running) openStream();
  }, [demo, openStream]);

  const stop = useCallback(async () => {
    if (simulating) {
      if (simTimerRef.current !== null) {
        window.clearInterval(simTimerRef.current);
        simTimerRef.current = null;
      }
      setSimulating(false);
      return;
    }
    const res = await api.stopLive();
    setLive(res);
    closeStream();
  }, [simulating, closeStream]);

  const startDemoSim = useCallback(() => {
    if (!demo || simulating) return;
    setSamples([]);
    setSimulating(true);
    let tick = 0;
    const push = () => {
      tick += 1;
      const hr = Math.round(64 + 4 * Math.sin(tick / 4) + ((tick % 5) - 2));
      const rr = [Math.round(60000 / hr), Math.round(60000 / (hr + 1))];
      setSamples((prev) => [...prev.slice(-119), { t: Date.now() / 1000, hr, rr }]);
    };
    push();
    simTimerRef.current = window.setInterval(push, 1000);
  }, [demo, simulating]);

  return { live, samples, simulating, start, stop, startDemoSim };
}

/** Runs and polls the local Hugging Face written summary job. */
export function useSummarize() {
  const [state, setState] = useState<SummarizeState | null>(null);

  useEffect(() => {
    api.summarizeState().then(setState, () => {});
  }, []);

  useEffect(() => {
    if (!state?.running) return;
    const t = setTimeout(() => api.summarizeState().then(setState, () => {}), 800);
    return () => clearTimeout(t);
  }, [state]);

  const generate = useCallback(async (days: number) => {
    const res = await api.startSummarize(days);
    setState(res);
  }, []);

  return { state, generate };
}

export function useSettings(reloadKey: number) {
  const [settings, setSettings] = useState<SettingsInfo | null>(null);
  useEffect(() => {
    api.settings().then(setSettings, () => {});
  }, [reloadKey]);
  return settings;
}

/** Adds the "in" class once the element scrolls into view. */
export function useReveal<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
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
