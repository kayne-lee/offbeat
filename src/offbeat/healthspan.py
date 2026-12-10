"""Healthspan: "Offbeat Age" and Pace of Aging from published all-cause mortality hazard ratios.

This is an open, transparent model built for Offbeat — NOT WHOOP's proprietary Healthspan algorithm.
It combines published epidemiological hazard-ratio (HR) associations across nine modifiable physiological
and behavioral inputs into an attenuated log-hazard score and maps that to an approximate biological-age
offset using the human Gompertz mortality doubling time (~8 years).

Combining rule:
  ln(HR_total) = ALPHA * sum_i(clamp(ln(HR_i), -0.45, +0.45))
  delta_age_years = clamp(ln(HR_total) / (ln(2) / 8.0), -12.0, +12.0)
  offbeat_age = chronological_age + delta_age_years
where ALPHA = 0.55 attenuates correlated domains (e.g. RHR, VO2 max, steps, vigorous minutes) so overlapping
cardiorespiratory pathways are not double-counted.

Pace of Aging:
  1.0 + annualized change in delta_age_years between the most recent 30-day window and the prior 30-day window
  (clamped to [0.5, 2.0]x; 1.0x = matching chronological pace, <1.0x = improving / slower biological aging).

Citations:
- Gompertz B (1825) Phil Trans R Soc 115:513-583; Finch CE (1990) Longevity, Senescence, and the Genome.
- Sleep duration: Cappuccio FP et al., Sleep 2010;33(5):585-592, doi:10.1093/sleep/33.5.585.
- Sleep consistency: Windred DP et al., Sleep 2024;47(1):zsad253, doi:10.1093/sleep/zsad253.
- Resting heart rate: Zhang D et al., CMAJ 2016;188(3):E53-E63, doi:10.1503/cmaj.150535.
- VO2 max / CRF: Kodama S et al., JAMA 2009;301(19):2024-2035, doi:10.1001/jama.2009.681;
  Mandsager K et al., JAMA Netw Open 2018;1(6):e183605, doi:10.1001/jamanetworkopen.2018.3605.
- Daily steps: Paluch AE et al., Lancet Public Health 2022;7(3):e219-e228, doi:10.1016/S2468-2667(21)00302-9.
- Moderate & vigorous HR zones: Lee DH et al., Circulation 2022;146(7):523-534,
  doi:10.1161/CIRCULATIONAHA.121.058162.
- Strength / muscular training: Momma H et al., Br J Sports Med 2022;56(13):755-763,
  doi:10.1136/bjsports-2021-105061.
- BMI: Global BMI Mortality Collaboration, Lancet 2016;388(10046):776-786, doi:10.1016/S0140-6736(16)30175-1.
"""
from __future__ import annotations

import datetime as dt
import math
import statistics

from .fitness import estimate_vo2_max, normalized_rhr, vo2_category
from .metrics import Day
from .profile import UserProfile
from .sleep_coach import sleep_consistency_score

DISCLAIMER = (
    "Population-level epidemiological estimate combining published hazard ratios, not a medical test, "
    "not WHOOP's proprietary Healthspan score, and not medical advice."
)

GOMPERTZ_DOUBLING_YEARS = 8.0
GOMPERTZ_BETA = math.log(2.0) / GOMPERTZ_DOUBLING_YEARS  # ~0.08664 / yr
CORRELATION_ATTENUATION = 0.55
MAX_DOMAIN_LOG_HR = 0.45
MAX_OFFSET_YEARS = 12.0


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _log_hr_to_years(log_hr: float) -> float:
    return (CORRELATION_ATTENUATION * log_hr) / GOMPERTZ_BETA


def _sleep_duration_log_hr(avg_h: float) -> float:
    """U-shaped risk centered on 7.0-8.0 h (Cappuccio et al. 2010)."""
    if 7.0 <= avg_h <= 8.0:
        return -0.05
    if avg_h < 7.0:
        # ~+12% risk per hour short below 7 h.
        return _clamp(0.115 * (7.0 - avg_h) - 0.05, -0.05, 0.35)
    # ~+15% risk per hour above 8 h.
    return _clamp(0.14 * (avg_h - 8.0) - 0.05, -0.05, 0.35)


def _sleep_consistency_log_hr(score: float) -> float:
    """Higher bed/wake regularity associated with lower mortality (Windred et al. 2024)."""
    # Reference 70%. Above 70 -> up to -0.18 log-HR; below 70 -> up to +0.20.
    return _clamp((70.0 - score) * 0.006, -0.18, 0.22)


def _rhr_log_hr(rhr_bpm: float) -> float:
    """~9% higher mortality per +10 bpm above 60 bpm reference (Zhang et al. 2016)."""
    return _clamp((rhr_bpm - 60.0) * (math.log(1.09) / 10.0), -0.16, 0.32)


def _vo2_log_hr(vo2: float, ref_good: float) -> float:
    """~13% lower mortality per +1 MET (+3.5 mL/kg/min) above age/sex reference (Kodama 2009; Mandsager 2018)."""
    mets_above = (vo2 - ref_good) / 3.5
    return _clamp(-mets_above * 0.13, -0.45, 0.45)


def _steps_log_hr(avg_steps: float) -> float:
    """Lower risk up to ~9,500 steps/day vs 6,000 ref; higher risk below 4,000 (Paluch et al. 2022)."""
    if avg_steps >= 6000:
        # Diminishing benefit above 6,000 up to 10,000 (-0.22 max).
        return _clamp(-0.22 * math.log1p((avg_steps - 6000.0) / 2000.0) / math.log1p(2.0), -0.25, 0.0)
    return _clamp(0.28 * ((6000.0 - avg_steps) / 4000.0), 0.0, 0.32)


def _z13_log_hr(weekly_min: float) -> float:
    """Moderate aerobic activity vs 150 min/wk guideline (Lee et al. 2022)."""
    if weekly_min >= 150:
        return _clamp(-0.16 * min(1.0, (weekly_min - 150.0) / 200.0), -0.18, 0.0)
    return _clamp(0.18 * (150.0 - weekly_min) / 150.0, 0.0, 0.20)


def _z45_log_hr(weekly_min: float) -> float:
    """Vigorous aerobic activity vs 75 min/wk guideline (Lee et al. 2022)."""
    if weekly_min >= 75:
        return _clamp(-0.20 * min(1.0, (weekly_min - 75.0) / 100.0), -0.22, 0.0)
    return _clamp(0.14 * (75.0 - weekly_min) / 75.0, 0.0, 0.16)


def _strength_log_hr(weekly_min: float) -> float:
    """Strength/muscular training 30-60 min/wk -> ~15% lower mortality (Momma et al. 2022)."""
    if weekly_min >= 30:
        return -0.15 if weekly_min <= 120 else -0.10
    return _clamp(0.08 * (30.0 - weekly_min) / 30.0, 0.0, 0.08)


def _bmi_log_hr(bmi: float) -> float:
    """J-shaped mortality curve lowest at 20-25 kg/m2 (Global BMI Mortality Collaboration 2016)."""
    if 20.0 <= bmi <= 25.0:
        return -0.04
    if bmi < 20.0:
        return _clamp(0.08 * (20.0 - bmi), 0.0, 0.30)
    return _clamp(0.055 * (bmi - 25.0), 0.0, 0.35)


def _evaluate_window(
    days: list[Day],
    profile: UserProfile,
    weekly_z13_min: float | None = None,
    weekly_z45_min: float | None = None,
    weekly_strength_min: float | None = None,
    today: dt.date | None = None,
) -> tuple[float | None, list[dict]]:
    """Return (delta_age_years, factor_breakdown) for a slice of days."""
    factors: list[dict] = []

    def add(key: str, label: str, value, unit: str, target: str, log_hr: float, citation: str) -> None:
        clamped = _clamp(log_hr, -MAX_DOMAIN_LOG_HR, MAX_DOMAIN_LOG_HR)
        yrs = round(_log_hr_to_years(clamped), 2)
        factors.append({
            "key": key,
            "label": label,
            "value": value,
            "unit": unit,
            "target": target,
            "log_hr": round(clamped, 3),
            "years_impact": yrs,
            "citation": citation,
        })

    # 1. Sleep duration
    sleeps = [d.asleep_h for d in days if d.asleep_h is not None]
    if len(sleeps) >= 3:
        avg_s = round(statistics.fmean(sleeps), 2)
        add("sleep_duration", "Sleep duration", avg_s, "h/night", "7.0-8.0 h",
            _sleep_duration_log_hr(avg_s), "Cappuccio et al. (2010), Sleep 33:585")

    # 2. Sleep consistency
    cons = sleep_consistency_score(days, window=min(14, max(7, len(days))))
    if cons["available"] and cons["score"] is not None:
        add("sleep_consistency", "Sleep consistency", cons["score"], "%", "≥ 80%",
            _sleep_consistency_log_hr(cons["score"]), "Windred et al. (2024), Sleep 47:zsad253")

    # 3. Resting HR
    rhrs = [r for d in days if (r := normalized_rhr(d)) is not None]
    if len(rhrs) >= 3:
        med_rhr = round(statistics.median(rhrs), 1)
        add("resting_hr", "Resting heart rate", med_rhr, "bpm", "< 60 bpm",
            _rhr_log_hr(med_rhr), "Zhang et al. (2016), CMAJ 188:E53")

    # 4. VO2 max
    vo2_res = estimate_vo2_max(days, profile, today=today)
    if vo2_res["available"] and vo2_res["value"] is not None:
        cat = vo2_category(vo2_res["value"], profile.effective_age(today), profile.sex)
        add("vo2_max", "VO2 max (est.)", vo2_res["value"], "mL/kg/min", f"≥ {cat['reference_good']} (Good)",
            _vo2_log_hr(vo2_res["value"], cat["reference_good"]), "Kodama et al. (2009), JAMA 301:2024; Mandsager et al. (2018)")

    # 5. Daily steps
    steps = [d.steps for d in days if d.steps is not None and d.steps > 0]
    if len(steps) >= 3:
        avg_st = round(statistics.fmean(steps))
        add("daily_steps", "Daily steps", avg_st, "steps/day", "≥ 8,000",
            _steps_log_hr(avg_st), "Paluch et al. (2022), Lancet Public Health 7:e219")

    # 6 & 7. HR Zones 1-3 and 4-5
    if weekly_z13_min is not None:
        add("hr_zones_1_3", "Moderate cardio (Z1-3)", round(weekly_z13_min), "min/wk", "150-300 min/wk",
            _z13_log_hr(weekly_z13_min), "Lee et al. (2022), Circulation 146:523")
    if weekly_z45_min is not None:
        add("hr_zones_4_5", "Vigorous cardio (Z4-5)", round(weekly_z45_min), "min/wk", "75-150 min/wk",
            _z45_log_hr(weekly_z45_min), "Lee et al. (2022), Circulation 146:523")

    # 8. Strength / muscular activity
    if weekly_strength_min is not None:
        add("strength_activity", "Strength / vigorous sessions", round(weekly_strength_min), "min/wk", "30-60 min/wk",
            _strength_log_hr(weekly_strength_min), "Momma et al. (2022), Br J Sports Med 56:755")

    # 9. BMI (optional, from profile)
    bmi = profile.bmi()
    if bmi is not None:
        add("bmi", "BMI", bmi, "kg/m²", "20-25",
            _bmi_log_hr(bmi), "Global BMI Mortality Collaboration (2016), Lancet 388:776")

    if len(factors) < 2:
        return None, factors
    total_log_hr = sum(f["log_hr"] for f in factors)
    delta = round(_clamp(_log_hr_to_years(total_log_hr), -MAX_OFFSET_YEARS, MAX_OFFSET_YEARS), 1)
    return delta, factors


def compute_healthspan(
    days: list[Day],
    profile: UserProfile,
    weekly_z13_min: float | None = None,
    weekly_z45_min: float | None = None,
    weekly_strength_min: float | None = None,
    prior_z13_min: float | None = None,
    prior_z45_min: float | None = None,
    prior_strength_min: float | None = None,
    today: dt.date | None = None,
) -> dict:
    """Compute Offbeat Age, biological-age offset, factor breakdown, and Pace of Aging."""
    if not days:
        return {
            "available": False,
            "reason": "Needs at least 3 days of biometric data.",
            "disclaimer": DISCLAIMER,
        }

    recent = days[-30:]
    delta_now, factors = _evaluate_window(
        recent, profile,
        weekly_z13_min=weekly_z13_min,
        weekly_z45_min=weekly_z45_min,
        weekly_strength_min=weekly_strength_min,
        today=today,
    )
    if delta_now is None:
        return {
            "available": False,
            "reason": "Needs at least 3 days of sleep/heart-rate data to estimate Offbeat Age.",
            "factors": factors,
            "disclaimer": DISCLAIMER,
        }

    chrono = profile.effective_age(today)
    offbeat_age = round(chrono + delta_now, 1) if chrono is not None else None

    # Pace of Aging: compare recent 30 days vs prior 30 days (or two 14-day halves when 28-59 days exist).
    pace_of_aging: float | None = None
    pace_note = "Needs at least 28 days of history to estimate Pace of Aging."
    if len(days) >= 28:
        split = min(30, len(days) // 2)
        prior_win = days[-(2 * split):-split]
        curr_win = days[-split:]
        _, prev_factors = _evaluate_window(
            prior_win, profile,
            weekly_z13_min=prior_z13_min,
            weekly_z45_min=prior_z45_min,
            weekly_strength_min=prior_strength_min,
            today=today,
        )
        _, curr_factors = _evaluate_window(
            curr_win, profile,
            weekly_z13_min=weekly_z13_min,
            weekly_z45_min=weekly_z45_min,
            weekly_strength_min=weekly_strength_min,
            today=today,
        )
        common_keys = {f["key"] for f in prev_factors} & {f["key"] for f in curr_factors}
        if len(common_keys) >= 2:
            d_prev = round(
                _clamp(_log_hr_to_years(sum(f["log_hr"] for f in prev_factors if f["key"] in common_keys)),
                       -MAX_OFFSET_YEARS, MAX_OFFSET_YEARS),
                1,
            )
            d_curr = round(
                _clamp(_log_hr_to_years(sum(f["log_hr"] for f in curr_factors if f["key"] in common_keys)),
                       -MAX_OFFSET_YEARS, MAX_OFFSET_YEARS),
                1,
            )
            # Annualize the shift gently (dampened so short-term noise doesn't swing wildly).
            shift_yr = d_curr - d_prev
            pace_of_aging = round(_clamp(1.0 + 0.35 * shift_yr, 0.5, 2.0), 2)
            pace_note = (
                f"Comparing the last {split} days against the preceding {split} days "
                f"across {len(common_keys)} shared factors (offset {d_prev:+.1f} yr -> {d_curr:+.1f} yr)."
            )

    return {
        "available": True,
        "chronological_age": chrono,
        "offbeat_age": offbeat_age,
        "age_offset_years": delta_now,
        "pace_of_aging": pace_of_aging,
        "pace_note": pace_note,
        "factors_used": len(factors),
        "factors_possible": 9,
        "factors": factors,
        "combining_rule": (
            f"Attenuated sum of published log-hazard ratios (alpha={CORRELATION_ATTENUATION}) converted to years "
            f"via Gompertz mortality doubling time ({GOMPERTZ_DOUBLING_YEARS:.0f} yr)."
        ),
        "profile_hint": None if chrono is not None else "Set your birth year or age in Profile to show Offbeat Age alongside your offset.",
        "disclaimer": DISCLAIMER,
    }
