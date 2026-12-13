"""Offline unit tests for opt-in Strava integration (TCX, OAuth refresh, dedup upload, label sync)."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from offbeat import data
from offbeat.activities import PersonalSportModel, load_activity_feedback
from offbeat.cli import main as cli_main
from offbeat.fitness import load_workout_labels
from offbeat.life import build_life_overview
from offbeat.store import Sample, Store
from offbeat.strava import (
    StravaAuthError,
    StravaClient,
    StravaDuplicateError,
    StravaNotConnectedError,
    load_strava_auth,
    save_strava_auth,
    strap_workouts,
    strava_status,
)
from offbeat.tcx import (
    TCX_NS,
    build_tcx,
    map_offbeat_to_strava_sport,
    map_offbeat_to_tcx_sport,
    map_strava_to_offbeat_sport,
)
from offbeat.web.server import POST_ROUTES, App


def _insert_workout_samples(
    store: Store,
    start_ts: int,
    duration_min: int = 30,
    *,
    hr: int = 158,
    activity: str = "run",
    accel: float = 0.55,
    steps_per_sec: float = 2.6,
) -> int:
    end_ts = start_ts + duration_min * 60
    rows = []
    step_acc = 0.0
    for i, t in enumerate(range(start_ts, end_ts)):
        step_acc += steps_per_sec
        rows.append((
            t, 0, hr + (i % 5) - 2, "[]", 36.2, 98, "WAKE", activity, int(step_acc) % 65536, accel,
        ))
    with store.db:
        store.db.executemany(
            "INSERT OR IGNORE INTO biometrics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
    return end_ts


# --- 1. TCX serializer ------------------------------------------------------------------------------------------

def test_tcx_generation_and_sport_mapping():
    start_ts = int(dt.datetime(2025, 5, 1, 14, 0, 0, tzinfo=dt.timezone.utc).timestamp())
    end_ts = start_ts + 120
    samples = [
        Sample(t=start_ts + i, hr=140 + (i % 20), rr=(), skin_c=None, spo2=None, state="WAKE", steps=i * 2)
        for i in range(120)
    ]

    xml_str = build_tcx(
        samples,
        start_ts=start_ts,
        end_ts=end_ts,
        sport="Running",
        name="Morning Run",
        calories_kcal=185,
        notes="Easy pace",
    )
    assert xml_str.startswith("<?xml ")
    root = ET.fromstring(xml_str)
    ns = {"t": TCX_NS}
    act = root.find("t:Activities/t:Activity", ns)
    assert act is not None
    assert act.attrib["Sport"] == "Running"
    assert act.findtext("t:Id", namespaces=ns) == "2025-05-01T14:00:00Z"
    assert "Morning Run - Easy pace" == act.findtext("t:Notes", namespaces=ns)

    lap = act.find("t:Lap", ns)
    assert lap is not None
    assert lap.attrib["StartTime"] == "2025-05-01T14:00:00Z"
    assert lap.findtext("t:TotalTimeSeconds", namespaces=ns) == "120.0"
    assert lap.findtext("t:Calories", namespaces=ns) == "185"
    assert lap.findtext("t:AverageHeartRateBpm/t:Value", namespaces=ns) == "150"
    assert lap.findtext("t:MaximumHeartRateBpm/t:Value", namespaces=ns) == "159"

    tps = lap.findall("t:Track/t:Trackpoint", ns)
    assert len(tps) == 120
    assert tps[0].findtext("t:Time", namespaces=ns) == "2025-05-01T14:00:00Z"
    assert tps[0].findtext("t:HeartRateBpm/t:Value", namespaces=ns) == "140"

    assert map_offbeat_to_tcx_sport("Cycling") == "Biking"
    assert map_offbeat_to_tcx_sport("Weightlifting") == "Other"
    assert map_offbeat_to_strava_sport("Running") == "Run"
    assert map_offbeat_to_strava_sport("Weightlifting") == "WeightTraining"
    assert map_strava_to_offbeat_sport("TrailRun") == "Running"
    assert map_strava_to_offbeat_sport("WeightTraining") == "Weightlifting"
    assert map_strava_to_offbeat_sport("Pickleball") == "Pickleball"


def test_tcx_rejects_empty_or_bad_span():
    with pytest.raises(ValueError):
        build_tcx([], start_ts=100, end_ts=200)
    with pytest.raises(ValueError):
        build_tcx([], start_ts=200, end_ts=100)


# --- 2. OAuth exchange, token refresh & disconnect --------------------------------------------------------------

def test_oauth_exchange_refresh_and_disconnect(tmp_path: Path):
    calls: list[tuple[str, str]] = []

    def fake_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
        calls.append((method, url))
        if url.endswith("/oauth/token"):
            payload = (body or b"").decode()
            if "grant_type=authorization_code" in payload:
                return 200, json.dumps({
                    "access_token": "tok_initial",
                    "refresh_token": "ref_initial",
                    "expires_at": 1500,
                    "athlete": {"id": 42, "firstname": "Ada", "lastname": "Lovelace"},
                }).encode()
            if "grant_type=refresh_token" in payload:
                return 200, json.dumps({
                    "access_token": "tok_refreshed",
                    "refresh_token": "ref_rotated",
                    "expires_at": 5000,
                }).encode()
        if url.endswith("/oauth/deauthorize"):
            return 200, b"{}"
        raise AssertionError(f"Unexpected call: {method} {url}")

    now = [1000.0]
    with Store(tmp_path / "t.db") as store:
        client = StravaClient(store, transport=fake_transport, now_fn=lambda: now[0])
        with pytest.raises(StravaNotConnectedError):
            client.ensure_access_token()

        st = client.exchange_code("12345", "super_secret", "auth_code_1")
        assert st["connected"] is True
        assert st["athlete_name"] == "Ada Lovelace"
        assert "super_secret" not in json.dumps(st)
        assert "tok_initial" not in json.dumps(st)

        # Valid token: no network call.
        assert client.ensure_access_token() == "tok_initial"
        assert len(calls) == 1

        # Within refresh margin (now=1300, expires_at=1500 -> <= 300s left): auto-refresh.
        now[0] = 1300.0
        assert client.ensure_access_token() == "tok_refreshed"
        assert len(calls) == 2
        auth = load_strava_auth(store)
        assert auth is not None
        assert auth["access_token"] == "tok_refreshed"
        assert auth["refresh_token"] == "ref_rotated"

        # Disconnect revokes and clears SQLite.
        disc = client.disconnect()
        assert disc["disconnected"] is True
        assert disc["connected"] is False
        assert load_strava_auth(store) is None


def test_oauth_refresh_error_raises_auth_error(tmp_path: Path):
    def failing_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
        return 401, json.dumps({"message": "Authorization Error"}).encode()

    with Store(tmp_path / "t.db") as store:
        save_strava_auth(
            store, client_id="1", client_secret="sec",
            access_token="old", refresh_token="bad_ref", expires_at=100,
        )
        client = StravaClient(store, transport=failing_transport, now_fn=lambda: 500.0)
        with pytest.raises(StravaAuthError):
            client.ensure_access_token()


# --- 3. Workout upload & deduplication --------------------------------------------------------------------------

def test_workout_upload_and_deduplication(tmp_path: Path):
    uploaded_bodies: list[bytes] = []

    def fake_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
        assert url.endswith("/api/v3/uploads")
        assert headers["Authorization"] == "Bearer tok_ok"
        assert body is not None
        uploaded_bodies.append(body)
        return 201, json.dumps({
            "id": 99901,
            "id_str": "99901",
            "activity_id": 777001,
            "status": "Your activity is ready.",
            "error": None,
        }).encode()

    tz = dt.timezone.utc
    today = dt.date(2025, 5, 2)
    start_ts = int(dt.datetime(2025, 5, 2, 8, 0, 0, tzinfo=tz).timestamp())

    with Store(tmp_path / "t.db") as store:
        _insert_workout_samples(store, start_ts, duration_min=30)
        save_strava_auth(
            store, client_id="1", client_secret="s",
            access_token="tok_ok", refresh_token="ref_ok", expires_at=9999999999,
        )
        ov = build_life_overview(store, days_count=7, today=today, tz=tz)
        strap_w = [w for w in ov["workouts"] if w["source"] == "strap"]
        assert len(strap_w) == 1
        w = strap_w[0]
        assert w["strava_uploaded"] is False

        client = StravaClient(store, transport=fake_transport, now_fn=lambda: 1000.0)
        res = client.upload_workout(w)
        assert res["workout_id"] == w["id"]
        assert res["strava_upload_id"] == "99901"
        assert res["strava_activity_id"] == 777001
        assert len(uploaded_bodies) == 1
        assert b"TrainingCenterDatabase" in uploaded_bodies[0]
        assert b'name="data_type"\r\n\r\ntcx' in uploaded_bodies[0]

        # Second upload of the same workout is blocked by local deduplication.
        with pytest.raises(StravaDuplicateError):
            client.upload_workout(w)
        assert len(uploaded_bodies) == 1

        # Life overview now marks the workout as uploaded.
        ov2 = build_life_overview(store, days_count=7, today=today, tz=tz)
        w2 = next(x for x in ov2["workouts"] if x["id"] == w["id"])
        assert w2["strava_uploaded"] is True
        assert w2["strava_activity_id"] == 777001
        assert strava_status(store)["uploaded_count"] == 1


# --- 4. Overlap label matching & PersonalSportModel -------------------------------------------------------------

def test_pull_labels_overlap_matching_and_personal_model(tmp_path: Path):
    tz = dt.timezone.utc
    today = dt.date(2025, 5, 2)
    start_ts = int(dt.datetime(2025, 5, 2, 17, 0, 0, tzinfo=tz).timestamp())

    # Strava returns one overlapping activity (Tennis, shifted by 2 min) and one non-overlapping activity.
    strava_activities = [
        {
            "id": 5001,
            "name": "Evening Tennis Match",
            "sport_type": "Tennis",
            "start_date": "2025-05-02T17:02:00Z",
            "elapsed_time": 1800,  # 30 min -> IoU = 28/32 = 0.875
        },
        {
            "id": 5002,
            "name": "Unrelated Morning Walk",
            "sport_type": "Walk",
            "start_date": "2025-05-02T07:00:00Z",
            "elapsed_time": 1800,
        },
    ]

    def fake_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
        assert method == "GET"
        assert "/api/v3/athlete/activities" in url
        return 200, json.dumps(strava_activities).encode()

    with Store(tmp_path / "t.db") as store:
        _insert_workout_samples(store, start_ts, duration_min=30, hr=145, activity="walk", accel=0.32, steps_per_sec=1.1)
        save_strava_auth(
            store, client_id="1", client_secret="s",
            access_token="tok_ok", refresh_token="ref_ok", expires_at=9999999999,
        )
        client = StravaClient(store, transport=fake_transport, now_fn=lambda: 1000.0)

        # Dry run matches without mutating DB.
        dry = client.pull_labels(days=7, dry_run=True, today=today, tz=tz)
        assert dry["matched"] == 1
        assert dry["updated"] == 0
        assert load_workout_labels(store) == {}

        # Real pull confirms + relabels and feeds PersonalSportModel.
        res = client.pull_labels(days=7, today=today, tz=tz)
        assert res["matched"] == 1
        assert res["updated"] == 1
        m = res["matches"][0]
        assert m["offbeat_label"] == "Tennis"
        assert m["strava_activity_id"] == 5001
        assert m["overlap"] >= 0.8

        wid = m["workout_id"]
        assert load_workout_labels(store)[wid]["label"] == "Tennis"
        fb = load_activity_feedback(store)[wid]
        assert fb["status"] == "confirmed"
        assert fb["label"] == "Tennis"

        model = PersonalSportModel.from_store(store)
        assert "Tennis" in model.templates
        assert model.templates["Tennis"].strap_count == 1


# --- 5. CLI & Web App integration -------------------------------------------------------------------------------

def test_cli_strava_status_and_web_app_routes(tmp_path: Path, capsys):
    db_path = tmp_path / "cli.db"
    # Verify all new Strava POST routes are protected by same-origin check in server.py.
    for route in ("/api/strava/config", "/api/strava/disconnect", "/api/strava/upload", "/api/strava/pull-labels"):
        assert route in POST_ROUTES

    # CLI status --json works offline on a fresh DB.
    rc = cli_main(["--db", str(db_path), "strava", "status", "--json"])
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is True
    assert doc["connected"] is False
    assert doc["uploaded_count"] == 0

    # Web App OAuth start + callback + disconnect roundtrip with mocked transport.
    def fake_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
        if url.endswith("/oauth/token"):
            return 200, json.dumps({
                "access_token": "web_tok",
                "refresh_token": "web_ref",
                "expires_at": 9999999999,
                "athlete": {"id": 7, "firstname": "Grace", "lastname": "Hopper"},
            }).encode()
        return 200, b"{}"

    app = App(str(db_path), demo_mode=False, strava_transport=fake_transport)
    started = app.strava_start_auth(
        {"client_id": "987", "client_secret": "sec_xyz"},
        "http://127.0.0.1:8765/api/strava/callback",
    )
    assert "client_id=987" in started["authorize_url"]
    # Extract state from authorize_url and complete OAuth callback.
    state = started["authorize_url"].split("state=")[1].split("&")[0]
    done = app.strava_complete_auth(state, "code_abc")
    assert done["connected"] is True
    assert done["athlete_name"] == "Grace Hopper"
    assert app.strava_status()["connected"] is True

    # Reusing the same state fails.
    with pytest.raises(ValueError):
        app.strava_complete_auth(state, "code_abc")

    # Starting a new OAuth flow without completing it must NOT wipe existing tokens.
    app.strava_start_auth(
        {"client_id": "111", "client_secret": "other_sec"},
        "http://127.0.0.1:8765/api/strava/callback",
    )
    assert app.strava_status()["connected"] is True
    assert app.strava_status()["athlete_name"] == "Grace Hopper"

    disc = app.strava_disconnect()
    assert disc["connected"] is False


def test_mcp_query_database_blocks_strava_auth(tmp_path: Path):
    db_path = tmp_path / "sec.db"
    with Store(db_path) as store:
        save_strava_auth(
            store, client_id="123", client_secret="top_secret",
            access_token="tok_priv", refresh_token="ref_priv", expires_at=9999999999,
        )
    with pytest.raises(sqlite3.DatabaseError):
        data.query(db_path, "SELECT * FROM strava_auth")
    # Non-secret tables remain queryable.
    res = data.query(db_path, "SELECT COUNT(*) AS n FROM strava_uploads")
    assert res["rows"] == [[0]]


def test_strap_workouts_beyond_30_days_and_pagination(tmp_path: Path):
    tz = dt.timezone.utc
    today = dt.date(2025, 5, 2)
    old_ts = int(dt.datetime(2025, 3, 15, 8, 0, 0, tzinfo=tz).timestamp())  # 48 days before today

    pages_seen: list[int] = []

    def paged_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
        if "page=1" in url:
            pages_seen.append(1)
            return 200, json.dumps([{"id": 1}, {"id": 2}]).encode()
        if "page=2" in url:
            pages_seen.append(2)
            return 200, json.dumps([{"id": 3}]).encode()
        raise AssertionError(f"Unexpected page request: {url}")

    with Store(tmp_path / "old.db") as store:
        _insert_workout_samples(store, old_ts, duration_min=30)
        save_strava_auth(
            store, client_id="1", client_secret="s",
            access_token="tok_ok", refresh_token="ref_ok", expires_at=9999999999,
        )
        # Found by days=60 (beyond the 30-day build_life_overview cap).
        ws_60 = strap_workouts(store, days=60, today=today, tz=tz)
        assert len(ws_60) == 1
        wid = ws_60[0]["id"]
        assert wid == f"strap:{old_ts}"

        # Found directly by workout_id even with default days=30.
        ws_id = strap_workouts(store, days=30, workout_id=wid, today=today, tz=tz)
        assert [w["id"] for w in ws_id] == [wid]

        # Pagination fetches page 1 (full) then page 2 (partial) and stops.
        client = StravaClient(store, transport=paged_transport, now_fn=lambda: 1000.0)
        acts = client.list_activities(after=0, per_page=2)
        assert pages_seen == [1, 2]
        assert [a["id"] for a in acts] == [1, 2, 3]
