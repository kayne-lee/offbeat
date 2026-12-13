"""Tests for consolidated SQLite schema migrations, read-only Store/data.py, concurrency, and App.life() caching."""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import sys
import threading

import pytest

from agent_data import synced_db
from offbeat import data
from offbeat.activities import (
    PersonalSportModel,
    activity_feedback_stamp,
    load_activity_feedback,
    save_activity_feedback,
)
from offbeat.fitness import load_workout_labels, save_workout_label, workout_labels_stamp
from offbeat.journal import journal_stamp, load_entries, log_entry
from offbeat.life import cycle_logs_stamp, load_period_starts, log_period_start
from offbeat.personal_recovery import load_recovery_model, recovery_model_stamp
from offbeat.profile import load_profile, profile_stamp
from offbeat.store import SCHEMA_VERSION, Store
from offbeat.web.server import App


V2_CORE_SCHEMA = """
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

CREATE TABLE IF NOT EXISTS whoop_export (
    kind        TEXT NOT NULL,
    key         TEXT NOT NULL,
    data        TEXT NOT NULL,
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

FEATURE_TABLES = {
    "user_profile",
    "journal_log",
    "workout_labels",
    "cycle_logs",
    "recovery_model",
    "activity_feedback",
    "strava_auth",
    "strava_uploads",
}


def _make_v2_db(path):
    """Create a v2 SQLite database with only the 5 core tables (no feature tables) in DELETE journal mode."""
    con = sqlite3.connect(path)
    try:
        con.executescript(V2_CORE_SCHEMA)
        now = int(dt.datetime.now().timestamp())
        # Insert 2 hours of synthetic sleep samples for today
        tz = dt.datetime.now().astimezone().tzinfo
        today = dt.date.today()
        start = int(dt.datetime.combine(today, dt.time(1, 0), tz).timestamp())
        rows = [
            (start + i, i, 54, "[1111]", 33.4, 98, "SLEEP", "idle", 0, 0.01)
            for i in range(7200)
        ]
        con.executemany("INSERT INTO biometrics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        con.execute("INSERT INTO syncs VALUES (?, ?, 1, 7200, 1)", (now - 60, now))
        con.execute("PRAGMA user_version = 2")
        con.commit()
    finally:
        con.close()
    return path


def test_schema_migration_from_v2_adds_all_feature_tables(tmp_path):
    db = _make_v2_db(tmp_path / "v2.db")

    # Before migration: user_version == 2 and none of the 6 feature tables exist
    con = sqlite3.connect(db)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == 2
        tables = {n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert FEATURE_TABLES.isdisjoint(tables)
    finally:
        con.close()

    # Opening Store read-write migrates once to SCHEMA_VERSION (4) and creates all feature tables
    with Store(db) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 4
        tables = {n for (n,) in store.db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert FEATURE_TABLES.issubset(tables)


def test_data_and_readonly_store_never_write_or_run_ddl(tmp_path):
    db = _make_v2_db(tmp_path / "readonly_v2.db")
    before_bytes = db.read_bytes()
    today = dt.date.today().isoformat()

    os.chmod(db, 0o444)
    try:
        # data.py read paths must all succeed without modifying the read-only v2 DB
        info = data.database_info(db)
        assert info["exists"] is True and info["counts"]["biometric_records"] == 7200

        day_rows = data.days(db, 3)
        assert len(day_rows) == 3 and day_rows[-1]["source"] == "strap"

        rec = data.records(db, "cycles")
        assert rec == {"kind": "cycles", "matched": 0, "records": []}

        detail = data.day_detail(db, today)
        assert detail["day"]["date"] == today
        assert len(detail["heart_rate"]["rows"]) == 120

        # Feature-module read helpers must gracefully handle missing tables without running DDL
        with Store(db, readonly=True) as store:
            assert load_profile(store).is_empty() is True
            assert profile_stamp(store) is None
            assert load_entries(store) == []
            assert journal_stamp(store) == (0, None)
            assert load_workout_labels(store) == {}
            assert workout_labels_stamp(store) == (0, None)
            assert load_period_starts(store) == []
            assert cycle_logs_stamp(store) == (0, None)
            assert load_recovery_model(store) is None
            assert recovery_model_stamp(store) is None
            assert load_activity_feedback(store) == {}
            assert activity_feedback_stamp(store) == (0, None)
            assert PersonalSportModel.from_store(store).templates == {}
            assert store.db.execute("PRAGMA user_version").fetchone()[0] == 2

        # File must be byte-for-byte untouched and no WAL/SHM sidecars created
        assert db.read_bytes() == before_bytes
        assert not (tmp_path / "readonly_v2.db-wal").exists()
        assert not (tmp_path / "readonly_v2.db-shm").exists()
    finally:
        os.chmod(db, 0o644)


def test_day_detail_matches_app_day_without_importing_web_server(tmp_path, monkeypatch):
    db = synced_db(tmp_path)
    today = dt.date.today().isoformat()

    # Compute App.day() first while web.server is importable
    app_minutes = App(str(db), False).day(today)["minutes"]
    expected = [
        [dt.datetime.fromtimestamp(m["t"]).strftime("%m-%d %H:%M"), m["hr"], "S" if m["state"] == "SLEEP" else "W"]
        for m in app_minutes
    ]

    # Now poison offbeat.web.server in sys.modules so importing it would fail
    monkeypatch.setitem(sys.modules, "offbeat.web.server", None)
    detail = data.day_detail(db, today, step_minutes=1)
    assert detail["heart_rate"]["rows"] == expected


def test_concurrent_readers_and_commit_chunk_writers(tmp_path):
    db = synced_db(tmp_path)
    today = dt.date.today().isoformat()
    tz = dt.datetime.now().astimezone().tzinfo
    base_ts = int(dt.datetime.combine(dt.date.today(), dt.time(12, 0), tz).timestamp())

    errors: list[BaseException] = []
    stop = threading.Event()

    def writer():
        try:
            with Store(db) as store:
                for batch in range(25):
                    frames = [
                        (
                            f"frame-{batch}-{i}".encode(),
                            {
                                "packet_type": 0x2F,
                                "layout": 18,
                                "unix_s": base_ts + batch * 10 + i,
                                "record_index": 10000 + batch * 10 + i,
                                "heart_rate": 72 + (i % 5),
                                "rr_ms": [820],
                                "skin_temp_c": 33.1,
                                "spo2_percent": 98,
                                "band_state": "WAKE",
                                "activity_class": "idle",
                                "step_counter": batch * 10 + i,
                                "dynamic_accel_g": 0.02,
                            },
                        )
                        for i in range(10)
                    ]
                    store.commit_chunk(frames)
        except BaseException as exc:
            errors.append(exc)
        finally:
            stop.set()

    def reader(worker_id: int):
        try:
            while not stop.is_set():
                with Store(db, readonly=True) as store:
                    store.time_range()
                    store.samples(base_ts - 3600, base_ts + 3600)
                if worker_id % 2 == 0:
                    data.days(db, 2)
                else:
                    data.day_detail(db, today, step_minutes=10)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer)]
    threads.extend(threading.Thread(target=reader, args=(i,)) for i in range(4))
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
        assert not t.is_alive(), "thread deadlocked"

    assert errors == [], f"concurrent SQLite errors: {errors!r}"
    with Store(db, readonly=True) as store:
        assert len(store.samples(base_ts, base_ts + 250)) == 250


def test_life_cache_invalidation_for_mutations_and_external_writes(tmp_path):
    db = synced_db(tmp_path)
    app = App(str(db), False)
    today = dt.date.today().isoformat()

    # Warm cache and confirm cache hit returns exact cached object
    ov1 = app.life(30)
    ov2 = app.life(30)
    assert ov1 is ov2

    # 1. Profile mutation via App clears cache
    app.profile_update({"age": 32, "sex": "male", "height_cm": 180, "weight_kg": 75})
    ov3 = app.life(30)
    assert ov3 is not ov1 and ov3["profile"]["age"] == 32

    # 2. Journal mutation via App clears cache
    app.journal_post({"date": today, "behavior": "alcohol", "value": False})
    ov4 = app.life(30)
    assert ov4 is not ov3
    assert any(e["behavior"] == "alcohol" for e in ov4["journal"]["entries"])

    # 3. External CLI-style journal write also busts cache via stamp
    with Store(db) as store:
        log_entry(store, today, "meditation", True)
    ov5 = app.life(30)
    assert ov5 is not ov4
    assert any(e["behavior"] == "meditation" for e in ov5["journal"]["entries"])

    # 4. External workout label & activity feedback writes bust cache via stamps
    with Store(db) as store:
        save_workout_label(store, "strap:12345", "Running")
    ov6 = app.life(30)
    assert ov6 is not ov5

    with Store(db) as store:
        save_activity_feedback(store, "strap:12345", "dismissed")
    ov7 = app.life(30)
    assert ov7 is not ov6

    # 5. External cycle log write busts cache via stamp
    with Store(db) as store:
        log_period_start(store, today)
    ov8 = app.life(30)
    assert ov8 is not ov7
