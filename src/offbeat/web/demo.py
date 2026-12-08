"""Made-up numbers for `offbeat web --demo`, so the dashboard can be previewed before the first sync.

Nothing here comes from a strap or a person; it is generated from a fixed seed."""
from __future__ import annotations

import datetime as dt
import math
import random

from ..metrics import Day
from ..sleep_stages import EPOCH_SECONDS, STAGES


def days(n: int, today: dt.date | None = None) -> list[Day]:
    today = today or dt.date.today()
    out = []
    for i in range(n - 1, -1, -1):
        d = today - dt.timedelta(days=i)
        r = random.Random(d.toordinal())
        wave = math.sin(d.toordinal() / 4.3)
        asleep = round(max(4.8, min(9.2, 7.2 + 0.7 * wave + r.gauss(0, 0.5))), 2)
        hrv = round(max(28.0, 58 + 9 * wave + r.gauss(0, 6)), 1)
        rhr = round(max(44.0, 52 - 2.5 * wave + r.gauss(0, 1.5)), 1)
        strain = round(max(3.0, min(19.5, 11 + 3.5 * math.sin(d.toordinal() / 2.1) + r.gauss(0, 2))), 1)
        need = round(8 + max(0.0, strain - 10) * 0.08, 2)
        perf = round(max(40.0, min(100.0, 100 * asleep / need - r.uniform(0, 6))), 0)
        recovery = round(max(5.0, min(99.0, 50 + 2.2 * (hrv - 55) - 1.8 * (rhr - 52) + 0.3 * (perf - 85))), 0)
        start_min = 23 * 60 + 15 + r.randint(-50, 70)
        end_min = (start_min + int(asleep * 60 / 0.92)) % (24 * 60)
        out.append(Day(
            date=d.isoformat(),
            sleep_start=f"{start_min // 60 % 24:02d}:{start_min % 60:02d}",
            sleep_end=f"{end_min // 60:02d}:{end_min % 60:02d}",
            asleep_h=asleep, hrv_ms=hrv, resting_hr=rhr,
            skin_temp_c=round(33.9 + r.gauss(0, 0.15), 2), spo2_pct=float(r.choice([95, 96, 96, 97, 97, 98])),
            sleep_need_h=need, sleep_perf=perf, recovery=recovery, strain=strain,
            steps=int(max(1500, 8500 + 2500 * wave + r.gauss(0, 1800))), max_hr=int(150 + strain * 2 + r.randint(-6, 6)),
            coverage_h=round(23.2 + r.uniform(0, 0.8), 1), source="strap",
        ))
    return out


def minutes(date: str) -> list[dict]:
    """Per-minute heart rate and band state from 20:00 the evening before to midnight."""
    d = dt.date.fromisoformat(date)
    day = next((x for x in days(1, d)), None)
    r = random.Random(d.toordinal() * 7)
    start = dt.datetime.combine(d - dt.timedelta(days=1), dt.time(20))
    sh, sm = map(int, day.sleep_start.split(":"))
    eh, em = map(int, day.sleep_end.split(":"))
    sleep_a = dt.datetime.combine(d - dt.timedelta(days=1) if sh >= 12 else d, dt.time(sh, sm))
    sleep_b = dt.datetime.combine(d, dt.time(eh, em))
    workout = dt.datetime.combine(d, dt.time(17, 30))
    out, hr = [], 70.0
    for m in range(28 * 60):
        t = start + dt.timedelta(minutes=m)
        asleep = sleep_a <= t < sleep_b
        if asleep:
            depth = math.sin(math.pi * (t - sleep_a).total_seconds() / max(1, (sleep_b - sleep_a).total_seconds()))
            target = day.resting_hr + 6 - 5 * depth + 3 * math.sin(m / 23)
        elif workout <= t < workout + dt.timedelta(minutes=55):
            target = 128 + 28 * math.sin(math.pi * (t - workout).total_seconds() / 3300)
        else:
            target = 72 + 10 * math.sin(m / 37) + (12 if r.random() < 0.04 else 0)
        hr += (target - hr) * 0.25 + r.gauss(0, 1.6)
        out.append({"t": int(t.timestamp()), "hr": round(hr), "state": "SLEEP" if asleep else "WAKE"})
    return out


def stages(date: str) -> dict:
    """Synthetic 30-second hypnogram matching the demo night's sleep window."""
    d = dt.date.fromisoformat(date)
    day = days(1, d)[0]
    sh, sm = map(int, day.sleep_start.split(":"))
    eh, em = map(int, day.sleep_end.split(":"))
    sleep_a = dt.datetime.combine(d - dt.timedelta(days=1) if sh >= 12 else d, dt.time(sh, sm))
    sleep_b = dt.datetime.combine(d, dt.time(eh, em))
    t0 = int(sleep_a.timestamp())
    t1 = int(sleep_b.timestamp())
    n_epochs = max(1, (t1 - t0) // EPOCH_SECONDS)
    r = random.Random(d.toordinal() * 13)
    epochs = []
    counts = {s: 0 for s in STAGES}
    for i in range(n_epochs):
        frac = i / max(1, n_epochs - 1)
        cycle = (i * EPOCH_SECONDS % 5400) / 5400.0  # ~90-minute ultradian cycle
        if i < 6 or i >= n_epochs - 4 or (0.45 < frac < 0.47 and r.random() < 0.6):
            st = "wake"
        elif frac < 0.42 and 0.18 <= cycle <= 0.52:
            st = "deep"
        elif frac > 0.22 and cycle >= 0.72:
            st = "rem"
        else:
            st = "light"
        counts[st] += 1
        probs = {s: 0.76 if s == st else 0.08 for s in STAGES}
        epochs.append({"t": t0 + i * EPOCH_SECONDS, "stage": st, "probs": probs})
    totals = {s: round(counts[s] * (EPOCH_SECONDS / 60.0), 1) for s in STAGES}
    return {
        "date": date,
        "available": True,
        "personalized": False,
        "model": "default",
        "epoch_seconds": EPOCH_SECONDS,
        "sleep_start": t0,
        "sleep_end": t1,
        "totals_min": totals,
        "priors": {"wake": 0.09, "light": 0.55, "deep": 0.14, "rem": 0.22},
        "personal_nights": 0,
        "epochs": epochs,
    }


def demo_profile():
    """Fictional demo user profile for `offbeat web --demo`."""
    from ..profile import UserProfile

    return UserProfile(
        birth_year=1993,
        sex="female",
        height_cm=168.0,
        weight_kg=62.0,
        sleep_baseline_h=7.8,
        wake_time="07:00",
        cycle_tracking=True,
    )


def life_overview(days_count: int = 30, date: str | None = None, wake_time: str | None = None,
                  today: dt.date | None = None) -> dict:
    """Made-up WHOOP Life metrics computed through the real formulas from seeded demo data."""
    from ..baselines import WINDOW_DAYS, assess
    from ..fitness import (
        estimate_vo2_max,
        normalized_rhr,
        strain_target,
        zone_boundaries,
    )
    from ..healthspan import compute_healthspan
    from ..journal import compute_journal_impacts
    from ..life import compute_cycle_insights, health_monitor, period_report
    from ..sleep_coach import sleep_coach

    ref_today = today or dt.date.today()
    profile = demo_profile()
    fetch = max(days_count, 60)
    history = days(fetch + WINDOW_DAYS, today=ref_today)

    # Deterministic made-up respiratory rates & slightly biphasic skin temperatures for cycle demo.
    resp_map: dict[str, float] = {}
    for d in history:
        r = random.Random(dt.date.fromisoformat(d.date).toordinal() * 13)
        resp_map[d.date] = round(14.8 + r.gauss(0, 0.5), 1)
        # Add mild biphasic temperature shift in last 14 days for cycle demo.
        days_ago = (ref_today - dt.date.fromisoformat(d.date)).days
        if 0 <= days_ago <= 8 and d.skin_temp_c is not None:
            d.skin_temp_c = round(d.skin_temp_c + 0.28, 2)

    normals_all = assess(history, resp_map, today=ref_today)
    all_days = history[WINDOW_DAYS:]
    normals = normals_all[WINDOW_DAYS:]
    selected_date = date if (date and any(d.date == date for d in all_days)) else all_days[-1].date
    selected_day = next(d for d in all_days if d.date == selected_date)

    obs_max = [d.max_hr for d in all_days if d.max_hr is not None]
    hr_info = profile.max_hr_info(obs_max, today=ref_today)
    rhr_med = normalized_rhr(selected_day) or 56.0
    bounds = zone_boundaries(hr_info["max_hr"], rhr_med)

    # Synthetic workouts & daily zones/calories.
    workouts = []
    daily_cals = {}
    daily_zones = {}
    bmr = round(profile.bmr_kcal(ref_today) or 1420)
    w_templates = [
        ("Running", 42, 154, 178, 14.2, {"z1": 4.0, "z2": 10.0, "z3": 14.0, "z4": 11.0, "z5": 3.0}),
        ("Strength / Functional", 48, 126, 152, 10.6, {"z1": 12.0, "z2": 18.0, "z3": 12.0, "z4": 5.0, "z5": 1.0}),
        ("Cycling / Cardio", 50, 142, 168, 13.1, {"z1": 6.0, "z2": 16.0, "z3": 18.0, "z4": 8.0, "z5": 2.0}),
        ("Walking", 35, 108, 124, 6.2, {"z1": 22.0, "z2": 11.0, "z3": 2.0, "z4": 0.0, "z5": 0.0}),
    ]
    for idx, d in enumerate(all_days):
        r = random.Random(dt.date.fromisoformat(d.date).toordinal() * 19)
        has_w = (idx % 2 == 0) or (d.date == selected_date)
        if has_w:
            name, dur, avg_hr, max_hr, st, zdict = w_templates[idx % len(w_templates)]
            dur_j = max(15, dur + r.randint(-6, 8))
            cal = round(dur_j * (9.5 if name == "Running" else 7.2 if name != "Walking" else 4.2))
            z13 = round(zdict["z1"] + zdict["z2"] + zdict["z3"], 1)
            z45 = round(zdict["z4"] + zdict["z5"], 1)
            workouts.append({
                "id": f"demo:{d.date}:{idx}",
                "date": d.date,
                "start": "17:30",
                "end": f"{17 + (30 + dur_j) // 60:02d}:{(30 + dur_j) % 60:02d}",
                "start_ts": None,
                "end_ts": None,
                "duration_min": dur_j,
                "label": name,
                "auto_label": name,
                "custom_label": False,
                "notes": None,
                "avg_hr": avg_hr + r.randint(-4, 4),
                "max_hr": max_hr + r.randint(-4, 4),
                "strain": round(st + r.uniform(-0.8, 0.8), 1),
                "calories_kcal": cal,
                "zones": dict(zdict),
                "z1_3_min": z13,
                "z4_5_min": z45,
                "source": "strap",
            })
            daily_zones[d.date] = {
                "available": True,
                "zones": {**zdict, "below_z1": 620.0},
                "z1_3_min": z13,
                "z4_5_min": z45,
                "total_active_min": round(z13 + z45, 1),
            }
            active_cal = cal + round((d.steps or 7000) * 0.03)
        else:
            daily_zones[d.date] = {
                "available": True,
                "zones": {"z1": 14.0, "z2": 4.0, "z3": 0.0, "z4": 0.0, "z5": 0.0, "below_z1": 680.0},
                "z1_3_min": 18.0,
                "z4_5_min": 0.0,
                "total_active_min": 18.0,
            }
            active_cal = round((d.steps or 6000) * 0.04)
        daily_cals[d.date] = {
            "available": True,
            "total_kcal": bmr + active_cal,
            "bmr_kcal": bmr,
            "active_kcal": active_cal,
            "partial": False,
            "source": "strap",
            "method": "BMR via Mifflin-St Jeor (1990) + active HR minutes via Keytel et al. (2005) + light-step NEAT.",
            "disclaimer": "Estimate from wearable heart rate and profile data, not a clinical test or medical advice.",
        }
    workouts.reverse()

    # Synthetic intraday 5-minute stress curve for the selected day.
    sel_d = dt.date.fromisoformat(selected_date)
    r_st = random.Random(sel_d.toordinal() * 23)
    day_start = dt.datetime.combine(sel_d, dt.time(0))
    stress_pts = []
    scored = []
    low_m = med_m = high_m = act_m = 0
    for step in range(288):
        t = day_start + dt.timedelta(minutes=step * 5)
        ts = int(t.timestamp())
        hr_of_day = step * 5 / 60.0
        if hr_of_day < 7.0 or hr_of_day >= 23.25:
            stress_pts.append({"t": ts, "score": None, "zone": "sleep", "hr": 53, "hrv_ms": None, "state": "sleep"})
        elif 17.5 <= hr_of_day < 18.3:
            act_m += 5
            stress_pts.append({"t": ts, "score": None, "zone": "activity", "hr": 146, "hrv_ms": None, "state": "activity"})
        else:
            wave = 1.05 + 0.65 * math.sin((hr_of_day - 9.0) * 0.55) + (0.65 if 10.5 <= hr_of_day <= 12.0 else 0.0)
            sc = round(max(0.15, min(2.85, wave + r_st.gauss(0, 0.22))), 2)
            z = "low" if sc < 1.0 else "medium" if sc < 2.0 else "high"
            if z == "low":
                low_m += 5
            elif z == "medium":
                med_m += 5
            else:
                high_m += 5
            scored.append(sc)
            stress_pts.append({"t": ts, "score": sc, "zone": z, "hr": round(64 + sc * 14), "hrv_ms": round(max(18.0, 62 - sc * 15), 1), "state": "awake"})

    stress = {
        "available": True,
        "date": selected_date,
        "avg_score": round(sum(scored) / len(scored), 2),
        "peak_score": max(scored),
        "low_min": low_m,
        "medium_min": med_m,
        "high_min": high_m,
        "activity_min": act_m,
        "baseline_source": "personal_baseline",
        "rhr_anchor_bpm": round(rhr_med, 1),
        "hrv_anchor_ms": 58.0,
        "points": stress_pts,
        "method": "5-minute waking HR and RMSSD HRV compared against your personal baseline from baselines.py (Task Force 1996; Kim et al. 2018), excluding sleep and physical activity.",
        "disclaimer": "Autonomic arousal estimate from non-active heart rate and HRV relative to your personal baseline. Not a medical or clinical stress diagnosis.",
    }

    # Synthetic journal entries with realistic associations.
    j_entries = []
    for d in all_days[:-1]:
        r = random.Random(dt.date.fromisoformat(d.date).toordinal() * 31)
        nxt = next((x for x in all_days if x.date == (dt.date.fromisoformat(d.date) + dt.timedelta(days=1)).isoformat()), None)
        rec_next = (nxt.recovery if nxt and nxt.recovery is not None else 60.0)
        # Correlate alcohol with lower next-day recovery, meditation with higher.
        alc = (rec_next < 55 and r.random() < 0.7) or (rec_next >= 55 and r.random() < 0.15)
        med = (rec_next > 68 and r.random() < 0.7) or (rec_next <= 68 and r.random() < 0.25)
        caff = r.random() < 0.35
        for key, lbl, val in (
            ("alcohol", "Alcohol", alc),
            ("meditation", "Meditation / breathwork", med),
            ("late_caffeine", "Caffeine after 2 PM", caff),
        ):
            j_entries.append({"date": d.date, "behavior": key, "label": lbl, "value": val, "notes": None, "source": "local"})

    vo2 = estimate_vo2_max(all_days, profile, today=ref_today)
    hspan = compute_healthspan(
        all_days, profile,
        weekly_z13_min=210.0, weekly_z45_min=55.0, weekly_strength_min=65.0,
        prior_z13_min=175.0, prior_z45_min=40.0, prior_strength_min=45.0,
        today=ref_today,
    )
    sleep_c = sleep_coach(all_days, profile, wake_time=wake_time)
    s_target = strain_target(selected_day.recovery, selected_day.strain)
    h_monitor = health_monitor(all_days, normals, resp_map)
    j_impact = compute_journal_impacts(j_entries, all_days)
    weekly_rep = period_report(all_days, "weekly", workouts=workouts, calories_by_date=daily_cals, vo2_series=vo2.get("series"))
    monthly_rep = period_report(all_days, "monthly", workouts=workouts, calories_by_date=daily_cals, vo2_series=vo2.get("series"))
    demo_starts = [
        {"start_date": (ref_today - dt.timedelta(days=50)).isoformat(), "notes": None},
        {"start_date": (ref_today - dt.timedelta(days=21)).isoformat(), "notes": None},
    ]
    cycle = compute_cycle_insights(profile, demo_starts, all_days, today=ref_today)

    return {
        "demo": True,
        "date": selected_date,
        "profile": profile.to_dict(today=ref_today),
        "health_monitor": h_monitor,
        "vo2_max": vo2,
        "healthspan": hspan,
        "hr_zones": {
            "boundaries": bounds,
            "day": daily_zones.get(selected_date),
            "weekly_z1_3_min": 210.0,
            "weekly_z4_5_min": 55.0,
            "disclaimer": "Estimate from wearable heart rate and max/resting HR, not medical advice.",
        },
        "calories": daily_cals.get(selected_date),
        "stress": stress,
        "sleep_coach": sleep_c,
        "strain_target": s_target,
        "workouts": workouts[:20],
        "respiratory_rate": {
            "latest": resp_map.get(selected_date),
            "unit": "rpm",
            "source": "strap_rsa",
            "series": [{"date": d.date, "rpm": resp_map[d.date], "source": "strap_rsa"} for d in all_days[-30:]],
            "method": "RR-interval respiratory sinus arrhythmia (0.15-0.45 Hz DFT peak across 60 s sleep windows; Charlton et al. 2016).",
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
