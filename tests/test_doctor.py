"""`offbeat doctor`, with Bluetooth mocked: no strap or radio is needed."""
import asyncio
import json
import re
import subprocess

import bleak
import pytest
from bleak.exc import BleakError

from agent_data import synced_db
from offbeat import ble, doctor, strap
from offbeat.cli import main
from offbeat.store import Store

PAIRED = {"error": None, "message": None, "visible": True, "paired": True}
NOWHERE = {"error": None, "message": None, "visible": False, "paired": None}


def mock_probe(monkeypatch, **result):
    monkeypatch.setattr(doctor, "run_probe", lambda scan_timeout, connect: {**NOWHERE, **result})


def statuses(checks):
    return {c.id: c.status for c in checks}


def test_json_schema_and_all_checks(tmp_path, capsys, monkeypatch):
    mock_probe(monkeypatch, **PAIRED)
    code = main(["--db", str(synced_db(tmp_path)), "doctor", "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert code == 0
    assert set(doc) == {"schema_version", "command", "ok", "error", "checks"} and doc["command"] == "doctor"
    assert [c["id"] for c in doc["checks"]] == [
        "python", "platform", "uv", "bluetooth", "strap_visible", "strap_paired", "database", "dashboard",
        "extra_mcp", "extra_ml"]
    assert all(set(c) == {"id", "status", "message", "fix"} for c in doc["checks"])
    assert all(c["status"] in ("ok", "warn", "fail", "skip") for c in doc["checks"])


def test_no_strap_is_not_a_blocker(tmp_path, monkeypatch):
    mock_probe(monkeypatch)
    checks = doctor.run_checks(tmp_path / "new.db")
    got = statuses(checks)
    assert got["bluetooth"] == "ok" and got["strap_visible"] == "warn" and got["strap_paired"] == "skip"
    assert got["database"] == "warn" and got["dashboard"] == "ok"
    assert doctor.report(checks)["ok"] is True
    assert not (tmp_path / "new.db").exists()  # checking doesn't create anything


def test_unpaired_strap_says_how_to_pair(monkeypatch):
    mock_probe(monkeypatch, visible=True, paired=False)
    paired = doctor.check_bluetooth(1, True, True)[-1]
    assert paired.status == "warn" and "offbeat status" in paired.fix


def test_blocked_bluetooth_fails_the_command(tmp_path, capsys, monkeypatch):
    mock_probe(monkeypatch, error="bluetooth_off", message=strap.MESSAGES["bluetooth_off"])
    assert main(["--db", str(tmp_path / "t.db"), "doctor"]) == 1
    out = capsys.readouterr().out
    assert "Bluetooth is off" in out and "fix:" in out and "1 problem(s) block use" in out


def test_no_bluetooth_flag_never_probes(tmp_path, capsys, monkeypatch):
    def probe(*_):
        raise AssertionError("used Bluetooth")

    monkeypatch.setattr(doctor, "run_probe", probe)
    assert main(["--db", str(tmp_path / "t.db"), "doctor", "--no-bluetooth"]) == 0
    assert "not checked" in capsys.readouterr().out


def test_database_is_reported_as_counts_only(tmp_path):
    check = doctor.check_database(synced_db(tmp_path))
    assert check.status == "ok" and "7800 strap records" in check.message and "1 syncs" in check.message
    counts = check.message.split(": ", 1)[1]  # after the path: no dates, times or readings
    assert not re.search(r"\d{4}-\d\d-\d\d|\d:\d\d|bpm", counts)


def test_broken_database_and_empty_database(tmp_path):
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"not a database" * 100)
    assert doctor.check_database(broken).status == "fail"
    assert doctor.check_database(tmp_path).status == "fail"  # a folder
    Store(tmp_path / "empty.db").close()
    assert doctor.check_database(tmp_path / "empty.db").status == "warn"


def test_missing_dashboard_build(tmp_path):
    assert doctor.check_dashboard(tmp_path).status == "fail"
    (tmp_path / "index.html").write_text('<script src="/static/assets/gone.js"></script>')
    check = doctor.check_dashboard(tmp_path)
    assert check.status == "fail" and "gone.js" in check.message


def test_extras(monkeypatch):
    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda name: None)
    check = doctor.check_extra("mcp", ("mcp",), "`offbeat mcp`")
    assert check.status == "skip" and "offbeat[mcp]" in check.fix


def test_missing_uv_only_warns(monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None)
    assert doctor.check_uv().status == "warn"


# --- the child process --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("returncode,stdout,error", [
    (0, json.dumps(PAIRED) + "\n", None),
    (-6, "", "bluetooth_denied"),  # macOS aborts a process whose app has no Bluetooth permission
    (1, "", "bluetooth_error"),
])
def test_run_probe_reads_the_child(monkeypatch, returncode, stdout, error):
    monkeypatch.setattr(doctor.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, returncode, stdout, "boom\n"))
    assert doctor.run_probe(1, True)["error"] == error


def test_run_probe_times_out(monkeypatch):
    def hang(cmd, **kw):
        assert kw["timeout"] and kw["stdin"] == subprocess.DEVNULL
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(doctor.subprocess, "run", hang)
    assert doctor.run_probe(1, True)["error"] == "bluetooth_timeout"


@pytest.mark.parametrize("notify_error,paired", [
    (None, True),
    (BleakError("Encryption is insufficient."), False),
    (BleakError("odd"), None),
])
def test_probe_checks_pairing(monkeypatch, notify_error, paired):
    class Scanner:
        @staticmethod
        async def find_device_by_filter(match, timeout):
            assert match is ble.is_strap
            return object()

    class Client:
        def __init__(self, device, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

        async def start_notify(self, uuid, callback):
            if notify_error:
                raise notify_error

    monkeypatch.setattr(bleak, "BleakScanner", Scanner)
    monkeypatch.setattr(bleak, "BleakClient", Client)
    result = asyncio.run(doctor.probe(1, True))
    assert result["visible"] and result["paired"] is paired and result["error"] is None


def test_is_strap_requires_whoop5_service():
    """A WHOOP 4.0 advertising only its name must not be mistaken for a WHOOP 5/MG strap."""
    from types import SimpleNamespace

    assert ble.is_strap(SimpleNamespace(name="WHOOP 5B00418585"), SimpleNamespace(service_uuids=[ble.SERVICE]))
    assert not ble.is_strap(SimpleNamespace(name="WHOOP 4A0607310"),
                            SimpleNamespace(service_uuids=["0000180d-0000-1000-8000-00805f9b34fb"]))
    assert not ble.is_strap(SimpleNamespace(name="WHOOP 4A0607310"), SimpleNamespace(service_uuids=[]))


def test_probe_reports_bluetooth_off(monkeypatch):
    from bleak import exc

    class Scanner:
        @staticmethod
        async def find_device_by_filter(match, timeout):
            raise exc.BleakBluetoothNotAvailableError("off", exc.BleakBluetoothNotAvailableReason.POWERED_OFF)

    monkeypatch.setattr(bleak, "BleakScanner", Scanner)
    assert asyncio.run(doctor.probe(1, True))["error"] == "bluetooth_off"


def test_cli_version_and_bare_help(capsys):
    from offbeat import __version__, cli

    with pytest.raises(SystemExit) as e:
        cli.main(["--version"])
    assert e.value.code == 0
    assert __version__ in capsys.readouterr().out

    assert cli.main([]) == 0
    out = capsys.readouterr().out
    assert "Quickstart:" in out and "offbeat web --demo" in out


def test_format_checks_includes_next_step():
    checks = [doctor.Check("python", doctor.OK, "Python 3.13"), doctor.Check("database", doctor.WARN, "empty", "sync")]
    text = doctor.format_checks(checks)
    assert "Next step:" in text and "offbeat web --demo" in text
