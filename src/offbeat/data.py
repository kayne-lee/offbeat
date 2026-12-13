"""Read access to the local database for agents: what's in it, one day in detail, export records, and SQL.

Nothing here creates a database or changes the data in one.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
import statistics
import time
from pathlib import Path

from .jsonout import timestamp
from .metrics import compute_days, day_minute_series
from .sleep_stages import personal_priors_from_store
from .store import Store

BASELINE_DAYS = 14
BASELINE_KEYS = ("asleep_h", "sleep_perf", "hrv_ms", "resting_hr", "recovery", "strain", "skin_temp_c")
# whoop_export kind -> the column that dates a row
RECORD_DATE = {"cycles": "Cycle start time", "sleeps": "Sleep onset", "workouts": "Workout start time",
               "journal": "Cycle start time"}
MAX_QUERY_ROWS = 1000
MAX_QUERY_CHARS = 60_000
QUERY_SECONDS = 10.0


def connect_readonly(path: str | Path) -> sqlite3.Connection:
    con = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=15.0)
    try:
        con.execute("PRAGMA busy_timeout=15000")
    except BaseException:
        con.close()
        raise
    return con


def database_info(path: str | Path) -> dict:
    """Where the database is, how much is in it, and when it was last synced. Raises sqlite3.Error if unreadable."""
    path = Path(path)
    counts = dict.fromkeys(("biometric_records", "raw_frames", "syncs", "whoop_cycles", "whoop_sleeps",
                            "whoop_workouts", "whoop_journal"), 0)
    info = {"path": str(path), "exists": path.is_file(), "last_sync": None, "data_start": None, "data_end": None,
            "counts": counts}
    if not info["exists"]:
        return info
    con = connect_readonly(path)
    try:
        tables = {n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for table, key in (("biometrics", "biometric_records"), ("frames", "raw_frames"), ("syncs", "syncs")):
            if table in tables:
                counts[key] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if "whoop_export" in tables:
            for kind, n in con.execute("SELECT kind, COUNT(*) FROM whoop_export GROUP BY kind"):
                counts[f"whoop_{kind}"] = n
        if "biometrics" in tables:
            lo, hi = con.execute("SELECT MIN(unix_s), MAX(unix_s) FROM biometrics").fetchone()
            info["data_start"], info["data_end"] = timestamp(lo), timestamp(hi)
        if "syncs" in tables:
            info["last_sync"] = timestamp(con.execute("SELECT MAX(ended_at) FROM syncs").fetchone()[0])
    finally:
        con.close()
    return info


def days(db: str | Path, count: int, today: dt.date | None = None) -> list[dict]:
    """Daily metrics, oldest first. Empty when there is no database yet."""
    if not Path(db).is_file():
        return []
    with Store(db, readonly=True) as store:
        return [d.row() for d in compute_days(store, count, today=today)]


def records(db: str | Path, kind: str, start: str | None = None, end: str | None = None, limit: int = 50) -> dict:
    """Rows of an imported WHOOP export, dated between start and end (inclusive), newest `limit` of them."""
    if kind not in RECORD_DATE:
        raise ValueError(f"kind must be one of {', '.join(RECORD_DATE)}")
    for value in (start, end):
        if value:
            dt.date.fromisoformat(value)
    rows: list[dict] = []
    if Path(db).is_file():
        with Store(db, readonly=True) as store:
            rows = store.whoop_rows(kind)
    column = RECORD_DATE[kind]
    rows = sorted((r for r in rows
                   if (not start or (r.get(column) or "")[:10] >= start)
                   and (not end or (r.get(column) or "9999")[:10] <= end)),
                  key=lambda r: r.get(column) or "")
    return {"kind": kind, "matched": len(rows), "records": rows[-max(1, limit):]}


def day_detail(db: str | Path, date: str, step_minutes: int = 1) -> dict:
    """One day: its metrics, the average of the days before it, heart rate through the night and day, and the
    workouts and journal answers around it from an imported export."""
    day = dt.date.fromisoformat(date)
    rows = days(db, BASELINE_DAYS + 1, today=day)
    previous = [r for r in rows[:-1] if r["source"]]
    baseline: dict = {"days_with_data": len(previous)}
    for key in BASELINE_KEYS:
        values = [r[key] for r in previous if r[key] is not None]
        baseline[key] = round(statistics.mean(values), 2) if values else None

    minutes: list[dict] = []
    if Path(db).is_file():
        tz = dt.datetime.now().astimezone().tzinfo
        start = int(dt.datetime.combine(day - dt.timedelta(days=1), dt.time(20), tz).timestamp())
        end = int(dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), tz).timestamp())
        with Store(db, readonly=True) as store:
            samples = store.samples(start, end)
            priors = personal_priors_from_store(store)
        minutes = day_minute_series(samples, day, tz, personal_priors=priors)
    step = max(1, step_minutes)
    series = []
    buckets: dict[int, list[dict]] = {}
    for m in minutes:
        buckets.setdefault(m["t"] // (60 * step) * 60 * step, []).append(m)
    for t, group in sorted(buckets.items()):
        rates = [m["hr"] for m in group if m["hr"] is not None]
        asleep = sum(m["state"] == "SLEEP" for m in group) > len(group) / 2
        series.append([dt.datetime.fromtimestamp(t).strftime("%m-%d %H:%M"),
                       round(statistics.mean(rates)) if rates else None, "S" if asleep else "W"])

    before = (day - dt.timedelta(days=1)).isoformat()
    cycles = records(db, "cycles", start=(day - dt.timedelta(days=3)).isoformat(), end=date)["records"]
    starts = {c.get("Cycle start time") for c in cycles
              if (c.get("Wake onset") or c.get("Cycle start time") or "")[:10] == date}
    return {
        "date": date,
        "day": rows[-1] if rows and rows[-1]["source"] else None,
        "baseline_previous_days": baseline,
        "heart_rate": {"from": "20:00 the evening before", "step_minutes": step,
                       "columns": ["month-day time", "bpm", "S=asleep W=awake"], "rows": series},
        "workouts_this_day_and_the_one_before": records(db, "workouts", start=before, end=date)["records"],
        "journal": [r for r in records(db, "journal", start=before, end=date)["records"]
                    if r.get("Cycle start time") in starts],
    }


def _authorize(action: int, arg1: str | None = None, *_) -> int:
    if action == sqlite3.SQLITE_READ and (arg1 or "").lower() == "strava_auth":
        return sqlite3.SQLITE_DENY
    allowed = (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
               getattr(sqlite3, "SQLITE_RECURSIVE", 33))
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


def _cell(value):
    if isinstance(value, bytes):
        return value.hex() if len(value) <= 32 else f"{value[:32].hex()}... ({len(value)} bytes)"
    if isinstance(value, str) and len(value) > 2000:
        return value[:2000] + "..."
    return value


def query(db: str | Path, sql: str, limit: int = 200) -> dict:
    """Run one SELECT. The connection is read-only and only reading is authorised."""
    if not Path(db).is_file():
        raise ValueError("there is no database yet: sync the strap or import a WHOOP export first")
    limit = max(1, min(MAX_QUERY_ROWS, limit))
    con = connect_readonly(db)
    try:
        if hasattr(con, "setlimit"):  # Python 3.11+: no giant strings or blobs
            con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
        con.set_authorizer(_authorize)
        deadline = time.monotonic() + QUERY_SECONDS
        con.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
        cur = con.execute(sql)
        if cur.description is None:
            raise ValueError("only SELECT queries are allowed")
        rows, size, truncated = [], 0, False
        for row in cur:
            cells = [_cell(v) for v in row]
            size += len(str(cells))
            if len(rows) >= limit or size > MAX_QUERY_CHARS:
                truncated = True
                break
            rows.append(cells)
        return {"columns": [c[0] for c in cur.description], "rows": rows, "truncated": truncated}
    finally:
        con.close()
