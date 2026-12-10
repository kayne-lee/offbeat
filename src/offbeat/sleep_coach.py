"""Sleep coaching & strap respiratory rate: sleep need, rolling debt, bedtime planner, consistency, and RSA RR-rate.

Citations:
- Sleep debt & cumulative neurobehavioral deficit: Van Dongen HPA et al., Sleep 2003;26(2):117-126,
  doi:10.1093/sleep/26.2.117.
- Sleep regularity / consistency: Phillips AJK et al., Sci Rep 2017;7:3216, doi:10.1038/s41598-017-03171-4;
  Windred DP et al., Sleep 2024;47(1):zsad253, doi:10.1093/sleep/zsad253.
- Respiratory rate from RR-interval respiratory sinus arrhythmia (RSA): Charlton PH et al., Physiol Meas
  2016;37(4):610-626, doi:10.1088/0967-3334/37/4/610; Karlen W et al., IEEE Trans Biomed Eng
  2013;60(7):1946-1953, doi:10.1109/TBME.2013.2246160.
"""
from __future__ import annotations

import datetime as dt
import math
import statistics

from .metrics import Day, main_sleep_samples, rr_beats, strain_need_ms, windowed
from .profile import UserProfile
from .store import Sample, Store

DISCLAIMER = "Estimate from wearable sleep and heartbeat timing, not medical advice."

DEFAULT_BASE_SLEEP_H = 8.0
DEFAULT_EFFICIENCY = 0.92  # typical asleep / time-in-bed ratio
DEBT_RECOVERY_FRAC = 0.25  # fraction of rolling sleep debt added to tonight's recommended need
MAX_DEBT_H = 10.0
MAX_DEBT_ADD_H = 2.0


def _hhmm_to_min(hhmm: str | None) -> int | None:
    if not hhmm or len(hhmm) < 5:
        return None
    try:
        return int(hhmm[:2]) * 60 + int(hhmm[3:5])
    except ValueError:
        return None


def _min_to_hhmm(m: float) -> str:
    t = round(m) % 1440
    return f"{t // 60:02d}:{t % 60:02d}"


def _circular_sd_minutes(minutes: list[int]) -> float:
    """Circular standard deviation in minutes on a 24-hour clock."""
    if len(minutes) < 2:
        return 0.0
    angles = [m / 1440.0 * math.tau for m in minutes]
    s = sum(math.sin(a) for a in angles) / len(angles)
    c = sum(math.cos(a) for a in angles) / len(angles)
    r = min(1.0, math.hypot(s, c))
    if r <= 1e-9:
        return 360.0
    # Circular SD in radians = sqrt(-2 * ln(R)); convert radians -> minutes.
    sd_rad = math.sqrt(max(0.0, -2.0 * math.log(r)))
    return sd_rad / math.tau * 1440.0


def sleep_consistency_score(days: list[Day], window: int = 7) -> dict:
    """Compute bedtime/wake regularity (0-100%) over the last `window` nights with sleep times."""
    with_times = [
        (d.date, _hhmm_to_min(d.sleep_start), _hhmm_to_min(d.sleep_end))
        for d in days
        if _hhmm_to_min(d.sleep_start) is not None and _hhmm_to_min(d.sleep_end) is not None
    ]
    series: list[dict] = []
    for idx in range(len(with_times)):
        win = with_times[max(0, idx - window + 1):idx + 1]
        if len(win) < 3:
            continue
        sd_bed = _circular_sd_minutes([b for _, b, _ in win if b is not None])
        sd_wake = _circular_sd_minutes([w for _, _, w in win if w is not None])
        combined = 0.5 * (sd_bed + sd_wake)
        score = max(0, min(100, round(100.0 * math.exp(-combined / 90.0))))
        series.append({
            "date": win[-1][0],
            "score": score,
            "bedtime_sd_min": round(sd_bed, 1),
            "wake_sd_min": round(sd_wake, 1),
        })
    if not series:
        return {
            "available": False,
            "score": None,
            "bedtime_sd_min": None,
            "wake_sd_min": None,
            "series": [],
            "method": "Requires at least 3 nights with sleep start and end times.",
            "disclaimer": DISCLAIMER,
        }
    latest = series[-1]
    return {
        "available": True,
        "score": latest["score"],
        "bedtime_sd_min": latest["bedtime_sd_min"],
        "wake_sd_min": latest["wake_sd_min"],
        "series": series[-30:],
        "method": "Circular dispersion (24 h clock SD) of sleep onset and wake times over a 7-night window (Phillips et al. 2017; Windred et al. 2024).",
        "disclaimer": DISCLAIMER,
    }


def sleep_coach(days: list[Day], profile: UserProfile, wake_time: str | None = None) -> dict:
    """Personal sleep need, rolling 7-night sleep debt, bedtime planner, and sleep consistency."""
    base_h = profile.sleep_baseline_h or DEFAULT_BASE_SLEEP_H
    debt = 0.0
    debt_series: list[dict] = []
    prev_strain: float | None = None

    for d in days:
        strain_add = (strain_need_ms(prev_strain) / 3.6e6) if (prev_strain and prev_strain > 0) else 0.0
        debt_add = min(MAX_DEBT_ADD_H, debt * DEBT_RECOVERY_FRAC)
        need_h = round(base_h + strain_add + debt_add, 2)
        if d.asleep_h is not None:
            diff = (base_h + strain_add) - d.asleep_h
            # Deficit accumulates with a 7-night rolling horizon (~0.75 daily retention); extra sleep repays debt.
            if diff >= 0:
                debt = min(MAX_DEBT_H, debt * 0.75 + diff)
            else:
                debt = max(0.0, debt * 0.75 - min(1.5, -diff))
        debt_series.append({
            "date": d.date,
            "need_h": need_h,
            "asleep_h": d.asleep_h,
            "debt_h": round(debt, 2),
        })
        prev_strain = d.strain

    latest_strain = next((d.strain for d in reversed(days) if d.strain is not None), None)
    tonight_strain_add = round(strain_need_ms(latest_strain) / 3.6e6, 2) if (latest_strain and latest_strain > 0) else 0.0
    tonight_debt_add = round(min(MAX_DEBT_ADD_H, debt * DEBT_RECOVERY_FRAC), 2)
    tonight_need_h = round(base_h + tonight_strain_add + tonight_debt_add, 2)

    target_wake = wake_time or profile.wake_time or "07:00"
    wake_min = _hhmm_to_min(target_wake)
    if wake_min is None:
        target_wake, wake_min = "07:00", 7 * 60

    plans = []
    for key, label, frac in (("peak", "Peak (100%)", 1.0), ("perform", "Perform (85%)", 0.85), ("get_by", "Get by (70%)", 0.70)):
        sleep_target = round(tonight_need_h * frac, 2)
        in_bed_h = round(sleep_target / DEFAULT_EFFICIENCY, 2)
        bedtime = _min_to_hhmm(wake_min - in_bed_h * 60.0)
        plans.append({
            "goal": key,
            "label": label,
            "sleep_h": sleep_target,
            "in_bed_h": in_bed_h,
            "bedtime": bedtime,
        })

    consistency = sleep_consistency_score(days)
    return {
        "available": True,
        "baseline_h": round(base_h, 2),
        "strain_add_h": tonight_strain_add,
        "debt_h": round(debt, 2),
        "debt_add_h": tonight_debt_add,
        "tonight_need_h": tonight_need_h,
        "wake_time": target_wake,
        "plans": plans,
        "consistency": consistency,
        "series": debt_series[-30:],
        "method": (
            "Personal sleep baseline + strain adjustment (wearable5.0) + 25% of rolling sleep debt "
            "(capped at +2 h, Van Dongen et al. 2003); bedtimes assume ~92% sleep efficiency."
        ),
        "disclaimer": DISCLAIMER,
    }


# --- Strap-derived Respiratory Rate during sleep (RSA spectral analysis) ---------------------------------------

def _rsa_window_rpm(rr_ms: list[int]) -> float | None:
    """Estimate respiratory rate (breaths/min) in one ~60 s RR window via RSA DFT peak (0.15-0.45 Hz).

    Clean beats are interpolated onto a uniform 4 Hz grid, linearly detrended, Hann-windowed, and
    evaluated across 9-27 rpm (0.15-0.45 Hz). Requires spectral peak prominence >= 2.0x band mean.
    """
    # Filter clean consecutive beats while building cumulative time axis (seconds).
    t_s: list[float] = []
    vals: list[float] = []
    cum = 0.0
    prev: int | None = None
    for rr in rr_ms:
        if rr <= 0:
            prev = None
            continue
        if not (300 <= rr <= 2000):
            prev = None
            continue
        if prev is not None and abs(rr - prev) > 0.25 * prev:
            prev = rr
            cum += rr / 1000.0
            continue
        cum += rr / 1000.0
        t_s.append(cum)
        vals.append(float(rr))
        prev = rr

    if len(t_s) < 25 or (t_s[-1] - t_s[0]) < 35.0:
        return None

    t0, t1 = t_s[0], t_s[-1]
    fs = 4.0
    n = int((t1 - t0) * fs)
    if n < 120:
        return None

    # Linear interpolation onto uniform 4 Hz grid.
    grid: list[float] = []
    j = 0
    for i in range(n):
        ti = t0 + i / fs
        while j + 1 < len(t_s) and t_s[j + 1] < ti:
            j += 1
        if j + 1 >= len(t_s):
            grid.append(vals[-1])
        else:
            dt_seg = t_s[j + 1] - t_s[j]
            frac = (ti - t_s[j]) / dt_seg if dt_seg > 0 else 0.0
            grid.append(vals[j] + frac * (vals[j + 1] - vals[j]))

    # Linear detrend + Hann window.
    mean_x = (n - 1) / 2.0
    mean_y = sum(grid) / n
    num = sum((i - mean_x) * (grid[i] - mean_y) for i in range(n))
    den = sum((i - mean_x) ** 2 for i in range(n)) or 1.0
    slope = num / den
    windowed_sig = [
        (grid[i] - (mean_y + slope * (i - mean_x))) * (0.5 - 0.5 * math.cos(math.tau * i / (n - 1)))
        for i in range(n)
    ]

    # Direct DFT power over 9.0 .. 27.0 rpm in 0.5 rpm steps (37 bins -> fast in pure Python).
    freqs_rpm = [9.0 + 0.5 * k for k in range(37)]
    powers: list[float] = []
    for rpm in freqs_rpm:
        f_hz = rpm / 60.0
        w = math.tau * f_hz / fs
        re_s = 0.0
        im_s = 0.0
        for i, x in enumerate(windowed_sig):
            ang = w * i
            re_s += x * math.cos(ang)
            im_s -= x * math.sin(ang)
        powers.append(re_s * re_s + im_s * im_s)

    mean_p = sum(powers) / len(powers)
    if mean_p <= 1e-6:
        return None
    best_i = max(range(len(powers)), key=lambda i: powers[i])
    if powers[best_i] / mean_p < 2.0:
        return None
    return freqs_rpm[best_i]


def nightly_respiratory_rate(sleep_samples: list[Sample]) -> float | None:
    """Median respiratory rate (breaths/min) across 60-second RSA windows during main sleep."""
    if not sleep_samples:
        return None
    est = []
    for w in windowed(sleep_samples, 60):
        rpm = _rsa_window_rpm(rr_beats(w))
        if rpm is not None:
            est.append(rpm)
    if len(est) < 5:
        return None
    return round(statistics.median(est), 1)


def strap_respiratory_rates(store: Store, dates: list[str], tz=None) -> dict[str, float]:
    """Compute strap-derived nightly respiratory rate (rpm) for each ISO date with strap sleep samples."""
    if not dates:
        return {}
    tz = tz or dt.datetime.now().astimezone().tzinfo
    parsed = sorted(dt.date.fromisoformat(d) for d in dates)
    start = int(dt.datetime.combine(parsed[0] - dt.timedelta(days=1), dt.time(12), tz).timestamp())
    end = int(dt.datetime.combine(parsed[-1], dt.time(18), tz).timestamp())
    all_samples = store.samples(start, end)
    if not all_samples:
        return {}

    import bisect
    times = [s.t for s in all_samples]
    out: dict[str, float] = {}
    for d in parsed:
        lo = int(dt.datetime.combine(d - dt.timedelta(days=1), dt.time(12), tz).timestamp())
        hi = int(dt.datetime.combine(d, dt.time(18), tz).timestamp())
        win = all_samples[bisect.bisect_left(times, lo):bisect.bisect_left(times, hi)]
        found = main_sleep_samples(win, d, tz)
        if found is None:
            continue
        _, _, sleep = found
        sleep_only = [s for s in sleep if s.state == "SLEEP"]
        rpm = nightly_respiratory_rate(sleep_only)
        if rpm is not None:
            out[d.isoformat()] = rpm
    return out
