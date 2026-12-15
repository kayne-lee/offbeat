"""Daily metrics computed locally from per-second strap records.

WHOOP computes its official scores on its servers, so these are estimates. Strain, sleep performance, sleep need and
recovery use the reverse-engineered formulas published by LeonardSEO/wearable5.0 (re/score_formulas.py, MIT),
fitted on one wearer's data: treat them as close approximations, not WHOOP's numbers.
"""
from __future__ import annotations

import bisect
import datetime as dt
import math
import statistics
from dataclasses import asdict, dataclass, replace

from .store import Sample, Store

BASE_SLEEP_NEED_MS = 8 * 3600 * 1000
STRAP_RHR_OFFSET = 4.6  # the strap's resting HR reads ~4.6 bpm below WHOOP's (wearable5.0 FINDINGS)
MAIN_SLEEP_MERGE_GAP_S = 2 * 3600  # shorter wake gaps stay part of the same night's sleep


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
    z = max(-50.0, min(50.0, z))
    return 100 / (1 + math.exp(-z))


# --- signal processing ------------------------------------------------------------------------------------------

def _has_real_imu(samples: list[Sample]) -> bool:
    """True when samples carry real non-zero accelerometer readings (vs synthetic tests with None or constant 0.0)."""
    return any(s.dyn_accel_g is not None and s.dyn_accel_g > 0.0 for s in samples)


def _minute_buckets(samples: list[Sample]) -> list[tuple[int, list[Sample]]]:
    buckets: dict[int, list[Sample]] = {}
    for s in samples:
        buckets.setdefault((s.t // 60) * 60, []).append(s)
    return sorted(buckets.items())


def _is_quiescent_in_bed_gap(gap: list[Sample], sleep_hr_med: float | None) -> bool:
    """True when a gap between strap SLEEP runs is a continuous low-motion in-bed stretch (not awake & walking)."""
    if not gap or not _has_real_imu(gap):
        return False
    # If the strap explicitly entered WAKE for more than a tiny fraction, treat as truly awake (e.g. before a nap).
    wake_frac = sum(1 for s in gap if s.state == "WAKE") / len(gap)
    if wake_frac > 0.15:
        return False
    if step_count(gap) >= 30:
        return False
    accels = [s.dyn_accel_g for s in gap if s.dyn_accel_g is not None]
    if not accels or statistics.fmean(accels) >= 0.06:
        return False
    hrs = [s.hr for s in gap if s.hr]
    if hrs and sleep_hr_med is not None and statistics.fmean(hrs) > sleep_hr_med + 20.0:
        return False
    return True


def _extend_still_onset(
    samples: list[Sample],
    start_ts: int,
    sleep_hr_med: float | None,
    max_extend_s: int = 7200,
) -> int:
    """Walk backward from a SLEEP anchor into contiguous quiescent STILL minutes (sleep onset missed by strap)."""
    lo = start_ts - max_extend_s
    pre = [s for s in samples if lo <= s.t < start_ts]
    if not pre or not _has_real_imu(pre):
        return start_ts
    buckets = _minute_buckets(pre)
    new_start = start_ts
    prev_m = (start_ts // 60) * 60
    brief_motion = 0
    for mts, g in reversed(buckets):
        if prev_m - mts > 120:
            break
        still_frac = sum(1 for s in g if s.state == "STILL") / len(g)
        accels = [s.dyn_accel_g for s in g if s.dyn_accel_g is not None]
        hrs = [s.hr for s in g if s.hr]
        if still_frac < 0.8 or step_count(g) > 0:
            break
        quiescent = (
            accels
            and statistics.fmean(accels) < 0.05
            and (sleep_hr_med is None or not hrs or statistics.fmean(hrs) <= sleep_hr_med + 10.0)
        )
        if quiescent:
            new_start = g[0].t
            brief_motion = 0
        elif brief_motion < 2 and accels and statistics.fmean(accels) < 0.15:
            # Allow a brief roll-over in bed without aborting onset extension.
            brief_motion += 1
        else:
            break
        prev_m = mts
    return new_start


def sleep_periods(samples: list[Sample], max_gap_s: int = 3600, min_len_s: int = 1800) -> list[tuple[int, int]]:
    """(start, end) runs of the strap's SLEEP band state, merging gaps up to max_gap_s seconds.

    When real 1 Hz IMU data is present and using the standard gap limit (>= 3600 s), also bridges longer
    quiescent in-bed UP/STILL dropouts (up to 3.5 h, near-zero steps and low wrist motion) and extends
    backward into contiguous quiescent STILL onset so fragmented strap SLEEP flags don't chop a night in half.
    """
    raw_runs: list[list[int]] = []
    for s in samples:
        if s.state != "SLEEP":
            continue
        if raw_runs and s.t - raw_runs[-1][1] - 1 <= max_gap_s:
            raw_runs[-1][1] = s.t
        else:
            raw_runs.append([s.t, s.t])

    if not raw_runs:
        return []

    has_imu = max_gap_s >= 3600 and _has_real_imu(samples)
    if has_imu:
        sleep_hrs = [s.hr for s in samples if s.state == "SLEEP" and s.hr]
        sleep_hr_med = statistics.median(sleep_hrs) if sleep_hrs else None
        times = [s.t for s in samples]
        merged: list[list[int]] = [raw_runs[0]]
        for run in raw_runs[1:]:
            gap_s = run[0] - merged[-1][1] - 1
            if gap_s <= 12600:
                i0 = bisect.bisect_right(times, merged[-1][1])
                i1 = bisect.bisect_left(times, run[0])
                if _is_quiescent_in_bed_gap(samples[i0:i1], sleep_hr_med):
                    merged[-1][1] = run[1]
                    continue
            merged.append(run)
        for run in merged:
            run[0] = _extend_still_onset(samples, run[0], sleep_hr_med)
        raw_runs = merged

    return [(a, b) for a, b in raw_runs if b - a + 1 >= min_len_s]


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
    """R-R intervals in time order, with a break (0) wherever non-empty records are more than 3 s apart."""
    beats: list[int] = []
    prev = None
    for s in window:
        if not s.rr:
            continue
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
    recovery_model: str | None = None  # "personal", "default", or "whoop" when recovery is set
    wake_min: float | None = None
    light_min: float | None = None
    deep_min: float | None = None
    rem_min: float | None = None
    stages_model: str | None = None  # "default", "personalized", or "whoop"

    def row(self) -> dict:
        return asdict(self)


def _ts(day: dt.date, hour: int, tz) -> int:
    return int(dt.datetime.combine(day, dt.time(hour), tz).timestamp())


def main_sleep_samples(window: list[Sample], d: dt.date, tz) -> tuple[int, int, list[Sample]] | None:
    """Return (start_ts, end_ts, samples) for the main sleep ending on date `d` before 18:00.

    Starts with the longest sleep period, then includes adjacent periods separated by less than
    MAIN_SLEEP_MERGE_GAP_S of wake time so a split night keeps its later stages and sleep timing.
    """
    periods = [p for p in sleep_periods(window) if p[1] >= _ts(d, 0, tz)]
    if not periods:
        return None
    main_idx = max(range(len(periods)), key=lambda i: periods[i][1] - periods[i][0])
    a, b = periods[main_idx]
    for start, end in reversed(periods[:main_idx]):
        if a - end - 1 >= MAIN_SLEEP_MERGE_GAP_S:
            break
        a = start
    for start, end in periods[main_idx + 1:]:
        if start - b - 1 >= MAIN_SLEEP_MERGE_GAP_S:
            break
        b = end
    return a, b, [s for s in window if a <= s.t <= b]


def compute_days(store: Store, days: int, tz=None, today: dt.date | None = None,
                 imported: dict[str, Day] | None = None, lead: int = 0,
                 include_stages: bool = True) -> list[Day]:
    """Metrics for the last `days` days, with up to 30 earlier days used as the recovery baseline.

    Days the strap has no night for are filled from an imported WHOOP export (WHOOP's own scores), when there is
    one. Those nights also count toward the recovery baseline, so recovery works from the first synced night.

    `lead` (at most 30) also returns that many days before the first one, for baselines, without changing any score."""
    from .personal_recovery import load_recovery_model
    from .sleep_stages import personal_priors_from_store, stage_night
    from .whoop_export import whoop_days

    imported = whoop_days(store) if imported is None else imported
    model = load_recovery_model(store)
    use_personal = model is not None and model.active
    personal_priors = personal_priors_from_store(store) if include_stages else None
    tz = tz or dt.datetime.now().astimezone().tzinfo
    today = today or dt.datetime.now(tz).date()
    first = today - dt.timedelta(days=days - 1)
    warmup = first - dt.timedelta(days=30)
    all_samples = store.samples(_ts(warmup - dt.timedelta(days=1), 12, tz), _ts(today + dt.timedelta(days=1), 0, tz))

    times = [s.t for s in all_samples]

    def between(a: int, b: int) -> list[Sample]:
        return all_samples[bisect.bisect_left(times, a):bisect.bisect_left(times, b)]

    history: list[tuple[float, float]] = []
    personal_history: list[tuple[float, float, float]] = []
    if use_personal and model is not None:
        warmup_iso = warmup.isoformat()
        prior = [
            imported[k] for k in sorted(imported)
            if k < warmup_iso and imported[k].hrv_ms and imported[k].hrv_ms > 0
            and imported[k].resting_hr and imported[k].resting_hr > 0
            and imported[k].sleep_perf is not None
        ]
        for imp in prior[-model.baseline_window:]:
            personal_history.append((imp.hrv_ms, imp.sleep_perf, imp.resting_hr))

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
        # main sleep: the longest period ending on this day before 18:00, plus nearby split periods
        window = between(_ts(d - dt.timedelta(days=1), 12, tz), _ts(d, 18, tz))
        found = main_sleep_samples(window, d, tz)
        if found is not None:
            a, b, sleep = found
            sleep_only = [s for s in sleep if s.state == "SLEEP"]
            asleep_ms = len(sleep_only) * 1000
            stages = None
            if include_stages and (d >= first or _has_real_imu(sleep)):
                stages = stage_night(sleep, personal_priors=personal_priors)
            if stages is not None and _has_real_imu(sleep):
                staged_asleep_ms = int(round(
                    (stages.totals_min["light"] + stages.totals_min["deep"] + stages.totals_min["rem"]) * 60_000
                ))
                if staged_asleep_ms > asleep_ms:
                    asleep_ms = staged_asleep_ms
            day.sleep_start = dt.datetime.fromtimestamp(a, tz).strftime("%H:%M")
            day.sleep_end = dt.datetime.fromtimestamp(b, tz).strftime("%H:%M")
            day.asleep_h = round(asleep_ms / 3.6e6, 2)
            day.hrv_ms = nightly_hrv(sleep_only)
            day.resting_hr = resting_hr(sleep_only)
            temps = [s.skin_c for s in sleep_only if s.skin_c]
            day.skin_temp_c = round(statistics.median(temps), 2) if temps else None
            spo2 = [s.spo2 for s in sleep_only if s.spo2]
            day.spo2_pct = round(statistics.median(spo2), 1) if spo2 else None
            need = BASE_SLEEP_NEED_MS + (strain_need_ms(prev_strain) if prev_strain else 0)
            day.sleep_need_h = round(need / 3.6e6, 2)
            if asleep_ms:
                day.sleep_perf = round(sleep_performance(asleep_ms, need), 0)
            if day.hrv_ms and day.hrv_ms > 0 and day.resting_hr and day.sleep_perf is not None:
                if use_personal and model is not None:
                    hrv_w = day.hrv_ms * model.hrv_scale
                    rhr_w = day.resting_hr + model.rhr_offset
                    day.recovery = round(model.predict(personal_history, hrv_w, day.sleep_perf, rhr_w), 0)
                    day.recovery_model = "personal"
                    personal_history.append((hrv_w, day.sleep_perf, rhr_w))
                else:
                    day.recovery = round(recovery_estimate(history[-30:], day.hrv_ms, day.sleep_perf,
                                                           day.resting_hr + STRAP_RHR_OFFSET), 0)
                    day.recovery_model = "default"
                history.append((day.hrv_ms, day.sleep_perf))
            if stages is not None and d >= first:
                day.wake_min = stages.totals_min["wake"]
                day.light_min = stages.totals_min["light"]
                day.deep_min = stages.totals_min["deep"]
                day.rem_min = stages.totals_min["rem"]
                day.stages_model = stages.model
        if day.asleep_h is not None or day.coverage_h is not None:
            day.source = "strap"
        if day.asleep_h is None and d.isoformat() in imported:
            day = replace(imported[d.isoformat()])
            if day.recovery is not None and day.recovery_model is None:
                day.recovery_model = "whoop"
            if day.hrv_ms and day.hrv_ms > 0 and day.sleep_perf is not None:
                history.append((day.hrv_ms, day.sleep_perf))
                if day.resting_hr and day.hrv_ms > 0 and day.resting_hr > 0:
                    personal_history.append((day.hrv_ms, day.sleep_perf, day.resting_hr))
        prev_strain = day.strain
        if d >= first - dt.timedelta(days=lead):
            out.append(day)
        d += dt.timedelta(days=1)
    return out


def day_minute_series(
    samples: list[Sample],
    day: dt.date,
    tz=None,
    *,
    personal_priors=None,
) -> list[dict]:
    """Per-minute heart rate and sleep/wake state from 20:00 the previous evening through `day`."""
    from .sleep_stages import stage_night

    tz = tz or dt.datetime.now().astimezone().tzinfo
    asleep_minutes: set[int] = set()
    found = main_sleep_samples(samples, day, tz)
    if found is not None:
        _, _, sleep_win = found
        st = stage_night(sleep_win, personal_priors=personal_priors)
        if st is not None:
            for ep in st.epochs:
                if ep.stage != "wake":
                    asleep_minutes.add((ep.t // 60) * 60)
    buckets: dict[int, list[Sample]] = {}
    for s in samples:
        buckets.setdefault(s.t // 60 * 60, []).append(s)
    minutes = []
    for t in sorted(buckets):
        group = buckets[t]
        hrs = [s.hr for s in group if s.hr]
        sleep = (t in asleep_minutes) or (sum(1 for s in group if s.state == "SLEEP") > len(group) / 2)
        minutes.append({"t": t, "hr": round(statistics.mean(hrs)) if hrs else None,
                        "state": "SLEEP" if sleep else "WAKE"})
    return minutes
