"""Local SQLite store: every raw frame, plus decoded per-second biometrics (R18 records)."""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import struct
import sys
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


def default_db_path(
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """OS-appropriate default SQLite path, overridable via OFFBEAT_DB."""
    environ = os.environ if env is None else env
    override = environ.get("OFFBEAT_DB")
    if override:
        return Path(override)
    plat = sys.platform if platform is None else platform
    h = Path.home() if home is None else home
    if plat == "darwin":
        return h / "Library" / "Application Support" / "offbeat" / "offbeat.db"
    if plat.startswith("win"):
        local = environ.get("LOCALAPPDATA")
        base = Path(local) if local else (h / "AppData" / "Local")
        return base / "offbeat" / "offbeat.db"
    xdg = environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else (h / ".local" / "share")
    return base / "offbeat" / "offbeat.db"


DEFAULT_DB = default_db_path()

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

CREATE TABLE IF NOT EXISTS biometrics_imu (
    unix_s       INTEGER NOT NULL,
    record_index INTEGER NOT NULL,
    gravity_x_g  REAL,
    gravity_y_g  REAL,
    gravity_z_g  REAL,
    cadence_raw  INTEGER,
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

CREATE TABLE IF NOT EXISTS user_profile (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    data        TEXT NOT NULL,
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS journal_log (
    date        TEXT NOT NULL,
    behavior    TEXT NOT NULL,
    value       INTEGER NOT NULL,
    notes       TEXT,
    updated_at  REAL NOT NULL,
    PRIMARY KEY (date, behavior)
);

CREATE TABLE IF NOT EXISTS workout_labels (
    workout_id  TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    notes       TEXT,
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS cycle_logs (
    start_date  TEXT PRIMARY KEY,
    notes       TEXT,
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS recovery_model (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    active      INTEGER NOT NULL,
    data        TEXT NOT NULL,
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_feedback (
    workout_id  TEXT PRIMARY KEY,
    status      TEXT NOT NULL,
    label       TEXT,
    notes       TEXT,
    start_ts    INTEGER,
    end_ts      INTEGER,
    dow         INTEGER,
    hour        REAL,
    features    TEXT,
    merged_into TEXT,
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS strava_auth (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    client_id     TEXT NOT NULL,
    client_secret TEXT NOT NULL,
    access_token  TEXT,
    refresh_token TEXT,
    expires_at    INTEGER,
    scope         TEXT,
    athlete_id    INTEGER,
    athlete_name  TEXT,
    updated_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS strava_uploads (
    workout_id         TEXT PRIMARY KEY,
    strava_upload_id   TEXT,
    strava_activity_id INTEGER,
    sport              TEXT,
    uploaded_at        REAL NOT NULL,
    status             TEXT NOT NULL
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
    gravity_x: float | None = None
    gravity_y: float | None = None
    gravity_z: float | None = None
    cadence_raw: int | None = None


SCHEMA_VERSION = 4
_INIT_LOCK = threading.Lock()


class Store:
    def __init__(self, path: str | os.PathLike = DEFAULT_DB, *, readonly: bool = False) -> None:
        self.path = Path(path)
        self.readonly = readonly
        if readonly:
            self.db = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=15.0)
            try:
                self.db.execute("PRAGMA busy_timeout=15000")
            except BaseException:
                self.db.close()
                raise
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=15.0)
        try:
            self.db.execute("PRAGMA busy_timeout=15000")
            ver = self.db.execute("PRAGMA user_version").fetchone()[0]
            if ver < SCHEMA_VERSION:
                with _INIT_LOCK:
                    ver = self.db.execute("PRAGMA user_version").fetchone()[0]
                    if ver < SCHEMA_VERSION:
                        try:
                            self.db.execute("PRAGMA journal_mode=WAL")
                            self.db.execute("PRAGMA synchronous=NORMAL")
                        except sqlite3.OperationalError:
                            pass  # another process may hold rollback-mode lock; keep going
                        self.db.executescript(SCHEMA)
                        self.db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                        self.db.commit()
        except BaseException:
            self.db.close()
            raise

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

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
                    rec_idx = d.get("record_index") or 0
                    cur = self.db.execute(
                        "INSERT OR IGNORE INTO biometrics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (d["unix_s"], rec_idx, d.get("heart_rate") or None, json.dumps(d.get("rr_ms") or []),
                         d.get("skin_temp_c"), d.get("spo2_percent"), d.get("band_state"), d.get("activity_class"),
                         d.get("step_counter"), d.get("dynamic_accel_g")),
                    )
                    new += cur.rowcount
                    gx, gy, gz = d.get("gravity_x_g"), d.get("gravity_y_g"), d.get("gravity_z_g")
                    gx = gx if isinstance(gx, (int, float)) and math.isfinite(gx) else None
                    gy = gy if isinstance(gy, (int, float)) and math.isfinite(gy) else None
                    gz = gz if isinstance(gz, (int, float)) and math.isfinite(gz) else None
                    cad = d.get("cadence_raw")
                    if gx is not None or gy is not None or gz is not None or cad is not None:
                        self.db.execute(
                            "INSERT OR IGNORE INTO biometrics_imu VALUES (?, ?, ?, ?, ?, ?)",
                            (d["unix_s"], rec_idx, gx, gy, gz, cad),
                        )
        return new

    def log_sync(self, started: float, chunks: int, records: int, complete: bool) -> None:
        with self.db:
            self.db.execute("INSERT INTO syncs VALUES (?, ?, ?, ?, ?)", (started, time.time(), chunks, records, int(complete)))

    def samples(self, start: int, end: int) -> list[Sample]:
        rows = self.db.execute(
            "SELECT b.unix_s, b.heart_rate, b.rr_ms, b.skin_temp_c, b.spo2_percent, b.band_state, "
            "       b.steps, b.activity, b.dyn_accel_g, i.gravity_x_g, i.gravity_y_g, i.gravity_z_g, i.cadence_raw "
            "FROM biometrics b "
            "LEFT JOIN biometrics_imu i ON i.unix_s = b.unix_s AND i.record_index = b.record_index "
            "WHERE b.unix_s >= ? AND b.unix_s < ? ORDER BY b.unix_s, b.record_index",
            (start, end),
        )
        return [Sample(t, hr, tuple(json.loads(rr or "[]")), skin, spo2, state, steps, activity, dyn_accel_g,
                       gx, gy, gz, cad)
                for t, hr, rr, skin, spo2, state, steps, activity, dyn_accel_g, gx, gy, gz, cad in rows]

    def backfill_imu(self, start: int | None = None, end: int | None = None) -> int:
        """Backfill biometrics_imu (gravity X/Y/Z and cadence_raw) from already-stored Layout 18 frames."""
        if self.readonly:
            return 0
        where = ["f.layout = 18", "f.unix_s IS NOT NULL"]
        params: list[int] = []
        if start is not None:
            where.append("f.unix_s >= ?")
            params.append(start)
        if end is not None:
            where.append("f.unix_s < ?")
            params.append(end)
        sql = (
            "SELECT f.unix_s, f.raw FROM frames f "
            "LEFT JOIN biometrics_imu i ON i.unix_s = f.unix_s "
            f"WHERE {' AND '.join(where)} AND i.unix_s IS NULL"
        )
        raws = self.db.execute(sql, params).fetchall()
        if not raws:
            return 0
        rows_to_insert: list[tuple] = []
        for unix_s, raw in raws:
            if not raw or len(raw) < 61:
                continue
            rec_idx = struct.unpack_from("<I", raw, 11)[0]
            gx, gy, gz = struct.unpack_from("<fff", raw, 45)
            cad = struct.unpack_from("<H", raw, 59)[0]
            gx = gx if math.isfinite(gx) else None
            gy = gy if math.isfinite(gy) else None
            gz = gz if math.isfinite(gz) else None
            if gx is not None or gy is not None or gz is not None or cad is not None:
                rows_to_insert.append((unix_s, rec_idx, gx, gy, gz, cad))
        if not rows_to_insert:
            return 0
        with self.db:
            cur = self.db.executemany(
                "INSERT OR IGNORE INTO biometrics_imu VALUES (?, ?, ?, ?, ?, ?)",
                rows_to_insert,
            )
            return cur.rowcount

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
        return self.db.execute(
            "SELECT ended_at, chunks, records FROM syncs WHERE complete = 1 ORDER BY ended_at DESC LIMIT 1"
        ).fetchone()
