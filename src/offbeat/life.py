"""High-level WHOOP Life feature orchestrators: Health Monitor, Weekly/Monthly Reports, Cycle Insights, and Life Overview.

Reuses `baselines.py` ("your normal") and `personal_recovery.py` without reimplementing them.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
import statistics
import time

from .baselines import BY_KEY, WINDOW_DAYS, assess, respiratory_rates
from .fitness import (
    daily_calories,
    detect_workouts,
    estimate_vo2_max,
    imported_workouts,
    load_workout_labels,
    normalized_rhr,
    strain_target,
    whoop_cycle_calories,
    zone_boundaries,
    zones_from_samples,
)
from .healthspan import compute_healthspan
from .journal import compute_journal_impacts, load_entries
from .metrics import Day, compute_days
from .profile import UserProfile, load_profile
from .sleep_coach import sleep_coach, sleep_consistency_score, strap_respiratory_rates
from .store import Store
from .stress import compute_day_stress

HEALTH_MONITOR_KEYS = ("resting_hr", "hrv_ms", "skin_temp_c", "spo2_pct", "respiratory_rate")

CYCLE_DISCLAIMER = (
    "Estimate from user-logged period start dates and nocturnal wrist skin temperature. "
    "Not medical advice and must not be used for contraception or fertility diagnosis."
)


# --- Health Monitor (Item 13) -----------------------------------------------------------------------------------

def combined_respiratory_rates(store: Store, days: list[Day], tz=None) -> dict[str, float]:
    """Merge imported WHOOP respiratory rates with strap RSA-derived respiratory rates."""
    merged = dict(respiratory_rates(store))
    strap_dates = [d.date for d in days if d.source == "strap" and d.asleep_h is not None]
    for sd in strap_dates:
        merged.pop(sd, None)
    if strap_dates:
        merged.update(strap_respiratory_rates(store, strap_dates, tz=tz))
    return merged


def health_monitor(days: list[Day], normals: list[dict], resp_map: dict[str, float]) -> dict:
    """Unified Health Monitor panel: 5 core vitals compared against 'your normal' from baselines.py."""
    if not days or not normals:
        return {
            "available": False,
            "date": None,
            "in_range_count": 0,
            "out_of_range_count": 0,
            "status_summary": "No synced or imported nights yet.",
            "vitals": [],
            "flags": [],
            "disclaimer": "Observations about your own data against your 28-day personal normal, not a medical diagnosis.",
        }

    # Pick the latest day that has at least one vital metric.
    chosen_idx = len(normals) - 1
    for idx in range(len(normals) - 1, -1, -1):
        if any(k in normals[idx]["metrics"] for k in HEALTH_MONITOR_KEYS):
            chosen_idx = idx
            break

    n_day = normals[chosen_idx]
    d_obj = days[chosen_idx]
    vitals: list[dict] = []
    in_range = 0
    out_range = 0

    for key in HEALTH_MONITOR_KEYS:
        m_spec = BY_KEY[key]
        entry = n_day["metrics"].get(key)
        # For strap days, baselines.assess() only populates respiratory_rate for whoop days unless we also
        # compute against recent strap respiratory rates — expose latest value + baseline cleanly.
        if entry is None and key == "respiratory_rate" and d_obj.date in resp_map:
            val = resp_map[d_obj.date]
            # Compare against prior 28-day strap respiratory rates if >= 14 exist.
            prior_rr = [
                resp_map[d.date] for d in days[:chosen_idx]
                if d.source == d_obj.source and d.date in resp_map
                and 0 < (dt.date.fromisoformat(d_obj.date) - dt.date.fromisoformat(d.date)).days <= WINDOW_DAYS
            ]
            if len(prior_rr) >= 14:
                med = statistics.median(prior_rr)
                mad = statistics.median([abs(x - med) for x in prior_rr])
                spread = max(1.4826 * mad, m_spec.floor)
                z = round((val - med) / spread, 2)
                unusual = abs(z) >= 2.0
                entry = {
                    "value": round(val, 1),
                    "n": len(prior_rr),
                    "baseline": round(med, 1),
                    "delta": round(val - med, 1),
                    "z": z,
                    "direction": "above" if z > 0 else "below" if z < 0 else "same",
                    "unusual": unusual,
                    "note": f"{'higher' if z > 0 else 'lower'} than your normal" if unusual else None,
                }
            else:
                entry = {
                    "value": round(val, 1),
                    "n": len(prior_rr),
                    "baseline": None,
                    "delta": None,
                    "z": None,
                    "direction": None,
                    "unusual": False,
                    "note": None,
                }

        if entry is None:
            vitals.append({
                "key": key,
                "label": m_spec.label,
                "unit": m_spec.unit,
                "value": None,
                "baseline": None,
                "delta": None,
                "z": None,
                "status": "missing",
                "note": "No reading on latest night.",
            })
            continue

        if entry["z"] is None:
            status = "building_baseline"
            note = f"Building personal normal ({entry['n']}/14 nights)."
        elif entry["unusual"]:
            status = "elevated" if entry["z"] > 0 else "low"
            note = entry["note"] or status
            out_range += 1
        else:
            status = "in_range"
            note = "Within your normal"
            in_range += 1

        vitals.append({
            "key": key,
            "label": m_spec.label,
            "unit": m_spec.unit,
            "value": entry["value"],
            "baseline": entry["baseline"],
            "delta": entry["delta"],
            "z": entry["z"],
            "n": entry["n"],
            "status": status,
            "note": note,
            "source": "strap_rsa" if (key == "respiratory_rate" and d_obj.source == "strap") else d_obj.source,
        })

    if out_range > 0:
        summary = f"{out_range} vital{'s' if out_range != 1 else ''} outside your normal range."
    elif in_range > 0:
        summary = f"All {in_range} tracked vitals within your normal range."
    else:
        summary = "Collecting nights to establish your personal normal (needs 14 nights from the same source)."

    return {
        "available": True,
        "date": d_obj.date,
        "source": d_obj.source,
        "in_range_count": in_range,
        "out_of_range_count": out_range,
        "status_summary": summary,
        "vitals": vitals,
        "flags": n_day.get("flags") or [],
        "method": (
            "Compares latest resting HR, HRV, skin temperature, SpO2, and respiratory rate (strap RSA or WHOOP export) "
            "against your 28-day rolling median/MAD baseline from baselines.py."
        ),
        "disclaimer": "Observations about your own data against your personal normal, not a medical diagnosis.",
    }


# --- Weekly & Monthly Performance Reports (Item 12) -------------------------------------------------------------

def _avg_field(days: list[Day], attr: str, digits: int = 1) -> float | None:
    vals = [getattr(d, attr) for d in days if getattr(d, attr) is not None]
    if not vals:
        return None
    val = statistics.fmean(vals)
    return round(val) if digits == 0 else round(val, digits)


def _metric_delta(curr: float | None, prev: float | None, digits: int = 1) -> dict:
    diff = round(curr - prev, digits) if (curr is not None and prev is not None) else None
    pct = round((curr - prev) / abs(prev) * 100.0, 1) if (curr is not None and prev not in (None, 0)) else None
    return {"current": curr, "previous": prev, "delta": diff, "pct_change": pct}


def period_report(
    days: list[Day],
    period: str = "weekly",
    workouts: list[dict] | None = None,
    calories_by_date: dict[str, dict] | None = None,
    vo2_series: list[dict] | None = None,
) -> dict:
    """Weekly (7 d vs prior 7 d) or Monthly (30 d vs prior 30 d) performance report."""
    if period not in ("weekly", "monthly"):
        raise ValueError("period must be 'weekly' or 'monthly'")
    span = 7 if period == "weekly" else 30
    curr_days = days[-span:] if days else []
    prev_days = days[-(2 * span):-span] if len(days) > span else []

    curr_dates = {d.date for d in curr_days}
    prev_dates = {d.date for d in prev_days}

    curr_cons = sleep_consistency_score(curr_days, window=min(span, 14)).get("score")
    prev_cons = sleep_consistency_score(prev_days, window=min(span, 14)).get("score") if prev_days else None

    w_list = workouts or []
    curr_w = [w for w in w_list if w["date"] in curr_dates]
    prev_w = [w for w in w_list if w["date"] in prev_dates]

    cal_map = calories_by_date or {}
    curr_cals = [cal_map[d]["total_kcal"] for d in curr_dates if d in cal_map and cal_map[d].get("total_kcal") is not None]
    prev_cals = [cal_map[d]["total_kcal"] for d in prev_dates if d in cal_map and cal_map[d].get("total_kcal") is not None]

    vo2_by_date = {v["date"]: v["vo2_max"] for v in (vo2_series or []) if v.get("vo2_max") is not None}
    curr_vo2 = [vo2_by_date[d] for d in curr_dates if d in vo2_by_date]
    prev_vo2 = [vo2_by_date[d] for d in prev_dates if d in vo2_by_date]

    curr_rhr = [r for d in curr_days if (r := normalized_rhr(d)) is not None]
    prev_rhr = [r for d in prev_days if (r := normalized_rhr(d)) is not None]

    metrics = {
        "recovery": _metric_delta(_avg_field(curr_days, "recovery", 1), _avg_field(prev_days, "recovery", 1), 1),
        "hrv_ms": _metric_delta(_avg_field(curr_days, "hrv_ms", 1), _avg_field(prev_days, "hrv_ms", 1), 1),
        "resting_hr": _metric_delta(
            round(statistics.fmean(curr_rhr), 1) if curr_rhr else None,
            round(statistics.fmean(prev_rhr), 1) if prev_rhr else None,
            1,
        ),
        "asleep_h": _metric_delta(_avg_field(curr_days, "asleep_h", 2), _avg_field(prev_days, "asleep_h", 2), 2),
        "sleep_perf": _metric_delta(_avg_field(curr_days, "sleep_perf", 1), _avg_field(prev_days, "sleep_perf", 1), 1),
        "sleep_consistency": _metric_delta(curr_cons, prev_cons, 0),
        "strain": _metric_delta(_avg_field(curr_days, "strain", 1), _avg_field(prev_days, "strain", 1), 1),
        "steps": _metric_delta(_avg_field(curr_days, "steps", 0), _avg_field(prev_days, "steps", 0), 0),
        "calories_kcal": _metric_delta(
            round(statistics.fmean(curr_cals)) if curr_cals else None,
            round(statistics.fmean(prev_cals)) if prev_cals else None,
            0,
        ),
        "vo2_max": _metric_delta(
            round(statistics.fmean(curr_vo2), 1) if curr_vo2 else None,
            round(statistics.fmean(prev_vo2), 1) if prev_vo2 else None,
            1,
        ),
        "workouts_count": _metric_delta(len(curr_w), len(prev_w) if prev_days else None, 0),
        "workout_minutes": _metric_delta(
            sum(w.get("duration_min") or 0 for w in curr_w),
            sum(w.get("duration_min") or 0 for w in prev_w) if prev_days else None,
            0,
        ),
    }

    green_days = sum(1 for d in curr_days if d.recovery is not None and d.recovery >= 67)
    yellow_days = sum(1 for d in curr_days if d.recovery is not None and 34 <= d.recovery < 67)
    red_days = sum(1 for d in curr_days if d.recovery is not None and d.recovery < 34)

    return {
        "period": period,
        "span_days": span,
        "start_date": curr_days[0].date if curr_days else None,
        "end_date": curr_days[-1].date if curr_days else None,
        "previous_start": prev_days[0].date if prev_days else None,
        "previous_end": prev_days[-1].date if prev_days else None,
        "days_with_data": sum(1 for d in curr_days if d.source is not None),
        "recovery_zones": {"green": green_days, "yellow": yellow_days, "red": red_days},
        "metrics": metrics,
        "method": f"Period averages over the last {span} days compared with the preceding {span} days.",
        "disclaimer": "Summary of local wearable estimates, not medical advice.",
    }


# --- Cycle Insights (Item 14, opt-in) ---------------------------------------------------------------------------

def cycle_logs_stamp(store: Store) -> tuple[int, float | None]:
    try:
        return store.db.execute("SELECT COUNT(*), MAX(created_at) FROM cycle_logs").fetchone()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e).lower():
            return (0, None)
        raise


def log_period_start(store: Store, start_date: str, notes: str | None = None) -> dict:
    dt.date.fromisoformat(start_date)
    clean_notes = (notes or "").strip() or None
    with store.db:
        store.db.execute(
            "INSERT OR REPLACE INTO cycle_logs (start_date, notes, created_at) VALUES (?, ?, ?)",
            (start_date, clean_notes, time.time()),
        )
    return {"start_date": start_date, "notes": clean_notes}


def load_period_starts(store: Store) -> list[dict]:
    try:
        rows = store.db.execute("SELECT start_date, notes FROM cycle_logs ORDER BY start_date").fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e).lower():
            return []
        raise
    return [{"start_date": s, "notes": n} for s, n in rows]


def compute_cycle_insights(
    profile: UserProfile,
    period_starts: list[dict],
    days: list[Day],
    today: dt.date | None = None,
) -> dict:
    """Opt-in menstrual cycle phase estimation from logged period starts + nocturnal skin temperature shift.

    Citations:
    - Shilaih M et al., Modern fertility awareness methods: wrist wearables capture the changes in
      temperature associated with the menstrual cycle. Biosci Rep 2018;38(6):BSR20171279,
      doi:10.1042/BSR20171279.
    """
    if not profile.cycle_tracking:
        return {
            "enabled": False,
            "available": False,
            "reason": "Cycle insights are opt-in. Enable 'Cycle tracking' in Profile to use this panel.",
            "disclaimer": CYCLE_DISCLAIMER,
        }

    ref_today = today or dt.date.today()
    starts = sorted(dt.date.fromisoformat(p["start_date"]) for p in period_starts if p.get("start_date"))
    if not starts:
        return {
            "enabled": True,
            "available": False,
            "logged_starts": [],
            "reason": "Log your most recent period start date to begin estimating cycle phase and temperature shifts.",
            "disclaimer": CYCLE_DISCLAIMER,
        }

    # Estimate cycle length from consecutive logged starts within physiological range (21-40 days).
    lengths = [
        (b - a).days for a, b in zip(starts, starts[1:])
        if 21 <= (b - a).days <= 40
    ]
    avg_len = round(statistics.median(lengths)) if lengths else 28
    last_start = starts[-1]
    cycle_day = (ref_today - last_start).days + 1
    next_period = last_start + dt.timedelta(days=avg_len)

    # Nocturnal skin temperature biphasic shift detection (3-over-6 rule: 3 consecutive nights >= baseline + 0.2 C).
    temps = [
        (dt.date.fromisoformat(d.date), d.skin_temp_c)
        for d in days
        if d.skin_temp_c is not None and dt.date.fromisoformat(d.date) >= last_start
    ]
    shift_date: str | None = None
    follicular_base: float | None = None
    if len(temps) >= 9:
        for i in range(6, len(temps) - 2):
            base_vals = [t for _, t in temps[i - 6:i]]
            base_med = statistics.median(base_vals)
            next_three = [t for _, t in temps[i:i + 3]]
            if all(t >= base_med + 0.20 for t in next_three):
                shift_date = temps[i][0].isoformat()
                follicular_base = round(base_med, 2)
                break

    if cycle_day <= 5:
        phase = "Menstrual"
        phase_note = "Early cycle days following logged period start."
    elif shift_date is not None:
        phase = "Luteal"
        phase_note = f"Sustained nocturnal skin-temperature rise (+0.2 °C) detected starting {shift_date}."
    elif max(10, avg_len - 16) <= cycle_day <= max(15, avg_len - 12):
        phase = "Ovulatory window (est.)"
        phase_note = "Mid-cycle window based on cycle length; awaiting sustained skin-temperature rise."
    elif cycle_day > avg_len - 12:
        phase = "Luteal (calendar est.)"
        phase_note = "Late cycle based on average length (no clear 3-night skin-temperature shift detected yet)."
    else:
        phase = "Follicular"
        phase_note = "Pre-ovulatory phase with lower baseline skin temperature."

    latest_temp = temps[-1][1] if temps else None
    temp_delta = round(latest_temp - follicular_base, 2) if (latest_temp is not None and follicular_base is not None) else None

    return {
        "enabled": True,
        "available": True,
        "cycle_day": cycle_day,
        "avg_cycle_length": avg_len,
        "last_period_start": last_start.isoformat(),
        "predicted_next_period": next_period.isoformat(),
        "phase": phase,
        "phase_note": phase_note,
        "temp_shift_date": shift_date,
        "follicular_temp_c": follicular_base,
        "latest_temp_c": latest_temp,
        "temp_delta_c": temp_delta,
        "logged_starts": period_starts[-12:],
        "method": (
            "Logged period start dates combined with nocturnal wrist skin-temperature 3-over-6 shift detection "
            "(+0.2 °C over prior 6-night baseline; Shilaih et al. 2018)."
        ),
        "disclaimer": CYCLE_DISCLAIMER,
    }


# --- Unified Overview Builder -----------------------------------------------------------------------------------

def build_life_overview(
    store: Store,
    days_count: int = 30,
    date: str | None = None,
    wake_time: str | None = None,
    today: dt.date | None = None,
    tz=None,
) -> dict:
    """Compute the full suite of Group A WHOOP Life features for a Store."""
    tz = tz or dt.datetime.now().astimezone().tzinfo
    ref_today = today or dt.date.today()
    profile = load_profile(store)

    # Fetch enough history for baselines (28 d), Pace of Aging (60 d), and monthly reports (60 d).
    fetch_days = max(days_count, 60)
    history = compute_days(store, fetch_days, tz=tz, today=ref_today, lead=WINDOW_DAYS, include_stages=False)
    resp_map = combined_respiratory_rates(store, history, tz=tz)
    normals_all = assess(history, resp_map, today=ref_today)
    days = history[WINDOW_DAYS:]
    normals = normals_all[WINDOW_DAYS:]

    # Determine selected day (latest with sleep/recovery by default, matching the dashboard's Today view).
    if date:
        selected_date = date
    else:
        with_sleep = [d.date for d in days if d.asleep_h is not None]
        with_data = [d.date for d in days if d.source is not None]
        selected_date = with_sleep[-1] if with_sleep else (with_data[-1] if with_data else ref_today.isoformat())
    selected_day = next((d for d in days if d.date == selected_date), None)

    obs_max = [d.max_hr for d in days if d.max_hr is not None]
    hr_info = profile.max_hr_info(obs_max, today=ref_today)
    hr_max = hr_info["max_hr"]
    rhrs = [r for d in days[-14:] if (r := normalized_rhr(d)) is not None]
    rhr_med = statistics.median(rhrs) if rhrs else None
    bounds = zone_boundaries(hr_max, rhr_med)

    # Load strap samples for the last 30 days (for daily zones, calories, workouts, and selected-day stress).
    from .activities import PersonalSportModel, SPORT_CATALOG, load_activity_feedback

    sel_d = dt.date.fromisoformat(selected_date)
    start_30 = int(dt.datetime.combine(ref_today - dt.timedelta(days=29), dt.time(0), tz).timestamp())
    end_30 = int(dt.datetime.combine(ref_today + dt.timedelta(days=1), dt.time(0), tz).timestamp())
    store.backfill_imu(start_30, end_30)
    samples_30 = store.samples(start_30, end_30)

    # Group strap samples by local calendar date.
    by_day_samples: dict[str, list] = {}
    for s in samples_30:
        d_iso = dt.datetime.fromtimestamp(s.t, tz).date().isoformat()
        by_day_samples.setdefault(d_iso, []).append(s)

    labels = load_workout_labels(store)
    personal_sports = PersonalSportModel.from_store(store)
    fb_map = load_activity_feedback(store)
    strap_workouts = detect_workouts(
        samples_30, profile, hr_max, rhr_med, tz=tz, labels=labels, today=ref_today,
        personal=personal_sports, feedback=fb_map,
    )
    first_date = days[0].date if days else ref_today.isoformat()
    last_date = days[-1].date if days else ref_today.isoformat()
    whoop_w = imported_workouts(store, first_date, last_date, labels=labels)
    strap_dates_set = set(by_day_samples.keys())
    from .strava import load_strava_uploads

    uploads_map = load_strava_uploads(store)
    workouts = sorted(
        strap_workouts + [w for w in whoop_w if w["date"] not in strap_dates_set],
        key=lambda w: (w["date"], w.get("start") or ""),
        reverse=True,
    )
    for w in workouts:
        up = uploads_map.get(w["id"])
        w["strava_uploaded"] = up is not None
        w["strava_activity_id"] = up["strava_activity_id"] if up else None

    # Daily zones & calories across recent 30 days.
    whoop_cals = whoop_cycle_calories(store)
    daily_zones_map: dict[str, dict] = {}
    daily_cals_map: dict[str, dict] = {}
    for d in days[-30:]:
        dsamp = by_day_samples.get(d.date, [])
        if dsamp:
            daily_zones_map[d.date] = zones_from_samples(dsamp, bounds)
        else:
            # Aggregate from imported workouts on that date if any.
            dw = [w for w in whoop_w if w["date"] == d.date]
            if dw:
                zsum = {f"z{i}": round(sum(w["zones"].get(f"z{i}", 0.0) for w in dw), 1) for i in range(1, 6)}
                z13 = round(sum(zsum[f"z{i}"] for i in (1, 2, 3)), 1)
                z45 = round(sum(zsum[f"z{i}"] for i in (4, 5)), 1)
                daily_zones_map[d.date] = {
                    "available": True,
                    "zones": zsum,
                    "z1_3_min": z13,
                    "z4_5_min": z45,
                    "total_active_min": round(z13 + z45, 1),
                }
        daily_cals_map[d.date] = daily_calories(
            dsamp, profile, normalized_rhr(d) or rhr_med, steps=d.steps, whoop_cal=whoop_cals.get(d.date), today=ref_today,
        )

    # Weekly zone and strength totals for Healthspan.
    recent_7_dates = {d.date for d in days[-7:]}
    prior_7_dates = {d.date for d in days[-14:-7]}

    def _weekly_totals(date_set: set[str]) -> tuple[float | None, float | None, float | None]:
        z_entries = [daily_zones_map[dt_s] for dt_s in date_set if dt_s in daily_zones_map and daily_zones_map[dt_s].get("available")]
        z13 = sum(z["z1_3_min"] for z in z_entries) if z_entries else None
        z45 = sum(z["z4_5_min"] for z in z_entries) if z_entries else None
        w_in = [w for w in workouts if w["date"] in date_set]
        strength_min = sum(
            w["duration_min"] for w in w_in
            if any(k in (w["label"] or "").lower() for k in ("strength", "weight", "lift", "functional", "hiit", "crossfit", "kettlebell"))
            or (w.get("z4_5_min") or 0) >= 10
        ) if (z_entries or w_in) else None
        return z13, z45, strength_min

    w_z13, w_z45, w_str = _weekly_totals(recent_7_dates)
    p_z13, p_z45, p_str = _weekly_totals(prior_7_dates)

    vo2 = estimate_vo2_max(days, profile, today=ref_today)
    hspan = compute_healthspan(
        days, profile,
        weekly_z13_min=w_z13, weekly_z45_min=w_z45, weekly_strength_min=w_str,
        prior_z13_min=p_z13, prior_z45_min=p_z45, prior_strength_min=p_str,
        today=ref_today,
    )
    sleep_c = sleep_coach(days, profile, wake_time=wake_time)
    s_target = strain_target(selected_day.recovery if selected_day else None, selected_day.strain if selected_day else None)

    sel_samples = by_day_samples.get(selected_date, [])
    if not sel_samples and sel_d < ref_today - dt.timedelta(days=29):
        s_lo = int(dt.datetime.combine(sel_d, dt.time(0), tz).timestamp())
        s_hi = int(dt.datetime.combine(sel_d + dt.timedelta(days=1), dt.time(0), tz).timestamp())
        sel_samples = store.samples(s_lo, s_hi)
    sel_spans = [(w["start_ts"], w["end_ts"]) for w in strap_workouts if w["date"] == selected_date and w["start_ts"]]
    stress = compute_day_stress(sel_samples, normals, days, selected_date, workout_spans=sel_spans)

    j_entries = load_entries(store)
    j_impact = compute_journal_impacts(j_entries, days)
    h_monitor = health_monitor(days, normals, resp_map)
    weekly_rep = period_report(days, "weekly", workouts=workouts, calories_by_date=daily_cals_map, vo2_series=vo2.get("series"))
    monthly_rep = period_report(days, "monthly", workouts=workouts, calories_by_date=daily_cals_map, vo2_series=vo2.get("series"))
    cycle = compute_cycle_insights(profile, load_period_starts(store), days, today=ref_today)

    resp_date = selected_date if selected_date in resp_map else (h_monitor.get("date") if h_monitor.get("date") in resp_map else None)
    resp_day = next((d for d in days if d.date == resp_date), None) if resp_date else None
    resp_src = ("strap_rsa" if resp_day.source == "strap" else "whoop") if resp_day else None

    return {
        "demo": False,
        "date": selected_date,
        "profile": profile.to_dict(today=ref_today),
        "health_monitor": h_monitor,
        "vo2_max": vo2,
        "healthspan": hspan,
        "hr_zones": {
            "boundaries": bounds,
            "day": daily_zones_map.get(selected_date, {"available": False, "zones": {}, "total_active_min": 0.0}),
            "weekly_z1_3_min": round(w_z13, 1) if w_z13 is not None else None,
            "weekly_z4_5_min": round(w_z45, 1) if w_z45 is not None else None,
            "disclaimer": "Estimate from wearable heart rate and max/resting HR, not medical advice.",
        },
        "calories": daily_cals_map.get(selected_date, daily_calories([], profile, rhr_med, today=ref_today)),
        "stress": stress,
        "sleep_coach": sleep_c,
        "strain_target": s_target,
        "workouts": workouts[:30],
        "sport_catalog": list(SPORT_CATALOG),
        "respiratory_rate": {
            "latest": resp_map.get(resp_date) if resp_date else None,
            "unit": "rpm",
            "source": resp_src,
            "series": [{"date": d.date, "rpm": resp_map[d.date], "source": "strap_rsa" if d.source == "strap" else "whoop"} for d in days[-30:] if d.date in resp_map],
            "method": "RR-interval respiratory sinus arrhythmia (0.15-0.45 Hz DFT peak across 60 s sleep windows; Charlton et al. 2016) for strap nights; WHOOP export for imported nights.",
            "disclaimer": "Estimate from nocturnal heartbeat modulation, not medical advice.",
        },
        "journal": {
            "entries": j_entries[-90:],
            "impact": j_impact,
        },
        "reports": {
            "weekly": weekly_rep,
            "monthly": monthly_rep,
        },
        "cycle": cycle,
    }
