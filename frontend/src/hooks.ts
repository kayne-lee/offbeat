import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Minute, type Summary, type SyncState } from "./api";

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
    const t = setTimeout(() => api.syncState().then(setSync, () => {}), 1000);
    return () => clearTimeout(t);
  }, [sync]);

  const start = useCallback(async () => {
    try {
      const s = await api.startSync();
      if (s.error && !s.running) throw new Error(s.error);
      setSync(s);
    } catch (e) {
      finished.current({ running: false, message: null, error: (e as Error).message, chunks: 0, records: 0,
        newest: null, finished_at: null });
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
