"""Cardiovascular fitness estimates: VO2 max, HR zones, calories, strain targets, and workout detection.

Every estimate is computed locally in pure Python from a published method and carries a plain
"estimate, not medical advice" note.

Citations:
- Uth N, Sorensen H, Overgaard K, Pedersen PK. Estimation of VO2max from the ratio between HRmax and HRrest —
  the Heart Rate Ratio Method. Eur J Appl Physiol 2004;91(1):111-115, doi:10.1007/s00421-003-0988-y.
- Nes BM, Janszky I, Vatten LJ, Nilsen TIL, Aspenes ST, Wisloff U. Estimating VO2peak from a nonexercise
  prediction model: the HUNT Study, Norway. Med Sci Sports Exerc 2011;43(11):2024-2030,
  doi:10.1249/MSS.0b013e31821d3f6f.
- Kaminsky LA, Arena R, Myers J. Reference standards for cardiorespiratory fitness measured with
  cardiopulmonary exercise testing: data from the Fitness Registry and the Importance of Exercise National
  Database (FRIEND). Mayo Clin Proc 2015;90(11):1515-1523, doi:10.1016/j.mayocp.2015.07.026.
- Karvonen MJ, Kentala E, Mustala O. The effects of training on heart rate; a longitudinal study.
  Ann Med Exp Biol Fenn 1957;35(3):307-315.
- Keytel LR, Goedecke JH, Noakes TD, Hiiloskorpi H, Laukkanen R, van der Merwe L, Lambert EV.
  Prediction of energy expenditure from heart rate monitoring during submaximal exercise.
  J Sports Sci 2005;23(3):289-297, doi:10.1080/02640410470001730089.
- Mifflin MD et al. A new predictive equation for resting energy expenditure in healthy individuals.
  Am J Clin Nutr 1990;51(2):241-247, doi:10.1093/ajcn/51.2.241.
"""
from __future__ import annotations

import datetime as dt
import math
import sqlite3
import statistics
import time
from dataclasses import dataclass

from .metrics import STRAP_RHR_OFFSET, Day, day_strain
from .profile import UserProfile
from .store import Sample, Store

DISCLAIMER = "Estimate from wearable heart rate and profile data, not a clinical test or medical advice."

# 5-zone bounds as fractions of HR reserve (Karvonen) or HRmax.
ZONE_SPECS = (
    (1, "Very light", 0.50, 0.60),
    (2, "Light", 0.60, 0.70),
    (3, "Moderate", 0.70, 0.80),
    (4, "Hard", 0.80, 0.90),
    (5, "Maximum", 0.90, 1.50),
)

# Age- and sex-stratified VO2 max category cutoffs (mL/kg/min), adapted from FRIEND Registry (Kaminsky 2015/2022)
# and ACSM Guidelines. Tuple = (Fair, Good, Excellent, Superior) lower bounds; below Fair = "Below average".
_VO2_NORMS: dict[str, list[tuple[int, tuple[float, float, float, float]]]] = {
    "male": [
        (29, (38.0, 44.0, 51.0, 56.0)),
        (39, (35.0, 41.0, 48.0, 53.0)),
        (49, (32.0, 38.0, 44.0, 49.0)),
        (59, (29.0, 35.0, 40.0, 45.0)),
        (69, (26.0, 31.0, 36.0, 41.0)),
        (120, (23.0, 28.0, 33.0, 38.0)),
    ],
    "female": [
        (29, (32.0, 37.0, 43.0, 48.0)),
        (39, (29.0, 34.0, 40.0, 45.0)),
        (49, (27.0, 31.0, 37.0, 42.0)),
        (59, (24.0, 28.0, 33.0, 38.0)),
        (69, (22.0, 26.0, 30.0, 35.0)),
        (120, (20.0, 24.0, 28.0, 32.0)),
    ],
    "other": [
        (29, (35.0, 40.5, 47.0, 52.0)),
        (39, (32.0, 37.5, 44.0, 49.0)),
        (49, (29.5, 34.5, 40.5, 45.5)),
        (59, (26.5, 31.5, 36.5, 41.5)),
        (69, (24.0, 28.5, 33.0, 38.0)),
        (120, (21.5, 26.0, 30.5, 35.0)),
    ],
}


def normalized_rhr(day: Day) -> float | None:
    """Resting HR normalized to waking/WHOOP scale (strap sleep nadir reads ~4.6 bpm lower)."""
    if day.resting_hr is None or day.resting_hr <= 0:
        return None
    if day.source == "strap":
        return round(day.resting_hr + STRAP_RHR_OFFSET, 1)
    return round(day.resting_hr, 1)


def vo2_category(vo2: float, age: int | None, sex: str | None) -> dict:
    """Return FRIEND/ACSM fitness category and reference median for age and sex."""
    sex_key = sex if sex in ("male", "female") else "other"
    eff_age = age if age is not None else 35
    cutoffs = _VO2_NORMS[sex_key][-1][1]
    for max_age, bounds in _VO2_NORMS[sex_key]:
        if eff_age <= max_age:
            cutoffs = bounds
            break
    fair, good, excellent, superior = cutoffs
    if vo2 >= superior:
        label = "Superior"
    elif vo2 >= excellent:
        label = "Excellent"
    elif vo2 >= good:
        label = "Good"
    elif vo2 >= fair:
        label = "Fair"
    else:
        label = "Below average"
    return {
        "label": label,
        "reference_good": good,
        "cutoffs": {"fair": fair, "good": good, "excellent": excellent, "superior": superior},
        "age_used": eff_age,
        "sex_used": sex_key,
    }


def _activity_index_nes(days: list[Day]) -> float:
    """Approximate HUNT PA-index (0..45) from recent daily strain and steps (Nes et al. 2011)."""
    recent = [d for d in days[-14:] if d.strain is not None]
    if not recent:
        return 15.0
    active_days_per_wk = sum(1 for d in recent if (d.strain or 0) >= 10.0) * (7.0 / len(recent))
    mean_strain = statistics.fmean(d.strain for d in recent if d.strain is not None)
    # Map frequency (0..5), duration proxy (1..1.5), intensity proxy (0..6) onto HUNT 0..45 scale.
    freq = min(5.0, active_days_per_wk)
    intensity = max(0.0, min(6.0, (mean_strain - 6.0) / 2.2))
    dur = 1.5 if mean_strain >= 12.0 else 1.0
    return round(max(0.0, min(45.0, freq * dur * intensity)), 1)


def _uth_vo2(hr_max: int, rhr: float) -> float:
    return max(15.0, min(85.0, 15.3 * hr_max / max(35.0, rhr)))


def _nes_vo2(age: int, sex: str | None, bmi: float, rhr: float, pa_index: float) -> float:
    """Nes et al. (2011) HUNT3 BMI non-exercise model (Table 2, Model 2)."""
    male = 92.05 - 0.327 * age - 0.933 * bmi - 0.167 * rhr + 0.257 * pa_index
    female = 70.77 - 0.244 * age - 0.749 * bmi - 0.107 * rhr + 0.213 * pa_index
    val = male if sex == "male" else female if sex == "female" else 0.5 * (male + female)
    return max(15.0, min(85.0, val))


def estimate_vo2_max(days: list[Day], profile: UserProfile, today: dt.date | None = None) -> dict:
    """Estimate VO2 max (mL/kg/min), fitness category, and rolling trend.

    Uses Nes et al. (2011) HUNT BMI regression when full profile (age, height, weight) is present,
    alongside Uth et al. (2004) HRmax/HRrest ratio. Falls back to Uth et al. (2004) alone when only
    HRmax (profile, credible observed peak, or Tanaka 2001) and resting HR are available.
    """
    obs_max = [d.max_hr for d in days if d.max_hr is not None]
    hr_info = profile.max_hr_info(obs_max, today=today)
    hr_max = hr_info["max_hr"]
    age = profile.effective_age(today)
    bmi = profile.bmi()

    rhr_series = [(d.date, normalized_rhr(d)) for d in days if normalized_rhr(d) is not None]
    if not rhr_series or (hr_max is None and (age is None or bmi is None)):
        return {
            "available": False,
            "value": None,
            "unit": "mL/kg/min",
            "reason": "Needs resting heart rate history and either age/max HR in Profile or 2+ vigorous workouts.",
            "max_hr_info": hr_info,
            "series": [],
            "disclaimer": DISCLAIMER,
        }

    has_nes = age is not None and bmi is not None
    # Rolling 14-day median RHR for smooth daily trend.
    series: list[dict] = []
    for idx, (date, _) in enumerate(rhr_series):
        win = [r for _, r in rhr_series[max(0, idx - 13):idx + 1]]
        rhr_med = statistics.median(win)
        uth = round(_uth_vo2(hr_max, rhr_med), 1) if hr_max is not None else None
        pa = _activity_index_nes([d for d in days if d.date <= date])
        nes = round(_nes_vo2(age, profile.sex, bmi, rhr_med, pa), 1) if has_nes else None
        primary = nes if nes is not None else uth
        series.append({
            "date": date,
            "vo2_max": primary,
            "uth_2004": uth,
            "nes_2011": nes,
            "rhr_norm": round(rhr_med, 1),
        })

    latest = series[-1]
    val = latest["vo2_max"]
    prev_ref = series[max(0, len(series) - 31)]["vo2_max"] if len(series) >= 14 else None
    delta_30d = round(val - prev_ref, 1) if (val is not None and prev_ref is not None) else None
    method_name = "nes_2011" if has_nes else "uth_2004"
    method_note = (
        "HUNT non-exercise model (Nes et al. 2011, age, sex, BMI, 14-day resting HR, activity) "
        "with Heart Rate Ratio (Uth et al. 2004, 15.3 * HRmax / HRrest) shown for comparison."
        if has_nes else
        "Heart Rate Ratio Method (Uth et al. 2004: 15.3 * HRmax / 14-day resting HR). "
        "Add height and weight in Profile for the anthropometric HUNT (Nes et al. 2011) estimate."
    )
    return {
        "available": True,
        "value": val,
        "unit": "mL/kg/min",
        "method": method_name,
        "method_note": method_note,
        "uth_2004": latest["uth_2004"],
        "nes_2011": latest["nes_2011"],
        "rhr_norm": latest["rhr_norm"],
        "max_hr_info": hr_info,
        "category": vo2_category(val, age, profile.sex),
        "delta_30d": delta_30d,
        "series": series[-60:],
        "disclaimer": DISCLAIMER,
    }


# --- Heart-rate zones -------------------------------------------------------------------------------------------

def zone_boundaries(hr_max: int | None, rhr: float | None = None) -> dict | None:
    """Compute 5 HR zone bpm bounds using Karvonen HRR (when RHR known) or %HRmax."""
    if hr_max is None or hr_max < 100:
        return None
    use_hrr = rhr is not None and 30.0 <= rhr < hr_max - 40
    zones = []
    for num, name, lo_p, hi_p in ZONE_SPECS:
        if use_hrr:
            assert rhr is not None
            lo_bpm = round(rhr + lo_p * (hr_max - rhr))
            hi_bpm = round(rhr + min(1.0, hi_p) * (hr_max - rhr)) if num < 5 else hr_max
        else:
            lo_bpm = round(lo_p * hr_max)
            hi_bpm = round(min(1.0, hi_p) * hr_max) if num < 5 else hr_max
        zones.append({
            "zone": num,
            "name": name,
            "pct_min": round(lo_p * 100),
            "pct_max": round(min(1.0, hi_p) * 100),
            "bpm_min": lo_bpm,
            "bpm_max": hi_bpm,
        })
    return {
        "method": "karvonen_hrr" if use_hrr else "pct_hrmax",
        "method_note": (
            "Heart Rate Reserve (Karvonen et al. 1957: RHR + % * (HRmax - RHR))."
            if use_hrr else
            "Percentage of estimated maximum heart rate (%HRmax)."
        ),
        "hr_max": hr_max,
        "rhr": round(rhr, 1) if use_hrr and rhr is not None else None,
        "zones": zones,
    }


def classify_hr_zone(hr: float, bounds: dict) -> int:
    """Return 0 (below Zone 1) or 1..5."""
    zs = bounds["zones"]
    if hr < zs[0]["bpm_min"]:
        return 0
    for z in zs:
        if z["zone"] == 5 or hr < z["bpm_max"]:
            return z["zone"]
    return 5


def zones_from_samples(samples: list[Sample], bounds: dict | None) -> dict:
    """Aggregate time (minutes) in HR zones 0..5 from per-second samples."""
    if not bounds:
        return {"available": False, "zones": {}, "total_active_min": 0.0}
    counts = {i: 0 for i in range(6)}
    for s in samples:
        if s.hr and s.state != "SLEEP":
            counts[classify_hr_zone(s.hr, bounds)] += 1
    mins = {f"z{i}": round(counts[i] / 60.0, 1) for i in range(1, 6)}
    mins["below_z1"] = round(counts[0] / 60.0, 1)
    active = round(sum(counts[i] for i in range(1, 6)) / 60.0, 1)
    z1_3 = round(sum(counts[i] for i in (1, 2, 3)) / 60.0, 1)
    z4_5 = round(sum(counts[i] for i in (4, 5)) / 60.0, 1)
    return {
        "available": True,
        "zones": mins,
        "z1_3_min": z1_3,
        "z4_5_min": z4_5,
        "total_active_min": active,
    }


# --- Calories ---------------------------------------------------------------------------------------------------

def keytel_kcal_per_min(hr: float, age: int, weight_kg: float, sex: str | None) -> float:
    """Keytel et al. (2005) HR-based total energy expenditure during exertion (kcal/min).

    Citation: Keytel LR et al., J Sports Sci 2005;23(3):289-297, doi:10.1080/02640410470001730089.
    """
    kj_m = -55.0969 + 0.6309 * hr + 0.1988 * weight_kg + 0.2017 * age
    kj_f = -20.4022 + 0.4472 * hr - 0.1263 * weight_kg + 0.074 * age
    kj = kj_m if sex == "male" else kj_f if sex == "female" else 0.5 * (kj_m + kj_f)
    return max(0.0, kj / 4.184)


def daily_calories(
    samples: list[Sample],
    profile: UserProfile,
    rhr: float | None,
    steps: int | None = None,
    whoop_cal: float | None = None,
    today: dt.date | None = None,
) -> dict:
    """Compute BMR (Mifflin-St Jeor 1990), active kcal (Keytel 2005 + light-step NEAT), and total kcal."""
    bmr = profile.bmr_kcal(today)
    age = profile.effective_age(today)
    if bmr is None or age is None or profile.weight_kg is None:
        if whoop_cal is not None:
            return {
                "available": True,
                "total_kcal": round(whoop_cal),
                "bmr_kcal": None,
                "active_kcal": None,
                "source": "whoop",
                "method": "Imported WHOOP cycle energy burned. Set age, height and weight in Profile for BMR + Keytel (2005).",
                "disclaimer": DISCLAIMER,
            }
        return {
            "available": False,
            "total_kcal": None,
            "bmr_kcal": None,
            "active_kcal": None,
            "reason": "Set age (or birth year), height, and weight in Profile to estimate calories.",
            "disclaimer": DISCLAIMER,
        }

    if not samples:
        if whoop_cal is not None:
            active = max(0.0, round(whoop_cal - bmr))
            return {
                "available": True,
                "total_kcal": round(whoop_cal),
                "bmr_kcal": round(bmr),
                "active_kcal": round(active),
                "source": "whoop",
                "method": "Total from imported WHOOP export; BMR from Mifflin-St Jeor (1990).",
                "disclaimer": DISCLAIMER,
            }
        return {
            "available": True,
            "total_kcal": round(bmr),
            "bmr_kcal": round(bmr),
            "active_kcal": 0,
            "source": "bmr_only",
            "method": "BMR from Mifflin-St Jeor (1990); no strap samples on this day.",
            "disclaimer": DISCLAIMER,
        }

    bmr_per_min = bmr / 1440.0
    hr_active_thresh = max(90.0, (rhr + 20.0) if rhr else 95.0)
    buckets: dict[int, list[Sample]] = {}
    for s in samples:
        buckets.setdefault(s.t // 60, []).append(s)

    active_kcal = 0.0
    exertion_steps = 0
    for minute in buckets.values():
        hrs = [s.hr for s in minute if s.hr]
        asleep = sum(1 for s in minute if s.state == "SLEEP") > len(minute) / 2
        if asleep or not hrs:
            continue
        mean_hr = statistics.fmean(hrs)
        if mean_hr >= hr_active_thresh:
            k_min = keytel_kcal_per_min(mean_hr, age, profile.weight_kg, profile.sex)
            active_kcal += max(0.0, k_min - bmr_per_min)
            # Track steps already accounted for in HR exertion minutes.
            st_vals = [s.steps for s in minute if s.steps is not None]
            if len(st_vals) >= 2:
                d = (st_vals[-1] - st_vals[0]) % 65536
                if d < 500:
                    exertion_steps += d

    # Light daily walking NEAT for steps taken below the HR exertion threshold (~0.04 kcal/step at 70 kg).
    non_exertion_steps = max(0, (steps or 0) - exertion_steps)
    neat_kcal = non_exertion_steps * 0.04 * (profile.weight_kg / 70.0)
    active_total = round(active_kcal + neat_kcal)
    coverage_frac = min(1.0, len(buckets) / 1440.0)
    partial = coverage_frac < 0.75
    effective_bmr = round(bmr * coverage_frac) if partial else round(bmr)
    total_kcal = effective_bmr + active_total
    return {
        "available": True,
        "total_kcal": total_kcal,
        "bmr_kcal": effective_bmr,
        "active_kcal": active_total,
        "partial": partial,
        "source": "strap",
        "method": "BMR via Mifflin-St Jeor (1990) + active HR minutes via Keytel et al. (2005) + light-step NEAT.",
        "disclaimer": DISCLAIMER,
    }


# --- Strain coach / target strain -------------------------------------------------------------------------------

def strain_target(recovery: float | None, current_strain: float | None = None) -> dict:
    """Recommended daily strain range (0-21 scale) from recovery score."""
    if recovery is None:
        return {
            "available": False,
            "target_min": None,
            "target_max": None,
            "zone": None,
            "guidance": "Needs a recovery score to suggest a strain target.",
            "disclaimer": DISCLAIMER,
        }
    rec = max(0.0, min(100.0, float(recovery)))
    if rec < 34:
        lo, hi = 0.0, 7.0
        zone, label = "red", "Restorative"
        guidance = "Low recovery: prioritize rest, mobility, or light Zone 1 movement."
    elif rec < 67:
        lo = round(8.0 + (rec - 34.0) / 33.0 * 4.0, 1)
        hi = round(lo + 2.5, 1)
        zone, label = "yellow", "Maintaining"
        guidance = "Moderate recovery: steady aerobic work maintains fitness without digging a deeper hole."
    else:
        lo = round(13.0 + (rec - 67.0) / 33.0 * 4.5, 1)
        hi = round(min(20.5, lo + 2.5), 1)
        zone, label = "green", "Building"
        guidance = "High recovery: your body is primed for a challenging training session."

    status = None
    if current_strain is not None:
        if current_strain < lo:
            status = "below_target"
        elif current_strain <= hi:
            status = "in_target"
        else:
            status = "above_target"
    return {
        "available": True,
        "recovery": round(rec),
        "zone": zone,
        "label": label,
        "target_min": lo,
        "target_max": hi,
        "current_strain": round(current_strain, 1) if current_strain is not None else None,
        "status": status,
        "guidance": guidance,
        "method": "Recovery-indexed strain band (Red <34%: 0-7; Yellow 34-66%: 8-14.5; Green >=67%: 13-20.5).",
        "disclaimer": DISCLAIMER,
    }


# --- Workout auto-detection & manual labels ---------------------------------------------------------------------

def workout_labels_stamp(store: Store) -> tuple[int, float | None]:
    try:
        return store.db.execute("SELECT COUNT(*), MAX(updated_at) FROM workout_labels").fetchone()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e).lower():
            return (0, None)
        raise


def load_workout_labels(store: Store) -> dict[str, dict]:
    try:
        rows = store.db.execute("SELECT workout_id, label, notes FROM workout_labels").fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e).lower():
            return {}
        raise
    return {wid: {"label": label, "notes": notes} for wid, label, notes in rows}


def save_workout_label(store: Store, workout_id: str, label: str, notes: str | None = None) -> dict:
    clean_id = workout_id.strip()
    clean_label = label.strip()
    if not clean_id or not clean_label:
        raise ValueError("workout_id and label are required")
    if len(clean_label) > 64:
        raise ValueError("label must be at most 64 characters")
    with store.db:
        store.db.execute(
            "INSERT OR REPLACE INTO workout_labels (workout_id, label, notes, updated_at) VALUES (?, ?, ?, ?)",
            (clean_id, clean_label, (notes or "").strip() or None, time.time()),
        )
    return {"workout_id": clean_id, "label": clean_label, "notes": (notes or "").strip() or None}


@dataclass
class _MinuteBin:
    minute_ts: int
    hr_mean: float
    hr_max: int
    accel_mean: float
    accel_p95: float
    grav_delta: float
    skin_temp: float | None
    move_frac: float
    run_frac: float
    walk_frac: float
    steps: int
    asleep: bool


def _bin_minutes(samples: list[Sample]) -> list[_MinuteBin]:
    groups: dict[int, list[Sample]] = {}
    for s in samples:
        groups.setdefault((s.t // 60) * 60, []).append(s)
    out: list[_MinuteBin] = []
    for mts in sorted(groups):
        g = groups[mts]
        hrs = [s.hr for s in g if s.hr]
        if not hrs:
            continue
        accels = [s.dyn_accel_g for s in g if s.dyn_accel_g is not None]
        if accels:
            acc_sorted = sorted(accels)
            acc_p95 = acc_sorted[min(len(acc_sorted) - 1, int(0.95 * (len(acc_sorted) - 1)))]
            acc_mean = statistics.fmean(accels)
        else:
            acc_p95 = 0.0
            acc_mean = 0.0
        g_deltas: list[float] = []
        prev_g: tuple[int, float, float, float] | None = None
        for s in g:
            if s.gravity_x is not None and s.gravity_y is not None and s.gravity_z is not None:
                if prev_g is not None and 0 < s.t - prev_g[0] <= 3:
                    dt_s = s.t - prev_g[0]
                    dx, dy, dz = s.gravity_x - prev_g[1], s.gravity_y - prev_g[2], s.gravity_z - prev_g[3]
                    g_deltas.append(math.sqrt(dx * dx + dy * dy + dz * dz) / dt_s)
                prev_g = (s.t, s.gravity_x, s.gravity_y, s.gravity_z)
        temps = [s.skin_c for s in g if s.skin_c is not None]
        acts = [s.activity for s in g if s.activity is not None]
        st_vals = [s.steps for s in g if s.steps is not None]
        steps = 0
        if len(st_vals) >= 2:
            d = (st_vals[-1] - st_vals[0]) % 65536
            if d < 500:
                steps = d
        asleep = sum(1 for s in g if s.state == "SLEEP") > len(g) / 2
        run_frac = sum(1 for a in acts if a == "run") / len(acts) if acts else 0.0
        walk_frac = sum(1 for a in acts if a == "walk") / len(acts) if acts else 0.0
        out.append(_MinuteBin(
            minute_ts=mts,
            hr_mean=statistics.fmean(hrs),
            hr_max=max(hrs),
            accel_mean=acc_mean,
            accel_p95=acc_p95,
            grav_delta=statistics.fmean(g_deltas) if g_deltas else 0.0,
            skin_temp=statistics.median(temps) if temps else None,
            move_frac=run_frac + walk_frac,
            run_frac=run_frac,
            walk_frac=walk_frac,
            steps=steps,
            asleep=asleep,
        ))
    return out


def _classify_workout(bins: list[_MinuteBin], hr_max: int | None) -> str:
    n = max(1, len(bins))
    avg_run = sum(b.run_frac for b in bins) / n
    avg_walk = sum(b.walk_frac for b in bins) / n
    avg_spm = sum(b.steps for b in bins) / n
    mean_hr = statistics.fmean(b.hr_mean for b in bins)
    avg_accel = statistics.fmean(b.accel_mean for b in bins)
    if avg_run >= 0.35 or avg_spm >= 135:
        return "Running"
    if avg_walk >= 0.45 and (hr_max is None or mean_hr < 0.72 * hr_max):
        return "Walking"
    if avg_spm < 45 and avg_accel >= 0.12 and (hr_max is None or mean_hr < 0.80 * hr_max):
        return "Strength / Functional"
    if avg_spm < 50 and mean_hr >= 120:
        return "Cycling / Cardio"
    return "Cardio Workout"


# Strength sessions alternate sets with rest. Between sets HR falls below the activity threshold for a few
# minutes while staying well above resting, so the gap rule above splits one session into short fragments that
# each fail the minimum duration. Bridge such rests.
REST_BRIDGE_MAX_MIN = 8
REST_BRIDGE_HR_ABOVE_RHR = 28.0
REST_BRIDGE_HR_FLOOR = 80.0


def _bridge_rest_gaps(
    runs: list[list[_MinuteBin]], bins: list[_MinuteBin], rhr: float | None, touched: set[str],
) -> list[list[_MinuteBin]]:
    """Join active runs separated by a short, still-elevated rest (between sets), keeping the gap minutes.

    A run whose own id the person already confirmed, relabelled or dismissed is never joined to an earlier one,
    so its id (``strap:<start>``) and their feedback stay attached.
    """
    if len(runs) < 2:
        return runs
    floor = max(REST_BRIDGE_HR_FLOOR, (rhr + REST_BRIDGE_HR_ABOVE_RHR) if rhr else REST_BRIDGE_HR_FLOOR)
    by_ts = {b.minute_ts: b for b in bins}
    out: list[list[_MinuteBin]] = [list(runs[0])]
    for run in runs[1:]:
        prev = out[-1]
        gap_start = prev[-1].minute_ts + 60
        gap_min = (run[0].minute_ts - gap_start) // 60
        gap_bins = [by_ts[t] for t in range(gap_start, run[0].minute_ts, 60) if t in by_ts]
        bridge = (
            0 < gap_min <= REST_BRIDGE_MAX_MIN
            and f"strap:{run[0].minute_ts}" not in touched
            and gap_bins and len(gap_bins) >= gap_min - 1  # strap was worn through the rest
            and not any(b.asleep for b in gap_bins)
            and statistics.fmean(b.hr_mean for b in gap_bins) >= floor
        )
        if bridge:
            prev.extend(gap_bins)
            prev.extend(run)
        else:
            out.append(list(run))
    return out


def detect_workouts(
    samples: list[Sample],
    profile: UserProfile,
    hr_max: int | None,
    rhr: float | None,
    tz=None,
    labels: dict[str, dict] | None = None,
    min_duration_min: int = 15,
    max_gap_min: int = 4,
    today: dt.date | None = None,
    personal=None,
    feedback: dict[str, dict] | None = None,
) -> list[dict]:
    """Auto-detect workout periods across cardio, strength, court/burst, and thermal sessions."""
    from .activities import classify_activity, extract_activity_features

    if not samples:
        return []
    tz = tz or dt.datetime.now().astimezone().tzinfo
    bins = _bin_minutes(samples)
    if not bins:
        return []
    bounds = zone_boundaries(hr_max, rhr)
    if hr_max and rhr:
        hr_thresh = max(102.0, rhr + 0.44 * (hr_max - rhr))
    elif rhr:
        hr_thresh = max(105.0, rhr + 38.0)
    else:
        hr_thresh = 112.0

    # Estimate quiet waking skin temp baseline for thermal/sauna detection
    awake_temps = [b.skin_temp for b in bins if not b.asleep and b.skin_temp is not None]
    base_temp = statistics.median(awake_temps) if len(awake_temps) >= 30 else None

    def is_active(b: _MinuteBin) -> bool:
        if b.asleep:
            return False
        motion = b.accel_mean >= 0.08 or b.move_frac >= 0.30 or b.steps >= 30
        if b.hr_mean >= hr_thresh and motion:
            return True
        # Stationary cardio / cycling / lifting where wrist motion may be low but HR is clearly sustained high.
        if b.hr_mean >= hr_thresh + 14.0:
            return True
        # Intermittent strength / court-sport bursts (high peak-g or wrist rotation at elevated HR).
        if b.hr_mean >= hr_thresh - 8.0 and (b.accel_p95 >= 0.45 or b.grav_delta >= 0.22):
            return True
        # Thermal / sauna session (elevated HR, minimal motion, clear skin temperature elevation).
        if (
            base_temp is not None
            and b.skin_temp is not None
            and (b.skin_temp - base_temp) >= 1.2
            and b.hr_mean >= max(86.0, (rhr + 28.0) if rhr else 88.0)
            and b.accel_mean < 0.05
        ):
            return True
        return False

    runs: list[list[_MinuteBin]] = []
    for b in bins:
        if not is_active(b):
            continue
        if runs and (b.minute_ts - runs[-1][-1].minute_ts) <= (max_gap_min + 1) * 60:
            runs[-1].append(b)
        else:
            runs.append([b])

    fb_map = feedback or {}
    runs = _bridge_rest_gaps(runs, bins, rhr, touched=set(fb_map) | set(labels or {}))
    age = profile.effective_age(today)
    workouts: list[dict] = []
    seen_spans: set[tuple[int, int]] = set()
    for run in runs:
        start_ts = run[0].minute_ts
        end_ts = run[-1].minute_ts + 60
        wid = f"strap:{start_ts}"
        fb = fb_map.get(wid)
        if fb and fb.get("status") in ("dismissed", "merged"):
            continue
        if fb and fb.get("start_ts") and fb.get("end_ts"):
            start_ts = int(fb["start_ts"])
            end_ts = int(fb["end_ts"])
        if (start_ts, end_ts) in seen_spans:
            continue
        seen_spans.add((start_ts, end_ts))

        dur_min = round((end_ts - start_ts) / 60.0)
        if dur_min < min_duration_min:
            continue
        # Collect full span of samples for accurate HR, strain, zones, calories, and multi-sport features.
        span_bins = [b for b in bins if start_ts <= b.minute_ts < end_ts]
        if not span_bins:
            continue
        hrs = [b.hr_mean for b in span_bins]
        mean_hr = statistics.fmean(hrs)
        w_strain = round(day_strain(hrs), 1)
        is_thermal = (
            base_temp is not None
            and statistics.fmean(b.accel_mean for b in span_bins) < 0.05
            and any(b.skin_temp is not None and (b.skin_temp - base_temp) >= 1.2 for b in span_bins)
        )
        if not is_thermal and (mean_hr < hr_thresh - 10.0 or w_strain < 3.5):
            continue
        span_samples = [s for s in samples if start_ts <= s.t < end_ts]
        feat = extract_activity_features(span_samples, hr_max, rhr, tz=tz)
        if feat is not None:
            clf = classify_activity(feat, personal=personal)
            auto_label = clf["sport"]
            candidates = clf["candidates"]
            confidence = clf["confidence"]
            confidence_score = clf["confidence_score"]
            reason = clf["reason"]
            feat_dict = feat.to_dict()
        else:
            auto_label = _classify_workout(span_bins, hr_max)
            candidates = [{"sport": auto_label, "confidence": 0.5, "source": "model"}]
            confidence = "low"
            confidence_score = 0.5
            reason = f"avg {round(mean_hr)} bpm"
            feat_dict = None

        override = (labels or {}).get(wid)
        fb_label = fb.get("label") if fb and fb.get("status") == "confirmed" else None
        fb_notes = fb.get("notes") if fb else None
        final_label = fb_label or (override["label"] if override else auto_label)
        final_notes = fb_notes or (override["notes"] if override else None)
        is_confirmed = bool(fb and fb.get("status") == "confirmed") or bool(override)

        z_info = zones_from_samples(span_samples, bounds)
        cals = None
        if age is not None and profile.weight_kg is not None:
            cals = round(sum(keytel_kcal_per_min(b.hr_mean, age, profile.weight_kg, profile.sex) for b in span_bins))
        start_dt = dt.datetime.fromtimestamp(start_ts, tz)
        end_dt = dt.datetime.fromtimestamp(end_ts, tz)
        workouts.append({
            "id": wid,
            "date": start_dt.date().isoformat(),
            "start": start_dt.strftime("%H:%M"),
            "end": end_dt.strftime("%H:%M"),
            "start_ts": start_ts,
            "end_ts": end_ts,
            "duration_min": dur_min,
            "label": final_label,
            "auto_label": auto_label,
            "custom_label": bool(fb_label or override),
            "feedback_status": "confirmed" if is_confirmed else "unconfirmed",
            "confidence": confidence,
            "confidence_score": confidence_score,
            "candidates": candidates,
            "reason": reason,
            "features": feat_dict,
            "notes": final_notes,
            "avg_hr": round(mean_hr),
            "max_hr": max(b.hr_max for b in span_bins),
            "strain": round(day_strain(hrs), 1),
            "calories_kcal": cals,
            "zones": z_info["zones"] if z_info["available"] else {},
            "z1_3_min": z_info.get("z1_3_min", 0.0),
            "z4_5_min": z_info.get("z4_5_min", 0.0),
            "source": "strap",
        })
    return workouts


def imported_workouts(store: Store, start_date: str, end_date: str, labels: dict[str, dict] | None = None) -> list[dict]:
    """Load workouts from an imported WHOOP export within [start_date, end_date]."""
    out: list[dict] = []
    for row in store.whoop_rows("workouts"):
        wstart = row.get("Workout start time") or ""
        wend = row.get("Workout end time") or ""
        date = wstart[:10]
        if len(date) != 10 or not (start_date <= date <= end_date):
            continue
        auto_label = (row.get("Activity name") or "Workout").strip() or "Workout"
        wid = f"whoop:{wstart}|{auto_label}"
        override = (labels or {}).get(wid)
        dur = _fnum(row.get("Duration (min)")) or 0.0
        zones = {}
        z13, z45 = 0.0, 0.0
        for z in range(1, 6):
            pct = _fnum(row.get(f"HR Zone {z} %"))
            if pct is not None:
                mins = round(dur * pct / 100.0, 1)
                zones[f"z{z}"] = mins
                if z <= 3:
                    z13 += mins
                else:
                    z45 += mins
        out.append({
            "id": wid,
            "date": date,
            "start": wstart[11:16] or None,
            "end": wend[11:16] or None,
            "start_ts": None,
            "end_ts": None,
            "duration_min": round(dur),
            "label": override["label"] if override else auto_label,
            "auto_label": auto_label,
            "custom_label": bool(override),
            "notes": override["notes"] if override else None,
            "avg_hr": _inum(row.get("Average HR (bpm)")),
            "max_hr": _inum(row.get("Max HR (bpm)")),
            "strain": _fnum(row.get("Activity Strain")),
            "calories_kcal": _inum(row.get("Energy burned (cal)")),
            "zones": zones,
            "z1_3_min": round(z13, 1),
            "z4_5_min": round(z45, 1),
            "source": "whoop",
        })
    return out


def whoop_cycle_calories(store: Store) -> dict[str, float]:
    """Date -> Energy burned (cal) from imported WHOOP cycles."""
    from .whoop_export import cycle_to_day

    best: dict[str, tuple[float, float]] = {}
    for row in store.whoop_rows("cycles"):
        day = cycle_to_day(row)
        cal = _fnum(row.get("Energy burned (cal)"))
        if day and cal is not None:
            prev = best.get(day.date)
            if prev is None or (day.asleep_h or 0) > prev[0]:
                best[day.date] = (day.asleep_h or 0, cal)
    return {d: c for d, (_, c) in best.items()}


def _fnum(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _inum(v) -> int | None:
    n = _fnum(v)
    return None if n is None else round(n)
