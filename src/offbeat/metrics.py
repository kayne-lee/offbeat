"""Daily metrics computed locally from per-second strap records.

WHOOP computes its official scores on its servers, so these are estimates. Strain, sleep performance, sleep need and
recovery use the reverse-engineered formulas published by LeonardSEO/wearable5.0 (re/score_formulas.py, MIT),
fitted on one wearer's data: treat them as close approximations, not WHOOP's numbers.
"""
from __future__ import annotations

import bisect
import csv
import datetime as dt
import math
import statistics
from dataclasses import asdict, dataclass, replace

from .store import Sample, Store

BASE_SLEEP_NEED_MS = 8 * 3600 * 1000
STRAP_RHR_OFFSET = 4.6  # the strap's resting HR reads ~4.6 bpm below WHOOP's (wearable5.0 FINDINGS)


# --- formulas from wearable5.0 re/score_formulas.py (MIT) -------------------------------------------------------

def day_strain(minute_hr: list[float]) -> float:
    """Cardio load from per-minute mean HR. Days with mostly muscular workouts read low."""
    load = sum(math.exp(0.065 * (h - 100)) for h in minute_hr if h >= 94)
    return 0.78115 * load ** 0.40855


def strain_need_ms(strain: float) -> float:
    return 25995.162137 * strain ** 0.728090984 * math.exp(0.167421361 * strain)


def sleep_performance(asleep_ms: float, need_ms: float, consistency: float = 0) -> float:
    c = consistency or 80
    return max(0.0, min(100.0, 94.81929 - 4.67893 * (asleep_ms / need_ms) ** -2.88390 + 0.23588 * (c - 80)))


def recovery_estimate(history: list[tuple[float, float]], hrv: float, sleep_perf: float, rhr_whoop_scale: float) -> float:
    """Logistic over HRV against a baseline that shrinks from a population prior to your own mean."""
    n = len(history)
    base = math.exp((5.0265 * math.log(103.2555) + sum(math.log(h) for h, _ in history)) / (5.0265 + n))
    s_ref = sum(s for _, s in history) / n if n else sleep_perf
    z = 1.57883 + 2.45494 * math.log(hrv / base) + 0.20044 * (sleep_perf - s_ref) / 10 - 0.11481 * (rhr_whoop_scale - 60)
    return 100 / (1 + math.exp(-z))


# --- signal processing ------------------------------------------------------------------------------------------

def sleep_periods(samples: list[Sample], max_gap_s: int = 900, min_len_s: int = 1800) -> list[tuple[int, int]]:
    """(start, end) runs of the strap's SLEEP band state, merging gaps up to max_gap_s."""
    periods: list[list[int]] = []
    for s in samples:
        if s.state != "SLEEP":
            continue
        if periods and s.t - periods[-1][1] <= max_gap_s:
            periods[-1][1] = s.t
        else:
            periods.append([s.t, s.t])
    return [(a, b) for a, b in periods if b - a >= min_len_s]


def rmssd(rr_ms: list[int]) -> float | None:
    """RMSSD over clean successive pairs: 300-2000 ms beats, and no jump above 20 % (ectopic/artifact)."""
    diffs = [b - a for a, b in zip(rr_ms, rr_ms[1:])
             if 300 <= a <= 2000 and 300 <= b <= 2000 and abs(b - a) <= 0.2 * a]
    if len(diffs) < 20:
        return None
    return math.sqrt(sum(d * d for d in diffs) / len(diffs))


def windowed(samples: list[Sample], seconds: int) -> list[list[Sample]]:
    out: list[list[Sample]] = []
    for s in samples:
        if out and s.t - out[-1][0].t < seconds:
            out[-1].append(s)
        else:
            out.append([s])
    return out


def rr_beats(window: list[Sample]) -> list[int]:
    """R-R intervals in time order, with a break (0) wherever records are more than 3 s apart."""
    beats: list[int] = []
    prev = None
    for s in window:
        if prev is not None and s.t - prev > 3:
            beats.append(0)
        beats.extend(s.rr)
        prev = s.t
    return beats


def nightly_hrv(sleep: list[Sample]) -> float | None:
    """Median of 5-minute RMSSD values across the main sleep."""
    vals = [v for w in windowed(sleep, 300) if (v := rmssd(rr_beats(w))) is not None]
    return round(statistics.median(vals), 1) if vals else None


def resting_hr(sleep: list[Sample]) -> float | None:
    """Lowest 5-minute mean heart rate during sleep."""
    means = [statistics.fmean(hrs) for w in windowed(sleep, 300) if len(hrs := [s.hr for s in w if s.hr]) >= 60]
    return round(min(means), 1) if means else None


def minute_hr(samples: list[Sample]) -> list[float]:
    buckets: dict[int, list[int]] = {}
    for s in samples:
        if s.hr:
            buckets.setdefault(s.t // 60, []).append(s.hr)
    return [statistics.fmean(v) for _, v in sorted(buckets.items())]


def step_count(samples: list[Sample]) -> int:
    """Sum of increments of the strap's 16-bit step counter, ignoring resets and implausible jumps."""
    total, prev = 0, None
    for s in samples:
        if s.steps is None:
            continue
        if prev is not None:
            d = (s.steps - prev) % 65536
            if d < 500:
                total += d
        prev = s.steps
    return total


# --- daily rollup -----------------------------------------------------------------------------------------------

@dataclass
class Day:
    date: str
    sleep_start: str | None = None
    sleep_end: str | None = None
    asleep_h: float | None = None
    hrv_ms: float | None = None
    resting_hr: float | None = None
    skin_temp_c: float | None = None
    spo2_pct: float | None = None
    sleep_need_h: float | None = None
    sleep_perf: float | None = None
    recovery: float | None = None
    strain: float | None = None
    steps: int | None = None
    max_hr: int | None = None
    coverage_h: float | None = None
    source: str | None = None  # "strap" (computed here) or "whoop" (from an imported WHOOP export)

    def row(self) -> dict:
        return asdict(self)


def _ts(day: dt.date, hour: int, tz) -> int:
    return int(dt.datetime.combine(day, dt.time(hour), tz).timestamp())


def compute_days(store: Store, days: int, tz=None, today: dt.date | None = None,
                 imported: dict[str, Day] | None = None) -> list[Day]:
    """Metrics for the last `days` days, with up to 30 earlier days used as the recovery baseline.

    Days the strap has no night for are filled from an imported WHOOP export (WHOOP's own scores), when there is
    one. Those nights also count toward the recovery baseline, so recovery works from the first synced night."""
    from .whoop_export import whoop_days

    imported = whoop_days(store) if imported is None else imported
    tz = tz or dt.datetime.now().astimezone().tzinfo
    today = today or dt.datetime.now(tz).date()
    first = today - dt.timedelta(days=days - 1)
    warmup = first - dt.timedelta(days=30)
    all_samples = store.samples(_ts(warmup - dt.timedelta(days=1), 12, tz), _ts(today + dt.timedelta(days=1), 0, tz))

    times = [s.t for s in all_samples]

    def between(a: int, b: int) -> list[Sample]:
        return all_samples[bisect.bisect_left(times, a):bisect.bisect_left(times, b)]

    history: list[tuple[float, float]] = []
    prev_strain: float | None = None
    out: list[Day] = []
    d = warmup
    while d <= today:
        day = Day(d.isoformat())
        awake = between(_ts(d, 0, tz), _ts(d + dt.timedelta(days=1), 0, tz))
        if awake:
            day.coverage_h = round(len(awake) / 3600, 1)
            day.strain = round(day_strain(minute_hr(awake)), 1)
            day.steps = step_count(awake)
            day.max_hr = max((s.hr for s in awake if s.hr), default=None)
        # main sleep: the longest sleep period that ends on this day before 18:00
        window = between(_ts(d - dt.timedelta(days=1), 12, tz), _ts(d, 18, tz))
        periods = [p for p in sleep_periods(window) if p[1] >= _ts(d, 0, tz)]
        if periods:
            a, b = max(periods, key=lambda p: p[1] - p[0])
            sleep = [s for s in window if a <= s.t <= b]
            asleep_ms = sum(1 for s in sleep if s.state == "SLEEP") * 1000
            day.sleep_start = dt.datetime.fromtimestamp(a, tz).strftime("%H:%M")
            day.sleep_end = dt.datetime.fromtimestamp(b, tz).strftime("%H:%M")
            day.asleep_h = round(asleep_ms / 3.6e6, 2)
            day.hrv_ms = nightly_hrv(sleep)
            day.resting_hr = resting_hr(sleep)
            temps = [s.skin_c for s in sleep if s.skin_c]
            day.skin_temp_c = round(statistics.median(temps), 2) if temps else None
            spo2 = [s.spo2 for s in sleep if s.spo2]
            day.spo2_pct = round(statistics.median(spo2), 1) if spo2 else None
            need = BASE_SLEEP_NEED_MS + (strain_need_ms(prev_strain) if prev_strain else 0)
            day.sleep_need_h = round(need / 3.6e6, 2)
            if asleep_ms:
                day.sleep_perf = round(sleep_performance(asleep_ms, need), 0)
            if day.hrv_ms and day.resting_hr and day.sleep_perf is not None:
                day.recovery = round(recovery_estimate(history, day.hrv_ms, day.sleep_perf,
                                                       day.resting_hr + STRAP_RHR_OFFSET), 0)
                history.append((day.hrv_ms, day.sleep_perf))
        if day.asleep_h is not None or day.coverage_h is not None:
            day.source = "strap"
        if day.asleep_h is None and d.isoformat() in imported:
            day = replace(imported[d.isoformat()])
            if day.hrv_ms and day.sleep_perf is not None:
                history.append((day.hrv_ms, day.sleep_perf))
        prev_strain = day.strain
        if d >= first:
            out.append(day)
        d += dt.timedelta(days=1)
    return out


def _parse_hm(value: str | None) -> int | None:
    if not value or ":" not in value:
        return None
    parts = value.split(":", 1)
    try:
        h, m = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return h * 60 + m


def _circular_stats(minutes: list[int]) -> tuple[str | None, int | None]:
    if not minutes:
        return None, None
    angles = [2 * math.pi * m / 1440 for m in minutes]
    mean_angle = math.atan2(sum(math.sin(a) for a in angles), sum(math.cos(a) for a in angles))
    mean_min = round(mean_angle * 1440 / (2 * math.pi)) % 1440
    diffs = [((m - mean_min + 720) % 1440) - 720 for m in minutes]
    sd = round(math.sqrt(sum(d * d for d in diffs) / len(diffs)))
    return f"{mean_min // 60:02d}:{mean_min % 60:02d}", sd


def sleep_consistency(days: list[Day] | list[dict]) -> dict:
    """Typical sleep onset/offset and variability (minutes SD and 0-100 consistency score)."""
    onsets: list[int] = []
    offsets: list[int] = []
    for d in days:
        start = d["sleep_start"] if isinstance(d, dict) else d.sleep_start
        end = d["sleep_end"] if isinstance(d, dict) else d.sleep_end
        s_min = _parse_hm(start)
        e_min = _parse_hm(end)
        if s_min is not None and e_min is not None:
            onsets.append(s_min)
            offsets.append(e_min)
    onset_avg, onset_sd = _circular_stats(onsets)
    offset_avg, offset_sd = _circular_stats(offsets)
    consistency_pct = None
    if len(onsets) >= 2 and onset_sd is not None and offset_sd is not None:
        consistency_pct = max(0, min(100, round(100 - (onset_sd + offset_sd) * 0.55)))
    return {
        "onset_avg": onset_avg,
        "offset_avg": offset_avg,
        "onset_sd_min": onset_sd,
        "offset_sd_min": offset_sd,
        "consistency_pct": consistency_pct,
        "nights": len(onsets),
    }


def write_daily_csv(days: list[Day], f) -> None:
    """Write daily summary rows to a text stream as CSV."""
    w = csv.DictWriter(f, fieldnames=list(days[0].row()) if days else ["date"])
    w.writeheader()
    for d in days:
        w.writerow(d.row())


def write_seconds_csv(samples, f) -> None:
    """Write per-second biometric samples to a text stream as CSV."""
    w = csv.writer(f)
    w.writerow(["unix_s", "heart_rate", "rr_ms", "skin_temp_c", "spo2_percent", "band_state", "steps"])
    for s in samples:
        w.writerow([s.t, s.hr, " ".join(map(str, s.rr)), s.skin_c, s.spo2, s.state, s.steps])
