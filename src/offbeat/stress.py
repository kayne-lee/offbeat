"""Daytime autonomic stress monitor (0-3 scale) from HR and HRV relative to personal baseline.

Reuses the user's personal resting HR and HRV baselines from `baselines.py` (or median of prior nights
when fewer than 14 days exist) and excludes sleep and physical activity (accelerometer / motion / workouts).

Citations:
- Task Force of the European Society of Cardiology and the North American Society of Pacing and
  Electrophysiology. Heart rate variability: standards of measurement, physiological interpretation,
  and clinical use. Circulation 1996;93(5):1043-1065, doi:10.1161/01.CIR.93.5.1043.
- Kim HG, Cheon EJ, Bai DS, Lee YH, Koo BH. Stress and Heart Rate Variability: A Meta-Analysis and
  Review of the Literature. Psychiatry Investig 2018;15(3):235-245, doi:10.30773/pi.2017.08.17.
"""
from __future__ import annotations

import math
import statistics

from .baselines import BY_KEY
from .metrics import STRAP_RHR_OFFSET, Day, rmssd, rr_beats
from .store import Sample

DISCLAIMER = (
    "Autonomic arousal estimate from non-active heart rate and HRV relative to your personal baseline. "
    "Physical, emotional, caffeine, and posture changes all affect it; not a medical or clinical stress diagnosis."
)

# Typical waking quiet baseline relative to nocturnal sleep nadir.
WAKE_RHR_OFFSET_BPM = 12.0
WAKE_HRV_SCALE = 0.78


def _personal_anchor(normals: list[dict], days: list[Day], target_date: str) -> tuple[float | None, float | None, float, float, str]:
    """Extract (rhr_base, hrv_base, rhr_spread, hrv_log_spread, source) on strap RHR scale."""
    whoop_fallback: tuple[float, float, float, float, str] | None = None
    for n in reversed(normals):
        if n["date"] <= target_date:
            m = n.get("metrics") or {}
            rhr_b = (m.get("resting_hr") or {}).get("baseline")
            hrv_b = (m.get("hrv_ms") or {}).get("baseline")
            if rhr_b is not None and hrv_b is not None:
                if n.get("source") == "strap":
                    return float(rhr_b), float(hrv_b), 6.0, 0.30, "personal_baseline"
                if whoop_fallback is None:
                    rhr_strap = float(rhr_b) - (STRAP_RHR_OFFSET if n.get("source") == "whoop" else 0.0)
                    whoop_fallback = (rhr_strap, float(hrv_b), 6.0, 0.30, "personal_baseline")
    if whoop_fallback is not None:
        return whoop_fallback

    # Fallback when fewer than 14 nights exist: median of prior available nights (normalized to strap RHR scale).
    prior_rhr = [
        (d.resting_hr - STRAP_RHR_OFFSET if d.source == "whoop" else d.resting_hr)
        for d in days if d.date <= target_date and d.resting_hr
    ]
    prior_hrv = [d.hrv_ms for d in days if d.date <= target_date and d.hrv_ms and d.hrv_ms > 0]
    if prior_rhr and prior_hrv:
        return float(statistics.median(prior_rhr)), float(statistics.median(prior_hrv)), 7.0, 0.35, "short_history"
    return None, None, 7.0, 0.35, "none"


def _score_from_arousal(z_arousal: float) -> float:
    """Map combined sympathetic arousal z-score smoothly to [0.0, 3.0]."""
    # At z=0 (typical quiet resting), score ~ 0.65; at z=1.5 ~ 1.5; at z=3.0 ~ 2.45; asymptotes at 3.0.
    val = 3.0 / (1.0 + math.exp(-0.85 * (z_arousal - 1.5)))
    return round(max(0.0, min(3.0, val)), 2)


def _zone(score: float) -> str:
    if score < 1.0:
        return "low"
    if score < 2.0:
        return "medium"
    return "high"


def compute_day_stress(
    samples: list[Sample],
    normals: list[dict],
    days: list[Day],
    date: str,
    workout_spans: list[tuple[int, int]] | None = None,
) -> dict:
    """Compute 5-minute intraday stress scores (0-3) and summary for one day, excluding activity & sleep."""
    rhr_base, hrv_base, rhr_spread, hrv_spread, anchor_src = _personal_anchor(normals, days, date)
    if not samples or rhr_base is None or hrv_base is None:
        return {
            "available": False,
            "date": date,
            "avg_score": None,
            "peak_score": None,
            "low_min": 0,
            "medium_min": 0,
            "high_min": 0,
            "activity_min": 0,
            "baseline_source": anchor_src,
            "points": [],
            "method": "Needs strap heart-rate/RR samples and a resting HR + HRV baseline.",
            "disclaimer": DISCLAIMER,
        }

    # Group into 5-minute windows aligned to 300 s boundaries.
    buckets: dict[int, list[Sample]] = {}
    for s in samples:
        buckets.setdefault((s.t // 300) * 300, []).append(s)

    wake_rhr = rhr_base + WAKE_RHR_OFFSET_BPM
    wake_hrv = max(10.0, hrv_base * WAKE_HRV_SCALE)
    spans = workout_spans or []

    points: list[dict] = []
    scored: list[float] = []
    low_min = med_min = high_min = act_min = 0

    for t0 in sorted(buckets):
        w = buckets[t0]
        hrs = [s.hr for s in w if s.hr]
        if len(hrs) < 15:
            continue
        asleep = sum(1 for s in w if s.state == "SLEEP") > len(w) / 2
        if asleep:
            points.append({"t": t0, "score": None, "zone": "sleep", "hr": round(statistics.fmean(hrs)), "hrv_ms": None, "state": "sleep"})
            continue

        accels = [s.dyn_accel_g for s in w if s.dyn_accel_g is not None]
        acts = [s.activity for s in w if s.activity is not None]
        mean_accel = statistics.fmean(accels) if accels else 0.0
        move_frac = sum(1 for a in acts if a in ("walk", "run")) / len(acts) if acts else 0.0
        in_workout = any(a < t0 + 300 and t0 < b for a, b in spans)
        mean_hr = statistics.fmean(hrs)
        # Exclude active periods (sustained wrist motion >= 0.15 g, walk/run classification, detected workout, or obvious exertion HR).
        if in_workout or mean_accel >= 0.15 or move_frac >= 0.30 or mean_hr >= wake_rhr + 38.0:
            act_min += 5
            points.append({"t": t0, "score": None, "zone": "activity", "hr": round(mean_hr), "hrv_ms": None, "state": "activity"})
            continue

        w_hrv = rmssd(rr_beats(w))
        z_hr = max(-2.0, min(5.0, (mean_hr - wake_rhr) / max(3.0, rhr_spread)))
        if w_hrv is not None and w_hrv > 0:
            z_hrv = max(-2.0, min(5.0, (math.log(wake_hrv) - math.log(w_hrv)) / max(0.15, hrv_spread)))
            arousal = 0.55 * z_hr + 0.45 * z_hrv
        else:
            arousal = z_hr

        score = _score_from_arousal(arousal)
        z = _zone(score)
        if z == "low":
            low_min += 5
        elif z == "medium":
            med_min += 5
        else:
            high_min += 5
        scored.append(score)
        points.append({
            "t": t0,
            "score": score,
            "zone": z,
            "hr": round(mean_hr),
            "hrv_ms": round(w_hrv, 1) if w_hrv is not None else None,
            "state": "awake",
        })

    if not scored:
        return {
            "available": False,
            "date": date,
            "avg_score": None,
            "peak_score": None,
            "low_min": 0,
            "medium_min": 0,
            "high_min": 0,
            "activity_min": act_min,
            "baseline_source": anchor_src,
            "points": points,
            "method": "No quiet non-active waking windows recorded on this day.",
            "disclaimer": DISCLAIMER,
        }

    return {
        "available": True,
        "date": date,
        "avg_score": round(statistics.fmean(scored), 2),
        "peak_score": round(max(scored), 2),
        "low_min": low_min,
        "medium_min": med_min,
        "high_min": high_min,
        "activity_min": act_min,
        "baseline_source": anchor_src,
        "rhr_anchor_bpm": round(rhr_base, 1),
        "hrv_anchor_ms": round(hrv_base, 1),
        "points": points,
        "method": (
            "5-minute waking HR and RMSSD HRV compared against your personal baseline from baselines.py "
            "(Task Force 1996; Kim et al. 2018), excluding sleep and physical activity (accelerometer/workouts)."
        ),
        "disclaimer": DISCLAIMER,
    }
