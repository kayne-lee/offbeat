"""Tests for CLI `--json` schemas, non-interactive flags, and single-line errors."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
from pathlib import Path

import pytest
import synth
from bleak.exc import BleakError

import offbeat.ble as ble
from offbeat import cli
from offbeat.store import Store
from test_metrics import fill
from test_sync import history_end, r18_at
from test_whoop_export import CYCLES, make_zip

UTC = dt.timezone.utc


class FakeStrapLink:
    """In-memory StrapLink stub for testing CLI status & sync without Bluetooth."""

    def __init__(self, *, name="WHOOP 5.0-SYNTH", hello_fields=None, range_fields=None, sync_frames=None, error=None):
        self.name = name
        self.hello_fields = hello_fields or {"battery_tenths": 825, "fw_major": 50, "fw_minor": 34, "fw_patch": 2, "fw_build": 0}
        self.range_fields = range_fields or {"pages_behind": 490, "total_pages": 131072}
        self.sync_frames = list(sync_frames or [])
        self.error = error
        self.listeners = []
        self.sent = []

    async def __aenter__(self):
        if self.error is not None:
            raise self.error
        return self

    async def __aexit__(self, *exc):
        return None

    async def request(self, command: int, args: bytes = b"", timeout: float = 3, min_len: int = 0):
        if command == 145:
            return {"fields": self.hello_fields}
        if command == 34:
            return {"fields": self.range_fields}
        return None

    async def send(self, command: int, args: bytes = b""):
        self.sent.append((command, args))
        if command == 22:  # SEND_HISTORICAL_DATA
            for raw in self.sync_frames:
                for fn in self.listeners:
                    fn(raw)


def test_doctor_json_cli(tmp_path, capsys):
    db = tmp_path / "doctor.db"
    rc = cli.main(["--db", str(db), "doctor", "--no-bluetooth", "--json"])
    assert rc == 0
    out = capsys.readouterr()
    data = json.loads(out.out)
    assert data["schema_version"] == 1
    assert data["command"] == "doctor"
    assert data["ok"] is True
    assert isinstance(data["checks"], list) and len(data["checks"]) == 8
    for c in data["checks"]:
        assert set(c) == {"name", "status", "summary", "details", "fix"}
    assert not db.exists()


def test_status_offline_json_and_human(tmp_path, capsys):
    db = tmp_path / "status.db"
    rc = cli.main(["--db", str(db), "status", "--offline", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["schema_version"] == 1
    assert data["command"] == "status"
    assert data["ok"] is True
    assert data["strap"] is None
    assert data["database"]["exists"] is False
    assert data["database"]["counts"]["biometrics"] == 0
    assert not db.exists()

    rc = cli.main(["--db", str(db), "status", "--offline"])
    assert rc == 0
    human = capsys.readouterr().out
    assert "database:" in human and "last sync: never" in human


def test_status_json_with_mocked_strap_and_error(tmp_path, monkeypatch, capsys):
    db = tmp_path / "status.db"
    monkeypatch.setattr(ble, "StrapLink", lambda **_kw: FakeStrapLink())
    rc = cli.main(["--db", str(db), "status", "--json", "--no-pair-wait", "--timeout", "1"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True
    assert data["strap"]["connected"] is True
    assert data["strap"]["battery_pct"] == 82.5
    assert data["strap"]["firmware"] == "50.34.2.0"
    assert data["strap"]["unsynced_hours"] == 2.0

    # StrapNotFound produces structured error JSON + exit code 2
    monkeypatch.setattr(ble, "StrapLink", lambda **_kw: FakeStrapLink(error=ble.StrapNotFound("No strap found.")))
    rc = cli.main(["--db", str(db), "status", "--json"])
    assert rc == 2
    err_data = json.loads(capsys.readouterr().out)
    assert err_data["ok"] is False
    assert err_data["strap"] is None
    assert err_data["error"]["code"] == "strap_not_found"
    assert "\n" not in err_data["error"]["message"]
    assert "database" in err_data


def test_report_json_and_default_human(tmp_path, capsys):
    db = tmp_path / "report.db"
    store = Store(db)
    try:
        today = dt.datetime.now().astimezone().date()
        tz = dt.datetime.now().astimezone().tzinfo
        night = dt.datetime.combine(today - dt.timedelta(days=1), dt.time(23, 0), tz)
        fill(store, night, 7 * 3600, "SLEEP", 54)
        fill(store, night + dt.timedelta(hours=7), 1800, "WAKE", 125, steps=200)
    finally:
        store.close()

    rc = cli.main(["--db", str(db), "report", "--days", "3", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["schema_version"] == 1
    assert data["command"] == "report"
    assert data["ok"] is True
    assert data["days_requested"] == 3
    assert len(data["days"]) == 3
    assert set(data["baseline"]) == {"hrv_ms", "resting_hr", "asleep_h", "strain", "recovery"}
    latest = data["days"][-1]
    assert latest["source"] == "strap"
    assert latest["asleep_h"] == 7.0
    assert latest["resting_hr"] == 54.0

    # Default output remains human-readable table
    rc = cli.main(["--db", str(db), "report", "--days", "3"])
    assert rc == 0
    table = capsys.readouterr().out
    assert "date" in table and "strap" in table


def test_import_json_success_and_error(tmp_path, capsys):
    db = tmp_path / "imp.db"
    zpath = make_zip(tmp_path, CYCLES)
    rc = cli.main(["--db", str(db), "import", str(zpath), "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["schema_version"] == 1
    assert data["command"] == "import"
    assert data["ok"] is True
    assert data["counts"] == {"cycles": 2, "workouts": 1}
    assert data["first"] == "2026-12-01" and data["last"] == "2026-12-03"

    # Bad export path -> exit 2 + JSON error
    rc = cli.main(["--db", str(db), "import", str(tmp_path / "nope.zip"), "--json"])
    assert rc == 2
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False
    assert err["error"]["code"] == "export_error"
    assert "\n" not in err["error"]["message"]


def test_sync_json_success_and_error(tmp_path, monkeypatch, capsys):
    db = tmp_path / "sync.db"
    frames = [
        r18_at(1_790_000_000, 1, hr=58),
        r18_at(1_790_000_001, 2, hr=59),
        history_end(b"TOKEN123"),
        synth.short_metadata(3),  # HISTORY_COMPLETE
    ]
    monkeypatch.setattr(ble, "StrapLink", lambda **_kw: FakeStrapLink(sync_frames=frames))
    rc = cli.main(["--db", str(db), "sync", "--json", "--no-pair-wait", "--idle-seconds", "1"])
    assert rc == 0
    captured = capsys.readouterr()
    # Stdout must be strictly valid JSON (no carriage-return progress output)
    data = json.loads(captured.out)
    assert data["schema_version"] == 1
    assert data["command"] == "sync"
    assert data["ok"] is True
    assert data["strap_name"] == "WHOOP 5.0-SYNTH"
    assert data["chunks"] == 1
    assert data["records"] == 2
    assert data["complete"] is True
    assert data["newest_unix"] == 1_790_000_001

    monkeypatch.setattr(ble, "StrapLink", lambda **_kw: FakeStrapLink(error=ble.StrapNotPaired("Strap is not paired.")))
    rc = cli.main(["--db", str(db), "sync", "--json"])
    assert rc == 2
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False
    assert err["error"]["code"] == "strap_not_paired"
    assert "\n" not in err["error"]["message"]


def test_strap_link_no_pair_wait_fails_immediately_with_single_line_error(capsys):
    class FakeClient:
        is_connected = True

        async def start_notify(self, _uuid, _cb):
            raise BleakError("Encryption is insufficient")

        async def disconnect(self):
            self.is_connected = False

    link = ble.StrapLink(pair_timeout=0.0, quiet=True)
    link.client = FakeClient()
    with pytest.raises(ble.StrapNotPaired) as exc_info:
        asyncio.run(link._start_notify(ble.FROM_STRAP[0]))
    assert "\n" not in str(exc_info.value)
    assert capsys.readouterr().out == ""
