""""Your normal": personal rolling baselines and unusual-day flags for every daily metric.

Method
------
For each metric on day t, the personal baseline uses only prior days in [t - window, t - 1]
(default window = 28 calendar days; at least min_days = 7 observations required before reporting):

1. Rolling median and MAD (median absolute deviation from the median), scaled by 1.4826 = 1 / Phi^-1(0.75)
   so it matches one standard deviation under a normal distribution while resisting single-day outliers
   (Hampel, 1974; Iglewicz & Hoaglin, 1993). A small per-metric minimum scale floor avoids division by zero
   on constant or integer-quantized series (such as strap SpO2).
2. Mixed sources: WHOOP's exported resting heart rate reads ~4.6 bpm higher than Offbeat's strap estimate
   (STRAP_RHR_OFFSET in metrics.py). Prior days from the other source are shifted onto the scored day's
   resting-HR scale before taking median and MAD, so baselines carry smoothly across an export-to-strap handover.
3. Flags (worded strictly as plain-language observations against the user's normal, never a medical diagnosis):
   - "unusual": |z| >= 2.0 on an individual metric.
   - "body_strain": overnight thermal/respiratory and autonomic signals shifting together — elevated skin
     temperature (z >= 1.5) combined with elevated resting HR (z >= 1.5), depressed HRV (z <= -1.5), and/or
     elevated respiratory rate (z >= 1.5); or, when skin temperature is unavailable on older imported rows,
     elevated respiratory rate (z >= 1.5) combined with elevated resting HR or depressed HRV.

References
----------
- Iglewicz, B. & Hoaglin, D. C. (1993). How to Detect and Handle Outliers. ASQC Basic References in Quality Control, 16.
- Mishra, T. et al. (2020). Pre-symptomatic detection of COVID-19 from smartwatch data.
  Nature Biomedical Engineering, 4, 1208-1220. https://doi.org/10.1038/s41551-020-00640-6
- Miller, D. J. et al. (2020). Analyzing changes in respiratory rate to predict the risk of COVID-19 infection.
  PLOS ONE, 15(12), e0243693. https://doi.org/10.1371/journal.pone.0243693
- Mason, A. E. et al. (2022). Detection of COVID-19 using multimodal data from a wearable device: results from
  the first TemPredict Study. Scientific Reports, 12, 3463. https://doi.org/10.1038/s41598-022-07314-0
"""
from __future__ import annotations

import bisect
import datetime as dt
import statistics
from dataclasses import dataclass

from .metrics import STRAP_RHR_OFFSET, Day, compute_days
from .store import Store

WINDOW_DAYS = 28
MIN_DAYS = 7
MAD_SCALE = 1.4826  # 1 / Phi^-1(0.75), normal-consistent scale factor for MAD
UNUSUAL_Z = 2.0
BODY_STRAIN_Z = 1.5

METRICS: tuple[str, ...] = (
    "hrv_ms",
    "resting_hr",
    "skin_temp_c",
    "spo2_pct",
    "asleep_h",
    "sleep_start",
    "strain",
    "steps",
    "respiratory_rate",
)

# metric -> (plain-language label, positive-z comparator, negative-z comparator, minimum scale floor)
_SPECS: dict[str, tuple[str, str, str, float]] = {
    "hrv_ms": ("HRV", "higher", "lower", 1.0),
    "resting_hr": ("Resting HR", "higher", "lower", 0.5),
    "skin_temp_c": ("Skin temperature", "higher", "lower", 0.05),
    "spo2_pct": ("SpO2", "higher", "lower", 0.75),
    "asleep_h": ("Sleep duration", "longer", "shorter", 0.15),
    "sleep_start": ("Sleep start", "later", "earlier", 10.0),
    "strain": ("Strain", "higher", "lower", 0.5),
    "steps": ("Steps", "higher", "lower", 250.0),
    "respiratory_rate": ("Respiratory rate", "higher", "lower", 0.25),
}


@dataclass
class MetricNormal:
    value: float | int | None = None
    median: float | None = None
    mad: float | None = None
    z: float | None = None
    direction: str | None = None  # "above", "below", or "normal"
    n: int = 0
    unusual: bool = False
    value_hhmm: str | None = None
    median_hhmm: str | None = None

    def row(self) -> dict:
        out = {
            "value": self.value,
            "median": self.median,
            "mad": self.mad,
            "z": self.z,
            "direction": self.direction,
            "n": self.n,
            "unusual": self.unusual,
        }
        if self.value_hhmm is not None or self.median_hhmm is not None:
            out["value_hhmm"] = self.value_hhmm
            out["median_hhmm"] = self.median_hhmm
        return out


@dataclass
class Flag:
    kind: str  # "body_strain" or "unusual"
    metrics: list[str]
    message: str

    def row(self) -> dict:
        return {"kind": self.kind, "metrics": list(self.metrics), "message": self.message}


@dataclass
class DayNormal:
    date: str
    source: str | None
    metrics: dict[str, MetricNormal]
    flags: list[Flag]

    def row(self) -> dict:
        return {
            "date": self.date,
            "source": self.source,
            "metrics": {k: v.row() for k, v in self.metrics.items()},
            "flags": [f.row() for f in self.flags],
        }


def _parse_sleep_start(hhmm: str | None) -> float | None:
    """Minutes relative to midnight in [-720, 720), using noon as the wraparound pivot (23:30 -> -30, 00:30 -> +30)."""
    if not hhmm or ":" not in hhmm:
        return None
    parts = hhmm.split(":")
    if len(parts) != 2:
        return None
    try:
        h, m = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if not (0 <= h < 24 and 0 <= m < 60):
        return None
    return float((h * 60 + m + 720) % 1440 - 720)


def _format_sleep_start(mins_from_midnight: float | None) -> str | None:
    if mins_from_midnight is None:
        return None
    total = round(mins_from_midnight) % 1440
    return f"{total // 60:02d}:{total % 60:02d}"


def _adjust_rhr(val: float, from_source: str | None, to_source: str | None) -> float:
    """Align resting HR onto `to_source`'s scale across the ~4.6 bpm WHOOP-vs-strap offset."""
    if from_source == "whoop" and to_source == "strap":
        return val - STRAP_RHR_OFFSET
    if from_source == "strap" and to_source == "whoop":
        return val + STRAP_RHR_OFFSET
    return val


def whoop_respiratory_rates(store: Store) -> dict[str, float]:
    """Nightly respiratory rate (rpm) by wake ISO date from imported WHOOP export cycles."""
    best: dict[str, tuple[float, float]] = {}
    for row in store.whoop_rows("cycles"):
        wake = row.get("Wake onset") or ""
        date = (wake or row.get("Cycle start time") or "")[:10]
        if len(date) != 10:
            continue
        raw = row.get("Respiratory rate (rpm)")
        try:
            rpm = float(raw) if raw not in (None, "") else None
        except ValueError:
            rpm = None
        if rpm is None:
            continue
        try:
            asleep = float(row.get("Asleep duration (min)") or 0)
        except ValueError:
            asleep = 0.0
        prev = best.get(date)
        if prev is None or asleep > prev[0]:
            best[date] = (asleep, round(rpm, 2))
    return {date: rpm for date, (_, rpm) in best.items()}


def _extract_value(day: Day, metric: str, resp_rates: dict[str, float],
                   target_source: str | None = None) -> float | int | None:
    if metric == "sleep_start":
        return _parse_sleep_start(day.sleep_start)
    if metric == "respiratory_rate":
        return resp_rates.get(day.date) if day.source != "strap" else None
    val = getattr(day, metric)
    if val is None:
        return None
    if metric == "resting_hr" and target_source is not None:
        return _adjust_rhr(float(val), day.source, target_source)
    return val if metric == "steps" else float(val)


def _join_labels(items: list[str]) -> str:
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _body_strain_flag(metrics: dict[str, MetricNormal]) -> Flag | None:
    """Combined thermal/respiratory + autonomic shift flag (Mason et al., 2022; Mishra et al., 2020; Miller et al., 2020)."""
    z_temp = metrics["skin_temp_c"].z
    z_rhr = metrics["resting_hr"].z
    z_hrv = metrics["hrv_ms"].z
    z_resp = metrics["respiratory_rate"].z

    temp_high = z_temp is not None and z_temp >= BODY_STRAIN_Z
    rhr_high = z_rhr is not None and z_rhr >= BODY_STRAIN_Z
    hrv_low = z_hrv is not None and z_hrv <= -BODY_STRAIN_Z
    resp_high = z_resp is not None and z_resp >= BODY_STRAIN_Z

    if temp_high and (rhr_high or hrv_low or resp_high):
        pass
    elif z_temp is None and resp_high and (rhr_high or hrv_low):
        pass
    else:
        return None

    involved: list[str] = []
    higher_names: list[str] = []
    if temp_high:
        involved.append("skin_temp_c")
        higher_names.append("skin temperature")
    if rhr_high:
        involved.append("resting_hr")
        higher_names.append("resting HR")
    if resp_high:
        involved.append("respiratory_rate")
        higher_names.append("respiratory rate")

    clauses: list[str] = []
    if higher_names:
        verb = "are" if len(higher_names) > 1 else "is"
        clauses.append(f"{_join_labels(higher_names)} {verb} higher than your normal")
    if hrv_low:
        involved.append("hrv_ms")
        clauses.append("HRV is lower than your normal")

    lead = " and ".join(clauses)
    lead = lead[0].upper() + lead[1:]
    msg = f"{lead} (a pattern often seen when your body is under extra strain; not a medical diagnosis)."
    return Flag(kind="body_strain", metrics=involved, message=msg)


def _score_metric(metric: str, val: float | int | None, history: list[float], min_days: int,
                  raw_sleep_start: str | None = None) -> MetricNormal:
    n = len(history)
    is_sleep_start = metric == "sleep_start"
    val_hhmm = raw_sleep_start if is_sleep_start and val is not None else None
    if n < min_days:
        return MetricNormal(value=val, n=n, value_hhmm=val_hhmm)

    med = float(statistics.median(history))
    mad = float(statistics.median(abs(x - med) for x in history))
    med_hhmm = _format_sleep_start(med) if is_sleep_start else None

    if val is None:
        return MetricNormal(
            value=None,
            median=round(med, 2),
            mad=round(mad, 3),
            n=n,
            median_hhmm=med_hhmm,
        )

    min_scale = _SPECS[metric][3]
    scale = max(MAD_SCALE * mad, min_scale)
    z = round((float(val) - med) / scale, 2)
    if z > 0:
        direction = "above"
    elif z < 0:
        direction = "below"
    else:
        direction = "normal"
    unusual = abs(z) >= UNUSUAL_Z
    return MetricNormal(
        value=val,
        median=round(med, 2),
        mad=round(mad, 3),
        z=z,
        direction=direction,
        n=n,
        unusual=unusual,
        value_hhmm=val_hhmm,
        median_hhmm=med_hhmm,
    )


def compute_baselines(days: list[Day], *, window: int = WINDOW_DAYS, min_days: int = MIN_DAYS,
                      resp_rates: dict[str, float] | None = None) -> list[DayNormal]:
    """Per-day rolling baselines, robust z-scores and unusual-day flags from a list of Days.

    Only days strictly earlier than each scored day (within `window` calendar days) contribute to its baseline.
    """
    if window < 1:
        raise ValueError("window must be at least 1 day")
    if min_days < 1:
        raise ValueError("min_days must be at least 1")

    resp = resp_rates or {}
    dated = sorted(((dt.date.fromisoformat(d.date), idx, d) for idx, d in enumerate(days)), key=lambda x: (x[0], x[1]))
    sorted_dates = [x[0] for x in dated]

    out: list[DayNormal] = []
    for d in days:
        d_date = dt.date.fromisoformat(d.date)
        lo = bisect.bisect_left(sorted_dates, d_date - dt.timedelta(days=window))
        hi = bisect.bisect_left(sorted_dates, d_date)
        prior_days = [dated[k][2] for k in range(lo, hi)]

        target_source = d.source
        if target_source is None and prior_days:
            target_source = next((p.source for p in reversed(prior_days) if p.source is not None), None)

        day_metrics: dict[str, MetricNormal] = {}
        for m in METRICS:
            val = _extract_value(d, m, resp)
            rhr_target = target_source if m == "resting_hr" else None
            hist = [float(pv) for p in prior_days if (pv := _extract_value(p, m, resp, rhr_target)) is not None]
            day_metrics[m] = _score_metric(m, val, hist, min_days, raw_sleep_start=d.sleep_start)

        flags: list[Flag] = []
        strain_flag = _body_strain_flag(day_metrics)
        if strain_flag is not None:
            flags.append(strain_flag)
        for m in METRICS:
            mn = day_metrics[m]
            if mn.unusual and mn.z is not None:
                label, above_word, below_word, _ = _SPECS[m]
                word = above_word if mn.z > 0 else below_word
                flags.append(Flag(kind="unusual", metrics=[m], message=f"{label} {word} than your normal"))

        out.append(DayNormal(date=d.date, source=d.source, metrics=day_metrics, flags=flags))
    return out


def compute_normals(store: Store, days: int, *, window: int = WINDOW_DAYS, min_days: int = MIN_DAYS,
                    tz=None, today: dt.date | None = None) -> list[DayNormal]:
    """Baselines for the last `days` days from `store`, fetching `window` earlier days so the first day is warm."""
    if days <= 0:
        return []
    all_days = compute_days(store, days + window, tz=tz, today=today)
    resp = whoop_respiratory_rates(store)
    return compute_baselines(all_days, window=window, min_days=min_days, resp_rates=resp)[-days:]


def format_report_cell(col: str, val, normal: DayNormal | None) -> str:
    """Format a table cell in `offbeat report`, adding ↑/↓ when the metric is unusual vs the user's normal."""
    if val is None:
        return "-"
    text = str(val)
    if normal is None:
        return text
    mn = normal.metrics.get(col)
    if mn is not None and mn.unusual and mn.z is not None:
        return f"{text}{'↑' if mn.z > 0 else '↓'}"
    return text


def format_report_notes(normals: list[DayNormal]) -> list[str]:
    """Compact footer lines explaining markers and any multi-signal or respiratory-rate flags in `offbeat report`."""
    has_any_baseline = any(mn.median is not None for n in normals for mn in n.metrics.values())
    if not has_any_baseline:
        return []

    has_any_flag = any(n.flags for n in normals)
    if not has_any_flag:
        return ["", f"All metrics within your prior {WINDOW_DAYS}-day normal (↑/↓ marks |z| >= {UNUSUAL_Z:g})."]

    lines = ["", f"↑/↓ = unusual vs your prior {WINDOW_DAYS}-day normal (|z| >= {UNUSUAL_Z:g}, after {MIN_DAYS}+ days of history)."]
    for n in normals:
        for f in n.flags:
            if f.kind == "body_strain":
                lines.append(f"! {n.date}: {f.message}")
            elif f.kind == "unusual" and f.metrics == ["respiratory_rate"]:
                mn = n.metrics["respiratory_rate"]
                arrow = "↑" if (mn.z or 0) > 0 else "↓"
                lines.append(f"  {n.date}: {f.message} ({mn.value} rpm{arrow}, normal {mn.median} rpm)")
    return lines
