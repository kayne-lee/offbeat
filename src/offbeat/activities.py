"""Pure-Python multi-sport automatic activity detection, classification, and personal sport fingerprints.

Combines three layers with zero external runtime dependencies:
1. Multi-modal 1 Hz feature extraction from `biometrics` + `biometrics_imu` (HRR dynamics, oscillation,
   step cadence & variance, dynamic accel peaks/burstiness, 3-axis wrist gravity orientation change,
   and skin temperature slope).
2. Zero-shot multi-sport scorer across 28 WHOOP-style sports returning top-3 candidates, confidence
   (high / medium / low), and a human-readable explanation.
3. Personal sport fingerprints (few-shot feature centroids) + day-of-week / time-of-day Bayes prior,
   seeded from imported WHOOP `workouts.csv` and user confirmations/relabels in SQLite.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sqlite3
import statistics
import time
from dataclasses import asdict, dataclass
from typing import Any

from .metrics import day_strain
from .profile import UserProfile
from .store import Sample, Store


# --- 28-sport catalog & zero-shot 1 Hz feature archetypes -------------------------------------------------------
# Each archetype specifies (center, scale) for key 1 Hz features; omitted features are uninformative for that sport.
# Features:
#   hrr:          mean %HRR (0..1)
#   spm:          mean steps/min
#   spm_cv:       step cadence coefficient of variation (0 = steady, >0.5 = intermittent stop-start)
#   run_frac:     strap activity_class == "run" fraction (0..1)
#   walk_frac:    strap activity_class == "walk" fraction (0..1)
#   accel:        mean dyn_accel_g
#   peak_ratio:   p95(dyn_accel_g) / max(mean, 0.02) (burstiness / impact spikes)
#   hr_osc:       mean abs minute-to-minute HR change (bpm)
#   grav_delta:   mean 1 Hz 3-axis gravity vector change (g/s)
#   temp_rise:    skin temperature rise across session (°C)

@dataclass(frozen=True)
class SportSpec:
    name: str
    category: str  # locomotion | court_burst | strength | restorative
    priors: dict[str, tuple[float, float]]
    base_prior: float = 1.0


SPORT_SPECS: tuple[SportSpec, ...] = (
    # --- Steady locomotion ---
    SportSpec("Running", "locomotion", {
        "hrr": (0.72, 0.16), "spm": (155.0, 22.0), "spm_cv": (0.15, 0.15),
        "run_frac": (0.75, 0.25), "accel": (0.55, 0.25), "peak_ratio": (2.2, 0.9),
        "hr_osc": (2.2, 2.0),
    }, base_prior=1.35),
    SportSpec("Walking", "locomotion", {
        "hrr": (0.36, 0.14), "spm": (102.0, 18.0), "spm_cv": (0.20, 0.16),
        "walk_frac": (0.75, 0.25), "run_frac": (0.02, 0.10), "accel": (0.22, 0.10),
        "peak_ratio": (2.2, 0.8), "hr_osc": (2.5, 2.0),
    }, base_prior=1.40),
    SportSpec("Hiking", "locomotion", {
        "hrr": (0.48, 0.15), "spm": (92.0, 20.0), "spm_cv": (0.32, 0.18),
        "walk_frac": (0.65, 0.25), "run_frac": (0.05, 0.12), "accel": (0.24, 0.12),
        "hr_osc": (4.0, 2.5),
    }, base_prior=1.05),
    SportSpec("Cycling", "locomotion", {
        "hrr": (0.64, 0.16), "spm": (12.0, 16.0), "run_frac": (0.0, 0.08),
        "walk_frac": (0.05, 0.12), "accel": (0.10, 0.08), "peak_ratio": (2.0, 0.9),
        "hr_osc": (3.0, 2.2), "grav_delta": (0.06, 0.06),
    }, base_prior=1.20),
    SportSpec("Spin", "locomotion", {
        "hrr": (0.72, 0.15), "spm": (10.0, 15.0), "run_frac": (0.0, 0.08),
        "accel": (0.11, 0.08), "hr_osc": (5.5, 2.8), "grav_delta": (0.07, 0.06),
    }, base_prior=0.90),
    SportSpec("Rowing", "locomotion", {
        "hrr": (0.68, 0.15), "spm": (12.0, 15.0), "run_frac": (0.0, 0.08),
        "accel": (0.28, 0.12), "peak_ratio": (2.4, 0.8), "hr_osc": (3.2, 2.0),
        "grav_delta": (0.14, 0.08),
    }, base_prior=0.95),
    SportSpec("Elliptical", "locomotion", {
        "hrr": (0.62, 0.14), "spm": (120.0, 20.0), "spm_cv": (0.14, 0.12),
        "run_frac": (0.20, 0.25), "accel": (0.24, 0.10), "peak_ratio": (2.0, 0.7),
        "hr_osc": (2.2, 1.8),
    }, base_prior=0.85),
    SportSpec("Stairmaster", "locomotion", {
        "hrr": (0.68, 0.14), "spm": (65.0, 20.0), "spm_cv": (0.18, 0.14),
        "walk_frac": (0.45, 0.28), "accel": (0.16, 0.09), "hr_osc": (2.5, 1.8),
    }, base_prior=0.85),
    SportSpec("Swimming", "locomotion", {
        "hrr": (0.64, 0.16), "spm": (8.0, 12.0), "accel": (0.42, 0.18),
        "grav_delta": (0.35, 0.14), "hr_osc": (4.5, 2.5),
    }, base_prior=0.85),
    SportSpec("Jumping Rope", "locomotion", {
        "hrr": (0.76, 0.14), "spm": (125.0, 25.0), "accel": (0.70, 0.22),
        "peak_ratio": (2.6, 0.8), "hr_osc": (5.5, 2.8),
    }, base_prior=0.80),

    # --- Court / field / burst sports ---
    SportSpec("Volleyball", "court_burst", {
        "hrr": (0.58, 0.16), "spm": (58.0, 22.0), "spm_cv": (0.55, 0.22),
        "accel": (0.30, 0.14), "peak_ratio": (3.8, 1.2), "hr_osc": (6.0, 2.8),
        "grav_delta": (0.24, 0.10),
    }, base_prior=1.00),
    SportSpec("Basketball", "court_burst", {
        "hrr": (0.68, 0.15), "spm": (85.0, 24.0), "spm_cv": (0.48, 0.20),
        "run_frac": (0.22, 0.18), "accel": (0.42, 0.16), "peak_ratio": (3.6, 1.1),
        "hr_osc": (5.8, 2.5), "grav_delta": (0.25, 0.10),
    }, base_prior=1.05),
    SportSpec("Tennis", "court_burst", {
        "hrr": (0.60, 0.16), "spm": (68.0, 22.0), "spm_cv": (0.50, 0.20),
        "accel": (0.36, 0.16), "peak_ratio": (4.0, 1.2), "hr_osc": (5.5, 2.5),
        "grav_delta": (0.28, 0.11),
    }, base_prior=1.00),
    SportSpec("Pickleball", "court_burst", {
        "hrr": (0.54, 0.15), "spm": (62.0, 20.0), "spm_cv": (0.48, 0.20),
        "walk_frac": (0.35, 0.22), "accel": (0.28, 0.13), "peak_ratio": (3.5, 1.1),
        "hr_osc": (5.0, 2.4), "grav_delta": (0.24, 0.10),
    }, base_prior=1.00),
    SportSpec("Table Tennis", "court_burst", {
        "hrr": (0.26, 0.14), "spm": (36.0, 22.0), "spm_cv": (0.52, 0.22),
        "run_frac": (0.0, 0.08), "accel": (0.32, 0.14), "peak_ratio": (3.8, 1.2),
        "hr_osc": (4.5, 2.2), "grav_delta": (0.34, 0.12),
    }, base_prior=1.00),
    SportSpec("Soccer", "court_burst", {
        "hrr": (0.72, 0.15), "spm": (105.0, 25.0), "spm_cv": (0.44, 0.20),
        "run_frac": (0.35, 0.22), "accel": (0.45, 0.18), "peak_ratio": (3.2, 1.0),
        "hr_osc": (5.2, 2.4),
    }, base_prior=1.00),
    SportSpec("Badminton", "court_burst", {
        "hrr": (0.62, 0.15), "spm": (66.0, 20.0), "spm_cv": (0.50, 0.20),
        "accel": (0.34, 0.14), "peak_ratio": (4.1, 1.2), "hr_osc": (5.8, 2.5),
        "grav_delta": (0.30, 0.12),
    }, base_prior=0.85),
    SportSpec("Squash", "court_burst", {
        "hrr": (0.72, 0.14), "spm": (78.0, 22.0), "spm_cv": (0.48, 0.20),
        "accel": (0.40, 0.16), "peak_ratio": (4.0, 1.2), "hr_osc": (6.0, 2.6),
        "grav_delta": (0.30, 0.12),
    }, base_prior=0.80),
    SportSpec("Boxing", "court_burst", {
        "hrr": (0.72, 0.15), "spm": (45.0, 22.0), "spm_cv": (0.52, 0.22),
        "accel": (0.55, 0.20), "peak_ratio": (4.2, 1.2), "hr_osc": (6.5, 2.8),
        "grav_delta": (0.34, 0.12),
    }, base_prior=0.90),
    SportSpec("Martial Arts", "court_burst", {
        "hrr": (0.66, 0.16), "spm": (42.0, 22.0), "spm_cv": (0.55, 0.22),
        "accel": (0.44, 0.18), "peak_ratio": (3.9, 1.2), "hr_osc": (6.2, 2.8),
        "grav_delta": (0.30, 0.12),
    }, base_prior=0.85),
    SportSpec("HIIT", "court_burst", {
        "hrr": (0.70, 0.15), "spm": (55.0, 28.0), "spm_cv": (0.60, 0.24),
        "accel": (0.36, 0.18), "peak_ratio": (3.4, 1.1), "hr_osc": (8.0, 3.0),
        "grav_delta": (0.22, 0.10),
    }, base_prior=1.10),

    # --- Strength & conditioning ---
    SportSpec("Weightlifting", "strength", {
        "hrr": (0.44, 0.16), "spm": (20.0, 16.0), "spm_cv": (0.65, 0.25),
        "run_frac": (0.0, 0.06), "accel": (0.16, 0.10), "peak_ratio": (3.6, 1.3),
        "hr_osc": (6.5, 2.8), "grav_delta": (0.20, 0.10),
    }, base_prior=1.25),
    SportSpec("Strength Trainer", "strength", {
        "hrr": (0.42, 0.16), "spm": (22.0, 16.0), "spm_cv": (0.65, 0.25),
        "run_frac": (0.0, 0.06), "accel": (0.15, 0.10), "peak_ratio": (3.5, 1.3),
        "hr_osc": (6.2, 2.8), "grav_delta": (0.19, 0.10),
    }, base_prior=1.15),
    SportSpec("Functional Fitness", "strength", {
        "hrr": (0.58, 0.16), "spm": (35.0, 20.0), "spm_cv": (0.60, 0.24),
        "accel": (0.26, 0.14), "peak_ratio": (3.5, 1.2), "hr_osc": (7.0, 2.8),
        "grav_delta": (0.22, 0.10),
    }, base_prior=1.10),
    SportSpec("CrossFit", "strength", {
        "hrr": (0.68, 0.15), "spm": (42.0, 24.0), "spm_cv": (0.58, 0.24),
        "accel": (0.34, 0.16), "peak_ratio": (3.6, 1.2), "hr_osc": (7.5, 3.0),
        "grav_delta": (0.24, 0.10),
    }, base_prior=0.95),
    SportSpec("Climbing", "strength", {
        "hrr": (0.50, 0.16), "spm": (15.0, 14.0), "spm_cv": (0.65, 0.25),
        "accel": (0.14, 0.09), "peak_ratio": (3.0, 1.1), "hr_osc": (6.0, 2.6),
        "grav_delta": (0.26, 0.10),
    }, base_prior=0.85),

    # --- Low-HR / restorative ---
    SportSpec("Yoga", "restorative", {
        "hrr": (0.28, 0.14), "spm": (6.0, 10.0), "run_frac": (0.0, 0.05),
        "walk_frac": (0.02, 0.08), "accel": (0.07, 0.05), "peak_ratio": (2.5, 1.0),
        "hr_osc": (3.2, 2.0), "grav_delta": (0.16, 0.08),
    }, base_prior=1.00),
    SportSpec("Pilates", "restorative", {
        "hrr": (0.32, 0.14), "spm": (8.0, 10.0), "run_frac": (0.0, 0.05),
        "accel": (0.09, 0.06), "hr_osc": (3.5, 2.0), "grav_delta": (0.18, 0.08),
    }, base_prior=0.85),
    SportSpec("Stretching", "restorative", {
        "hrr": (0.24, 0.12), "spm": (6.0, 10.0), "accel": (0.06, 0.04),
        "hr_osc": (2.5, 1.8), "grav_delta": (0.14, 0.07),
    }, base_prior=0.85),
    SportSpec("Sauna", "restorative", {
        "hrr": (0.40, 0.16), "spm": (2.0, 6.0), "run_frac": (0.0, 0.05),
        "walk_frac": (0.0, 0.06), "accel": (0.02, 0.03), "hr_osc": (2.0, 1.8),
        "grav_delta": (0.03, 0.04), "temp_rise": (1.6, 0.7),
    }, base_prior=0.90),
)

SPORT_CATALOG: tuple[str, ...] = tuple(s.name for s in SPORT_SPECS)
_SPEC_BY_NAME: dict[str, SportSpec] = {s.name: s for s in SPORT_SPECS}


# --- Feature extraction -----------------------------------------------------------------------------------------

@dataclass
class ActivityFeatures:
    duration_min: float
    avg_hr: float
    max_hr: float
    hrr: float
    hr_std: float
    hr_osc: float
    spm: float
    spm_cv: float
    run_frac: float
    walk_frac: float
    accel: float
    accel_p95: float
    peak_ratio: float
    burst_duty: float
    grav_delta: float | None
    cadence_mean: float | None
    temp_rise: float | None
    dow: int
    hour: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _percentile(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    pos = q * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = min(len(s) - 1, lo + 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _gravity_deltas(samples: list[Sample]) -> list[float]:
    deltas: list[float] = []
    prev: tuple[int, float, float, float] | None = None
    for s in samples:
        if s.gravity_x is None or s.gravity_y is None or s.gravity_z is None:
            continue
        if prev is not None and 0 < s.t - prev[0] <= 3:
            dt_s = s.t - prev[0]
            dx = s.gravity_x - prev[1]
            dy = s.gravity_y - prev[2]
            dz = s.gravity_z - prev[3]
            deltas.append(math.sqrt(dx * dx + dy * dy + dz * dz) / dt_s)
        prev = (s.t, s.gravity_x, s.gravity_y, s.gravity_z)
    return deltas


def extract_activity_features(
    samples: list[Sample],
    hr_max: int | None,
    rhr: float | None,
    tz=None,
) -> ActivityFeatures | None:
    """Extract multi-modal 1 Hz activity features from a workout's per-second samples."""
    if not samples:
        return None
    tz = tz or dt.datetime.now().astimezone().tzinfo
    start_ts, end_ts = samples[0].t, samples[-1].t
    dur_min = max(1.0, (end_ts - start_ts + 1) / 60.0)

    # Per-minute bins for HR oscillation and step cadence variance
    min_bins: dict[int, list[Sample]] = {}
    for s in samples:
        min_bins.setdefault((s.t // 60) * 60, []).append(s)

    min_hrs: list[float] = []
    min_spms: list[float] = []
    for mts in sorted(min_bins):
        g = min_bins[mts]
        hrs = [s.hr for s in g if s.hr]
        if hrs:
            min_hrs.append(statistics.fmean(hrs))
        st_vals = [s.steps for s in g if s.steps is not None]
        steps = 0
        if len(st_vals) >= 2:
            d = (st_vals[-1] - st_vals[0]) % 65536
            if d < 500:
                steps = d
        min_spms.append(float(steps))

    if not min_hrs:
        return None

    all_hrs = [s.hr for s in samples if s.hr]
    avg_hr = statistics.fmean(min_hrs)
    max_hr = float(max(all_hrs))
    eff_rhr = rhr if rhr is not None else 55.0
    eff_max = float(hr_max) if hr_max is not None and hr_max > eff_rhr + 40 else 190.0
    hrr = max(0.0, min(1.2, (avg_hr - eff_rhr) / (eff_max - eff_rhr)))

    hr_std = statistics.pstdev(min_hrs) if len(min_hrs) >= 2 else 0.0
    hr_osc = (
        statistics.fmean(abs(b - a) for a, b in zip(min_hrs, min_hrs[1:]))
        if len(min_hrs) >= 2 else 0.0
    )

    spm = statistics.fmean(min_spms) if min_spms else 0.0
    spm_cv = (statistics.pstdev(min_spms) / spm) if (len(min_spms) >= 2 and spm >= 5.0) else 0.0

    acts = [s.activity for s in samples if s.activity is not None]
    run_frac = sum(1 for a in acts if a == "run") / len(acts) if acts else 0.0
    walk_frac = sum(1 for a in acts if a == "walk") / len(acts) if acts else 0.0

    accels = [s.dyn_accel_g for s in samples if s.dyn_accel_g is not None]
    accel = statistics.fmean(accels) if accels else 0.0
    accel_p95 = _percentile(accels, 0.95) if accels else 0.0
    peak_ratio = accel_p95 / max(accel, 0.02) if accels else 1.0
    burst_duty = sum(1 for a in accels if a >= 0.35) / len(accels) if accels else 0.0

    g_deltas = _gravity_deltas(samples)
    grav_delta = statistics.fmean(g_deltas) if len(g_deltas) >= 10 else None

    cads = [s.cadence_raw for s in samples if s.cadence_raw is not None and s.cadence_raw > 0]
    cadence_mean = statistics.fmean(cads) if len(cads) >= 10 else None

    temps = [s.skin_c for s in samples if s.skin_c is not None]
    temp_rise: float | None = None
    if len(temps) >= 60:
        edge = max(15, len(temps) // 5)
        temp_rise = round(statistics.median(temps[-edge:]) - statistics.median(temps[:edge]), 2)

    start_dt = dt.datetime.fromtimestamp(start_ts, tz)
    return ActivityFeatures(
        duration_min=round(dur_min, 1),
        avg_hr=round(avg_hr, 1),
        max_hr=round(max_hr, 1),
        hrr=round(hrr, 3),
        hr_std=round(hr_std, 2),
        hr_osc=round(hr_osc, 2),
        spm=round(spm, 1),
        spm_cv=round(spm_cv, 3),
        run_frac=round(run_frac, 3),
        walk_frac=round(walk_frac, 3),
        accel=round(accel, 4),
        accel_p95=round(accel_p95, 4),
        peak_ratio=round(peak_ratio, 2),
        burst_duty=round(burst_duty, 3),
        grav_delta=round(grav_delta, 4) if grav_delta is not None else None,
        cadence_mean=round(cadence_mean, 1) if cadence_mean is not None else None,
        temp_rise=temp_rise,
        dow=start_dt.weekday(),
        hour=round(start_dt.hour + start_dt.minute / 60.0, 2),
    )


# --- Personal sport fingerprints & schedule Bayes prior ---------------------------------------------------------

@dataclass
class _SportTemplate:
    sport: str
    count: int
    avg_hr: float | None
    max_hr: float | None
    duration_min: float | None
    spm: float | None
    accel: float | None
    hr_osc: float | None
    peak_ratio: float | None
    grav_delta: float | None
    dows: tuple[int, ...]
    hours: tuple[float, ...]
    strap_count: int = 0  # sessions measured by the strap and labelled by the person (vs WHOOP-export rows)


NEUTRAL_SIM = 0.35  # feature similarity that gives no personal bonus or penalty (see `bonus`)
STRAP_FEAT_WEIGHT = 0.8  # extra weight on feature similarity per labelled strap session (up to 3)


class PersonalSportModel:
    """Few-shot personal sport prototypes + day-of-week/time-of-day Bayes prior."""

    def __init__(self, templates: dict[str, _SportTemplate]) -> None:
        self.templates = templates

    @classmethod
    def from_store(cls, store: Store) -> "PersonalSportModel":
        buckets: dict[str, list[dict[str, Any]]] = {}

        # 1. Seed from imported WHOOP workouts.csv
        for row in store.whoop_rows("workouts"):
            sport = (row.get("Activity name") or "").strip()
            if not sport or sport.lower() in ("activity", "workout", "other"):
                continue
            wstart = (row.get("Workout start time") or "").strip()
            dow, hour = _parse_dow_hour(wstart)
            buckets.setdefault(sport, []).append({
                "avg_hr": _fnum(row.get("Average HR (bpm)")),
                "max_hr": _fnum(row.get("Max HR (bpm)")),
                "duration_min": _fnum(row.get("Duration (min)")),
                "spm": None,
                "accel": None,
                "hr_osc": None,
                "peak_ratio": None,
                "grav_delta": None,
                "dow": dow,
                "hour": hour,
            })

        # 2. Confirmed / relabelled strap activities. These are measured the same way new sessions are, so where a
        #    sport has any, they define its profile; WHOOP's own numbers are only a fallback (see below).
        try:
            rows = store.db.execute(
                "SELECT label, dow, hour, features, start_ts, end_ts, updated_at FROM activity_feedback "
                "WHERE status = 'confirmed' AND label IS NOT NULL ORDER BY updated_at DESC"
            ).fetchall()
        except sqlite3.OperationalError as e:
            if "no such table" in str(e).lower():
                rows = []
            else:
                raise
        strap_buckets: dict[str, list[dict[str, Any]]] = {}
        spans: list[tuple[int, int]] = []
        for label, dow, hour, feat_json, start_ts, end_ts, _updated in rows:
            sport = (label or "").strip()
            if not sport:
                continue
            # The same session confirmed under two ids (e.g. before and after its span changed): count it once.
            if start_ts is not None and end_ts is not None:
                if any(start_ts < e and end_ts > s for s, e in spans):
                    continue
                spans.append((int(start_ts), int(end_ts)))
            f = json.loads(feat_json) if feat_json else {}
            entry = {
                "avg_hr": f.get("avg_hr"),
                "max_hr": f.get("max_hr"),
                "duration_min": f.get("duration_min"),
                "spm": f.get("spm"),
                "accel": f.get("accel"),
                "hr_osc": f.get("hr_osc"),
                "peak_ratio": f.get("peak_ratio"),
                "grav_delta": f.get("grav_delta"),
                "dow": dow if dow is not None else f.get("dow"),
                "hour": hour if hour is not None else f.get("hour"),
            }
            strap_buckets.setdefault(sport, []).append(entry)

        templates: dict[str, _SportTemplate] = {}
        for sport in set(buckets) | set(strap_buckets):
            whoop_items = buckets.get(sport, [])
            strap_items = strap_buckets.get(sport, [])
            items = whoop_items + strap_items

            def _med(k: str) -> float | None:
                # WHOOP's export uses its own segmentation (logged sessions often include warm-up and rest), so its
                # HR and duration only stand in when there is no strap-measured session of this sport.
                for src in (strap_items, whoop_items):
                    vs = [float(x[k]) for x in src if x.get(k) is not None]
                    if vs:
                        return statistics.median(vs)
                return None

            templates[sport] = _SportTemplate(
                sport=sport,
                count=len(items),
                avg_hr=_med("avg_hr"),
                max_hr=_med("max_hr"),
                duration_min=_med("duration_min"),
                spm=_med("spm"),
                accel=_med("accel"),
                hr_osc=_med("hr_osc"),
                peak_ratio=_med("peak_ratio"),
                grav_delta=_med("grav_delta"),
                dows=tuple(int(x["dow"]) for x in items if x.get("dow") is not None),
                hours=tuple(float(x["hour"]) for x in items if x.get("hour") is not None),
                strap_count=len(strap_items),
            )
        return cls(templates)

    def bonus(self, sport: str, feat: ActivityFeatures) -> tuple[float, bool]:
        """Return (log_bonus, matched_strongly) for `sport` given `feat`."""
        tpl = self.templates.get(sport)
        if tpl is None or tpl.count == 0:
            return 0.0, False

        # Shrinkage weight ramps smoothly: 1 session -> 0.45, 2 -> 0.75, 3+ -> 1.0
        strength = min(1.0, 0.15 + 0.30 * tpl.count)

        # Feature centroid similarity (Gaussian kernel around personal median)
        sims: list[float] = []
        checks = (
            ("avg_hr", feat.avg_hr, tpl.avg_hr, 15.0),
            ("max_hr", feat.max_hr, tpl.max_hr, 18.0),
            ("duration_min", feat.duration_min, tpl.duration_min, 35.0),
            ("spm", feat.spm, tpl.spm, 22.0),
            ("accel", feat.accel, tpl.accel, 0.15),
            ("hr_osc", feat.hr_osc, tpl.hr_osc, 2.5),
            ("peak_ratio", feat.peak_ratio, tpl.peak_ratio, 1.2),
            ("grav_delta", feat.grav_delta, tpl.grav_delta, 0.10),
        )
        for _, cur, ref, scale in checks:
            if cur is None:
                continue
            if ref is None:
                # Nothing known about this sport for this feature (e.g. WHOOP-only profiles have no motion data):
                # neutral, so an HR-only match can't outweigh a profile that also matches how you moved.
                sims.append(NEUTRAL_SIM)
                continue
            z = (cur - ref) / scale
            sims.append(math.exp(-0.5 * z * z))

        feat_sim = statistics.fmean(sims) if sims else 0.5

        # Schedule Bayes prior: soft boost when day-of-week & time-of-day match user's habit
        sched_sim = 0.0
        if tpl.hours:
            hour_sims = []
            for h in tpl.hours:
                diff = min(abs(feat.hour - h), 24.0 - abs(feat.hour - h))
                hour_sims.append(math.exp(-0.5 * (diff / 2.5) ** 2))
            hour_match = max(hour_sims)
            dow_match = (sum(1 for d in tpl.dows if d == feat.dow) / len(tpl.dows)) if tpl.dows else 0.0
            sched_sim = 0.6 * hour_match + 0.4 * dow_match

        # Log-prior bonus: strong positive when personal features + habit align; mild penalty if very dissimilar
        # Sessions the person labelled on the strap carry the same sensor features as this one, so closeness to
        # them (or distance from them) counts for more than an HR-only match against WHOOP-export rows.
        feat_weight = 2.6 + STRAP_FEAT_WEIGHT * min(3, tpl.strap_count)
        prior_boost = strength * (feat_weight * (feat_sim - NEUTRAL_SIM) + 1.1 * sched_sim)
        return prior_boost, (feat_sim >= 0.65 and tpl.count >= 1)


def _parse_dow_hour(ts_str: str) -> tuple[int | None, float | None]:
    if len(ts_str) < 16:
        return None, None
    try:
        d = dt.datetime.strptime(ts_str[:16], "%Y-%m-%d %H:%M")
        return d.weekday(), round(d.hour + d.minute / 60.0, 2)
    except ValueError:
        return None, None


def _fnum(v: Any) -> float | None:
    try:
        if v in (None, ""):
            return None
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


# --- Multi-sport classifier -------------------------------------------------------------------------------------

def _zero_shot_log_score(spec: SportSpec, feat: ActivityFeatures) -> float:
    fdict = {
        "hrr": feat.hrr,
        "spm": feat.spm,
        "spm_cv": feat.spm_cv,
        "run_frac": feat.run_frac,
        "walk_frac": feat.walk_frac,
        "accel": feat.accel,
        "peak_ratio": feat.peak_ratio,
        "hr_osc": feat.hr_osc,
        "grav_delta": feat.grav_delta,
        "temp_rise": feat.temp_rise,
    }
    sq_sum = 0.0
    n_used = 0
    for k, (center, scale) in spec.priors.items():
        val = fdict.get(k)
        if val is None:
            continue
        z = (val - center) / scale
        sq_sum += min(9.0, z * z)
        n_used += 1
    if n_used == 0:
        return -5.0
    # Normalized negative squared distance so sports with different numbers of features stay comparable
    return math.log(spec.base_prior) - 1.35 * (sq_sum / n_used)


def classify_activity(
    feat: ActivityFeatures,
    personal: PersonalSportModel | None = None,
) -> dict[str, Any]:
    """Classify an activity into top-3 sports with confidence and human-readable explanation."""
    raw_scores: dict[str, float] = {}
    personal_hits: dict[str, bool] = {}

    # Score all 28 catalog sports
    for spec in SPORT_SPECS:
        sc = _zero_shot_log_score(spec, feat)
        hit = False
        if personal is not None:
            bonus, hit = personal.bonus(spec.name, feat)
            sc += bonus
        raw_scores[spec.name] = sc
        personal_hits[spec.name] = hit

    # Also allow custom sports from the user's personal templates (e.g. "Track Intervals", "BJJ")
    if personal is not None:
        for sport, tpl in personal.templates.items():
            if sport in raw_scores:
                continue
            bonus, hit = personal.bonus(sport, feat)
            if hit:
                # Baseline score below well-matched catalog sports + personal bonus
                raw_scores[sport] = -1.9 + bonus
                personal_hits[sport] = True

    # Softmax over all scored sports
    mx = max(raw_scores.values())
    exps = {k: math.exp(max(-30.0, v - mx)) for k, v in raw_scores.items()}
    z_sum = sum(exps.values()) or 1.0
    ranked = sorted(((k, exps[k] / z_sum) for k in raw_scores), key=lambda x: x[1], reverse=True)

    top3 = [
        {
            "sport": name,
            "confidence": round(prob, 2),
            "source": "personal" if personal_hits.get(name) else "model",
        }
        for name, prob in ranked[:3]
    ]
    top_sport, top_prob = ranked[0]
    conf_level = "high" if top_prob >= 0.45 else ("medium" if top_prob >= 0.25 else "low")
    reason = _explain(top_sport, feat, personal, personal_hits.get(top_sport, False))
    return {
        "sport": top_sport,
        "confidence": conf_level,
        "confidence_score": round(top_prob, 2),
        "candidates": top3,
        "reason": reason,
    }


def _explain(sport: str, feat: ActivityFeatures, personal: PersonalSportModel | None, personal_hit: bool) -> str:
    parts: list[str] = []
    if feat.run_frac >= 0.35 or feat.spm >= 135:
        parts.append(f"steady running cadence ({round(feat.spm)} spm)")
    elif feat.walk_frac >= 0.45 and feat.spm >= 60:
        parts.append(f"walking cadence ({round(feat.spm)} spm)")
    elif feat.temp_rise is not None and feat.temp_rise >= 0.8 and feat.accel < 0.05:
        parts.append(f"elevated HR with +{feat.temp_rise:.1f}°C skin temp rise and minimal motion")
    elif feat.hr_osc >= 4.5 and feat.peak_ratio >= 3.0:
        parts.append(f"intermittent bursts (HR swing {feat.hr_osc:.1f} bpm/m, peak-g {feat.peak_ratio:.1f}x)")
    elif feat.spm < 35 and feat.accel < 0.14:
        parts.append(f"low-step sustained effort (avg {round(feat.avg_hr)} bpm)")
    else:
        parts.append(f"avg {round(feat.avg_hr)} bpm, {round(feat.spm)} spm")

    if personal_hit and personal is not None and sport in personal.templates:
        tpl = personal.templates[sport]
        if tpl.strap_count:
            n = tpl.strap_count
            parts.append(f"like the {n} {sport} {'session' if n == 1 else 'sessions'} you labelled")
        else:
            n = tpl.count
            parts.append(f"matches your {sport} profile ({n} {'session' if n == 1 else 'sessions'})")
    return " · ".join(parts)


# --- SQLite persistence for confirm / relabel / merge / dismiss -------------------------------------------------

def activity_feedback_stamp(store: Store) -> tuple[int, float | None]:
    try:
        return store.db.execute("SELECT COUNT(*), MAX(updated_at) FROM activity_feedback").fetchone()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e).lower():
            return (0, None)
        raise


def load_activity_feedback(store: Store) -> dict[str, dict[str, Any]]:
    """Return workout_id -> feedback row dict."""
    try:
        rows = store.db.execute(
            "SELECT workout_id, status, label, notes, start_ts, end_ts, dow, hour, features, merged_into, updated_at "
            "FROM activity_feedback"
        ).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e).lower():
            return {}
        raise
    out: dict[str, dict[str, Any]] = {}
    for wid, status, label, notes, start_ts, end_ts, dow, hour, feat_json, merged_into, updated_at in rows:
        out[wid] = {
            "workout_id": wid,
            "status": status,
            "label": label,
            "notes": notes,
            "start_ts": start_ts,
            "end_ts": end_ts,
            "dow": dow,
            "hour": hour,
            "features": json.loads(feat_json) if feat_json else None,
            "merged_into": merged_into,
            "updated_at": updated_at,
        }
    return out


def restore_activity(store: Store, workout_id: str) -> dict[str, Any]:
    """Undo a dismissal so the workout is shown again.

    If the person had labelled it, it comes back confirmed with its label and features (so it keeps teaching the
    personal sport model); otherwise the dismissal is simply forgotten.
    """
    existing = load_activity_feedback(store).get(workout_id)
    if not existing or existing.get("status") != "dismissed":
        raise ValueError(f"{workout_id} is not a dismissed workout")
    try:
        labelled = store.db.execute(
            "SELECT label FROM workout_labels WHERE workout_id = ?", (workout_id,)
        ).fetchone()
    except sqlite3.OperationalError:
        labelled = None
    if labelled and labelled[0]:
        save_activity_feedback(store, workout_id, "confirmed", label=labelled[0])
        return {"workout_id": workout_id, "status": "restored", "label": labelled[0]}
    with store.db:
        store.db.execute(
            "DELETE FROM activity_feedback WHERE workout_id = ? AND status = 'dismissed'", (workout_id,)
        )
    return {"workout_id": workout_id, "status": "restored"}


def save_activity_feedback(
    store: Store,
    workout_id: str,
    status: str,
    *,
    label: str | None = None,
    notes: str | None = None,
    start_ts: int | None = None,
    end_ts: int | None = None,
    features: dict[str, Any] | None = None,
    merged_into: str | None = None,
) -> dict[str, Any]:
    """Persist confirm, relabel, dismiss, or merge feedback for a detected activity."""
    if status not in ("confirmed", "dismissed", "merged"):
        raise ValueError("status must be 'confirmed', 'dismissed', or 'merged'")
    existing = load_activity_feedback(store).get(workout_id) or {}
    eff_label = label.strip() if label is not None else existing.get("label")
    eff_notes = notes.strip() if notes is not None else existing.get("notes")
    eff_start = start_ts if start_ts is not None else existing.get("start_ts")
    eff_end = end_ts if end_ts is not None else existing.get("end_ts")
    eff_feat = features if features is not None else existing.get("features")
    dow = eff_feat.get("dow") if isinstance(eff_feat, dict) else existing.get("dow")
    hour = eff_feat.get("hour") if isinstance(eff_feat, dict) else existing.get("hour")
    now = time.time()
    with store.db:
        store.db.execute(
            "INSERT OR REPLACE INTO activity_feedback VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                workout_id,
                status,
                eff_label,
                eff_notes,
                eff_start,
                eff_end,
                dow,
                hour,
                json.dumps(eff_feat) if eff_feat is not None else None,
                merged_into,
                now,
            ),
        )
    return {
        "workout_id": workout_id,
        "status": status,
        "label": eff_label,
        "notes": eff_notes,
        "start_ts": eff_start,
        "end_ts": eff_end,
        "merged_into": merged_into,
    }


def merge_activities(
    store: Store,
    workout_ids: list[str],
    *,
    start_ts: int,
    end_ts: int,
    label: str | None = None,
    features: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge two or more strap workout IDs into a single confirmed span."""
    if len(workout_ids) < 2:
        raise ValueError("merge requires at least two workout IDs")
    primary = min(workout_ids)
    res = save_activity_feedback(
        store,
        primary,
        "confirmed",
        label=label,
        start_ts=start_ts,
        end_ts=end_ts,
        features=features,
    )
    for wid in workout_ids:
        if wid != primary:
            save_activity_feedback(store, wid, "merged", merged_into=primary)
    return res
