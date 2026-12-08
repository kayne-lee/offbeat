"""Stable, documented JSON output schemas and read-only database summary helpers for Offbeat CLI commands.

Every ``--json`` command emits a single JSON object on stdout with:
- ``schema_version`` (int, currently 1)
- ``command`` (str: "doctor" | "status" | "report" | "import" | "sync")
- ``ok`` (bool)
- ``error`` (present when ``ok`` is false): ``{"code": str, "message": str}``
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


def single_line_error(exc: BaseException | str) -> str:
    """Collapse whitespace so error messages are always a single actionable line."""
    text = str(exc).strip() or type(exc).__name__
    return " ".join(text.split())


def error_code(exc: BaseException) -> str:
    """Stable machine-readable error code for known Offbeat exceptions."""
    name = type(exc).__name__
    mapping = {
        "StrapNotFound": "strap_not_found",
        "StrapNotPaired": "strap_not_paired",
        "StrapError": "strap_error",
        "CommandNotAllowed": "command_not_allowed",
        "ExportError": "export_error",
        "FileNotFoundError": "file_not_found",
        "PermissionError": "permission_error",
    }
    if name in mapping:
        return mapping[name]
    if isinstance(exc, OSError):
        return "io_error"
    return "error"


def error_obj(exc: BaseException) -> dict[str, str]:
    return {"code": error_code(exc), "message": single_line_error(exc)}


def iso_time(t: int | float | None) -> str | None:
    if t is None:
        return None
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%dT%H:%M:%S")


def baseline_stats(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for key in ("hrv_ms", "resting_hr", "asleep_h", "strain", "recovery"):
        vals = [r[key] for r in rows if r.get(key) is not None]
        out[key] = round(statistics.mean(vals), 1) if vals else None
    return out


def _empty_counts() -> dict[str, int]:
    return {
        "frames": 0,
        "biometrics": 0,
        "syncs": 0,
        "whoop_cycles": 0,
        "whoop_sleeps": 0,
        "whoop_workouts": 0,
        "whoop_journal": 0,
    }


def open_readonly(path: Path) -> sqlite3.Connection:
    # Use SQLite URI read-only mode so inspecting a DB never creates or modifies it.
    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.execute("PRAGMA query_only = ON")
    return conn


def database_counts(path: str | Path) -> dict[str, Any]:
    """Return path, existence, size, and table row counts ONLY (never health values)."""
    p = Path(path).expanduser()
    counts = _empty_counts()
    if not p.exists():
        return {"path": str(p), "exists": False, "size_bytes": 0, "counts": counts}
    if p.is_dir():
        raise sqlite3.OperationalError(f"{p} is a directory, not a SQLite database")
    size = p.stat().st_size
    conn = open_readonly(p)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for table in ("frames", "biometrics", "syncs"):
            if table in tables:
                counts[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        if "whoop_export" in tables:
            for kind, n in conn.execute("SELECT kind, COUNT(*) FROM whoop_export GROUP BY kind"):
                key = f"whoop_{kind}"
                if key in counts:
                    counts[key] = int(n)
    finally:
        conn.close()
    return {"path": str(p), "exists": True, "size_bytes": size, "counts": counts}


def database_summary(path: str | Path) -> dict[str, Any]:
    """Read-only database status (metadata & counts, no health metric values)."""
    info = database_counts(path)
    last_sync_unix: float | None = None
    data_start_unix: int | None = None
    data_end_unix: int | None = None
    if info["exists"]:
        conn = open_readonly(Path(info["path"]))
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if "syncs" in tables:
                row = conn.execute("SELECT ended_at FROM syncs ORDER BY ended_at DESC LIMIT 1").fetchone()
                if row and row[0] is not None:
                    last_sync_unix = float(row[0])
            if "biometrics" in tables:
                lo, hi = conn.execute("SELECT MIN(unix_s), MAX(unix_s) FROM biometrics").fetchone()
                if lo is not None and hi is not None:
                    data_start_unix, data_end_unix = int(lo), int(hi)
        finally:
            conn.close()
    return {
        "path": info["path"],
        "exists": info["exists"],
        "last_sync": iso_time(last_sync_unix),
        "last_sync_unix": last_sync_unix,
        "data_start": iso_time(data_start_unix),
        "data_end": iso_time(data_end_unix),
        "data_start_unix": data_start_unix,
        "data_end_unix": data_end_unix,
        "counts": info["counts"],
    }


def doctor_payload(ok: bool, checks: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "command": "doctor",
        "ok": ok,
        "checks": checks,
    }


def status_payload(
    database: dict[str, Any],
    strap: dict[str, Any] | None = None,
    *,
    error: BaseException | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "command": "status",
        "ok": error is None,
        "strap": strap,
        "database": database,
    }
    if error is not None:
        out["error"] = error_obj(error)
    return out


def report_payload(db_path: str | Path, days_requested: int, days: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "command": "report",
        "ok": True,
        "days_requested": days_requested,
        "database": str(Path(db_path).expanduser()),
        "baseline": baseline_stats(days),
        "days": days,
    }


def import_payload(
    db_path: str | Path,
    source_path: str | Path,
    *,
    counts: dict[str, int] | None = None,
    first: str | None = None,
    last: str | None = None,
    error: BaseException | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "command": "import",
        "ok": error is None,
        "path": str(source_path),
        "database": str(Path(db_path).expanduser()),
    }
    if error is not None:
        out["error"] = error_obj(error)
    else:
        out["counts"] = dict(counts or {})
        out["first"] = first
        out["last"] = last
    return out


def sync_payload(
    db_path: str | Path,
    *,
    strap_name: str | None = None,
    chunks: int = 0,
    records: int = 0,
    complete: bool = False,
    seconds: float = 0.0,
    newest: int | None = None,
    error: BaseException | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "command": "sync",
        "ok": error is None,
        "database": str(Path(db_path).expanduser()),
    }
    if error is not None:
        out["error"] = error_obj(error)
    else:
        out.update({
            "strap_name": strap_name,
            "chunks": chunks,
            "records": records,
            "complete": complete,
            "seconds": round(seconds, 2),
            "newest": iso_time(newest),
            "newest_unix": newest,
        })
    return out


def emit(payload: dict[str, Any], stream=None) -> None:
    out = sys.stdout if stream is None else stream
    print(json.dumps(payload, indent=2), file=out)
