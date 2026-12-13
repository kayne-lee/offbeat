"""Pure-Python Garmin TCX (Training Center Database v2) XML serializer & sport mapping.

Produces valid TCX files accepted by Strava, Garmin Connect, and Intervals.icu with 1 Hz heart rate,
timestamps, calories, and mapped sport types. Zero external dependencies.
"""
from __future__ import annotations

import datetime as dt
import re
import statistics
import xml.etree.ElementTree as ET
from pathlib import Path

from . import __version__
from .activities import PersonalSportModel, load_activity_feedback
from .fitness import detect_workouts, load_workout_labels, normalized_rhr
from .metrics import compute_days
from .profile import load_profile
from .store import Sample, Store

TCX_NS = "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
TCX_SCHEMA_LOC = (
    "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2 "
    "http://www.garmin.com/xmlschemas/TrainingCenterDatabasev2.xsd"
)

_RUNNING_KEYWORDS = ("run", "jog", "sprint", "treadmill", "marathon")
_BIKING_KEYWORDS = ("cycl", "bik", "spin", "peloton")

# Offbeat sport label -> Strava API v3 sport_type
_OFFBEAT_TO_STRAVA: dict[str, str] = {
    "running": "Run",
    "walking": "Walk",
    "hiking": "Hike",
    "cycling": "Ride",
    "cycling / cardio": "Ride",
    "spin": "VirtualRide",
    "rowing": "Rowing",
    "elliptical": "Elliptical",
    "stairmaster": "StairStepper",
    "swimming": "Swim",
    "jumping rope": "Workout",
    "volleyball": "Workout",
    "basketball": "Workout",
    "tennis": "Tennis",
    "pickleball": "Pickleball",
    "table tennis": "TableTennis",
    "soccer": "Soccer",
    "badminton": "Badminton",
    "squash": "Squash",
    "boxing": "Workout",
    "martial arts": "Workout",
    "hiit": "HighIntensityIntervalTraining",
    "weightlifting": "WeightTraining",
    "strength trainer": "WeightTraining",
    "strength / functional": "WeightTraining",
    "functional fitness": "Crossfit",
    "crossfit": "Crossfit",
    "climbing": "RockClimbing",
    "yoga": "Yoga",
    "pilates": "Pilates",
    "stretching": "Workout",
    "sauna": "Workout",
    "cardio workout": "Workout",
}

# Strava sport_type / type (lowercased) -> Offbeat catalog sport name
_STRAVA_TO_OFFBEAT: dict[str, str] = {
    "run": "Running",
    "trailrun": "Running",
    "virtualrun": "Running",
    "walk": "Walking",
    "hike": "Hiking",
    "ride": "Cycling",
    "mountainbikeride": "Cycling",
    "gravelride": "Cycling",
    "ebikeride": "Cycling",
    "virtualride": "Spin",
    "rowing": "Rowing",
    "elliptical": "Elliptical",
    "stairstepper": "Stairmaster",
    "swim": "Swimming",
    "tennis": "Tennis",
    "pickleball": "Pickleball",
    "tabletennis": "Table Tennis",
    "soccer": "Soccer",
    "badminton": "Badminton",
    "squash": "Squash",
    "highintensityintervaltraining": "HIIT",
    "weighttraining": "Weightlifting",
    "crossfit": "CrossFit",
    "rockclimbing": "Climbing",
    "yoga": "Yoga",
    "pilates": "Pilates",
}


def map_tcx_sport(label: str | None) -> str:
    """Map an Offbeat / WHOOP activity label to a valid TCX v2 Sport attribute (Running, Biking, Other)."""
    low = (label or "").strip().lower()
    if any(k in low for k in _RUNNING_KEYWORDS):
        return "Running"
    if any(k in low for k in _BIKING_KEYWORDS):
        return "Biking"
    return "Other"


map_offbeat_to_tcx_sport = map_tcx_sport


def map_offbeat_to_strava_sport(label: str | None) -> str:
    """Map an Offbeat sport label to a Strava API v3 sport_type."""
    key = (label or "").strip().lower()
    return _OFFBEAT_TO_STRAVA.get(key, "Workout")


def map_strava_to_offbeat_sport(strava_sport: str | None) -> str:
    """Map a Strava sport_type (or legacy type) to an Offbeat sport label."""
    raw = (strava_sport or "").strip()
    if not raw:
        return "Workout"
    key = raw.lower().replace(" ", "").replace("_", "")
    if key in _STRAVA_TO_OFFBEAT:
        return _STRAVA_TO_OFFBEAT[key]
    return raw


def _iso_utc(unix_s: int | float) -> str:
    return dt.datetime.fromtimestamp(int(unix_s), tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "workout").lower()).strip("-")
    return s[:40] or "workout"


def build_tcx(
    samples: list[Sample],
    *,
    start_ts: int,
    end_ts: int,
    sport: str = "Other",
    name: str | None = None,
    calories_kcal: int | None = None,
    notes: str | None = None,
    avg_hr: float | None = None,
    max_hr: float | None = None,
) -> str:
    """Build a valid TrainingCenterDatabase v2 XML document from 1 Hz Offbeat samples."""
    if end_ts <= start_ts:
        raise ValueError("end_ts must be greater than start_ts")
    in_span = sorted((s for s in samples if start_ts <= s.t <= end_ts), key=lambda s: s.t)
    if not in_span:
        raise ValueError("no biometric samples found in workout time span")

    ET.register_namespace("", TCX_NS)
    ET.register_namespace("xsi", XSI_NS)

    def tag(local: str) -> str:
        return f"{{{TCX_NS}}}{local}"

    root = ET.Element(tag("TrainingCenterDatabase"), {f"{{{XSI_NS}}}schemaLocation": TCX_SCHEMA_LOC})
    activities = ET.SubElement(root, tag("Activities"))
    act = ET.SubElement(activities, tag("Activity"), {"Sport": map_tcx_sport(sport)})

    start_iso = _iso_utc(start_ts)
    ET.SubElement(act, tag("Id")).text = start_iso

    lap = ET.SubElement(act, tag("Lap"), {"StartTime": start_iso})
    ET.SubElement(lap, tag("TotalTimeSeconds")).text = f"{float(end_ts - start_ts):.1f}"
    ET.SubElement(lap, tag("DistanceMeters")).text = "0.0"
    ET.SubElement(lap, tag("Calories")).text = str(max(0, int(round(calories_kcal or 0))))

    hrs = [s.hr for s in in_span if s.hr is not None and s.hr > 0]
    eff_avg = avg_hr if avg_hr is not None else (round(statistics.fmean(hrs)) if hrs else None)
    eff_max = max_hr if max_hr is not None else (max(hrs) if hrs else None)
    if eff_avg is not None:
        avg_el = ET.SubElement(lap, tag("AverageHeartRateBpm"))
        ET.SubElement(avg_el, tag("Value")).text = str(int(round(eff_avg)))
    if eff_max is not None:
        max_el = ET.SubElement(lap, tag("MaximumHeartRateBpm"))
        ET.SubElement(max_el, tag("Value")).text = str(int(round(eff_max)))

    ET.SubElement(lap, tag("Intensity")).text = "Active"
    ET.SubElement(lap, tag("TriggerMethod")).text = "Manual"

    track = ET.SubElement(lap, tag("Track"))
    seen_ts: set[int] = set()
    for s in in_span:
        if s.t in seen_ts:
            continue
        seen_ts.add(s.t)
        tp = ET.SubElement(track, tag("Trackpoint"))
        ET.SubElement(tp, tag("Time")).text = _iso_utc(s.t)
        if s.hr is not None and s.hr > 0:
            hr_el = ET.SubElement(tp, tag("HeartRateBpm"))
            ET.SubElement(hr_el, tag("Value")).text = str(int(s.hr))

    note_parts = [p for p in (name or sport, notes) if p]
    if note_parts:
        ET.SubElement(act, tag("Notes")).text = " - ".join(note_parts)

    author = ET.SubElement(root, tag("Author"), {f"{{{XSI_NS}}}type": "Application_t"})
    ET.SubElement(author, tag("Name")).text = f"Offbeat {__version__}"

    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n"


def workout_to_tcx(workout: dict, samples: list[Sample]) -> str:
    """Serialize one detected workout and its 1 Hz samples to a TCX v2 XML string."""
    start_ts = workout.get("start_ts")
    end_ts = workout.get("end_ts")
    if start_ts is None or end_ts is None:
        raise ValueError("TCX export requires strap workout start_ts and end_ts")
    label = str(workout.get("label") or "Workout")
    extra_notes = []
    if workout.get("strain") is not None:
        extra_notes.append(f"Offbeat strain {workout['strain']}")
    if workout.get("notes"):
        extra_notes.append(str(workout["notes"]))
    extra_notes.append("Exported by Offbeat (local WHOOP 5.0 / MG data)")
    span = [s for s in samples if int(start_ts) <= s.t < int(end_ts)]
    return build_tcx(
        span,
        start_ts=int(start_ts),
        end_ts=int(end_ts),
        sport=label,
        name=label,
        calories_kcal=workout.get("calories_kcal"),
        notes=" | ".join(extra_notes),
        avg_hr=workout.get("avg_hr"),
        max_hr=workout.get("max_hr"),
    )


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
