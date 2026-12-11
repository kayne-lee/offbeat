"""Unit tests for safe SQLite backups, snapshot rotation, sync locking, log rotation, and macOS launchd plists.

Never touches the user's real database or ~/Library/LaunchAgents.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import plistlib
import sqlite3
import stat
import subprocess
from pathlib import Path

import pytest

from agent_data import synced_db
from offbeat import ble
from offbeat.backup import (
    BackupError,
    backup_database,
    list_snapshots,
    rotate_snapshots,
    should_auto_backup,
)
from offbeat.cli import main
from offbeat.schedule import (
    SYNC_LABEL,
    WEB_LABEL,
    ScheduleError,
    SyncLock,
    SyncLockedError,
    build_sync_plist,
    build_web_plist,
    install_schedule,
    read_lock_status,
    render_plist,
    rotate_log_file,
    schedule_status,
    uninstall_schedule,
)
from offbeat.store import Store

from test_json import FakeLink


# ---------------------------------------------------------------------------
# Backup & rotation tests
# ---------------------------------------------------------------------------

def test_backup_integrity_while_wal_readers_and_writers_open(tmp_path):
    db = synced_db(tmp_path)
    out = tmp_path / "backups"

    # Keep both a read-only Store (like `offbeat web`) and a read-write Store open in WAL mode
    with Store(db) as rw, Store(db, readonly=True) as ro:
        rw.db.execute(
            "INSERT INTO journal_log (date, behavior, value, notes, updated_at) VALUES (?, ?, ?, ?, ?)",
            ("2026-04-01", "meditation", 1, "morning", 1_790_000_000.0),
        )
        rw.db.commit()
        assert ro.db.execute("SELECT COUNT(*) FROM biometrics").fetchone()[0] == 7800

        res = backup_database(db, out, keep=7)

    assert res.integrity_ok is True
    assert res.path.is_file()
    assert res.size_bytes == res.path.stat().st_size > 0
    assert res.kept == 1
    assert res.pruned == ()
    assert not any(p.name.startswith(".") for p in out.iterdir())

    # Restrictive 0600 permissions for private health data
    if os.name == "posix":
        assert stat.S_IMODE(res.path.stat().st_mode) == 0o600

    # Verify snapshot is an independent, valid SQLite DB with all rows intact
    conn = sqlite3.connect(res.path)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM biometrics").fetchone()[0] == 7800
        jrow = conn.execute("SELECT behavior, value FROM journal_log WHERE date = '2026-04-01'").fetchone()
        assert jrow == ("meditation", 1)
    finally:
        conn.close()


def test_backup_rotation_and_unrelated_files_preserved(tmp_path):
    db = synced_db(tmp_path)
    out = tmp_path / "icloud_backups"
    out.mkdir()

    # An unrelated .db file in the same folder must never be touched by rotation
    unrelated = out / "other-app.db"
    unrelated.write_bytes(b"keep-me")

    base = dt.datetime(2026, 4, 1, 8, 0, 0, tzinfo=dt.timezone.utc)
    created: list[Path] = []
    for i in range(10):
        res = backup_database(db, out, keep=7, now=base + dt.timedelta(hours=i))
        created.append(res.path)

    remaining = list_snapshots(out)
    assert len(remaining) == 7
    # Newest 7 are kept, oldest 3 are pruned
    assert set(remaining) == set(created[3:])
    for old in created[:3]:
        assert not old.exists()
    assert unrelated.read_bytes() == b"keep-me"


def test_backup_same_second_collision_and_keep_zero(tmp_path):
    db = synced_db(tmp_path)
    out = tmp_path / "backups"
    ts = dt.datetime(2026, 4, 1, 12, 30, 0, tzinfo=dt.timezone.utc)

    # Create 12 same-second snapshots to verify numeric suffix ordering (-10 > -2 > -1 > base)
    results = [backup_database(db, out, keep=0, now=ts) for _ in range(12)]
    assert results[0].path.name == "offbeat-20260401-123000.db"
    assert results[1].path.name == "offbeat-20260401-123000-1.db"
    assert results[10].path.name == "offbeat-20260401-123000-10.db"
    assert results[11].path.name == "offbeat-20260401-123000-11.db"

    # Unrelated file that starts with prefix- and ends with a timestamp must not match
    unrelated = out / "offbeat-other-20260401-123000.db"
    unrelated.write_bytes(b"keep-me")

    listed = list_snapshots(out)
    assert [p.name for p in listed[:3]] == [
        "offbeat-20260401-123000-11.db",
        "offbeat-20260401-123000-10.db",
        "offbeat-20260401-123000-9.db",
    ]
    assert listed[-1].name == "offbeat-20260401-123000.db"

    pruned = rotate_snapshots(out, keep=2)
    assert len(pruned) == 10
    assert [p.name for p in list_snapshots(out)] == [
        "offbeat-20260401-123000-11.db",
        "offbeat-20260401-123000-10.db",
    ]
    assert unrelated.read_bytes() == b"keep-me"


def test_backup_in_source_dir_never_prunes_source_db(tmp_path):
    # Restored snapshot named like a backup in the same directory as --out
    src = synced_db(tmp_path)
    restored = tmp_path / "offbeat-20260401-080000.db"
    src.rename(restored)

    t1 = dt.datetime(2026, 4, 2, 8, 0, 0, tzinfo=dt.timezone.utc)
    t2 = dt.datetime(2026, 4, 3, 8, 0, 0, tzinfo=dt.timezone.utc)
    r1 = backup_database(restored, tmp_path, keep=1, now=t1)
    r2 = backup_database(restored, tmp_path, keep=1, now=t2)

    assert restored.is_file()  # source DB is never deleted by rotation
    assert not r1.path.exists()
    assert r2.path.is_file()
    assert r2.kept == 1


def test_backup_errors_and_temp_cleanup(tmp_path):
    out = tmp_path / "backups"

    with pytest.raises(BackupError, match="in-memory"):
        backup_database(":memory:", out)

    with pytest.raises(BackupError, match="does not exist"):
        backup_database(tmp_path / "missing.db", out)

    bad_db = tmp_path / "corrupt.db"
    bad_db.write_bytes(b"not a sqlite database at all")
    with pytest.raises(BackupError):
        backup_database(bad_db, out)
    assert not any(out.iterdir())  # no leftover temp files


def test_should_auto_backup(tmp_path):
    db = synced_db(tmp_path)
    out = tmp_path / "backups"
    # No backups exist yet -> True even with 0 new records
    assert should_auto_backup(out, new_records=0) is True
    assert should_auto_backup(out, new_records=5) is True

    backup_database(db, out, keep=7)
    assert should_auto_backup(out, new_records=0) is False
    assert should_auto_backup(out, new_records=1) is True


def test_cli_backup_json_and_text(tmp_path, capsys):
    db = synced_db(tmp_path)
    out = tmp_path / "backups"

    code = main(["--db", str(db), "backup", "--out", str(out), "--keep", "3", "--json"])
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is True
    assert doc["command"] == "backup"
    assert doc["integrity_ok"] is True
    assert doc["kept"] == 1
    assert Path(doc["path"]).is_file()

    code = main(["--db", str(db), "backup", "--out", str(out), "--keep", "3"])
    assert code == 0
    text = capsys.readouterr().out
    assert "backup written:" in text

    code = main(["--db", str(tmp_path / "nope.db"), "backup", "--out", str(out), "--json"])
    assert code == 2
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False and err["error"]["code"] == "backup_error"


def test_cli_sync_with_post_sync_backup(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ble, "StrapLink", FakeLink)
    db = tmp_path / "t.db"
    bdir = tmp_path / "snaps"

    code = main(["--db", str(db), "sync", "--backup-dir", str(bdir), "--backup-keep", "2", "--json"])
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is True
    assert doc["new_records"] == 2
    assert doc["backup"]["integrity_ok"] is True
    assert Path(doc["backup"]["path"]).is_file()


# ---------------------------------------------------------------------------
# Sync lock & log rotation tests
# ---------------------------------------------------------------------------

def test_sync_lock_blocks_concurrent_and_releases(tmp_path):
    db = tmp_path / "offbeat.db"
    assert read_lock_status(db)["locked"] is False

    with SyncLock(db) as lock:
        status = read_lock_status(db)
        assert status["locked"] is True
        assert status["pid"] == os.getpid()

        with pytest.raises(SyncLockedError) as exc:
            SyncLock(db).acquire()
        assert exc.value.holder_pid == os.getpid()
        assert lock.path.exists()

    assert read_lock_status(db)["locked"] is False


def test_cli_sync_locked_fail_and_skip(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ble, "StrapLink", FakeLink)
    db = tmp_path / "offbeat.db"

    with SyncLock(db):
        # Default fails with exit 2 and sync_locked
        code = main(["--db", str(db), "sync", "--json"])
        assert code == 2
        doc = json.loads(capsys.readouterr().out)
        assert doc["ok"] is False and doc["error"]["code"] == "sync_locked"

        # --skip-if-locked exits cleanly with 0
        code = main(["--db", str(db), "sync", "--skip-if-locked", "--json"])
        assert code == 0
        doc = json.loads(capsys.readouterr().out)
        assert doc["ok"] is True and doc["skipped"] == "already_running"


def test_rotate_log_file_copy_truncates_open_fd(tmp_path):
    log_path = tmp_path / "sync.log"
    assert rotate_log_file(log_path, max_bytes=100, backup_count=2) is False

    log_path.write_bytes(b"a" * 50)
    assert rotate_log_file(log_path, max_bytes=100, backup_count=2) is False

    # Keep an open O_APPEND handle (simulating launchd's StandardOutPath) across rotation
    log_path.write_bytes(b"1" * 120)
    orig_inode = log_path.stat().st_ino
    with open(log_path, "ab") as f:
        assert rotate_log_file(log_path, max_bytes=100, backup_count=2) is True
        assert log_path.stat().st_ino == orig_inode
        assert log_path.stat().st_size == 0
        assert Path(f"{log_path}.1").read_bytes() == b"1" * 120
        f.write(b"after-rotate\n")
        f.flush()
    assert log_path.read_bytes() == b"after-rotate\n"
    assert Path(f"{log_path}.1").read_bytes() == b"1" * 120

    log_path.write_bytes(b"2" * 120)
    assert rotate_log_file(log_path, max_bytes=100, backup_count=2) is True
    assert Path(f"{log_path}.1").read_bytes() == b"2" * 120
    assert Path(f"{log_path}.2").read_bytes() == b"1" * 120

    log_path.write_bytes(b"3" * 120)
    assert rotate_log_file(log_path, max_bytes=100, backup_count=2) is True
    assert Path(f"{log_path}.1").read_bytes() == b"3" * 120
    assert Path(f"{log_path}.2").read_bytes() == b"2" * 120
    assert not Path(f"{log_path}.3").exists()


# ---------------------------------------------------------------------------
# Plist generation & launchd lifecycle tests (isolated in tmp_path)
# ---------------------------------------------------------------------------

def test_build_sync_and_web_plists_roundtrip(tmp_path):
    db = tmp_path / "offbeat.db"
    logs = tmp_path / "logs"
    bdir = tmp_path / "icloud"

    sync_plist = build_sync_plist(
        db_path=db,
        interval_minutes=30,
        max_minutes=10,
        log_dir=logs,
        backup_dir=bdir,
        backup_keep=5,
        executable="/usr/local/bin/python3",
    )
    parsed = plistlib.loads(render_plist(sync_plist))
    assert parsed["Label"] == SYNC_LABEL
    assert parsed["StartInterval"] == 1800
    assert parsed["RunAtLoad"] is True
    assert parsed["ProcessType"] == "Background"
    assert parsed["LowPriorityIO"] is True
    assert parsed["StandardOutPath"] == str(logs / "sync.log")
    assert parsed["StandardErrorPath"] == str(logs / "sync.log")
    argv = parsed["ProgramArguments"]
    assert argv[:5] == ["/usr/local/bin/python3", "-m", "offbeat.cli", "--db", str(db.resolve())]
    assert "sync" in argv
    assert "--max-minutes" in argv and argv[argv.index("--max-minutes") + 1] == "10"
    assert "--skip-if-locked" in argv
    assert "--rotate-log" in argv
    assert "--backup-dir" in argv and argv[argv.index("--backup-dir") + 1] == str(bdir.resolve())
    assert "--backup-keep" in argv and argv[argv.index("--backup-keep") + 1] == "5"

    web_plist = build_web_plist(db_path=db, port=9000, log_dir=logs, executable="/usr/local/bin/python3")
    wparsed = plistlib.loads(render_plist(web_plist))
    assert wparsed["Label"] == WEB_LABEL
    assert wparsed["KeepAlive"] is True
    assert wparsed["RunAtLoad"] is True
    assert "--no-open" in wparsed["ProgramArguments"]
    assert "--rotate-log" in wparsed["ProgramArguments"]
    assert wparsed["ProgramArguments"][wparsed["ProgramArguments"].index("--port") + 1] == "9000"

    # Relative paths resolve to absolute paths, and :memory: is rejected
    rel_plist = build_sync_plist(db_path="rel.db", log_dir="rel_logs", backup_dir="rel_backups")
    assert Path(rel_plist["ProgramArguments"][4]).is_absolute()
    assert Path(rel_plist["StandardOutPath"]).is_absolute()
    with pytest.raises(ValueError, match=":memory:"):
        build_sync_plist(db_path=":memory:")
    with pytest.raises(ValueError, match=":memory:"):
        build_web_plist(db_path=":memory:")


def test_schedule_install_status_uninstall_with_mock_launchctl(tmp_path):
    agents_dir = tmp_path / "LaunchAgents"
    log_dir = tmp_path / "Logs"
    db = tmp_path / "offbeat.db"
    bdir = tmp_path / "Backups"

    calls: list[list[str]] = []

    def fake_runner(cmd, **kwargs):
        calls.append(cmd)
        if cmd[:2] == ["launchctl", "print"]:
            return subprocess.CompletedProcess(
                cmd, 0,
                stdout="gui/501/com.offbeat.sync = {\n\tstate = waiting\n\tpid = 4242\n\tlast exit code = 0\n}\n",
                stderr="",
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    res = install_schedule(
        db_path=db,
        interval_minutes=45,
        max_minutes=10,
        with_web=True,
        web_port=8888,
        backup_dir=bdir,
        backup_keep=7,
        launch_agents_dir=agents_dir,
        log_dir=log_dir,
        load=True,
        runner=fake_runner,
        platform="darwin",
        uid=501,
    )
    assert res["installed"] is True and res["loaded"] is True
    assert (agents_dir / f"{SYNC_LABEL}.plist").is_file()
    assert (agents_dir / f"{WEB_LABEL}.plist").is_file()
    assert ["launchctl", "bootstrap", "gui/501", str(agents_dir / f"{SYNC_LABEL}.plist")] in calls
    assert ["launchctl", "bootstrap", "gui/501", str(agents_dir / f"{WEB_LABEL}.plist")] in calls

    st = schedule_status(
        db_path=db,
        launch_agents_dir=agents_dir,
        runner=fake_runner,
        platform="darwin",
        uid=501,
    )
    assert st["installed"] is True
    assert st["sync"]["interval_minutes"] == 45
    assert st["sync"]["backup_dir"] == str(bdir.resolve())
    assert st["sync"]["runtime"] == {"loaded": True, "state": "waiting", "pid": 4242, "last_exit_code": 0}
    assert st["web"]["port"] == 8888
    assert st["lock"]["locked"] is False

    # Reinstalling without --with-web removes stale com.offbeat.web.plist and boots it out
    reinstall = install_schedule(
        db_path=db,
        interval_minutes=30,
        with_web=False,
        launch_agents_dir=agents_dir,
        log_dir=log_dir,
        load=True,
        runner=fake_runner,
        platform="darwin",
        uid=501,
    )
    assert reinstall["web"] is None
    assert not (agents_dir / f"{WEB_LABEL}.plist").exists()
    assert ["launchctl", "bootout", f"gui/501/{WEB_LABEL}"] in calls

    un = uninstall_schedule(
        launch_agents_dir=agents_dir,
        unload=True,
        runner=fake_runner,
        platform="darwin",
        uid=501,
    )
    assert un["uninstalled"] is True
    assert un["removed"] == [SYNC_LABEL]
    assert not (agents_dir / f"{SYNC_LABEL}.plist").exists()
    assert not (agents_dir / f"{WEB_LABEL}.plist").exists()


def test_schedule_validation_leaves_no_partial_files(tmp_path):
    agents_dir = tmp_path / "LaunchAgents"
    log_dir = tmp_path / "Logs"
    with pytest.raises(ValueError, match="port"):
        install_schedule(
            db_path=tmp_path / "offbeat.db",
            with_web=True,
            web_port=99999,
            launch_agents_dir=agents_dir,
            log_dir=log_dir,
            load=False,
        )
    assert not agents_dir.exists()


def test_schedule_non_macos_and_bootstrap_error(tmp_path):
    agents_dir = tmp_path / "LaunchAgents"
    log_dir = tmp_path / "Logs"

    with pytest.raises(ScheduleError, match="requires macOS"):
        install_schedule(
            db_path=tmp_path / "offbeat.db",
            launch_agents_dir=agents_dir,
            log_dir=log_dir,
            load=True,
            platform="linux",
        )

    # --no-load works on any platform for writing/inspecting plists
    res = install_schedule(
        db_path=tmp_path / "offbeat.db",
        launch_agents_dir=agents_dir,
        log_dir=log_dir,
        load=False,
        platform="linux",
    )
    assert res["installed"] is True and res["loaded"] is False

    def failing_runner(cmd, **kwargs):
        if cmd[:2] == ["launchctl", "bootstrap"]:
            return subprocess.CompletedProcess(cmd, 5, stdout="", stderr="Bootstrap failed: 5: Input/output error")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with pytest.raises(ScheduleError, match="launchctl failed"):
        install_schedule(
            db_path=tmp_path / "offbeat.db",
            launch_agents_dir=agents_dir,
            log_dir=log_dir,
            load=True,
            runner=failing_runner,
            platform="darwin",
            uid=501,
        )


def test_cli_schedule_no_load_lifecycle(tmp_path, capsys, monkeypatch):
    from offbeat import schedule as sched_mod

    monkeypatch.setattr(
        sched_mod.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="not loaded"),
    )
    agents_dir = tmp_path / "LaunchAgents"
    log_dir = tmp_path / "Logs"
    db = tmp_path / "offbeat.db"

    code = main([
        "--db", str(db), "schedule", "install",
        "--interval", "30", "--max-minutes", "10",
        "--with-web", "--web-port", "8766",
        "--launch-agents-dir", str(agents_dir),
        "--log-dir", str(log_dir),
        "--no-load", "--json",
    ])
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is True and doc["action"] == "install" and doc["installed"] is True
    assert doc["sync"]["interval_minutes"] == 30
    assert doc["web"]["port"] == 8766

    code = main(["--db", str(db), "schedule", "status", "--launch-agents-dir", str(agents_dir), "--json"])
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is True and doc["installed"] is True and doc["lock"]["locked"] is False

    code = main(["--db", str(db), "schedule", "uninstall", "--launch-agents-dir", str(agents_dir), "--no-load", "--json"])
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is True and set(doc["removed"]) == {SYNC_LABEL, WEB_LABEL}

    # Validation error in --json preserves action
    code = main([
        "--db", str(db), "schedule", "install", "--interval", "0",
        "--launch-agents-dir", str(agents_dir), "--no-load", "--json",
    ])
    assert code == 2
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False and err["action"] == "install" and err["error"]["code"] == "schedule_error"
