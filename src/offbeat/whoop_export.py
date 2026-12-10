"""Import the data export WHOOP emails you (my_whoop_data_*.zip) into the local database.

The export holds WHOOP's own scores, one row per physiological cycle, plus sleeps, workouts and journal answers.
All times in it are local wall-clock times in the cycle's time zone (the "Cycle timezone" column), so dates are
taken straight from the text, with no time-zone conversion.
"""
from __future__ import annotations

import csv
import io
import math
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

# file name -> (kind stored in the database, columns that make a row unique)
FILES = {
    "physiological_cycles.csv": ("cycles", ("Cycle start time",)),
    "sleeps.csv": ("sleeps", ("Sleep onset", "Cycle start time")),
    "workouts.csv": ("workouts", ("Workout start time", "Activity name")),
    "journal_entries.csv": ("journal", ("Cycle start time", "Question text")),
}
REQUIRED = {"physiological_cycles.csv": {"Cycle start time", "Recovery score %", "Heart rate variability (ms)"}}


MAX_UNZIPPED = 300 * 1024 * 1024  # cumulative uncompressed CSV limit (guards against zip bombs)
_READ_CHUNK = 64 * 1024


class ExportError(ValueError):
    pass


class ExportSizeError(ExportError):
    """Raised when an export exceeds the uncompressed byte cap."""
    pass


@dataclass
class ImportResult:
    counts: dict[str, int] = field(default_factory=dict)
    first: str | None = None
    last: str | None = None


def _read_bounded(stream, remaining: int, limit: int) -> bytes:
    """Read a zip entry in chunks, aborting if actual decompressed bytes exceed `remaining`."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = stream.read(min(_READ_CHUNK, remaining - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > remaining:
            raise ExportSizeError(
                f"The export unpacks to more than {limit // 1024 // 1024} MB, "
                "which is far more than a WHOOP export holds."
            )
        chunks.append(chunk)
    return b"".join(chunks)


def read_export(path: str | Path, *, max_unzipped: int | None = None) -> dict[str, list[dict[str, str]]]:
    """Rows of each known CSV in a WHOOP export, from the .zip or an unzipped folder."""
    path = Path(path).expanduser()
    limit = MAX_UNZIPPED if max_unzipped is None else max_unzipped
    texts: dict[str, str] = {}
    if path.is_dir():
        remaining = limit
        for name in FILES:
            hits = sorted(path.rglob(name))
            if hits:
                with hits[0].open("rb") as f:
                    raw = _read_bounded(f, remaining, limit)
                remaining -= len(raw)
                texts[name] = raw.decode("utf-8-sig")
    elif zipfile.is_zipfile(path):
        remaining = limit
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                name = Path(info.filename).name
                if name in FILES and not info.is_dir():
                    with z.open(info) as f:
                        raw = _read_bounded(f, remaining, limit)
                    remaining -= len(raw)
                    texts[name] = raw.decode("utf-8-sig")
    else:
        raise ExportError(f"{path} is not a WHOOP export (expected the .zip WHOOP sent, or its unzipped folder)")
    if "physiological_cycles.csv" not in texts:
        raise ExportError(f"{path} has no physiological_cycles.csv, so it doesn't look like a WHOOP data export")

    out = {}
    for name, text in texts.items():
        rows = list(csv.DictReader(io.StringIO(text)))
        missing = REQUIRED.get(name, set()) - set(rows[0] if rows else ())
        if rows and missing:
            raise ExportError(f"{name} is missing columns {sorted(missing)}; the export format may have changed")
        out[name] = rows
    return out


def row_key(name: str, row: dict[str, str]) -> str:
    return "|".join(row.get(c, "") for c in FILES[name][1])


def import_export(store, path: str | Path, *, max_unzipped: int | None = None) -> ImportResult:
    data = read_export(path, max_unzipped=max_unzipped)
    result = ImportResult()
    for name, rows in data.items():
        kind = FILES[name][0]
        result.counts[kind] = store.save_whoop_rows(kind, [(row_key(name, r), r) for r in rows])
    starts = sorted(r["Cycle start time"][:10] for r in data["physiological_cycles.csv"] if r.get("Cycle start time"))
    if starts:
        result.first, result.last = starts[0], starts[-1]
    return result


# --- turning cycles into days --------------------------------------------------------------------------------

def _num(v: str | None) -> float | None:
    try:
        if v in (None, ""):
            return None
        val = float(v)
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def _int(v: str | None) -> int | None:
    n = _num(v)
    return None if n is None else round(n)


def cycle_to_day(row: dict[str, str]):
    """One WHOOP cycle as a Day. The day is the date you woke up, matching how offbeat dates strap nights."""
    from .metrics import Day

    wake, onset = row.get("Wake onset") or "", row.get("Sleep onset") or ""
    date = (wake or row.get("Cycle start time") or "")[:10]
    if len(date) != 10:
        return None
    asleep = _num(row.get("Asleep duration (min)"))
    need = _num(row.get("Sleep need (min)"))
    recovery = _num(row.get("Recovery score %"))
    wake_min = _num(row.get("Awake duration (min)"))
    light_min = _num(row.get("Light sleep duration (min)"))
    deep_min = _num(row.get("Deep (SWS) duration (min)"))
    rem_min = _num(row.get("REM duration (min)"))
    has_stages = any(v is not None for v in (wake_min, light_min, deep_min, rem_min))
    return Day(
        date=date,
        sleep_start=onset[11:16] or None,
        sleep_end=wake[11:16] or None,
        asleep_h=round(asleep / 60, 2) if asleep is not None else None,
        hrv_ms=_num(row.get("Heart rate variability (ms)")),
        resting_hr=_num(row.get("Resting heart rate (bpm)")),
        skin_temp_c=_num(row.get("Skin temp (celsius)")),
        spo2_pct=_num(row.get("Blood oxygen %")),
        sleep_need_h=round(need / 60, 2) if need is not None else None,
        sleep_perf=_num(row.get("Sleep performance %")),
        recovery=recovery,
        strain=_num(row.get("Day Strain")),
        max_hr=_int(row.get("Max HR (bpm)")),
        source="whoop",
        recovery_model="whoop" if recovery is not None else None,
        wake_min=wake_min,
        light_min=light_min,
        deep_min=deep_min,
        rem_min=rem_min,
        stages_model="whoop" if has_stages else None,
    )


def whoop_days(store) -> dict[str, "Day"]:  # noqa: F821
    """Imported days by ISO date. If two cycles end on the same date, the one with more sleep wins."""
    out = {}
    for row in store.whoop_rows("cycles"):
        day = cycle_to_day(row)
        if day is None:
            continue
        prev = out.get(day.date)
        if prev is None or (day.asleep_h or 0) > (prev.asleep_h or 0):
            out[day.date] = day
    return out
