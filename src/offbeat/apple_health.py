"""Apple Health JSON export for macOS/iOS Shortcuts ingestion.

Writes a flat, self-describing JSON document with daily vitals, sleep sessions (with stage totals),
and detected + imported workouts. See `docs/apple-health-shortcut.md` for the Shortcuts recipe.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .fitness import imported_workouts, load_workout_labels
from .metrics import compute_days
from .store import Store
from .tcx import detect_store_workouts


def _sleep_bounds_iso(date_str: str, start_hhmm: str | None, end_hhmm: str | None) -> tuple[str | None, str | None]:
    if not start_hhmm or not end_hhmm:
        return None, None
    try:
        wake_date = dt.date.fromisoformat(date_str)
        sh, sm = map(int, start_hhmm.split(":"))
        eh, em = map(int, end_hhmm.split(":"))
    except ValueError:
        return None, None
    end_dt = dt.datetime(wake_date.year, wake_date.month, wake_date.day, eh, em)
    start_date = wake_date - dt.timedelta(days=1) if (sh, sm) > (eh, em) else wake_date
    start_dt = dt.datetime(start_date.year, start_date.month, start_date.day, sh, sm)
    return start_dt.isoformat(timespec="minutes"), end_dt.isoformat(timespec="minutes")


def build_apple_health_json(store: Store, days: int = 30, today: dt.date | None = None, tz=None) -> dict:
    """Build an Apple Health Shortcuts-friendly JSON structure from the local store."""
    local_tz = tz or dt.datetime.now().astimezone().tzinfo
    ref_day = today or dt.date.today()
    computed = compute_days(store, days, tz=local_tz, today=ref_day)

    daily_out: list[dict] = []
    sleep_out: list[dict] = []
    for d in computed:
        if d.source is None:
            continue
        daily_out.append({
            "date": d.date,
            "source": d.source,
            "resting_heart_rate_bpm": d.resting_hr,
            "hrv_ms": d.hrv_ms,
            "oxygen_saturation_pct": d.spo2_pct,
            "skin_temperature_c": d.skin_temp_c,
            "steps": d.steps,
            "max_hr_bpm": d.max_hr,
            "recovery_score": d.recovery,
            "strain_score": d.strain,
        })
        if d.asleep_h is not None:
            start_iso, end_iso = _sleep_bounds_iso(d.date, d.sleep_start, d.sleep_end)
            stages = None
            if any(v is not None for v in (d.wake_min, d.light_min, d.deep_min, d.rem_min)):
                stages = {
                    "wake": d.wake_min,
                    "light": d.light_min,
                    "deep": d.deep_min,
                    "rem": d.rem_min,
                }
            sleep_out.append({
                "date": d.date,
                "source": d.source,
                "start": start_iso,
                "end": end_iso,
                "asleep_minutes": round(d.asleep_h * 60),
                "sleep_performance_pct": d.sleep_perf,
                "stages_minutes": stages,
            })

    strap_workouts, _ = detect_store_workouts(store, days=days, today=ref_day, tz=local_tz)
    start_date = (ref_day - dt.timedelta(days=max(1, days) - 1)).isoformat()
    end_date = ref_day.isoformat()
    whoop_workouts = imported_workouts(store, start_date, end_date, labels=load_workout_labels(store))

    workouts_out: list[dict] = []
    for w in strap_workouts + whoop_workouts:
        start_iso = (
            dt.datetime.fromtimestamp(w["start_ts"], tz=local_tz).isoformat(timespec="seconds")
            if w.get("start_ts") is not None else
            (f"{w['date']}T{w['start']}:00" if w.get("start") else None)
        )
        end_iso = (
            dt.datetime.fromtimestamp(w["end_ts"], tz=local_tz).isoformat(timespec="seconds")
            if w.get("end_ts") is not None else
            (f"{w['date']}T{w['end']}:00" if w.get("end") else None)
        )
        workouts_out.append({
            "id": w["id"],
            "date": w["date"],
            "activity": w["label"],
            "start": start_iso,
            "end": end_iso,
            "duration_minutes": w["duration_min"],
            "avg_hr_bpm": w.get("avg_hr"),
            "max_hr_bpm": w.get("max_hr"),
            "calories_kcal": w.get("calories_kcal"),
            "strain": w.get("strain"),
            "source": w["source"],
        })
    workouts_out.sort(key=lambda x: (x["date"], x["start"] or ""))

    return {
        "schema_version": 1,
        "generator": "offbeat",
        "exported_at": dt.datetime.now(tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days_requested": days,
        "daily": daily_out,
        "sleep": sleep_out,
        "workouts": workouts_out,
    }


def write_apple_health_json(store: Store, out_path: Path | str, days: int = 30, today: dt.date | None = None, tz=None) -> Path:
    """Write `apple-health.json` (or `out_path` directly if it ends with `.json`)."""
    p = Path(out_path)
    target = p if p.suffix.lower() == ".json" else (p / "apple-health.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    doc = build_apple_health_json(store, days=days, today=today, tz=tz)
    target.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return target
