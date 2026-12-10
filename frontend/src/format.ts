import type { Day } from "./api";

export const isNum = (v: unknown): v is number => typeof v === "number" && !Number.isNaN(v);

export function parseDate(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}

export const fmtDate = (iso: string, opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" }) =>
  parseDate(iso).toLocaleDateString(undefined, opts);
export const fmtLong = (iso: string) => fmtDate(iso, { weekday: "long", month: "long", day: "numeric" });
export const fmtShortDay = (iso: string) => fmtDate(iso, { weekday: "short", month: "short", day: "numeric" });
export const fmtClock = (unix: number) =>
  new Date(unix * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });

/** Hours as [h, m]. */
export function hm(h: number | null | undefined): [number, number] | null {
  if (!isNum(h)) return null;
  const m = Math.round(h * 60);
  return [Math.floor(m / 60), m % 60];
}

export function fmtH(h: number | null | undefined): string {
  const v = hm(h);
  return v ? `${v[0]}h ${String(v[1]).padStart(2, "0")}m` : "-";
}

export const fmtNum = (v: number | null | undefined, digits = 0) =>
  isNum(v) ? v.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits }) : "-";

export type Zone = "green" | "yellow" | "red";
export const zone = (rec: number | null | undefined): Zone | null =>
  !isNum(rec) ? null : rec >= 67 ? "green" : rec >= 34 ? "yellow" : "red";
export const ZONE_NAME: Record<Zone, string> = { green: "Recovered", yellow: "Steady", red: "Run down" };

export function ago(ts: number | null): string {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 90) return "just now";
  if (s < 3600) {
    const m = Math.round(s / 60);
    return `${m} ${m === 1 ? "minute" : "minutes"} ago`;
  }
  if (s < 86400 * 1.5) {
    const h = Math.round(s / 3600);
    return `${h} ${h === 1 ? "hour" : "hours"} ago`;
  }
  const d = Math.round(s / 86400);
  return `${d} ${d === 1 ? "day" : "days"} ago`;
}

export const hasData = (d: Day | undefined) => !!d && (isNum(d.asleep_h) || isNum(d.coverage_h));

/** Round tick values between lo and hi. */
export function niceTicks(lo: number, hi: number, count = 3): number[] {
  const step0 = (hi - lo || 1) / count;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= step0) ?? 10 * mag;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
  return out;
}

export function fmtBytes(n: number | null | undefined): string {
  if (!isNum(n)) return "-";
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB"];
  let v = n / 1024, i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toLocaleString(undefined, { maximumFractionDigits: v < 10 ? 1 : 0 })} ${units[i]}`;
}

export function fmtDuration(s: number): string {
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m}m ${String(s % 60).padStart(2, "0")}s` : `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
}

export const fmtDateTime = (unix: number) =>
  new Date(unix * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });

/** Local calendar date as YYYY-MM-DD. */
export function isoDate(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function addDays(iso: string, n: number): string {
  const d = parseDate(iso);
  d.setDate(d.getDate() + n);
  return isoDate(d);
}

/** "HH:MM" as minutes relative to midnight, with afternoon/evening times negative (23:30 is -30), so nights line up. */
export function nightMinutes(hhmm: string | null | undefined): number | null {
  if (!hhmm) return null;
  const [h, m] = hhmm.split(":").map(Number);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
  const v = h * 60 + m;
  return v >= 16 * 60 ? v - 24 * 60 : v;
}

export function fmtNightMinutes(v: number): string {
  const m = ((Math.round(v) % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

/** Mean and standard deviation (minutes) of a list of night-relative times; null with fewer than 2. */
export function spread(vals: number[]): { mean: number; sd: number } | null {
  if (vals.length < 2) return null;
  const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
  const sd = Math.sqrt(vals.reduce((a, b) => a + (b - mean) ** 2, 0) / (vals.length - 1));
  return { mean, sd };
}
