""""Your normal": each day's metrics against the same person's recent days.

These are observations about your own data, not a medical diagnosis.

Method, for every metric and day:

* Baseline: the median of that metric over the previous 28 calendar days. The day being scored and anything after it
  are never included. Nothing is reported until 14 of those days have a value.
* Spread: 1.4826 x the median absolute deviation (MAD), which equals the standard deviation for normally distributed
  data but is barely moved by a few odd days (Leys et al. 2013, J Exp Soc Psychol 49:764, doi:10.1016/j.jesp.2013.03.013).
  Each metric has a floor on the spread, so that a very steady history doesn't make a trivial change look extreme.
* z = (value - baseline) / spread. A metric is "unusual" when |z| >= 2.
* HRV is compared on a log scale, as is usual for RMSSD (Plews et al. 2013, Sports Med 43:773,
  doi:10.1007/s40279-013-0071-8). Sleep start is compared as a time on a 24-hour clock, so 23:50 and 00:10 are
  20 minutes apart.
* Days from the strap and days from a WHOOP export have separate baselines. The two measure differently (WHOOP's
  resting heart rate reads about 4-5 bpm higher), so a day is only compared with days from the same source.

One combined rule, "body strain": on the same night, skin temperature is raised (z >= 1.5) and so is resting heart
rate (z >= 1.5), or HRV is lowered (z <= -1.5), or both. Temperature is required because resting heart rate and HRV
come from the same heartbeats and often move together, so those two alone are not two separate pieces of evidence.
Wearable studies of infection report this direction of change:

* heart rate up and HRV down: Natarajan et al. 2020, npj Digit Med 3:156, doi:10.1038/s41746-020-00363-7
* raised resting heart rate before symptoms: Mishra et al. 2020, Nat Biomed Eng 4:1208, doi:10.1038/s41551-020-00640-6
* raised peripheral temperature with fever: Smarr et al. 2020, Sci Rep 10:21640, doi:10.1038/s41598-020-78355-6
* temperature improves detection alongside heart rate and HRV: Mason et al. 2022, Sci Rep 12:3463,
  doi:10.1038/s41598-022-07314-0

The same studies' signals also follow other things: Alavi et al. 2022 (Nat Med 28:175, doi:10.1038/s41591-021-01593-2)
saw alerts after stress, alcohol and travel. The thresholds, window and floors here are simple choices made for
Offbeat, not taken from those papers, and have not been validated against illness records.
"""
from __future__ import annotations

import datetime as dt
import math
import statistics
from dataclasses import dataclass

from .metrics import Day
from .whoop_export import cycle_to_day

WINDOW_DAYS = 28
MIN_DAYS = 14
UNUSUAL_Z = 2.0
SIGNAL_Z = 1.5  # lower than UNUSUAL_Z because body strain needs two signals at once
MIN_COVERAGE_H = 18.0  # strain and steps add up over a day, so a partly recorded strap day isn't comparable
MAD_TO_SD = 1.4826


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    unit: str
    floor: float  # smallest spread used, in `unit` (for HRV: natural-log units, 0.08 is about 8 %)
    digits: int = 1
    scale: str = "linear"  # "linear", "log" or "clock"
    whole_day: bool = False  # a running total, only comparable once the day is complete


METRICS = (
    Metric("hrv_ms", "HRV", "ms", 0.08, scale="log"),
    Metric("resting_hr", "Resting heart rate", "bpm", 1.5),
    Metric("skin_temp_c", "Skin temperature", "°C", 0.2, digits=2),
    Metric("spo2_pct", "SpO₂", "%", 1.0),
    Metric("respiratory_rate", "Respiratory rate", "rpm", 0.5),
    Metric("asleep_h", "Sleep duration", "h", 0.5, digits=2),
    Metric("sleep_start", "Sleep start", "min", 30.0, scale="clock"),  # values are "HH:MM", differences are minutes
    Metric("strain", "Strain", "", 1.5, whole_day=True),
    Metric("steps", "Steps", "steps", 1500.0, digits=0, whole_day=True),
)
BY_KEY = {m.key: m for m in METRICS}

# metric -> the direction that counts toward body strain; the first is required, plus at least one of the others
BODY_STRAIN_SIGNALS = (("skin_temp_c", 1), ("resting_hr", 1), ("hrv_ms", -1))
BODY_STRAIN_CONTEXT = ("This pattern can come before an illness, and also follows alcohol, hard training, short sleep, "
                       "heat or travel. It is not a diagnosis.")


def respiratory_rates(store) -> dict[str, float]:
    """Respiratory rate by date from the imported WHOOP export (the strap's records don't give one)."""
    best: dict[str, tuple[float, str]] = {}
    for row in store.whoop_rows("cycles"):
        day = cycle_to_day(row)
        # the same cycle per date that whoop_days() picks: the one with the most sleep
        if day and (day.date not in best or (day.asleep_h or 0) > best[day.date][0]):
            best[day.date] = (day.asleep_h or 0, row.get("Respiratory rate (rpm)") or "")
    out = {}
    for date, (_, text) in best.items():
        try:
            out[date] = float(text)
        except ValueError:
            pass
    return out


def _words(m: Metric, above: bool) -> str:
    pair = {"sleep_start": ("later", "earlier"), "asleep_h": ("longer", "shorter")}.get(m.key, ("higher", "lower"))
    return f"{pair[0] if above else pair[1]} than your normal"


def _values(day: Day, resp: dict[str, float], today: str) -> dict[str, float]:
    """The day's comparable numbers; HRV in ms, sleep start in minutes after midnight."""
    row = day.row()
    if day.source == "whoop":
        row["respiratory_rate"] = resp.get(day.date)
    partial = day.date >= today or (day.source == "strap" and (day.coverage_h or 0) < MIN_COVERAGE_H)
    out = {}
    for m in METRICS:
        v = row.get(m.key)
        if v is None or (m.whole_day and partial) or (m.scale == "log" and v <= 0):
            continue
        if m.scale == "clock":
            v = int(v[:2]) * 60 + int(v[3:5])
        out[m.key] = float(v)
    return out


def _wrap(minutes: float) -> float:
    """A clock difference as -720..720 minutes."""
    return (minutes + 720) % 1440 - 720


def _compare(m: Metric, value: float, history: list[float]) -> tuple[float, float, float]:
    """(baseline, value - baseline, z) with baseline and difference in the metric's unit."""
    if m.scale == "clock":
        angles = [h / 1440 * math.tau for h in history]
        mean = math.atan2(sum(map(math.sin, angles)), sum(map(math.cos, angles))) / math.tau * 1440
        xs, x = [_wrap(h - mean) for h in history], _wrap(value - mean)
    elif m.scale == "log":
        xs, x = [math.log(h) for h in history], math.log(value)
    else:
        xs, x = history, value
    center = statistics.median(xs)
    spread = max(MAD_TO_SD * statistics.median([abs(h - center) for h in xs]), m.floor)
    diff = _wrap(x - center) if m.scale == "clock" else x - center
    z = diff / spread
    if m.scale == "clock":
        return (mean + center) % 1440, diff, z
    if m.scale == "log":
        return math.exp(center), value - math.exp(center), z
    return center, diff, z


def _show(m: Metric, v: float):
    if m.scale == "clock":
        t = round(v) % 1440
        return f"{t // 60:02d}:{t % 60:02d}"
    return round(v) if m.digits == 0 else round(v, m.digits)


def _body_strain(metrics: dict[str, dict]) -> list[dict]:
    hit = [(key, sign) for key, sign in BODY_STRAIN_SIGNALS
           if (z := metrics.get(key, {}).get("z")) is not None and z * sign >= SIGNAL_Z]
    if len(hit) < 2 or hit[0] != BODY_STRAIN_SIGNALS[0]:
        return []
    short = {"skin_temp_c": "skin temperature", "resting_hr": "resting heart rate", "hrv_ms": "HRV"}
    names = [f"{short[k]} {'higher' if s > 0 else 'lower'}" for k, s in hit]
    seen = ", ".join(names[:-1]) + f" and {names[-1]}"
    seen = seen[0].upper() + seen[1:]
    return [{"id": "body_strain", "signals": [k for k, _ in hit],
             "text": f"{seen} than your normal. {BODY_STRAIN_CONTEXT}"}]


def assess(days: list[Day], resp: dict[str, float] | None = None, today: dt.date | None = None) -> list[dict]:
    """Compare each day with the days before it. Returns one JSON-ready dict per input day, in the same order.

    Pass up to WINDOW_DAYS extra days before the ones you want to show, or the earliest ones will lack history.
    `resp` is respiratory_rates(store); `today` is the unfinished day, which gets no strain or steps comparison."""
    today_iso = (today or dt.date.today()).isoformat()
    values = [_values(d, resp or {}, today_iso) for d in days]
    ordinals = [dt.date.fromisoformat(d.date).toordinal() for d in days]
    out = []
    for day, mine, when in zip(days, values, ordinals):
        past = [v for d, v, t in zip(days, values, ordinals)
                if d.source == day.source and 0 < when - t <= WINDOW_DAYS]
        metrics = {}
        for key, value in mine.items():
            m = BY_KEY[key]
            history = [v[key] for v in past if key in v]
            entry = {"value": _show(m, value), "n": len(history), "baseline": None, "delta": None, "z": None,
                     "direction": None, "unusual": False, "note": None}
            if len(history) >= MIN_DAYS:
                baseline, diff, z = _compare(m, value, history)
                z = round(z, 2)
                entry.update(baseline=_show(m, baseline), delta=round(diff, m.digits or None), z=z,
                             direction="above" if z > 0 else "below" if z < 0 else "same",
                             unusual=abs(z) >= UNUSUAL_Z)
                if entry["unusual"]:
                    entry["note"] = _words(m, z > 0)
            metrics[key] = entry
        out.append({"date": day.date, "source": day.source, "metrics": metrics, "flags": _body_strain(metrics)})
    return out


def payload(normals: list[dict], demo: bool = False) -> dict:
    """The body of /api/normals."""
    return {"demo": demo, "window_days": WINDOW_DAYS, "min_days": MIN_DAYS, "unusual_z": UNUSUAL_Z,
            "signal_z": SIGNAL_Z, "disclaimer": "Observations about your own data, not a medical diagnosis.",
            "metrics": {m.key: {"label": m.label, "unit": m.unit} for m in METRICS}, "days": normals}


# --- `offbeat report` ------------------------------------------------------------------------------------------

def marker(normal: dict, key: str) -> str:
    """One character to print after a value: an arrow if it is unusual, otherwise a space."""
    entry = normal["metrics"].get(key)
    if not entry or not entry["unusual"]:
        return " "
    return "↑" if entry["z"] > 0 else "↓"


def report_notes(normals: list[dict], shown: tuple[str, ...]) -> list[str]:
    """Lines under the report table. `shown` is the metrics that have their own column."""
    lines = [f"↑ ↓ unusually high or low (sleep start: late or early) against the previous {WINDOW_DAYS} days "
             "from the same source."]
    if not any(e["z"] is not None for n in normals for e in n["metrics"].values()):
        lines.append(f"Nothing to compare yet: needs {MIN_DAYS} earlier days from the same source.")
    for n in normals:
        for key, e in n["metrics"].items():
            if e["unusual"] and key not in shown:
                lines.append(f"{n['date']}  {BY_KEY[key].label} {e['note']}.")
    flagged = [(n["date"], f) for n in normals for f in n["flags"]]
    if flagged:
        lines.append("! body strain:")
        lines += [f"  {date}  {f['text'].removesuffix(' ' + BODY_STRAIN_CONTEXT)}" for date, f in flagged]
        lines.append(f"  {BODY_STRAIN_CONTEXT}")
    return lines
