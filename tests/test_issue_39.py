"""Unit tests for Issue #39: haptic smart alarm, Linux/Windows BLE, and TCX / Apple Health exports."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from bleak.exc import BleakError

from offbeat import alarm, ble, doctor
from offbeat.apple_health import build_apple_health_json, write_apple_health_json
from offbeat.cli import main
from offbeat.profile import update_profile
from offbeat.store import Sample, Store, default_db_path
from offbeat.tcx import TCX_NS, export_workouts_tcx, map_tcx_sport, workout_to_tcx
from offbeat.web.jobs import AlarmJob, StrapGate
from offbeat.web.server import POST_ROUTES
from offbeat.whoop5 import crc16_modbus, crc32


# --- helpers ----------------------------------------------------------------------------------------------------

def _cmd_response(command: int, result: int, data: bytes = b"", seq: int = 1) -> bytes:
    """Build a CRC-valid format-1 COMMAND_RESPONSE (type 36) frame."""
    body = bytearray([36, seq, command, seq, result]) + data
    while len(body) % 4:
        body.append(0)
    header = bytearray([0xAA, 0x01]) + struct.pack("<H", len(body) + 4) + bytes([0x00, 0x01])
    header += struct.pack("<H", crc16_modbus(bytes(header)))
    return bytes(header + body + struct.pack("<I", crc32(bytes(body))))


class _FakeGattClient:
    def __init__(self, link: ble.StrapLink, replies: list[bytes | None]) -> None:
        self.link = link
        self.replies = list(replies)
        self.sent: list[bytes] = []

    async def write_gatt_char(self, _uuid, data, response=True):
        self.sent.append(bytes(data))
        reply = self.replies.pop(0) if self.replies else None
        if reply is not None:
            asyncio.get_running_loop().call_soon(self.link._on_notify, ble.FROM_STRAP[0], reply)


def _seed_workout_db(tmp_path: Path, today: dt.date | None = None) -> tuple[Path, dt.date]:
    """Create a synthetic SQLite DB with one night of sleep + one 30-min running workout."""
    d = today or dt.date.today()
    tz = dt.datetime.now().astimezone().tzinfo
    db = tmp_path / "offbeat.db"
    with Store(db) as store:
        update_profile(store, {"age": 32, "sex": "male", "height_cm": 178, "weight_kg": 74, "max_hr": 188})
        # Night sleep: 23:00 previous day to 06:30 today (1 sample every 5s to keep fast)
        sleep_start = int(dt.datetime.combine(d - dt.timedelta(days=1), dt.time(23, 0), tz).timestamp())
        sleep_end = int(dt.datetime.combine(d, dt.time(6, 30), tz).timestamp())
        rows = []
        steps = 0
        for t in range(sleep_start, sleep_end, 5):
            rows.append((t, 0, 52, json.dumps([1140, 1160]), 34.1, 97, "SLEEP", "still", steps, 0.01))
        # Morning run: 08:00 to 08:30 today (1 Hz samples)
        run_start = int(dt.datetime.combine(d, dt.time(8, 0), tz).timestamp())
        run_end = run_start + 30 * 60
        for idx, t in enumerate(range(run_start, run_end)):
            steps = (steps + (3 if idx % 1 == 0 else 0)) % 65536
            hr = 152 + (idx % 10)
            rows.append((t, 0, hr, json.dumps([390, 395]), 34.5, None, "WAKE", "run", steps, 0.65))
        with store.db:
            store.db.executemany("INSERT INTO biometrics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return db, d


# --- Part 1: Haptic smart alarm ---------------------------------------------------------------------------------

def test_alarm_commands_allowlisted_and_destructive_blocked():
    assert {66, 67, 69}.issubset(ble.ALLOWED_COMMANDS)
    for forbidden in (1, 16, 68, 120, 124):
        assert forbidden not in ble.ALLOWED_COMMANDS


def test_alarm_request_builders_protocol_wire_format():
    ts = 1_765_700_000
    # rev1: [0x01][alarmTime u32][field u16] = 7 bytes
    rev1 = alarm.build_set_alarm_args(ts, revision=1, field=7)
    assert len(rev1) == 7
    assert struct.unpack("<BIH", rev1) == (1, ts, 7)

    # rev4: [0x04][alarmId u8][alarmTime u32][field u16][12B AlarmHapticsPattern] = 20 bytes
    pat = alarm.AlarmHapticsPattern(effects=(1, 2, 3, 4, 5, 6, 7, 8), loop_control_for_effects=2, overall_loop_control=3, duration_seconds=45)
    rev4 = alarm.build_set_alarm_args(ts, revision=4, alarm_id=2, field=0, haptics=pat)
    assert len(rev4) == 20
    assert struct.unpack("<BBIH8BHBB", rev4) == (4, 2, ts, 0, 1, 2, 3, 4, 5, 6, 7, 8, 2, 3, 45)

    assert alarm.build_get_alarm_args(revision=1) == b"\x01"
    assert alarm.build_get_alarm_args(revision=4, alarm_id=2) == b"\x04\x02"
    assert alarm.build_disable_alarm_args(revision=1) == b"\x01\xff"
    assert alarm.build_disable_alarm_args(revision=4, alarm_id=3) == b"\x04\x03"

    with pytest.raises(ValueError):
        alarm.build_set_alarm_args(ts, revision=2)


def test_parse_alarm_time_input():
    tz = dt.timezone.utc
    now = dt.datetime(2026, 12, 13, 22, 0, tzinfo=tz)
    # 07:00 is tomorrow
    ts_tom = alarm.parse_alarm_time_input("07:00", now=now)
    assert dt.datetime.fromtimestamp(ts_tom, tz) == dt.datetime(2026, 12, 14, 7, 0, tzinfo=tz)
    # 23:30 is today
    ts_tod = alarm.parse_alarm_time_input("23:30", now=now)
    assert dt.datetime.fromtimestamp(ts_tod, tz) == dt.datetime(2026, 12, 13, 23, 30, tzinfo=tz)
    # ISO datetime (local and UTC 'Z')
    ts_iso = alarm.parse_alarm_time_input("2026-12-15T06:45", now=now)
    assert dt.datetime.fromtimestamp(ts_iso, tz) == dt.datetime(2026, 12, 15, 6, 45, tzinfo=tz)
    ts_z = alarm.parse_alarm_time_input("2026-12-15T06:45:00Z", now=now)
    assert dt.datetime.fromtimestamp(ts_z, tz) == dt.datetime(2026, 12, 15, 6, 45, tzinfo=tz)
    # Raw unix timestamp
    assert alarm.parse_alarm_time_input("1765700000", now=now) == 1_765_700_000
    # Invalid & out-of-range
    with pytest.raises(ValueError):
        alarm.parse_alarm_time_input("25:99", now=now)
    with pytest.raises(ValueError):
        alarm.parse_alarm_time_input("1999-01-01T07:00:00Z", now=now)


def test_parse_get_alarm_body_variants():
    ts = 1_765_700_000
    tz = dt.timezone.utc
    # Raw u32
    d_raw = alarm.parse_get_alarm_body(struct.pack("<I", ts), tz=tz)
    assert d_raw["enabled"] is True and d_raw["alarm_unix_s"] == ts
    # rev1 prefixed
    d_rev1 = alarm.parse_get_alarm_body(struct.pack("<BI", 1, ts), tz=tz)
    assert d_rev1["enabled"] is True and d_rev1["revision"] == 1 and d_rev1["alarm_unix_s"] == ts
    # rev4 prefixed with alarm_id
    d_rev4 = alarm.parse_get_alarm_body(struct.pack("<BBI", 4, 1, ts), tz=tz)
    assert d_rev4["enabled"] is True and d_rev4["revision"] == 4 and d_rev4["alarm_id"] == 1 and d_rev4["alarm_unix_s"] == ts
    # Disabled (0 or 0xFFFFFFFF)
    assert alarm.parse_get_alarm_body(struct.pack("<BI", 1, 0), tz=tz)["enabled"] is False
    assert alarm.parse_get_alarm_body(struct.pack("<I", 0xFFFFFFFF), tz=tz)["enabled"] is False
    assert alarm.parse_get_alarm_body(b"", tz=tz)["enabled"] is False


def test_alarm_roundtrip_over_mocked_ble_link():
    ts = 1_765_700_000

    async def run():
        link = ble.StrapLink()
        link.name = "WHOOP 5.0 (mock)"
        link.client = _FakeGattClient(
            link,
            [
                _cmd_response(66, 1, b"\x01"),
                _cmd_response(67, 1, struct.pack("<BI", 1, ts)),
                _cmd_response(69, 1, b"\x01"),
            ],
        )
        r_set = await alarm.set_alarm_on_link(link, ts, tz=dt.timezone.utc)
        r_get = await alarm.get_alarm_on_link(link, tz=dt.timezone.utc)
        r_off = await alarm.disable_alarm_on_link(link)
        return r_set, r_get, r_off, len(link.client.sent)

    r_set, r_get, r_off, writes = asyncio.run(run())
    assert writes == 3
    assert r_set["ok"] is True and r_set["enabled"] is True and r_set["alarm_unix_s"] == ts
    assert r_get["ok"] is True and r_get["enabled"] is True and r_get["alarm_unix_s"] == ts
    assert r_off["ok"] is True and r_off["enabled"] is False


def test_alarm_defaults_use_whoop5_mg_revisions():
    ts = 1_765_700_000

    async def run():
        link = ble.StrapLink()
        link.name = "WHOOP 5.0 (mock)"
        link.client = _FakeGattClient(
            link,
            [
                _cmd_response(66, 1, b"\x04\x01"),
                _cmd_response(67, 1, struct.pack("<BBI", 4, 1, ts)),
                _cmd_response(69, 1, b"\x02\x01"),
            ],
        )
        await alarm.set_alarm_on_link(link, ts, tz=dt.timezone.utc)
        await alarm.get_alarm_on_link(link, tz=dt.timezone.utc)
        await alarm.disable_alarm_on_link(link)
        return link.client.sent

    sent = asyncio.run(run())
    # args start at offset 11: COMMAND body is [type=35, seq, command, args...]
    assert sent[0][10] == 66 and sent[0][11] == 4 and sent[0][12] == 1
    # Default haptics tail must match the canonical WHOOP 5/MG wake pattern (not a silent pattern).
    assert sent[0][19:31] == bytes([47, 152, 0, 0, 0, 0, 0, 0, 0, 0, 7, 30])
    assert sent[1][10] == 67 and sent[1][11:13] == b"\x04\x01"
    assert sent[2][10] == 69 and sent[2][11:13] == b"\x02\x01"


def test_cli_alarm_commands_json(monkeypatch, capsys):
    ts = 1_765_700_000

    async def fake_set(alarm_unix_s, **_kw):
        return {"ok": True, "strap_name": "WHOOP-MOCK", "enabled": True, "alarm_unix_s": alarm_unix_s,
                "alarm_time": "07:00", "alarm_iso": "2026-12-14T07:00:00+00:00", "result": "SUCCESS"}

    async def fake_get(**_kw):
        return {"ok": True, "strap_name": "WHOOP-MOCK", "enabled": True, "alarm_unix_s": ts,
                "alarm_time": "07:00", "alarm_iso": "2026-12-14T07:00:00+00:00", "result": "SUCCESS"}

    async def fake_off(**_kw):
        return {"ok": True, "strap_name": "WHOOP-MOCK", "enabled": False, "alarm_unix_s": None,
                "alarm_time": None, "alarm_iso": None, "result": "SUCCESS"}

    monkeypatch.setattr(alarm, "set_alarm", fake_set)
    monkeypatch.setattr(alarm, "get_alarm", fake_get)
    monkeypatch.setattr(alarm, "disable_alarm", fake_off)

    assert main(["alarm", "set", "07:00", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is True and doc["command"] == "alarm" and doc["action"] == "set" and doc["enabled"] is True

    assert main(["alarm", "show", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is True and doc["action"] == "show" and doc["alarm_unix_s"] == ts

    assert main(["alarm", "off", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is True and doc["action"] == "off" and doc["enabled"] is False

    # Invalid time fails cleanly in --json mode
    assert main(["alarm", "set", "not-a-time", "--json"]) == 2
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False and err["error"]["code"] == "invalid_time"


def test_web_alarm_job_and_post_route_protection():
    assert "/api/alarm" in POST_ROUTES
    gate = StrapGate()
    job = AlarmJob(gate, demo=True)
    ts = 1_765_700_000
    assert job.start("set", ts) is True
    # Wait briefly for demo thread to finish
    import time
    for _ in range(30):
        if not job.snapshot()["running"]:
            break
        time.sleep(0.05)
    snap = job.snapshot()
    assert snap["running"] is False and snap["ok"] is True and snap["enabled"] is True and snap["alarm_unix_s"] == ts


# --- Part 2: Linux/Windows experimental BLE ---------------------------------------------------------------------

def test_os_aware_default_db_path():
    home = Path("/Users/tester")
    assert default_db_path("darwin", {}, home) == home / "Library" / "Application Support" / "offbeat" / "offbeat.db"
    assert default_db_path("linux", {}, home) == home / ".local" / "share" / "offbeat" / "offbeat.db"
    assert default_db_path("linux", {"XDG_DATA_HOME": "/srv/data"}, home) == Path("/srv/data/offbeat/offbeat.db")
    assert default_db_path("win32", {"LOCALAPPDATA": "/WinLocal"}, home) == Path("/WinLocal/offbeat/offbeat.db")
    assert default_db_path("win32", {}, home) == home / "AppData" / "Local" / "offbeat" / "offbeat.db"
    assert default_db_path("linux", {"OFFBEAT_DB": "/custom/my.db"}, home) == Path("/custom/my.db")


@pytest.mark.parametrize("msg,expected", [
    ("Encryption is insufficient.", True),
    ("Authentication is insufficient.", True),
    ("org.bluez.Error.NotAuthorized: Not authorized", True),
    ("org.bluez.Error.AuthenticationFailed", True),
    ("Insufficient Authentication (ATT error: 0x05)", True),
    ("WinRT error 0x80070005: Access is denied.", True),
    ("Protocol Error 0x0F: Insufficient Encryption", True),
    ("Device is not paired", True),
    ("Device disconnected unexpectedly", False),
    ("GATT service not found", False),
])
def test_is_pairing_error_cross_platform(msg, expected):
    assert ble._is_pairing_error(BleakError(msg)) is expected


def test_doctor_platform_check_os_aware():
    mac = doctor.check_platform("darwin")
    assert mac.status == doctor.OK and "macOS" in mac.message

    lin = doctor.check_platform("linux")
    assert lin.status == doctor.WARN and "BlueZ" in lin.message and "linux-windows-ble.md" in (lin.fix or "")

    win = doctor.check_platform("win32")
    assert win.status == doctor.WARN and "WinRT" in win.message and "linux-windows-ble.md" in (win.fix or "")

    other = doctor.check_platform("freebsd14")
    assert other.status == doctor.WARN


# --- Part 3: Standard exports (TCX & Apple Health JSON) ---------------------------------------------------------

def test_map_tcx_sport():
    assert map_tcx_sport("Running") == "Running"
    assert map_tcx_sport("Trail Run") == "Running"
    assert map_tcx_sport("Cycling / Cardio") == "Biking"
    assert map_tcx_sport("Indoor Cycling") == "Biking"
    assert map_tcx_sport("Strength / Functional") == "Other"
    assert map_tcx_sport("Table Tennis") == "Other"


def test_workout_to_tcx_xml_structure():
    start_ts = 1_765_700_000
    samples = [Sample(start_ts + i, 150 + (i % 5), (), 34.2, None, "WAKE", i, "run", 0.6) for i in range(120)]
    workout = {
        "id": f"strap:{start_ts}",
        "date": "2025-12-14",
        "start": "08:00",
        "end": "08:02",
        "start_ts": start_ts,
        "end_ts": start_ts + 120,
        "duration_min": 2,
        "label": "Running",
        "avg_hr": 152,
        "max_hr": 154,
        "calories_kcal": 28,
        "strain": 5.4,
    }
    xml_text = workout_to_tcx(workout, samples)
    root = ET.fromstring(xml_text)
    assert root.tag == f"{{{TCX_NS}}}TrainingCenterDatabase"
    ns = {"t": TCX_NS}
    act = root.find("t:Activities/t:Activity", ns)
    assert act is not None and act.attrib["Sport"] == "Running"
    lap = act.find("t:Lap", ns)
    assert lap is not None
    assert lap.findtext("t:TotalTimeSeconds", namespaces=ns) == "120.0"
    assert lap.findtext("t:Calories", namespaces=ns) == "28"
    assert lap.findtext("t:AverageHeartRateBpm/t:Value", namespaces=ns) == "152"
    assert lap.findtext("t:MaximumHeartRateBpm/t:Value", namespaces=ns) == "154"
    tps = lap.findall("t:Track/t:Trackpoint", ns)
    assert len(tps) == 120
    assert tps[0].findtext("t:HeartRateBpm/t:Value", namespaces=ns) == "150"
    assert "Offbeat" in (act.findtext("t:Notes", namespaces=ns) or "")


def test_export_tcx_and_apple_health_json_and_csv_backcompat(tmp_path, capsys):
    db, today = _seed_workout_db(tmp_path)

    # 1. Default CSV export stays 100% backwards-compatible
    csv_dir = tmp_path / "csv_out"
    assert main(["--db", str(db), "export", "--out", str(csv_dir), "--days", "7"]) == 0
    assert (csv_dir / "daily.csv").is_file() and (csv_dir / "seconds.csv").is_file()
    capsys.readouterr()

    # 2. TCX export via CLI
    tcx_dir = tmp_path / "tcx_out"
    assert main(["--db", str(db), "export", "--format", "tcx", "--out", str(tcx_dir), "--days", "7", "--json"]) == 0
    tcx_doc = json.loads(capsys.readouterr().out)
    assert tcx_doc["ok"] is True and tcx_doc["format"] == "tcx" and tcx_doc["count"] >= 1
    tcx_file = Path(tcx_doc["files"][0])
    assert tcx_file.suffix == ".tcx" and tcx_file.is_file()
    root = ET.fromstring(tcx_file.read_text(encoding="utf-8"))
    assert root.tag == f"{{{TCX_NS}}}TrainingCenterDatabase"

    # 3. Apple Health JSON export via CLI
    ah_dir = tmp_path / "ah_out"
    assert main(["--db", str(db), "export", "--format", "apple-health-json", "--out", str(ah_dir), "--days", "7", "--json"]) == 0
    ah_doc = json.loads(capsys.readouterr().out)
    assert ah_doc["ok"] is True and ah_doc["format"] == "apple-health-json"
    ah_file = Path(ah_doc["files"][0])
    assert ah_file.name == "apple-health.json" and ah_file.is_file()
    payload = json.loads(ah_file.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1 and payload["generator"] == "offbeat"
    assert len(payload["daily"]) >= 1
    assert len(payload["sleep"]) >= 1
    assert len(payload["workouts"]) >= 1
    assert payload["workouts"][0]["avg_hr_bpm"] >= 140

    # Also test direct helpers
    with Store(db) as store:
        written = export_workouts_tcx(store, tmp_path / "tcx_direct", days=7, today=today)
        assert len(written) >= 1
        direct_json = write_apple_health_json(store, tmp_path / "custom.json", days=7, today=today)
        assert direct_json.name == "custom.json" and direct_json.is_file()
        built = build_apple_health_json(store, days=7, today=today)
        assert built["daily"][-1]["date"] == today.isoformat()
