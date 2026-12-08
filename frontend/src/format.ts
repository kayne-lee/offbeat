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
  return v ? `${v[0]}h ${String(v[1]).padStart(2, "0")}m` : "–";
}

export const fmtNum = (v: number | null | undefined, digits = 0) =>
  isNum(v) ? v.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits }) : "–";

export function fmtBytes(bytes: number | null | undefined): string {
  if (!isNum(bytes)) return "–";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function hmToMinutes(hmStr: string | null | undefined): number | null {
  if (!hmStr || !hmStr.includes(":")) return null;
  const [h, m] = hmStr.split(":").map(Number);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
  return h * 60 + m;
}

export type Zone = "green" | "yellow" | "red";
export const zone = (rec: number | null | undefined): Zone | null =>
  !isNum(rec) ? null : rec >= 67 ? "green" : rec >= 34 ? "yellow" : "red";
export const ZONE_NAME: Record<Zone, string> = { green: "Recovered", yellow: "Steady", red: "Run down" };

export function ago(ts: number | null | undefined): string {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} minutes ago`;
  if (s < 86400 * 1.5) return `${Math.round(s / 3600)} hours ago`;
  return `${Math.round(s / 86400)} days ago`;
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
