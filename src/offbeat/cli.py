"""offbeat command line."""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import logging
import os
import shlex
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from . import strap
from .baselines import WINDOW_DAYS, assess, marker, report_notes, respiratory_rates
from .data import database_info
from .jsonout import document, emit, timestamp
from .log import configure_logging
from .metrics import compute_days
from .ops import start_live_hr, stop_live_hr, write_daily_csv, write_seconds_csv
from .store import DEFAULT_DB, Store

log = logging.getLogger(__name__)


def _fmt_time(t: int | float | None) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M") if t else "-"


def _fail(args, code: str, message: str) -> int:
    """One line on stderr, or the command's --json document with the error in it."""
    log.warning("Command %s failed (%s): %s", getattr(args, "cmd", "?"), code, message)
    if getattr(args, "json", False):
        extra = {}
        if args.cmd == "status":  # still say what's here when the strap can't be reached
            try:
                extra["database"] = database_info(args.db)
            except sqlite3.Error:
                pass  # an unreadable database is then the error itself
        elif args.cmd == "schedule":
            extra["action"] = getattr(args, "action", None)
        elif args.cmd == "alarm":
            extra["action"] = getattr(args, "action", None)
        emit(document(args.cmd, (code, message), **extra))
    else:
        print(f"offbeat: {message}", file=sys.stderr)
    return 2


def _progress_event(**fields) -> None:
    print(json.dumps({"type": "sync_progress", **fields}), file=sys.stderr, flush=True)


async def _sync(args) -> int:
    from .backup import BackupError, backup_database, should_auto_backup
    from .schedule import SyncLock, SyncLockedError, rotate_log_file

    if getattr(args, "rotate_log", None):
        rotate_log_file(args.rotate_log)

    def on_connect(name: str | None) -> None:
        if args.json:
            _progress_event(phase="connected", strap_name=name)
        else:
            print(f"connected to {name}")

    def progress(chunks: int, records: int, newest: int | None) -> None:
        if args.json:
            _progress_event(phase="downloading", chunks=chunks, records=records, newest=newest)
        elif newest:
            print(f"\r  synced up to {_fmt_time(newest)} ({records} new records)", end="", flush=True)

    lock = SyncLock(args.db)
    try:
        lock.acquire()
    except SyncLockedError as e:
        if getattr(args, "skip_if_locked", False):
            log.info("Skipping sync: %s", e)
            if args.json:
                emit(document("sync", skipped="already_running"))
            else:
                print(f"sync skipped: {e}")
            return 0
        return _fail(args, "sync_locked", str(e))

    try:
        with Store(args.db) as store:
            try:
                result = await strap.sync_history(store, args.max_minutes * 60, args.scan_timeout, args.pairing_timeout,
                                                  on_connect, progress)
            except strap.error_types() as e:
                return _fail(args, *strap.describe_error(e))

        backup_info: dict | None = None
        backup_dir = getattr(args, "backup_dir", None)
        if backup_dir:
            backup_keep = getattr(args, "backup_keep", 7)
            if should_auto_backup(backup_dir, new_records=result["new_records"]):
                try:
                    bres = backup_database(args.db, backup_dir, keep=backup_keep)
                    backup_info = bres.to_dict()
                except (BackupError, ValueError, OSError) as e:
                    log.warning("Post-sync backup failed: %s", e)
                    backup_info = {"error": str(e)}
            else:
                backup_info = {"skipped": "no_new_records"}
    finally:
        lock.release()

    if args.json:
        extra = {"backup": backup_info} if backup_info is not None else {}
        emit(document("sync", **{**result, "newest_record": timestamp(result["newest_record"]), **extra}))
    else:
        print()
        state = "complete" if result["complete"] else "stopped early (run sync again to continue)"
        print(f"sync {state}: {result['new_records']} new records in {result['seconds']:.0f}s")
        if backup_info is not None:
            if "error" in backup_info:
                print(f"offbeat: post-sync backup failed: {backup_info['error']}", file=sys.stderr)
            elif "skipped" in backup_info:
                print("backup skipped (no new records)")
            else:
                print(f"backup saved: {backup_info['path']} (kept {backup_info['kept']})")
    return 0


async def _status(args) -> int:
    found = None
    if not args.offline:
        try:
            found = await strap.read_status(args.scan_timeout, args.pairing_timeout)
        except strap.error_types() as e:
            return _fail(args, *strap.describe_error(e))
    if args.json:
        emit(document("status", strap=found, database=database_info(args.db)))
        return 0
    if found:
        print(f"strap: {found['name']}")
        if found["battery_pct"] is not None:
            print(f"battery: {found['battery_pct']:.0f}%")
        if found["firmware"] is not None:
            print(f"firmware: {found['firmware']}")
        if found["unsynced_hours"] is not None:
            print(f"unsynced: ~{found['unsynced_hours']:.1f} hours of data on the strap")
        if found["memory_days"]:
            print(f"strap memory: ~{found['memory_days']} days")
    with Store(args.db) as store:
        last = store.last_sync()
        rng = store.time_range()
        db_path = store.path
    print(f"database: {db_path}")
    print(f"last sync: {_fmt_time(last[0]) if last else 'never'}")
    if rng:
        print(f"data: {_fmt_time(rng[0])} .. {_fmt_time(rng[1])}")
    return 0


async def _live(args) -> int:
    as_json = getattr(args, "json", False)

    def emit_event(obj: dict) -> None:
        print(json.dumps(obj), flush=True)

    def on_hr(hr: int, rr: list[int]) -> None:
        if as_json:
            emit_event({"type": "hr", "t": round(time.time(), 2), "bpm": int(hr), "rr_ms": [int(x) for x in rr]})
        else:
            print(f"{time.strftime('%H:%M:%S')}  {hr} bpm  rr {' '.join(map(str, rr))}", flush=True)

    try:
        if as_json:
            emit_event({"type": "state", "phase": "connecting", "running": True})
        async with strap.connect(args.scan_timeout, args.pairing_timeout) as link:
            if as_json:
                emit_event({"type": "state", "phase": "streaming", "running": True, "strap_name": link.name})
            else:
                print(f"streaming from {link.name} for {args.seconds}s (Ctrl-C to stop)")
            await start_live_hr(link, on_hr)
            try:
                await asyncio.sleep(args.seconds)
            finally:
                await stop_live_hr(link)
        if as_json:
            emit_event({"type": "state", "phase": "stopped", "running": False})
    except strap.error_types() as e:
        code, msg = strap.describe_error(e)
        if as_json:
            emit_event({"type": "state", "phase": "failed", "running": False, "error": {"code": code, "message": msg}})
            return 2
        return _fail(args, code, msg)
    return 0


def _report(args) -> int:
    if getattr(args, "period", None):
        from .life_cli import cmd_period_report
        return cmd_period_report(args)
    with_normals = getattr(args, "with_normals", False)
    if not Path(args.db).is_file():
        if args.json:
            extra = {"normals": []} if with_normals else {}
            emit(document("report", days_requested=args.days, days=[], **extra))
            return 0
        days, normals = [], []
    else:
        with Store(args.db, readonly=True) as store:
            if args.json:
                if with_normals:
                    history = compute_days(store, args.days, lead=WINDOW_DAYS)
                    days = history[WINDOW_DAYS:]
                    normals = assess(history, respiratory_rates(store))[WINDOW_DAYS:]
                    emit(document("report", days_requested=args.days, days=[d.row() for d in days], normals=normals))
                else:
                    days = compute_days(store, args.days)
                    emit(document("report", days_requested=args.days, days=[d.row() for d in days]))
                return 0
            history = compute_days(store, args.days, lead=WINDOW_DAYS)
            days, normals = history[WINDOW_DAYS:], assess(history, respiratory_rates(store))[WINDOW_DAYS:]
    cols = [("date", 10), ("sleep_start", 5), ("sleep_end", 5), ("asleep_h", 5), ("sleep_perf", 5), ("hrv_ms", 6),
            ("resting_hr", 5), ("recovery", 5), ("strain", 6), ("steps", 6), ("skin_temp_c", 6), ("spo2_pct", 5),
            ("source", 6)]
    heads = ["date", "sleep", "wake", "slept", "sleep%", "HRV", "RHR", "recov", "strain", "steps", "skin°C", "SpO2", "from"]
    print("  ".join(h.rjust(w) for h, (_, w) in zip(heads, cols)))
    for d, normal in zip(days, normals):
        row = d.row()
        # the character after each value is a space, or an arrow when it is unusual for you
        line = " ".join(("-" if row[c] is None else str(row[c])).rjust(w) + marker(normal, c) for c, w in cols)
        print((line + (" !" if normal["flags"] else "")).rstrip())
    print("\nfrom: strap = estimated on this Mac; whoop = WHOOP's own score, from your imported export.")
    print("Recovery needs about a week of nights to settle (imported nights count toward it).")
    print("\n".join(report_notes(normals, tuple(c for c, _ in cols))))
    return 0


def _day(args) -> int:
    from .activities import SPORT_CATALOG
    from .data import build_day_view, no_stages

    try:
        dt.date.fromisoformat(args.date)
    except ValueError as e:
        return _fail(args, "invalid_date", str(e))
    if not Path(args.db).is_file():
        payload = {
            "date": args.date,
            "minutes": [],
            "activities": [],
            "sport_catalog": list(SPORT_CATALOG),
            "stages": no_stages(args.date),
        }
    else:
        with Store(args.db, readonly=True) as store:
            payload = build_day_view(store, args.date, include_stages=True)
    if args.json:
        emit(document("day", **payload))
        return 0
    print(f"Day {payload['date']}: {len(payload['minutes'])} minute points, {len(payload['activities'])} activities")
    st = payload.get("stages") or {}
    if st.get("available") and st.get("totals_min"):
        t = st["totals_min"]
        print(f"  sleep stages ({st.get('model')}): wake {t.get('wake', 0)}m, light {t.get('light', 0)}m, "
              f"deep {t.get('deep', 0)}m, rem {t.get('rem', 0)}m")
    for act in payload["activities"]:
        print(f"  workout {act.get('start') or '--:--'}-{act.get('end') or '--:--'}: {act['label']} "
              f"({act['duration_min']}m, avg {act.get('avg_hr') or '-'} bpm)")
    return 0


def _import(args) -> int:
    from .whoop_export import ExportError, import_export

    with Store(args.db) as store:
        try:
            result = import_export(store, args.path)
        except ExportError as e:
            return _fail(args, "bad_export", str(e))
        except OSError as e:
            return _fail(args, "os_error", f"couldn't read the export: {e}")
    c = result.counts
    if args.json:
        counts = {k: c.get(k, 0) for k in ("cycles", "sleeps", "workouts", "journal")}
        emit(document("import", counts=counts, first_date=result.first, last_date=result.last))
        return 0
    print(f"imported {c.get('cycles', 0)} days ({result.first} .. {result.last}), {c.get('sleeps', 0)} sleeps, "
          f"{c.get('workouts', 0)} workouts, {c.get('journal', 0)} journal answers")
    print("Days the strap has no night for now show WHOOP's own scores, and those nights seed your recovery baseline.")
    return 0


async def _alarm(args) -> int:
    from . import alarm

    try:
        if args.action == "set":
            try:
                alarm_unix_s = alarm.parse_alarm_time_input(args.time)
            except ValueError as e:
                return _fail(args, "invalid_time", str(e))
            res = await alarm.set_alarm(
                alarm_unix_s,
                scan_timeout=args.scan_timeout,
                pairing_timeout=args.pairing_timeout,
                revision=args.revision,
                alarm_id=args.alarm_id,
            )
        elif args.action == "show":
            res = await alarm.get_alarm(
                scan_timeout=args.scan_timeout,
                pairing_timeout=args.pairing_timeout,
                revision=args.revision,
                alarm_id=args.alarm_id,
            )
        elif args.action == "off":
            res = await alarm.disable_alarm(
                scan_timeout=args.scan_timeout,
                pairing_timeout=args.pairing_timeout,
                revision=args.revision,
                alarm_id=args.alarm_id,
            )
        else:
            return _fail(args, "invalid_action", f"unknown alarm action: {args.action}")
    except ValueError as e:
        return _fail(args, "invalid_argument", str(e))
    except strap.error_types() as e:
        return _fail(args, *strap.describe_error(e))

    if not res.get("ok"):
        return _fail(args, "alarm_error", res.get("error") or "Strap rejected the alarm command.")

    if args.json:
        emit(document("alarm", action=args.action, **{k: v for k, v in res.items() if k != "ok"}))
        return 0

    if args.action == "set":
        print(f"alarm set on {res.get('strap_name') or 'strap'} for {res['alarm_time']} ({res['alarm_iso']})")
    elif args.action == "show":
        if res.get("enabled"):
            print(f"alarm on {res.get('strap_name') or 'strap'}: {res['alarm_time']} ({res['alarm_iso']})")
        else:
            print(f"alarm on {res.get('strap_name') or 'strap'}: off")
    elif args.action == "off":
        print(f"alarm disabled on {res.get('strap_name') or 'strap'}")
    return 0


def _export(args) -> int:
    fmt = getattr(args, "format", "csv")
    out = Path(args.out)
    with Store(args.db) as store:
        if fmt == "csv":
            out.mkdir(parents=True, exist_ok=True)
            days = compute_days(store, args.days)
            with open(out / "daily.csv", "w", newline="") as f:
                write_daily_csv(f, days)
            start = int(time.time()) - args.days * 86400
            with open(out / "seconds.csv", "w", newline="") as f:
                write_seconds_csv(f, store, start, int(time.time()) + 86400)
            files = [str(out / "daily.csv"), str(out / "seconds.csv")]
            if getattr(args, "json", False):
                emit(document("export", format=fmt, files=files))
            else:
                print(f"wrote {out / 'daily.csv'} and {out / 'seconds.csv'}")
            return 0
        if fmt == "tcx":
            from .tcx import export_workouts_tcx

            paths = export_workouts_tcx(store, out, days=args.days)
            files = [str(p) for p in paths]
            if getattr(args, "json", False):
                emit(document("export", format=fmt, count=len(files), files=files))
            elif files:
                print(f"wrote {len(files)} TCX workout file(s) to {out}")
            else:
                print(f"no strap workouts found in the last {args.days} days")
            return 0
        if fmt == "apple-health-json":
            from .apple_health import write_apple_health_json

            target = write_apple_health_json(store, out, days=args.days)
            if getattr(args, "json", False):
                emit(document("export", format=fmt, files=[str(target)]))
            else:
                print(f"wrote {target}")
            return 0
    return _fail(args, "invalid_format", f"unsupported export format: {fmt}")


def _summarize(args) -> int:
    from .life import build_life_overview
    from .summarize import summarize

    with Store(args.db) as store:
        history = compute_days(store, args.days, lead=WINDOW_DAYS)
        days = history[WINDOW_DAYS:]
        normals = assess(history, respiratory_rates(store))[WINDOW_DAYS:]
        ov = build_life_overview(store, days_count=args.days)
    start_date = days[0].date if days else ""
    workouts = [w for w in ov.get("workouts") or [] if w.get("date", "") >= start_date]
    journal = [e for e in (ov.get("journal") or {}).get("entries") or [] if e.get("date", "") >= start_date]
    print(summarize(days, model=args.model, normals=normals, workouts=workouts, journal=journal))
    return 0


def _web(args) -> int:
    from .schedule import rotate_log_file
    from .web import serve

    if getattr(args, "rotate_log", None):
        rotate_log_file(args.rotate_log)

    try:
        serve(args.db, host=args.host, port=args.port, demo_mode=args.demo, open_browser=not args.no_open)
    except OSError as e:
        shown_port = args.port if args.port is not None else 8765
        print(f"couldn't start the dashboard on {args.host}:{shown_port}: {e.strerror or e}. Try --port.", file=sys.stderr)
        return 2
    return 0


def _calibrate(args) -> int:
    from .personal_recovery import calibrate, format_report

    with Store(args.db) as store:
        model = calibrate(store)
        db_path = str(store.path)
    if args.json:
        print(json.dumps(model.to_dict(), indent=2))
    else:
        print(format_report(model, db_path=db_path))
    return 0


def _doctor(args) -> int:
    from . import doctor

    checks = doctor.run_checks(args.db, bluetooth=not args.no_bluetooth, connect=not args.no_connect,
                               scan_timeout=args.scan_timeout)
    result = doctor.report(checks)
    if args.json:
        emit(result)
    else:
        print(doctor.format_checks(checks))
    return 0 if result["ok"] else 1


def _resolve_mcp_command(db: str | Path) -> tuple[str, list[str]]:
    """Resolve the executable and args for launching `offbeat mcp` from external AI clients."""
    py_exe = os.path.abspath(sys.executable)
    sibling = Path(py_exe).parent / "offbeat"
    if sibling.is_file() and os.access(sibling, os.X_OK):
        command, base_args = os.path.abspath(sibling), []
    elif (which := shutil.which("offbeat")):
        command, base_args = os.path.abspath(which), []
    else:
        command, base_args = py_exe, ["-m", "offbeat.cli"]
    resolved_db = Path(db).expanduser().resolve()
    db_args = ["--db", str(resolved_db)] if resolved_db != DEFAULT_DB.expanduser().resolve() else []
    return command, [*base_args, *db_args, "mcp"]


def _mcp_config(db: str | Path) -> dict:
    command, args = _resolve_mcp_command(db)
    json_entry = {"mcpServers": {"offbeat": {"command": command, "args": args}}}
    json_snippet = json.dumps(json_entry, indent=2)
    toml_snippet = f"[mcp_servers.offbeat]\ncommand = {json.dumps(command)}\nargs = {json.dumps(args)}"
    claude_code_cmd = f"claude mcp add offbeat -- {shlex.join([command, *args])}"
    return {
        "executable": command,
        "args": args,
        "clients": {
            "claude_code": {"name": "Claude Code", "snippet": claude_code_cmd},
            "claude_desktop": {
                "name": "Claude Desktop",
                "path": "~/Library/Application Support/Claude/claude_desktop_config.json",
                "config": json_entry,
                "snippet": json_snippet,
            },
            "cursor": {
                "name": "Cursor",
                "path": "~/.cursor/mcp.json",
                "config": json_entry,
                "snippet": json_snippet,
            },
            "codex": {
                "name": "Codex",
                "path": "~/.codex/config.toml",
                "snippet": toml_snippet,
            },
            "gemini_cli": {
                "name": "Gemini CLI",
                "path": "~/.gemini/settings.json",
                "config": json_entry,
                "snippet": json_snippet,
            },
        },
    }


def _mcp(args) -> int:
    if getattr(args, "mcp_cmd", None) == "config":
        cfg = _mcp_config(args.db)
        if getattr(args, "json", False):
            emit(document("mcp_config", **cfg))
            return 0
        for key in ("claude_code", "claude_desktop", "cursor", "codex", "gemini_cli"):
            c = cfg["clients"][key]
            header = f"{c['name']} ({c['path']}):" if c.get("path") else f"{c['name']}:"
            print(header)
            print(c["snippet"])
            print()
        return 0
    try:
        from .mcp_server import serve
    except ImportError as e:
        if (e.name or "").split(".")[0] not in ("mcp", "mcp_types"):
            raise
        return _fail(args, "missing_extra",
                     "the MCP server needs the optional extra: install with `pip install 'offbeat[mcp]'` (or `uv tool install 'offbeat[mcp]'`)")
    serve(args.db)
    return 0


def _fmt_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _backup(args) -> int:
    from .backup import BackupError, backup_database

    try:
        res = backup_database(args.db, args.out, keep=args.keep)
    except (BackupError, ValueError) as e:
        return _fail(args, "backup_error", str(e))
    if args.json:
        emit(document("backup", **res.to_dict()))
    else:
        pruned_note = f", pruned {len(res.pruned)} old" if res.pruned else ""
        print(f"backup written: {res.path} ({_fmt_bytes(res.size_bytes)}, {res.kept} kept{pruned_note})")
    return 0


def _schedule(args) -> int:
    from .schedule import ScheduleError, install_schedule, schedule_status, uninstall_schedule

    agents_dir = args.launch_agents_dir
    try:
        if args.action == "install":
            kwargs: dict = {
                "db_path": args.db,
                "interval_minutes": args.interval,
                "max_minutes": args.max_minutes,
                "with_web": args.with_web,
                "web_port": args.web_port,
                "backup_dir": args.backup_dir,
                "backup_keep": args.backup_keep,
                "load": not args.no_load,
            }
            if agents_dir is not None:
                kwargs["launch_agents_dir"] = agents_dir
            if args.log_dir is not None:
                kwargs["log_dir"] = args.log_dir
            res = install_schedule(**kwargs)
            if args.json:
                emit(document("schedule", action="install", **res))
            else:
                sync_info = res["sync"]
                state = "installed and loaded" if res["loaded"] else "written (not loaded)"
                print(f"sync schedule {state}: {sync_info['plist_path']}")
                print(f"  interval: every {sync_info['interval_minutes']} min (max {sync_info['max_minutes']} min/run)")
                print(f"  log: {sync_info['log_path']}")
                if sync_info.get("backup_dir"):
                    print(f"  post-sync backup: {sync_info['backup_dir']} (keep {sync_info['backup_keep']})")
                if res["web"]:
                    print(f"web dashboard agent: {res['web']['plist_path']} (port {res['web']['port']})")
            return 0

        if args.action == "status":
            kwargs = {"db_path": args.db}
            if agents_dir is not None:
                kwargs["launch_agents_dir"] = agents_dir
            res = schedule_status(**kwargs)
            if args.json:
                emit(document("schedule", action="status", **res))
            else:
                if not res["installed"]:
                    print("sync schedule: not installed (run `offbeat schedule install`)")
                else:
                    s = res["sync"]
                    rt = s.get("runtime") or {}
                    loaded_str = "loaded" if rt.get("loaded") else ("not loaded" if rt.get("loaded") is False else "unknown")
                    print(f"sync schedule: installed ({loaded_str})")
                    print(f"  plist: {s['plist_path']}")
                    print(f"  interval: every {s.get('interval_minutes')} min (max {s.get('max_minutes')} min/run)")
                    if s.get("backup_dir"):
                        print(f"  post-sync backup: {s['backup_dir']} (keep {s.get('backup_keep')})")
                    if rt.get("last_exit_code") is not None:
                        print(f"  last exit code: {rt['last_exit_code']}")
                    print(f"  log: {s.get('log_path')}")
                if res["web"]:
                    w = res["web"]
                    wrt = w.get("runtime") or {}
                    wloaded = "loaded" if wrt.get("loaded") else ("not loaded" if wrt.get("loaded") is False else "unknown")
                    print(f"web dashboard agent: installed ({wloaded}, port {w.get('port')})")
                lock = res["lock"]
                if lock["locked"]:
                    print(f"sync lock: active (pid {lock['pid']})")
                else:
                    print("sync lock: idle")
            return 0

        if args.action == "uninstall":
            kwargs = {"unload": not args.no_load}
            if agents_dir is not None:
                kwargs["launch_agents_dir"] = agents_dir
            res = uninstall_schedule(**kwargs)
            if args.json:
                emit(document("schedule", action="uninstall", **res))
            else:
                if res["removed"]:
                    print(f"removed schedule agents: {', '.join(res['removed'])}")
                else:
                    print("no installed schedule agents found")
            return 0
    except (ScheduleError, ValueError) as e:
        return _fail(args, "schedule_error", str(e))
    return 0


def _strava(args) -> int:
    import os
    from .strava import (
        StravaClient,
        StravaDuplicateError,
        StravaError,
        load_strava_auth,
        run_local_oauth,
        strap_workouts,
        strava_status,
    )

    with Store(args.db) as store:
        client = StravaClient(store)
        try:
            if args.action == "status":
                st = strava_status(store)
                if args.json:
                    emit(document("strava", action="status", **st))
                elif st["connected"]:
                    who = st["athlete_name"] or f"athlete #{st['athlete_id']}"
                    print(f"Strava: connected as {who} (client_id {st['client_id']}, {st['uploaded_count']} uploaded)")
                else:
                    print("Strava: not connected (opt-in; run `offbeat strava auth --client-id ID --client-secret SECRET`)")
                return 0

            if args.action == "disconnect":
                res = client.disconnect(revoke=not args.no_revoke)
                if args.json:
                    emit(document("strava", action="disconnect", **res))
                else:
                    print("Strava disconnected and local tokens removed." if res["disconnected"] else "Strava was not connected.")
                return 0

            if args.action == "auth":
                existing = load_strava_auth(store) or {}
                cid = (args.client_id or os.environ.get("STRAVA_CLIENT_ID") or existing.get("client_id") or "").strip()
                csec = (args.client_secret or os.environ.get("STRAVA_CLIENT_SECRET") or existing.get("client_secret") or "").strip()
                if not cid or not csec:
                    return _fail(
                        args,
                        "missing_credentials",
                        "pass --client-id and --client-secret (or set STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET) from https://www.strava.com/settings/api",
                    )
                if args.code:
                    st = client.exchange_code(cid, csec, args.code)
                else:
                    def _show_url(url: str) -> None:
                        if not args.json:
                            print(f"Open in browser to authorize Strava:\n  {url}", flush=True)
                    st = run_local_oauth(
                        client,
                        client_id=cid,
                        client_secret=csec,
                        port=args.port,
                        timeout=args.timeout,
                        open_browser=not args.no_open,
                        on_url=_show_url,
                    )
                if args.json:
                    emit(document("strava", action="auth", **st))
                else:
                    who = st.get("athlete_name") or f"athlete #{st.get('athlete_id')}"
                    print(f"Connected to Strava as {who}.")
                return 0

            if args.action == "upload":
                workouts = strap_workouts(store, days=args.days, workout_id=args.workout_id)
                if args.workout_id:
                    targets = [w for w in workouts if w["id"] == args.workout_id]
                    if not targets:
                        return _fail(args, "workout_not_found", f"strap workout {args.workout_id!r} not found")
                else:
                    cutoff = (dt.date.today() - dt.timedelta(days=max(1, args.days) - 1)).isoformat()
                    targets = [w for w in workouts if w["date"] >= cutoff]

                uploaded: list[dict] = []
                skipped: list[dict] = []
                for w in targets:
                    try:
                        uploaded.append(client.upload_workout(w, force=args.force))
                    except StravaDuplicateError as e:
                        if args.workout_id:
                            return _fail(args, e.code, str(e))
                        skipped.append({"workout_id": w["id"], "reason": "already_uploaded", **e.upload})
                if args.json:
                    emit(document("strava", action="upload", uploaded=uploaded, skipped=skipped))
                else:
                    if not targets:
                        print(f"No strap workouts found in the last {args.days} days.")
                    else:
                        print(f"Uploaded {len(uploaded)} workout(s) to Strava ({len(skipped)} skipped as already uploaded).")
                        for u in uploaded:
                            print(f"  {u['workout_id']} -> upload {u.get('strava_upload_id') or '-'} ({u.get('sport') or '-'})")
                return 0

            if args.action == "pull-labels":
                res = client.pull_labels(days=args.days, min_overlap=args.min_overlap, dry_run=args.dry_run)
                if args.json:
                    emit(document("strava", action="pull-labels", **res))
                else:
                    verb = "Would update" if res["dry_run"] else "Updated"
                    print(
                        f"Matched {res['matched']} of {res['offbeat_workouts']} Offbeat workout(s) "
                        f"against {res['strava_activities']} Strava activit(ies). {verb} {res['matched']}."
                    )
                    for m in res["matches"]:
                        print(f"  {m['date']} {m['workout_id']}: {m['previous_label']} -> {m['offbeat_label']} (overlap {m['overlap']:.0%})")
                return 0
        except (StravaError, ValueError) as e:
            code = getattr(e, "code", "strava_error")
            return _fail(args, code, str(e))
    return 0


def _add_agent_arguments(sub) -> None:
    """--json, non-interactive time limits, and the doctor and mcp commands."""
    for name in ("sync", "status", "report", "day", "import", "live"):
        sub.choices[name].add_argument("--json", action="store_true",
                                       help="print JSON output instead of text (see docs/json.md)")
    for name in ("sync", "status", "live"):
        p = sub.choices[name]
        p.add_argument("--scan-timeout", type=float, default=strap.SCAN_TIMEOUT,
                       help="seconds to look for the strap (default: %(default)g)")
        p.add_argument("--pairing-timeout", type=float, default=strap.PAIRING_TIMEOUT,
                       help="seconds to keep retrying while macOS pairs (default: %(default)g)")
    sub.choices["status"].add_argument("--offline", action="store_true",
                                       help="only the database; don't use Bluetooth")
    p = sub.add_parser("doctor", help="check this Mac is ready, and how to fix what isn't (run this first)")
    p.add_argument("--json", action="store_true", help="print one JSON document instead of text")
    p.add_argument("--no-bluetooth", action="store_true", help="don't use Bluetooth at all (no permission dialog)")
    p.add_argument("--no-connect", action="store_true", help="look for a strap but don't connect to it")
    p.add_argument("--scan-timeout", type=float, default=10, help="seconds to look for a strap (default: %(default)g)")
    p = sub.add_parser("mcp", help="MCP server on stdio, or `offbeat mcp config` for client setup snippets")
    msub = p.add_subparsers(dest="mcp_cmd", required=False)
    mc = msub.add_parser("config", help="print copy-paste MCP config snippets for AI clients")
    mc.add_argument("--json", action="store_true", help="print one JSON document instead of text")
def main(argv: list[str] | None = None) -> int:
    from . import __version__
    from .summarize import DEFAULT_MODEL

    ap = argparse.ArgumentParser(prog="offbeat", description="Offbeat: use your WHOOP 5.0 / MG strap on your Mac, offline.")
    ap.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("--db", default=str(DEFAULT_DB), help=f"SQLite database (default: {DEFAULT_DB})")
    ap.add_argument("-v", "--verbose", action="count", default=0,
                    help="verbose operational logs to stderr (-v info, -vv debug)")
    ap.add_argument("--log-file", default=None,
                    help="rotating log file path, or 'none' to disable file logging")
    sub = ap.add_subparsers(dest="cmd", required=False)
    p = sub.add_parser("sync", help="download stored history from the strap into the local database")
    p.add_argument("--max-minutes", type=float, default=60)
    p.add_argument("--backup-dir", default=None, help="directory for automatic post-sync SQLite snapshots")
    p.add_argument("--backup-keep", type=int, default=7, help="snapshots to keep with --backup-dir (0 = keep all, default: 7)")
    p.add_argument("--skip-if-locked", action="store_true", help="exit 0 without syncing if another sync is already running")
    p.add_argument("--rotate-log", default=None, help=argparse.SUPPRESS)
    sub.add_parser("status", help="battery, firmware, unsynced hours, and database info")
    p = sub.add_parser("live", help="stream live heart rate")
    p.add_argument("--seconds", type=float, default=60)
    p = sub.add_parser("report", help="daily sleep, HRV, resting HR, recovery and strain")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--period", choices=("weekly", "monthly"), default=None, help="weekly or monthly comparison report")
    p.add_argument("--with-normals", action="store_true", help="include 28-day personal normals in --json output")
    p = sub.add_parser("day", help="minute-by-minute heart rate, sleep stages, and detected activities for one date")
    p.add_argument("date", help="ISO date YYYY-MM-DD")
    p = sub.add_parser("import", help="import the data export WHOOP emailed you (my_whoop_data_*.zip)")
    p.add_argument("path", help="the .zip, or the folder you unzipped it into")
    p = sub.add_parser("export", help="export daily/seconds CSV, TCX workouts, or Apple Health JSON")
    p.add_argument("--out", default="export")
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--format", choices=("csv", "tcx", "apple-health-json"), default="csv",
                   help="export format: csv (default), tcx (Strava/Garmin/Intervals.icu), or apple-health-json")
    p.add_argument("--json", action="store_true", help="print one JSON document instead of text")
    p = sub.add_parser("alarm", help="set, inspect, or disable the strap's haptic alarm over BLE")
    asub = p.add_subparsers(dest="action", required=True)
    aset = asub.add_parser("set", help="set the strap haptic alarm (HH:MM, ISO datetime, or Unix seconds)")
    aset.add_argument("time", help="target wake time (e.g. 07:00 or 2026-12-14T07:00)")
    aset.add_argument("--revision", type=int, choices=(1, 4), default=4, help="protocol revision (default: 4 for WHOOP 5/MG)")
    aset.add_argument("--alarm-id", type=int, default=1, help="strap alarm slot ID, 1-6 on WHOOP 5/MG (default: 1)")
    ashow = asub.add_parser("show", help="read the current alarm time from the strap")
    ashow.add_argument("--revision", type=int, choices=(1, 2, 3, 4), default=4, help="protocol revision (default: 4 for WHOOP 5/MG)")
    ashow.add_argument("--alarm-id", type=int, default=1, help="strap alarm slot ID, 1-6 on WHOOP 5/MG (default: 1)")
    aoff = asub.add_parser("off", help="disable the strap haptic alarm")
    aoff.add_argument("--revision", type=int, choices=(1, 2, 3, 4), default=2, help="protocol revision (default: 2 for WHOOP 5/MG)")
    aoff.add_argument("--alarm-id", type=int, default=1, help="strap alarm slot ID, 1-6 or 255 = all (default: 1)")
    for ap_sub in (aset, ashow, aoff):
        ap_sub.add_argument("--scan-timeout", type=float, default=strap.SCAN_TIMEOUT,
                            help="seconds to look for the strap (default: %(default)g)")
        ap_sub.add_argument("--pairing-timeout", type=float, default=strap.PAIRING_TIMEOUT,
                            help="seconds to keep retrying while pairing (default: %(default)g)")
        ap_sub.add_argument("--json", action="store_true", help="print one JSON document instead of text")
    p = sub.add_parser("backup", help="write a safe online SQLite backup snapshot with optional rotation")
    p.add_argument("--out", required=True, help="directory to write the backup snapshot (e.g. an iCloud Drive folder)")
    p.add_argument("--keep", type=int, default=7, help="snapshots to retain in --out (0 = keep all, default: 7)")
    p.add_argument("--json", action="store_true", help="print one JSON document instead of text")
    p = sub.add_parser("schedule", help="manage macOS launchd background auto-sync (and optional web dashboard)")
    ssub = p.add_subparsers(dest="action", required=True)
    si = ssub.add_parser("install", help="install and load ~/Library/LaunchAgents/com.offbeat.sync.plist")
    si.add_argument("--interval", type=int, default=60, help="minutes between sync attempts (default: 60)")
    si.add_argument("--max-minutes", type=float, default=10, help="max minutes per scheduled sync run (default: 10)")
    si.add_argument("--with-web", action="store_true", help="also keep `offbeat web` running in the background")
    si.add_argument("--web-port", type=int, default=8765, help="port for background `offbeat web` (default: 8765)")
    si.add_argument("--backup-dir", default=None, help="directory for automatic post-sync SQLite snapshots")
    si.add_argument("--backup-keep", type=int, default=7, help="snapshots to keep in --backup-dir (0 = keep all, default: 7)")
    si.add_argument("--launch-agents-dir", default=None, help=argparse.SUPPRESS)
    si.add_argument("--log-dir", default=None, help=argparse.SUPPRESS)
    si.add_argument("--no-load", action="store_true", help="write plist file(s) without calling launchctl")
    si.add_argument("--json", action="store_true", help="print one JSON document instead of text")
    ss = ssub.add_parser("status", help="show installed schedule, launchd state, and sync lock status")
    ss.add_argument("--launch-agents-dir", default=None, help=argparse.SUPPRESS)
    ss.add_argument("--json", action="store_true", help="print one JSON document instead of text")
    su = ssub.add_parser("uninstall", help="unload and remove Offbeat launchd agent plist(s)")
    su.add_argument("--launch-agents-dir", default=None, help=argparse.SUPPRESS)
    su.add_argument("--no-load", action="store_true", help="remove plist file(s) without calling launchctl")
    su.add_argument("--json", action="store_true", help="print one JSON document instead of text")
    p = sub.add_parser("summarize", help="written summary of recent days from a local Hugging Face model")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p = sub.add_parser("web", help="open the dashboard in your browser (served from this Mac only)")
    p.add_argument("--port", type=int, default=None, help="port to listen on (default: 8765, or next free port)")
    p.add_argument("--host", default="127.0.0.1", help="interface to listen on (default: this Mac only)")
    p.add_argument("--demo", action="store_true", help="show made-up data, to preview before your first sync")
    p.add_argument("--no-open", action="store_true", help="don't open a browser tab")
    p.add_argument("--rotate-log", default=None, help=argparse.SUPPRESS)
    p = sub.add_parser("calibrate", help="fit and validate a personal recovery model from your WHOOP export")
    p.add_argument("--json", action="store_true", help="print calibration metrics as JSON")

    p = sub.add_parser("profile", help="view or edit your local user profile (age, sex, height, weight, max HR)")
    p.add_argument("--birth-year", type=int, default=None)
    p.add_argument("--age", type=int, default=None)
    p.add_argument("--sex", choices=("male", "female", "other"), default=None)
    p.add_argument("--height-cm", type=float, default=None)
    p.add_argument("--weight-kg", type=float, default=None)
    p.add_argument("--max-hr", type=int, default=None)
    p.add_argument("--sleep-baseline-h", type=float, default=None)
    p.add_argument("--wake-time", default=None, help="target wake time HH:MM for sleep planner")
    p.add_argument("--cycle-tracking", action=argparse.BooleanOptionalAction, default=None, help="opt in/out of cycle insights")
    p.add_argument("--clear", action="store_true", help="clear all profile fields")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("life", help="VO2 max, Offbeat Age, HR zones, calories, stress, sleep coach, strain target, health monitor")
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--date", default=None, help="ISO date YYYY-MM-DD (default: latest day with data)")
    p.add_argument("--wake", default=None, help="target wake time HH:MM for sleep planner")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("workouts", help="auto-detected and imported workouts (confirm, relabel, merge, dismiss, restore)")
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--set-label", nargs=2, metavar=("WORKOUT_ID", "LABEL"), default=None)
    p.add_argument("--confirm", metavar="WORKOUT_ID", default=None, help="confirm a detected activity and train your personal sport model")
    p.add_argument("--dismiss", metavar="WORKOUT_ID", default=None, help="dismiss a false-positive detected activity")
    p.add_argument("--restore", metavar="WORKOUT_ID", default=None, help="restore a previously dismissed detected activity")
    p.add_argument("--merge", nargs=2, metavar=("ID1", "ID2"), default=None, help="merge two adjacent detected activities")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("journal", help="log daily behaviors and inspect their estimated impact")
    jsub = p.add_subparsers(dest="action", required=True)
    jl = jsub.add_parser("log", help="log one behavior (yes/no)")
    jl.add_argument("behavior", help="e.g. alcohol, late_caffeine, meditation, or custom name")
    jl.add_argument("answer", help="yes or no")
    jl.add_argument("--date", default=None, help="ISO date YYYY-MM-DD (default: today)")
    jl.add_argument("--notes", default=None)
    jl.add_argument("--json", action="store_true")
    jls = jsub.add_parser("list", help="list recent journal entries")
    jls.add_argument("--limit", type=int, default=30)
    jls.add_argument("--json", action="store_true")
    ji = jsub.add_parser("impact", help="regression impact estimates on recovery, HRV, and sleep")
    ji.add_argument("--days", type=int, default=90)
    ji.add_argument("--json", action="store_true")

    p = sub.add_parser("cycle", help="opt-in cycle insights (period logging and skin-temp phase estimate)")
    csub = p.add_subparsers(dest="action", required=True)
    cs = csub.add_parser("status", help="show current cycle phase estimate")
    cs.add_argument("--json", action="store_true")
    cl = csub.add_parser("log", help="log a period start date")
    cl.add_argument("date", help="ISO date YYYY-MM-DD")
    cl.add_argument("--notes", default=None)
    cl.add_argument("--json", action="store_true")

    p = sub.add_parser("strava", help="opt-in Strava integration (local OAuth2, TCX upload, and label sync)")
    stsub = p.add_subparsers(dest="action", required=True)
    sa = stsub.add_parser("auth", help="authorize your own Strava API app via local loopback callback")
    sa.add_argument("--client-id", default=None, help="Strava API Client ID (or STRAVA_CLIENT_ID env var)")
    sa.add_argument("--client-secret", default=None, help="Strava API Client Secret (or STRAVA_CLIENT_SECRET env var)")
    sa.add_argument("--port", type=int, default=0, help="local callback port on 127.0.0.1 (default: auto)")
    sa.add_argument("--timeout", type=float, default=180, help="seconds to wait for OAuth callback (default: 180)")
    sa.add_argument("--no-open", action="store_true", help="print the authorize URL without opening a browser")
    sa.add_argument("--code", default=None, help="exchange an authorization code directly (non-interactive)")
    sa.add_argument("--json", action="store_true")
    sst = stsub.add_parser("status", help="show local Strava connection status and upload count")
    sst.add_argument("--json", action="store_true")
    sd = stsub.add_parser("disconnect", help="revoke and remove stored Strava tokens from local SQLite")
    sd.add_argument("--no-revoke", action="store_true", help="only remove local tokens without calling Strava")
    sd.add_argument("--json", action="store_true")
    supl = stsub.add_parser("upload", help="upload strap workout(s) as TCX to Strava (deduplicated)")
    supl.add_argument("--workout-id", default=None, help="specific strap workout ID to upload (e.g. strap:1700000000)")
    supl.add_argument("--days", type=int, default=7, help="upload strap workouts from the last N days (default: 7)")
    supl.add_argument("--force", action="store_true", help="re-upload even if already recorded in local SQLite")
    supl.add_argument("--json", action="store_true")
    spl = stsub.add_parser("pull-labels", help="match Strava activities by time overlap to confirm/relabel Offbeat workouts")
    spl.add_argument("--days", type=int, default=30, help="lookback window in days (default: 30)")
    spl.add_argument("--min-overlap", type=float, default=0.5, help="minimum IoU overlap ratio 0..1 (default: 0.5)")
    spl.add_argument("--dry-run", action="store_true", help="show matches without modifying local labels")
    spl.add_argument("--json", action="store_true")

    _add_agent_arguments(sub)
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help()
        print("\nQuickstart: `offbeat web --demo` to preview, `offbeat doctor` to check setup, `offbeat sync` to sync.")
        return 0

    configure_logging(verbosity=args.verbose, log_file=args.log_file, db_path=args.db)
    log.debug("Running CLI command=%s", args.cmd)

    try:
        return _run(args)
    except KeyboardInterrupt:
        log.info("Command %s interrupted", args.cmd)
        return 130
    except sqlite3.Error as e:
        return _fail(args, "database_error", f"database {args.db}: {e}. Run `offbeat doctor`.")
    except OSError as e:
        return _fail(args, "os_error", str(e))
    except Exception as e:
        log.exception("Unhandled error in command %s", args.cmd)
        if not getattr(args, "json", False):
            raise
        return _fail(args, "internal_error", f"{type(e).__name__}: {' '.join(str(e).split())}")


def _run(args) -> int:
    if args.cmd == "sync":
        return asyncio.run(_sync(args))
    if args.cmd == "status":
        return asyncio.run(_status(args))
    if args.cmd == "live":
        try:
            return asyncio.run(_live(args))
        except KeyboardInterrupt:
            return 0
    if args.cmd == "alarm":
        return asyncio.run(_alarm(args))
    if args.cmd in ("profile", "life", "workouts", "journal", "cycle"):
        from .life_cli import cmd_cycle, cmd_journal, cmd_life, cmd_profile, cmd_workouts
        return {"profile": cmd_profile, "life": cmd_life, "workouts": cmd_workouts,
                "journal": cmd_journal, "cycle": cmd_cycle}[args.cmd](args)
    return {"report": _report, "day": _day, "export": _export, "backup": _backup, "schedule": _schedule,
            "summarize": _summarize, "web": _web, "import": _import, "calibrate": _calibrate, "doctor": _doctor,
            "mcp": _mcp, "strava": _strava}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
