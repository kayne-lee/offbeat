"""CLI handlers for WHOOP Life features: profile, life overview, workouts, journal, cycle, and period reports."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from .fitness import save_workout_label
from .journal import BUILTIN_BEHAVIORS, compute_journal_impacts, load_entries, log_entry
from .life import build_life_overview, log_period_start
from .metrics import compute_days
from .profile import UserProfile, load_profile, save_profile, update_profile
from .store import Store


def cmd_profile(args) -> int:
    store = Store(args.db)
    try:
        if args.clear:
            prof = save_profile(store, UserProfile())
        else:
            patch = {}
            for key in ("birth_year", "age", "sex", "height_cm", "weight_kg", "max_hr", "sleep_baseline_h", "wake_time"):
                val = getattr(args, key, None)
                if val is not None:
                    patch[key] = val
            if args.cycle_tracking is not None:
                patch["cycle_tracking"] = args.cycle_tracking
            prof = update_profile(store, patch) if patch else load_profile(store)
    except ValueError as e:
        print(f"profile error: {e}", file=sys.stderr)
        return 2
    finally:
        store.close()

    data = prof.to_dict()
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    if data["empty"]:
        print("Profile is empty. Set fields with e.g. `offbeat profile --birth-year 1992 --sex male --height-cm 178 --weight-kg 74`.")
        return 0
    print("User profile (stored locally):")
    for label, key, unit in (
        ("Birth year", "birth_year", ""),
        ("Age", "effective_age", " yrs"),
        ("Sex", "sex", ""),
        ("Height", "height_cm", " cm"),
        ("Weight", "weight_kg", " kg"),
        ("BMI", "bmi", " kg/m²"),
        ("BMR (Mifflin-St Jeor)", "bmr_kcal", " kcal/day"),
        ("Max HR override", "max_hr", " bpm"),
        ("Sleep baseline", "sleep_baseline_h", " h"),
        ("Target wake time", "wake_time", ""),
        ("Cycle tracking", "cycle_tracking", ""),
    ):
        v = data.get(key)
        if v is not None:
            print(f"  {label:22s} {v}{unit}")
    return 0


def _open_readonly_or_memory(db: str | Path) -> Store:
    """Open an existing DB read-only, or an empty in-memory Store so read commands never create an empty file."""
    return Store(db, readonly=True) if Path(db).is_file() else Store(":memory:")


def cmd_life(args) -> int:
    store = _open_readonly_or_memory(args.db)
    try:
        ov = build_life_overview(store, days_count=args.days, date=args.date, wake_time=args.wake)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        store.close()

    if args.json:
        print(json.dumps(ov, indent=2))
        return 0

    print(f"Offbeat Life ({ov['date']})")
    print("=" * 64)

    # Health Monitor
    hm = ov["health_monitor"]
    print(f"\nHealth Monitor: {hm['status_summary']}")
    for v in hm.get("vitals", []):
        val = "-" if v["value"] is None else f"{v['value']} {v['unit']}".strip()
        base = "" if v["baseline"] is None else f" (normal {v['baseline']})"
        print(f"  {v['label']:20s} {val:14s}{base}  [{v['status']}]")
    for fl in hm.get("flags", []):
        print(f"  ! {fl['text']}")

    # VO2 max
    vo2 = ov["vo2_max"]
    print("\nVO2 max (estimate):")
    if vo2["available"]:
        cat = vo2["category"]["label"]
        delta = f" ({vo2['delta_30d']:+.1f} vs 30d)" if vo2.get("delta_30d") is not None else ""
        print(f"  {vo2['value']} mL/kg/min ({cat}{delta})")
        print(f"  Method: {vo2['method_note']}")
    else:
        print(f"  Unavailable: {vo2.get('reason')}")

    # Offbeat Age / Pace of Aging
    hs = ov["healthspan"]
    print("\nHealthspan (Offbeat Age & Pace of Aging):")
    if hs["available"]:
        if hs["offbeat_age"] is not None:
            print(f"  Offbeat Age: {hs['offbeat_age']} yrs (chronological {hs['chronological_age']}, offset {hs['age_offset_years']:+.1f} yrs)")
        else:
            print(f"  Biological age offset: {hs['age_offset_years']:+.1f} yrs (set birth year/age in Profile for Offbeat Age)")
        if hs.get("pace_of_aging") is not None:
            print(f"  Pace of Aging: {hs['pace_of_aging']:.2f}x  ({hs['pace_note']})")
        else:
            print(f"  Pace of Aging: {hs.get('pace_note')}")
        for f in hs["factors"]:
            print(f"    - {f['label']:28s} {f['value']} {f['unit']}  ({f['years_impact']:+.2f} yr)")
    else:
        print(f"  Unavailable: {hs.get('reason')}")

    # Strain target & Calories & HR zones
    st = ov["strain_target"]
    print("\nStrain Coach:")
    if st["available"]:
        cur = f" (current {st['current_strain']})" if st.get("current_strain") is not None else ""
        print(f"  Target strain: {st['target_min']}-{st['target_max']} ({st['label']}){cur}")
        print(f"  {st['guidance']}")
    else:
        print(f"  {st.get('guidance')}")

    cal = ov["calories"]
    print("\nCalories:")
    if cal["available"]:
        print(f"  Total: {cal['total_kcal']} kcal  (BMR {cal['bmr_kcal']} + active {cal['active_kcal']})")
    else:
        print(f"  Unavailable: {cal.get('reason')}")

    hz = ov["hr_zones"]["day"]
    print("\nHR Zones (day):")
    if hz.get("available"):
        z = hz["zones"]
        print(f"  Z1 {z.get('z1', 0)}m · Z2 {z.get('z2', 0)}m · Z3 {z.get('z3', 0)}m · Z4 {z.get('z4', 0)}m · Z5 {z.get('z5', 0)}m  (active {hz['total_active_min']}m)")
    else:
        print("  No strap HR zone minutes on this day.")

    # Stress
    stress = ov["stress"]
    print("\nStress Monitor (0-3 scale, non-active waking):")
    if stress["available"]:
        print(f"  Avg {stress['avg_score']} · Peak {stress['peak_score']}  (low {stress['low_min']}m, med {stress['medium_min']}m, high {stress['high_min']}m; activity excluded {stress['activity_min']}m)")
    else:
        print(f"  Unavailable: {stress.get('method')}")

    # Sleep Coach
    sc = ov["sleep_coach"]
    print(f"\nSleep Coach (target wake {sc['wake_time']}):")
    print(f"  Tonight's need: {sc['tonight_need_h']} h (base {sc['baseline_h']} + strain {sc['strain_add_h']} + debt {sc['debt_add_h']}; rolling debt {sc['debt_h']} h)")
    for p in sc["plans"]:
        print(f"    {p['label']:14s} bedtime {p['bedtime']} ({p['sleep_h']} h asleep / {p['in_bed_h']} h in bed)")
    if sc["consistency"]["available"]:
        print(f"  Sleep consistency (7 d): {sc['consistency']['score']}%")

    print("\nNote: All figures are local estimates from published formulas, not medical advice.")
    return 0


def cmd_period_report(args) -> int:
    store = _open_readonly_or_memory(args.db)
    try:
        ov = build_life_overview(store, days_count=60)
    finally:
        store.close()
    rep = ov["reports"][args.period]
    if getattr(args, "json", False):
        print(json.dumps(rep, indent=2))
        return 0
    print(f"{rep['period'].title()} Performance Report ({rep['start_date']} .. {rep['end_date']} vs {rep['previous_start']} .. {rep['previous_end']})")
    print("=" * 72)
    rz = rep["recovery_zones"]
    print(f"Days with data: {rep['days_with_data']}  |  Recovery zones: green {rz['green']}, yellow {rz['yellow']}, red {rz['red']}\n")
    rows = [
        ("Recovery", "recovery", "%"),
        ("HRV", "hrv_ms", " ms"),
        ("Resting HR", "resting_hr", " bpm"),
        ("Sleep duration", "asleep_h", " h"),
        ("Sleep performance", "sleep_perf", "%"),
        ("Sleep consistency", "sleep_consistency", "%"),
        ("Daily strain", "strain", ""),
        ("Daily steps", "steps", ""),
        ("Daily calories", "calories_kcal", " kcal"),
        ("VO2 max (est.)", "vo2_max", " mL/kg/min"),
        ("Workouts", "workouts_count", ""),
        ("Workout time", "workout_minutes", " min"),
    ]
    print(f"{'Metric':20s} {'Current':>12s} {'Previous':>12s} {'Change':>12s}")
    for label, key, unit in rows:
        m = rep["metrics"][key]
        cur = "-" if m["current"] is None else f"{m['current']}{unit}"
        prv = "-" if m["previous"] is None else f"{m['previous']}{unit}"
        chg = "-" if m["delta"] is None else f"{m['delta']:+}{unit}"
        print(f"{label:20s} {cur:>12s} {prv:>12s} {chg:>12s}")
    print(f"\n{rep['disclaimer']}")
    return 0


def cmd_workouts(args) -> int:
    from .activities import merge_activities, restore_activity, save_activity_feedback

    is_write = bool(
        getattr(args, "dismiss", None)
        or getattr(args, "restore", None)
        or getattr(args, "confirm", None)
        or args.set_label
        or getattr(args, "merge", None)
    )
    store = Store(args.db) if is_write else _open_readonly_or_memory(args.db)
    try:
        if getattr(args, "dismiss", None):
            saved = save_activity_feedback(store, args.dismiss, "dismissed")
            if args.json:
                print(json.dumps(saved, indent=2))
            else:
                print(f"Dismissed {saved['workout_id']}")
            return 0
        if getattr(args, "restore", None):
            saved = restore_activity(store, args.restore)
            if args.json:
                print(json.dumps(saved, indent=2))
            else:
                print(f"Restored {saved['workout_id']}")
            return 0
        if getattr(args, "confirm", None) or args.set_label or getattr(args, "merge", None):
            ov = build_life_overview(store, days_count=max(args.days, 30))
            by_id = {w["id"]: w for w in ov["workouts"]}
            if getattr(args, "merge", None):
                id1, id2 = args.merge
                w1, w2 = by_id.get(id1), by_id.get(id2)
                if not w1 or not w2 or w1.get("start_ts") is None or w2.get("start_ts") is None:
                    raise ValueError("both IDs must be detected strap workouts in range")
                lo = min(int(w1["start_ts"]), int(w2["start_ts"]))
                hi = max(int(w1["end_ts"]), int(w2["end_ts"]))
                saved = merge_activities(store, [id1, id2], start_ts=lo, end_ts=hi, label=w1["label"], features=w1.get("features"))
                if args.json:
                    print(json.dumps(saved, indent=2))
                else:
                    print(f"Merged {id1} + {id2} -> {saved['workout_id']} ({saved['label']})")
                return 0
            if getattr(args, "confirm", None):
                wid = args.confirm
                w = by_id.get(wid)
                label = w["label"] if w else None
                saved = save_activity_feedback(
                    store, wid, "confirmed", label=label,
                    start_ts=w.get("start_ts") if w else None,
                    end_ts=w.get("end_ts") if w else None,
                    features=w.get("features") if w else None,
                )
                if args.json:
                    print(json.dumps(saved, indent=2))
                else:
                    print(f"Confirmed {saved['workout_id']} as {saved['label']}")
                return 0
            if args.set_label:
                wid, new_label = args.set_label
                w = by_id.get(wid)
                saved = save_workout_label(store, wid, new_label)
                save_activity_feedback(
                    store, wid, "confirmed", label=saved["label"],
                    start_ts=w.get("start_ts") if w else None,
                    end_ts=w.get("end_ts") if w else None,
                    features=w.get("features") if w else None,
                )
                if args.json:
                    print(json.dumps(saved, indent=2))
                else:
                    print(f"Updated {saved['workout_id']} -> {saved['label']} (saved to personal sport model)")
                return 0
        ov = build_life_overview(store, days_count=args.days)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        store.close()
    workouts = ov["workouts"]
    if args.json:
        print(json.dumps(workouts, indent=2))
        return 0
    if not workouts:
        print("No workouts detected or imported in this range.")
        return 0
    print(f"{'Date':10s} {'Time':11s} {'Dur':>5s} {'AvgHR':>5s} {'MaxHR':>5s} {'Str':>5s} {'Kcal':>5s}  {'Label':22s} {'Conf':6s}  ID")
    for w in workouts:
        span = f"{w.get('start') or '--:--'}-{w.get('end') or '--:--'}"
        cal = "-" if w.get("calories_kcal") is None else str(w["calories_kcal"])
        st = "-" if w.get("strain") is None else str(w["strain"])
        conf = "ok" if w.get("feedback_status") == "confirmed" else (w.get("confidence") or "-")
        print(f"{w['date']:10s} {span:11s} {w['duration_min']:4d}m {str(w.get('avg_hr') or '-'):>5s} "
              f"{str(w.get('max_hr') or '-'):>5s} {st:>5s} {cal:>5s}  {w['label']:22s} {conf:6s}  {w['id']}")
        cands = w.get("candidates") or []
        if w.get("source") == "strap" and w.get("feedback_status") != "confirmed" and len(cands) > 1:
            alts = ", ".join(f"{c['sport']} {round(c['confidence'] * 100)}%" for c in cands)
            print(f"           candidates: {alts}  |  {w.get('reason') or ''}")
    return 0


def cmd_journal(args) -> int:
    store = Store(args.db)
    try:
        if args.action == "log":
            date = args.date or dt.date.today().isoformat()
            ans = args.answer.strip().lower()
            if ans not in ("yes", "no", "y", "n", "true", "false", "1", "0"):
                raise ValueError("answer must be yes or no")
            saved = log_entry(store, date, args.behavior, ans in ("yes", "y", "true", "1"), args.notes)
            if args.json:
                print(json.dumps(saved, indent=2))
            else:
                print(f"Logged {saved['date']}  {saved['label']}: {'yes' if saved['value'] else 'no'}")
            return 0

        entries = load_entries(store)
        if args.action == "list":
            recent = entries[-args.limit:]
            if args.json:
                print(json.dumps({"entries": recent, "catalog": list(BUILTIN_BEHAVIORS)}, indent=2))
                return 0
            if not recent:
                print("No journal entries yet. Try: offbeat journal log alcohol no")
                return 0
            for e in recent:
                print(f"{e['date']}  {'yes' if e['value'] else 'no ':3s}  {e['label']} ({e['source']})")
            return 0

        # impact
        days = compute_days(store, max(args.days, 90))
        impact = compute_journal_impacts(entries, days)
    except ValueError as e:
        print(f"journal error: {e}", file=sys.stderr)
        return 2
    finally:
        store.close()

    if args.json:
        print(json.dumps(impact, indent=2))
        return 0
    if not impact["behaviors"]:
        print("No journal entries yet. Log habits daily to estimate their effect on recovery, HRV, and sleep.")
        return 0
    print("Journal Impact Estimates (next-day outcomes, 95% CI):")
    for b in impact["behaviors"]:
        rec = b["outcomes"]["recovery"]
        hrv = b["outcomes"]["hrv_ms"]
        slp = b["outcomes"]["asleep_h"]
        if b["status"] != "ok":
            print(f"  {b['label']:28s}  not enough data yet ({b['n_yes']} yes / {b['n_no']} no; need ≥{impact['min_group_n']} each, ≥{impact['min_total_n']} total)")
            continue
        def _fmt(o: dict) -> str:
            if o["status"] != "ok":
                return "-"
            star = "*" if o["significant"] else ""
            return f"{o['effect']:+}{o['unit']} [{o['ci_low']:+}, {o['ci_high']:+}]{star}"
        print(f"  {b['label']:28s}  rec {_fmt(rec)}  |  HRV {_fmt(hrv)}  |  sleep {_fmt(slp)}")
    print(f"\n{impact['disclaimer']}")
    return 0


def cmd_cycle(args) -> int:
    store = Store(args.db)
    try:
        if args.action == "log":
            saved = log_period_start(store, args.date, args.notes)
            if args.json:
                print(json.dumps(saved, indent=2))
            else:
                print(f"Logged period start: {saved['start_date']}")
            return 0
        ov = build_life_overview(store, days_count=60)
    except ValueError as e:
        print(f"cycle error: {e}", file=sys.stderr)
        return 2
    finally:
        store.close()
    c = ov["cycle"]
    if args.json:
        print(json.dumps(c, indent=2))
        return 0
    if not c.get("enabled"):
        print(c["reason"])
        print("Enable with: offbeat profile --cycle-tracking")
        return 0
    if not c.get("available"):
        print(c["reason"])
        return 0
    print(f"Cycle Insights: Day {c['cycle_day']} ({c['phase']})")
    print(f"  {c['phase_note']}")
    print(f"  Last period start: {c['last_period_start']}  |  Avg cycle: {c['avg_cycle_length']} d  |  Predicted next: {c['predicted_next_period']}")
    if c.get("temp_shift_date"):
        print(f"  Skin temp shift: detected {c['temp_shift_date']} (baseline {c['follicular_temp_c']} °C, latest {c['latest_temp_c']} °C)")
    print(f"\n{c['disclaimer']}")
    return 0
