"""Tests for `offbeat doctor` diagnostics (with Bluetooth mocked and synthetic data only)."""
from __future__ import annotations

import asyncio
import datetime as dt
import json

from offbeat.doctor import (
    BluetoothProbe,
    check_dashboard,
    check_database,
    check_extras,
    check_python,
    check_uv,
    run_doctor,
)
from offbeat.store import Store
from offbeat.whoop_export import import_export
from test_metrics import fill
from test_whoop_export import CYCLES, make_zip

UTC = dt.timezone.utc


async def _probe(result: BluetoothProbe):
    return result


def test_doctor_all_ok_when_strap_visible_and_paired(tmp_path):
    db = tmp_path / "t.db"
    probe = BluetoothProbe(
        bleak_installed=True,
        platform_name="Darwin",
        authorization="allowed",
        bt_available=True,
        strap_visible=True,
        strap_paired=True,
    )
    report = asyncio.run(
        run_doctor(
            db,
            probe_fn=lambda _t: _probe(probe),
            version_info=(3, 13, 0),
            which=lambda _n: "/usr/local/bin/uv",
            find_spec=lambda _n: object(),
        )
    )
    assert report.ok is True
    by_name = {c.name: c for c in report.checks}
    assert set(by_name) == {
        "python",
        "uv",
        "bluetooth",
        "strap_visible",
        "strap_paired",
        "database",
        "dashboard",
        "extras",
    }
    assert all(c.status == "ok" for c in report.checks)
    # Doctor must not create a missing database file.
    assert not db.exists()


def test_doctor_no_strap_present_is_warning_not_blocker(tmp_path):
    db = tmp_path / "missing.db"
    probe = BluetoothProbe(
        bleak_installed=True,
        platform_name="Darwin",
        authorization="allowed",
        bt_available=True,
        strap_visible=False,
        strap_paired=None,
    )
    report = asyncio.run(run_doctor(db, scan_timeout=1.0, probe_fn=lambda _t: _probe(probe)))
    assert report.ok is True
    by_name = {c.name: c for c in report.checks}
    assert by_name["bluetooth"].status == "ok"
    assert by_name["strap_visible"].status == "warn"
    assert by_name["strap_visible"].fix
    assert by_name["strap_paired"].status == "skip"
    assert "Doctor: ready" in report.format_human()


def test_doctor_unpaired_strap_blocks_use(tmp_path):
    probe = BluetoothProbe(
        bleak_installed=True,
        platform_name="Darwin",
        authorization="allowed",
        bt_available=True,
        strap_visible=True,
        strap_paired=False,
        pair_error="Encryption is insufficient",
    )
    report = asyncio.run(run_doctor(tmp_path / "t.db", probe_fn=lambda _t: _probe(probe)))
    assert report.ok is False
    by_name = {c.name: c for c in report.checks}
    assert by_name["strap_visible"].status == "ok"
    assert by_name["strap_paired"].status == "fail"
    assert "flashes blue" in (by_name["strap_paired"].fix or "")
    assert "blocking issue" in report.format_human()


def test_doctor_bluetooth_denied_blocks_use(tmp_path):
    probe = BluetoothProbe(
        bleak_installed=True,
        platform_name="Darwin",
        authorization="denied",
        bt_available=False,
        bt_error="macOS Bluetooth permission is denied",
    )
    report = asyncio.run(run_doctor(tmp_path / "t.db", probe_fn=lambda _t: _probe(probe)))
    assert report.ok is False
    by_name = {c.name: c for c in report.checks}
    assert by_name["bluetooth"].status == "fail"
    assert "Privacy & Security" in (by_name["bluetooth"].fix or "")
    assert by_name["strap_visible"].status == "skip"
    assert by_name["strap_paired"].status == "skip"


def test_doctor_skip_bluetooth(tmp_path):
    called = False

    async def fail_if_called(_t):
        nonlocal called
        called = True
        raise AssertionError("should not probe Bluetooth")

    report = asyncio.run(run_doctor(tmp_path / "t.db", skip_bluetooth=True, probe_fn=fail_if_called))
    assert not called
    assert report.ok is True
    by_name = {c.name: c for c in report.checks}
    assert by_name["bluetooth"].status == "skip"
    assert by_name["strap_visible"].status == "skip"
    assert by_name["strap_paired"].status == "skip"


def test_doctor_individual_checks(tmp_path):
    assert check_python((3, 9, 18)).status == "fail"
    assert check_python((3, 10, 0)).status == "ok"

    uv_missing = check_uv(which=lambda _n: None)
    assert uv_missing.status == "warn" and uv_missing.fix

    empty_static = tmp_path / "static"
    empty_static.mkdir()
    dash = check_dashboard(empty_static)
    assert dash.status == "fail" and "npm run build" in (dash.fix or "")

    bad_db = tmp_path / "corrupt.db"
    bad_db.write_bytes(b"not a sqlite database at all")
    db_chk = check_database(bad_db)
    assert db_chk.status == "fail"

    extras_none = check_extras(find_spec=lambda _n: None)
    assert extras_none.status == "ok"
    assert extras_none.details == {"mcp": False, "ml": False}
    assert "--extra mcp" in (extras_none.fix or "")


def test_doctor_never_prints_health_values_only_counts(tmp_path):
    """Privacy invariant: doctor outputs row counts only, never biometric or imported health values."""
    db = tmp_path / "synthetic.db"
    store = Store(db)
    try:
        # Distinctive synthetic values that must never appear in doctor output
        night = dt.datetime(2026, 12, 1, 23, 0, tzinfo=UTC)
        fill(store, night, 30, "SLEEP", hr=177, rr=(913, 927))
        with store.db:
            store.db.execute("UPDATE biometrics SET skin_temp_c = 39.42, spo2_percent = 88")
        import_export(store, make_zip(tmp_path, CYCLES))
    finally:
        store.close()

    report = asyncio.run(run_doctor(db, skip_bluetooth=True))
    assert report.ok is True
    human = report.format_human()
    dumped = json.dumps(report.to_dict())

    for text in (human, dumped):
        assert "39.42" not in text
        assert "177" not in text
        assert "913" not in text
        assert "2026-12-01" not in text
        assert "Running" not in text

    db_check = next(c for c in report.checks if c.name == "database")
    counts = db_check.details["counts"]
    assert counts["biometrics"] == 30
    assert counts["whoop_cycles"] == 2
    assert counts["whoop_workouts"] == 1
