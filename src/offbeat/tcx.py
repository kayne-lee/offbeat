"""Pure-Python Garmin TCX (Training Center Database v2) XML workout exporter.

Produces valid TCX files accepted by Strava, Garmin Connect, and Intervals.icu with 1 Hz heart rate,
timestamps, calories, and mapped sport types. Zero external dependencies.
"""
from __future__ import annotations

import datetime as dt
import re
import statistics
import xml.etree.ElementTree as ET
from pathlib import Path

from .activities import PersonalSportModel, load_activity_feedback
from .fitness import detect_workouts, load_workout_labels, normalized_rhr
from .metrics import compute_days
from .profile import load_profile
from .store import Sample, Store

TCX_NS = "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"

_RUNNING_KEYWORDS = ("run", "jog", "sprint", "treadmill", "marathon")
_BIKING_KEYWORDS = ("cycl", "bik", "spin", "peloton")


def map_tcx_sport(label: str | None) -> str:
    """Map an Offbeat / WHOOP activity label to a valid TCX v2 Sport attribute (Running, Biking, Other)."""
    low = (label or "").strip().lower()
    if any(k in low for k in _RUNNING_KEYWORDS):
        return "Running"
    if any(k in low for k in _BIKING_KEYWORDS):
        return "Biking"
    return "Other"


def _utc_iso(unix_s: int | float) -> str:
    return dt.datetime.fromtimestamp(unix_s, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "workout").lower()).strip("-")
    return s[:40] or "workout"


def workout_to_tcx(workout: dict, samples: list[Sample]) -> str:
    """Serialize one detected workout and its 1 Hz samples to a TCX v2 XML string."""
    start_ts = workout.get("start_ts")
    end_ts = workout.get("end_ts")
    if start_ts is None or end_ts is None:
        raise ValueError("TCX export requires strap workout start_ts and end_ts")

    label = str(workout.get("label") or "Workout")
    sport = map_tcx_sport(label)
    start_iso = _utc_iso(start_ts)
    total_seconds = max(1, int(end_ts - start_ts))
    calories = max(0, int(round(workout.get("calories_kcal") or 0)))

    span = [s for s in samples if start_ts <= s.t < end_ts]
    hrs = [s.hr for s in span if s.hr is not None and s.hr > 0]
    avg_hr = workout.get("avg_hr") or (round(statistics.fmean(hrs)) if hrs else None)
    max_hr = workout.get("max_hr") or (max(hrs) if hrs else None)

    root = ET.Element(
        "TrainingCenterDatabase",
        {
            "xmlns": TCX_NS,
            "xmlns:xsi": XSI_NS,
        },
    )
    activities = ET.SubElement(root, "Activities")
    activity = ET.SubElement(activities, "Activity", {"Sport": sport})
    ET.SubElement(activity, "Id").text = start_iso

    lap = ET.SubElement(activity, "Lap", {"StartTime": start_iso})
    ET.SubElement(lap, "TotalTimeSeconds").text = f"{total_seconds:.1f}"
    ET.SubElement(lap, "DistanceMeters").text = "0.0"
    ET.SubElement(lap, "Calories").text = str(calories)
    if avg_hr is not None:
        avg_el = ET.SubElement(lap, "AverageHeartRateBpm")
        ET.SubElement(avg_el, "Value").text = str(int(round(avg_hr)))
    if max_hr is not None:
        max_el = ET.SubElement(lap, "MaximumHeartRateBpm")
        ET.SubElement(max_el, "Value").text = str(int(round(max_hr)))
    ET.SubElement(lap, "Intensity").text = "Active"
    ET.SubElement(lap, "TriggerMethod").text = "Manual"

    track = ET.SubElement(lap, "Track")
    for s in span:
        if s.hr is None or s.hr <= 0:
            continue
        tp = ET.SubElement(track, "Trackpoint")
        ET.SubElement(tp, "Time").text = _utc_iso(s.t)
        hr_el = ET.SubElement(tp, "HeartRateBpm")
        ET.SubElement(hr_el, "Value").text = str(int(s.hr))

    notes_parts = [label]
    if workout.get("strain") is not None:
        notes_parts.append(f"Offbeat strain {workout['strain']}")
    if workout.get("notes"):
        notes_parts.append(str(workout["notes"]))
    notes_parts.append("Exported by Offbeat (local WHOOP 5.0 / MG data)")
    ET.SubElement(activity, "Notes").text = " | ".join(notes_parts)

    creator = ET.SubElement(activity, "Creator", {"xsi:type": "Device_t"})
    ET.SubElement(creator, "Name").text = "Offbeat (WHOOP 5.0 / MG)"

    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def detect_store_workouts(store: Store, days: int = 30, today: dt.date | None = None, tz=None) -> tuple[list[dict], list[Sample]]:
    """Detect strap workouts over the last `days` days along with the underlying 1 Hz samples."""
    local_tz = tz or dt.datetime.now().astimezone().tzinfo
    ref_day = today or dt.date.today()
    start_ts = int(dt.datetime.combine(ref_day - dt.timedelta(days=max(1, days) - 1), dt.time(0), local_tz).timestamp())
    end_ts = int(dt.datetime.combine(ref_day + dt.timedelta(days=1), dt.time(0), local_tz).timestamp())
    samples = store.samples(start_ts, end_ts)
    if not samples:
        return [], []
    profile = load_profile(store)
    recent_days = compute_days(store, max(days, 14), tz=local_tz, today=ref_day)
    obs_max = [d.max_hr for d in recent_days if d.max_hr is not None]
    hr_max = profile.max_hr_info(obs_max, today=ref_day)["max_hr"]
    rhrs = [r for d in recent_days if (r := normalized_rhr(d)) is not None]
    rhr_med = statistics.median(rhrs) if rhrs else None
    workouts = detect_workouts(
        samples,
        profile,
        hr_max,
        rhr_med,
        tz=local_tz,
        labels=load_workout_labels(store),
        today=ref_day,
        personal=PersonalSportModel.from_store(store),
        feedback=load_activity_feedback(store),
    )
    return workouts, samples


def export_workouts_tcx(store: Store, out_dir: Path | str, days: int = 30, today: dt.date | None = None, tz=None) -> list[Path]:
    """Write one TCX file per detected strap workout into `out_dir`."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    workouts, samples = detect_store_workouts(store, days=days, today=today, tz=tz)
    written: list[Path] = []
    for w in workouts:
        start_ts = w.get("start_ts")
        if start_ts is None:
            continue
        hhmm = (w.get("start") or "0000").replace(":", "")
        fname = f"{w['date']}_{hhmm}_{_slug(w.get('label') or 'workout')}.tcx"
        path = out / fname
        path.write_text(workout_to_tcx(w, samples), encoding="utf-8")
        written.append(path)
    return written
