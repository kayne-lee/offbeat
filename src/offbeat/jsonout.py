"""The documents printed by --json. The schema is described in docs/json.md; tests pin it.

Every document has the same envelope, and a command's keys are all present even when it fails. Within one
SCHEMA_VERSION keys may be added, but not removed, renamed or given a different type.
"""
from __future__ import annotations

import datetime as dt
import json

SCHEMA_VERSION = 1

FIELDS = {
    "status": {"strap": None, "database": None},
    "report": {"days_requested": None, "days": []},
    "day": {"date": None, "minutes": [], "activities": [], "sport_catalog": [], "stages": None},
    "doctor": {"checks": []},
    "import": {"counts": None, "first_date": None, "last_date": None},
    "sync": {"strap_name": None, "complete": False, "chunks": 0, "new_records": 0, "seconds": None,
             "newest_record": None},
    "backup": {"path": None, "size_bytes": None, "kept": None, "pruned": [], "created_at": None,
               "integrity_ok": False},
    "schedule": {"action": None},
}


def timestamp(t: int | float | None) -> str | None:
    """ISO 8601 in local time with its UTC offset."""
    return dt.datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds") if t else None


def document(command: str, error: tuple[str, str] | None = None, ok: bool | None = None, **fields) -> dict:
    return {"schema_version": SCHEMA_VERSION, "command": command, "ok": error is None if ok is None else ok,
            "error": None if error is None else {"code": error[0], "message": error[1]},
            **FIELDS.get(command, {}), **fields}


def emit(doc: dict) -> None:
    print(json.dumps(doc), flush=True)
