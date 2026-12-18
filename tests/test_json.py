"""The --json documents (docs/json.md) and the single-line errors agents act on."""
import asyncio
import json

import pytest
from bleak.exc import BleakError

from agent_data import export_zip, synced_db
from offbeat import ble, strap
from offbeat.cli import main
from offbeat.jsonout import timestamp
from offbeat.metrics import Day
from offbeat.store import Store

import synth
from test_sync import history_end, r18_at

ENVELOPE = {"schema_version", "command", "ok", "error"}
DATABASE = {"path", "exists", "last_sync", "data_start", "data_end", "counts"}
COUNTS = {"biometric_records", "raw_frames", "syncs", "whoop_cycles", "whoop_sleeps", "whoop_workouts",
          "whoop_journal"}
STRAP = {"name", "battery_pct", "firmware", "unsynced_hours", "memory_days"}
SYNC = {"strap_name", "complete", "chunks", "new_records", "seconds", "newest_record"}
DAY = {"date", "sleep_start", "sleep_end", "asleep_h", "hrv_ms", "resting_hr", "skin_temp_c", "spo2_pct",
       "sleep_need_h", "sleep_perf", "recovery", "strain", "steps", "max_hr", "coverage_h", "source"}


def run(capsys, *argv):
    code = main([str(a) for a in argv])
    out = capsys.readouterr().out
    assert out.count("\n") == 1, "stdout must hold exactly one JSON document"
    return code, json.loads(out)


class FakeLink:
    """Stands in for StrapLink: answers requests, and sends a two-record history when asked for it."""

    def __init__(self, scan_timeout=20, pairing_wait=45):
        self.name, self.listeners = "SYNTHETIC STRAP", []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def request(self, command, args=b"", timeout=3, min_len=0):
        if command == 145:
            return {"fields": {"battery_tenths": 815, "fw_major": 1, "fw_minor": 2, "fw_patch": 3, "fw_build": 4}}
        return {"fields": {"pages_behind": 490, "total_pages": 245 * 24 * 14}}

    async def send(self, command, args=b""):
        if command == 22:
            for raw in (r18_at(1_790_000_000, 1), r18_at(1_790_000_001, 2), history_end(b"TOKEN123"),
                        synth.short_metadata(3)):
                for listener in self.listeners:
                    listener(raw)


def failing_link(error):
    class Link(FakeLink):
        async def __aenter__(self):
            raise error

    return Link


def test_report(tmp_path, capsys):
    code, doc = run(capsys, "--db", synced_db(tmp_path), "report", "--days", 3, "--json")
    assert code == 0 and set(doc) == ENVELOPE | {"days_requested", "days"}
    assert (doc["schema_version"], doc["command"], doc["ok"], doc["error"]) == (1, "report", True, None)
    assert doc["days_requested"] == 3 and len(doc["days"]) == 3
    # keys may be added to a day within a schema version, never removed
    assert all(DAY <= set(d) for d in doc["days"]) and DAY <= set(Day("2026-01-01").row())
    assert doc["days"][-1]["source"] == "strap" and doc["days"][-1]["resting_hr"] == 52


def test_import_and_its_error(tmp_path, capsys):
    path, yesterday = export_zip(tmp_path)
    db = tmp_path / "t.db"
    code, doc = run(capsys, "--db", db, "import", path, "--json")
    assert code == 0 and set(doc) == ENVELOPE | {"counts", "first_date", "last_date"}
    assert doc["counts"] == {"cycles": 1, "sleeps": 0, "workouts": 1, "journal": 1}
    assert doc["first_date"] <= doc["last_date"] <= yesterday

    code, doc = run(capsys, "--db", db, "import", tmp_path / "missing.zip", "--json")
    assert code == 2 and doc["ok"] is False and doc["error"]["code"] == "bad_export"
    assert doc["counts"] is None and "\n" not in doc["error"]["message"]


def test_status_offline_does_not_touch_bluetooth(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ble, "StrapLink", failing_link(AssertionError("used Bluetooth")))
    code, doc = run(capsys, "--db", synced_db(tmp_path), "status", "--offline", "--json")
    assert code == 0 and set(doc) == ENVELOPE | {"strap", "database"}
    assert doc["strap"] is None and set(doc["database"]) == DATABASE and set(doc["database"]["counts"]) == COUNTS
    assert doc["database"]["counts"]["biometric_records"] == 7800 and doc["database"]["last_sync"]


def test_last_sync_ignores_incomplete_syncs(tmp_path, capsys):
    db = tmp_path / "t.db"
    store = Store(db)
    with store.db:
        store.db.execute("INSERT INTO syncs VALUES (100, 200, 1, 1, 1)")
        store.db.execute("INSERT INTO syncs VALUES (300, 400, 1, 1, 0)")
    assert store.last_sync() == (200, 1, 1)
    store.close()

    code, doc = run(capsys, "--db", db, "status", "--offline", "--json")
    assert code == 0 and doc["database"]["last_sync"] == timestamp(200)


def test_status_with_a_strap(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ble, "StrapLink", FakeLink)
    code, doc = run(capsys, "--db", tmp_path / "t.db", "status", "--json")
    assert code == 0 and set(doc["strap"]) == STRAP
    assert doc["strap"] == {"name": "SYNTHETIC STRAP", "battery_pct": 81.5, "firmware": "1.2.3.4",
                            "unsynced_hours": 2.0, "memory_days": 14}
    assert doc["database"]["exists"] is False
    assert not (tmp_path / "t.db").exists()  # looking doesn't create a database

    assert main(["--db", str(tmp_path / "t.db"), "status"]) == 0
    text = capsys.readouterr().out
    assert "battery: 82%" in text and "unsynced: ~2.0 hours" in text and "last sync: never" in text


def test_sync(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ble, "StrapLink", FakeLink)
    code, doc = run(capsys, "--db", tmp_path / "t.db", "sync", "--json")
    assert code == 0 and set(doc) == ENVELOPE | SYNC
    assert (doc["complete"], doc["chunks"], doc["new_records"]) == (True, 1, 2)
    assert doc["newest_record"].startswith("2026-")


def test_sync_json_writes_progress_to_stderr(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ble, "StrapLink", FakeLink)
    code = main(["--db", str(tmp_path / "t.db"), "sync", "--json"])
    captured = capsys.readouterr()
    assert code == 0 and captured.out.count("\n") == 1
    assert json.loads(captured.out)["complete"] is True
    events = [json.loads(line) for line in captured.err.splitlines() if line.startswith("{")]
    assert events == [
        {"type": "sync_progress", "phase": "connected", "strap_name": "SYNTHETIC STRAP"},
        {"type": "sync_progress", "phase": "downloading", "chunks": 1, "records": 2, "newest": 1_790_000_001},
    ]


@pytest.mark.parametrize("error,code", [
    (ble.StrapNotFound("x"), "strap_not_found"),
    (ble.StrapNotPaired("two\nlines"), "strap_not_paired"),
    (asyncio.TimeoutError(), "strap_timeout"),
    (BleakError("something\nodd"), "bluetooth_error"),
])
def test_strap_errors_are_one_line(tmp_path, capsys, monkeypatch, error, code):
    monkeypatch.setattr(ble, "StrapLink", failing_link(error))
    db = synced_db(tmp_path)
    for command in ("sync", "status"):
        status, doc = run(capsys, "--db", db, command, "--json")
        assert status == 2 and doc["ok"] is False and doc["error"]["code"] == code
        assert "\n" not in doc["error"]["message"]
    assert set(doc["database"]) == DATABASE  # status still reports what is stored

    for command in (["sync"], ["status"], ["live", "--seconds", "1"]):
        assert main(["--db", str(db), *command]) == 2
        captured = capsys.readouterr()
        assert captured.err.startswith("offbeat: ") and captured.err.count("\n") == 1 and captured.out == ""


def test_bluetooth_off_and_denied():
    from bleak import exc

    reasons = exc.BleakBluetoothNotAvailableReason
    off = exc.BleakBluetoothNotAvailableError("off", reasons.POWERED_OFF)
    denied = exc.BleakBluetoothNotAvailableError("no", reasons.DENIED_BY_USER)
    assert strap.describe_error(off)[0] == "bluetooth_off"
    assert strap.describe_error(denied)[0] == "bluetooth_denied"


def test_connecting_gives_up(monkeypatch):
    class Hangs(FakeLink):
        async def __aenter__(self):
            await asyncio.sleep(60)

    monkeypatch.setattr(ble, "StrapLink", Hangs)
    monkeypatch.setattr(strap, "CONNECT_TIMEOUT", 0.05)

    async def go():
        async with strap.connect(scan_timeout=0, pairing_timeout=0):
            pass

    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(go())


def test_unreadable_database(tmp_path, capsys):
    db = tmp_path / "broken.db"
    db.write_bytes(b"this is not a database" * 100)
    for command in (["report"], ["status", "--offline"]):
        code, doc = run(capsys, "--db", db, *command, "--json")
        assert code == 2 and doc["error"]["code"] == "database_error"
    assert main(["--db", str(db), "report"]) == 2
    assert capsys.readouterr().err.count("\n") == 1


def test_read_commands_do_not_create_missing_db(tmp_path, capsys):
    missing = tmp_path / "does_not_exist.db"
    code, doc = run(capsys, "--db", missing, "report", "--days", 7, "--json")
    assert code == 0 and doc["ok"] is True and doc["days"] == []
    assert not missing.exists()

    code, doc = run(capsys, "--db", missing, "report", "--days", 7, "--with-normals", "--json")
    assert code == 0 and doc["ok"] is True and doc["days"] == [] and doc["normals"] == []
    assert not missing.exists()

    code, doc = run(capsys, "--db", missing, "day", "2026-04-01", "--json")
    assert code == 0 and doc["ok"] is True and doc["date"] == "2026-04-01"
    assert doc["minutes"] == [] and doc["activities"] == [] and doc["stages"]["available"] is False
    assert isinstance(doc["sport_catalog"], list) and len(doc["sport_catalog"]) > 0
    assert not missing.exists()

    assert main(["--db", str(missing), "life", "--json"]) == 0
    life_doc = json.loads(capsys.readouterr().out)
    assert life_doc["health_monitor"]["available"] is True or life_doc["health_monitor"]["available"] is False
    assert "profile" in life_doc and "sleep_coach" in life_doc
    assert not missing.exists()

    assert main(["--db", str(missing), "report", "--period", "weekly", "--json"]) == 0
    weekly_doc = json.loads(capsys.readouterr().out)
    assert weekly_doc["period"] == "weekly" and weekly_doc["days_with_data"] == 0
    assert not missing.exists()

    assert main(["--db", str(missing), "workouts", "--json"]) == 0
    workouts_doc = json.loads(capsys.readouterr().out)
    assert workouts_doc == []
    assert not missing.exists()


def test_report_with_normals(tmp_path, capsys):
    db = synced_db(tmp_path)
    code, doc = run(capsys, "--db", db, "report", "--days", 3, "--with-normals", "--json")
    assert code == 0 and doc["ok"] is True
    assert set(doc) == ENVELOPE | {"days_requested", "days", "normals"}
    assert len(doc["normals"]) == len(doc["days"]) == 3
    assert all({"date", "source", "metrics", "flags"} <= set(n) for n in doc["normals"])


def test_day_json_with_data_and_invalid_date(tmp_path, capsys):
    db = synced_db(tmp_path)
    code, rep = run(capsys, "--db", db, "report", "--days", 3, "--json")
    target_date = rep["days"][-1]["date"]

    code, doc = run(capsys, "--db", db, "day", target_date, "--json")
    assert code == 0 and doc["ok"] is True
    assert set(doc) == ENVELOPE | {"date", "minutes", "activities", "sport_catalog", "stages"}
    assert doc["date"] == target_date and len(doc["minutes"]) > 0
    assert doc["stages"]["date"] == target_date

    code, err = run(capsys, "--db", db, "day", "not-a-date", "--json")
    assert code == 2 and err["ok"] is False and err["error"]["code"] == "invalid_date"


def test_workouts_restore_json(tmp_path, capsys):
    db = synced_db(tmp_path)
    wid = "strap:1790000000"
    assert main(["--db", str(db), "workouts", "--dismiss", wid, "--json"]) == 0
    dismissed = json.loads(capsys.readouterr().out)
    assert dismissed["workout_id"] == wid and dismissed["status"] == "dismissed"

    assert main(["--db", str(db), "workouts", "--restore", wid, "--json"]) == 0
    restored = json.loads(capsys.readouterr().out)
    assert restored["workout_id"] == wid and restored["status"] == "restored"


def test_live_json_ndjson_and_error(tmp_path, capsys, monkeypatch):
    async def fake_start_live(link, on_hr):
        on_hr(72, [830, 845])
        on_hr(74, [810])

    async def fake_stop_live(link):
        pass

    from offbeat import cli as cli_mod
    monkeypatch.setattr(ble, "StrapLink", FakeLink)
    monkeypatch.setattr(cli_mod, "start_live_hr", fake_start_live)
    monkeypatch.setattr(cli_mod, "stop_live_hr", fake_stop_live)

    code = main(["--db", str(tmp_path / "t.db"), "live", "--seconds", "0.01", "--json"])
    assert code == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert lines[0] == {"type": "state", "phase": "connecting", "running": True}
    assert lines[1]["type"] == "state" and lines[1]["phase"] == "streaming" and lines[1]["strap_name"] == "SYNTHETIC STRAP"
    hr_lines = [e for e in lines if e["type"] == "hr"]
    assert len(hr_lines) == 2 and hr_lines[0]["bpm"] == 72 and hr_lines[0]["rr_ms"] == [830, 845]
    assert lines[-1] == {"type": "state", "phase": "stopped", "running": False}

    monkeypatch.setattr(ble, "StrapLink", failing_link(ble.StrapNotFound("nope")))
    code = main(["--db", str(tmp_path / "t.db"), "live", "--seconds", "0.01", "--json"])
    assert code == 2
    err_lines = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert err_lines[-1]["type"] == "state" and err_lines[-1]["phase"] == "failed"
    assert err_lines[-1]["error"]["code"] == "strap_not_found"
