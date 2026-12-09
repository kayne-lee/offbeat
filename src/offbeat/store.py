"""Local SQLite store: every raw frame, plus decoded per-second biometrics (R18 records)."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DB = Path(os.environ.get("OFFBEAT_DB", Path.home() / "Library" / "Application Support" / "offbeat" / "offbeat.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames (
    hash        BLOB PRIMARY KEY,
    packet_type INTEGER NOT NULL,
    layout      INTEGER,
    unix_s      INTEGER,
    raw         BLOB NOT NULL,
    received_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS frames_time ON frames (unix_s);

CREATE TABLE IF NOT EXISTS biometrics (
    unix_s       INTEGER NOT NULL,
    record_index INTEGER NOT NULL,
    heart_rate   INTEGER,
    rr_ms        TEXT,
    skin_temp_c  REAL,
    spo2_percent INTEGER,
    band_state   TEXT,
    activity     TEXT,
    steps        INTEGER,
    dyn_accel_g  REAL,
    PRIMARY KEY (unix_s, record_index)
);

-- rows from a WHOOP data export (offbeat import), kept as the CSV gave them
CREATE TABLE IF NOT EXISTS whoop_export (
    kind        TEXT NOT NULL,   -- cycles, sleeps, workouts, journal
    key         TEXT NOT NULL,
    data        TEXT NOT NULL,   -- JSON object of the CSV row
    imported_at REAL NOT NULL,
    PRIMARY KEY (kind, key)
);

CREATE TABLE IF NOT EXISTS syncs (
    started_at REAL NOT NULL,
    ended_at   REAL NOT NULL,
    chunks     INTEGER NOT NULL,
    records    INTEGER NOT NULL,
    complete   INTEGER NOT NULL
);
"""


@dataclass(frozen=True)
class Sample:
    """One per-second biometric record."""
    t: int
    hr: int | None
    rr: tuple[int, ...]
    skin_c: float | None
    spo2: int | None
    state: str | None
    steps: int | None
    activity: str | None = None
    dyn_accel_g: float | None = None


class Store:
    def __init__(self, path: str | os.PathLike = DEFAULT_DB) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def commit_chunk(self, frames: list[tuple[bytes, dict]]) -> int:
        """Write one history chunk in a single transaction. Returns the number of new biometric rows.

        Must return before the chunk is acknowledged: the strap deletes what we acknowledge.
        """
        now = time.time()
        new = 0
        with self.db:
            for raw, d in frames:
                self.db.execute(
                    "INSERT OR IGNORE INTO frames VALUES (?, ?, ?, ?, ?, ?)",
                    (hashlib.sha1(raw).digest(), d.get("packet_type"), d.get("layout"), d.get("unix_s"), raw, now),
                )
                if d.get("layout") == 18 and d.get("unix_s"):
                    cur = self.db.execute(
                        "INSERT OR IGNORE INTO biometrics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (d["unix_s"], d.get("record_index") or 0, d.get("heart_rate") or None, json.dumps(d.get("rr_ms") or []),
                         d.get("skin_temp_c"), d.get("spo2_percent"), d.get("band_state"), d.get("activity_class"),
                         d.get("step_counter"), d.get("dynamic_accel_g")),
                    )
                    new += cur.rowcount
        return new

    def log_sync(self, started: float, chunks: int, records: int, complete: bool) -> None:
        with self.db:
            self.db.execute("INSERT INTO syncs VALUES (?, ?, ?, ?, ?)", (started, time.time(), chunks, records, int(complete)))

    def samples(self, start: int, end: int) -> list[Sample]:
        rows = self.db.execute(
            "SELECT unix_s, heart_rate, rr_ms, skin_temp_c, spo2_percent, band_state, steps, activity, dyn_accel_g "
            "FROM biometrics WHERE unix_s >= ? AND unix_s < ? ORDER BY unix_s, record_index", (start, end))
        return [Sample(t, hr, tuple(json.loads(rr or "[]")), skin, spo2, state, steps, activity, dyn_accel_g)
                for t, hr, rr, skin, spo2, state, steps, activity, dyn_accel_g in rows]

    def time_range(self) -> tuple[int, int] | None:
        lo, hi = self.db.execute("SELECT MIN(unix_s), MAX(unix_s) FROM biometrics").fetchone()
        return None if lo is None else (lo, hi)

    def save_whoop_rows(self, kind: str, rows: list[tuple[str, dict]]) -> int:
        """Store export rows; importing the same export again replaces them rather than duplicating."""
        now = time.time()
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO whoop_export VALUES (?, ?, ?, ?)",
                                [(kind, key, json.dumps(row), now) for key, row in rows])
        return len(rows)

    def whoop_rows(self, kind: str) -> list[dict]:
        return [json.loads(d) for (d,) in self.db.execute("SELECT data FROM whoop_export WHERE kind = ? ORDER BY key", (kind,))]

    def whoop_import_stamp(self) -> tuple[int, float | None]:
        """Changes whenever an import adds or replaces rows (used to invalidate cached results)."""
        return self.db.execute("SELECT COUNT(*), MAX(imported_at) FROM whoop_export").fetchone()

    def last_sync(self) -> tuple[float, int, int] | None:
        return self.db.execute("SELECT ended_at, chunks, records FROM syncs ORDER BY ended_at DESC LIMIT 1").fetchone()
