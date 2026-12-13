"""Pure-Python Garmin TCX serializer and sport-name mapping for Offbeat workouts."""
from __future__ import annotations

import datetime as dt
import statistics
import xml.etree.ElementTree as ET

from . import __version__
from .store import Sample

TCX_NS = "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
TCX_SCHEMA_LOC = (
    "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2 "
    "http://www.garmin.com/xmlschemas/TrainingCenterDatabasev2.xsd"
)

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


def map_offbeat_to_tcx_sport(label: str | None) -> str:
    """TCX only allows Running, Biking, or Other as the Activity Sport attribute."""
    key = (label or "").strip().lower()
    if key == "running" or "run" in key:
        return "Running"
    if key in ("cycling", "spin", "cycling / cardio") or "cycl" in key or "bike" in key:
        return "Biking"
    return "Other"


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


def _iso_utc(ts: int) -> str:
    return dt.datetime.fromtimestamp(int(ts), tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_tcx(
    samples: list[Sample],
    *,
    start_ts: int,
    end_ts: int,
    sport: str = "Other",
    name: str | None = None,
    calories_kcal: int | None = None,
    notes: str | None = None,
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
    tcx_sport = map_offbeat_to_tcx_sport(sport)
    act = ET.SubElement(activities, tag("Activity"), {"Sport": tcx_sport})

    start_iso = _iso_utc(start_ts)
    ET.SubElement(act, tag("Id")).text = start_iso

    lap = ET.SubElement(act, tag("Lap"), {"StartTime": start_iso})
    ET.SubElement(lap, tag("TotalTimeSeconds")).text = f"{float(end_ts - start_ts):.1f}"
    ET.SubElement(lap, tag("DistanceMeters")).text = "0.0"
    ET.SubElement(lap, tag("Calories")).text = str(max(0, int(round(calories_kcal or 0))))

    hrs = [s.hr for s in in_span if s.hr is not None and s.hr > 0]
    if hrs:
        avg_el = ET.SubElement(lap, tag("AverageHeartRateBpm"))
        ET.SubElement(avg_el, tag("Value")).text = str(round(statistics.fmean(hrs)))
        max_el = ET.SubElement(lap, tag("MaximumHeartRateBpm"))
        ET.SubElement(max_el, tag("Value")).text = str(max(hrs))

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

    return ET.tostring(root, encoding="unicode", xml_declaration=True)
