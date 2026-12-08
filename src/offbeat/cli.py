"""offbeat command line."""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import sqlite3
import sys
import time
from pathlib import Path

from . import strap
from .data import database_info
from .jsonout import document, emit, timestamp
from .metrics import compute_days
from .store import DEFAULT_DB, Store


def _fmt_time(t: int | float | None) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M") if t else "-"


def _fail(args, code: str, message: str) -> int:
    """One line on stderr, or the command's --json document with the error in it."""
    if getattr(args, "json", False):
        extra = {}
        if args.cmd == "status":  # still say what's here when the strap can't be reached
            try:
                extra["database"] = database_info(args.db)
            except sqlite3.Error:
                pass  # an unreadable database is then the error itself
        emit(document(args.cmd, (code, message), **extra))
    else:
        print(f"offbeat: {message}", file=sys.stderr)
    return 2


async def _sync(args) -> int:
    def on_connect(name: str | None) -> None:
        if not args.json:
            print(f"connected to {name}")

    def progress(chunks: int, records: int, newest: int | None) -> None:
        if not args.json:
            print(f"\r  {chunks} chunks, {records} new records, up to {_fmt_time(newest)}", end="", flush=True)

    store = Store(args.db)
    try:
        result = await strap.sync_history(store, args.max_minutes * 60, args.scan_timeout, args.pairing_timeout,
                                          on_connect, progress)
    except strap.error_types() as e:
        return _fail(args, *strap.describe_error(e))
    finally:
        store.close()
    if args.json:
        emit(document("sync", **{**result, "newest_record": timestamp(result["newest_record"])}))
    else:
        print()
        state = "complete" if result["complete"] else "stopped early (run sync again to continue)"
        print(f"sync {state}: {result['new_records']} new records in {result['seconds']:.0f}s")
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
    store = Store(args.db)
    last = store.last_sync()
    rng = store.time_range()
    print(f"database: {store.path}")
    print(f"last sync: {_fmt_time(last[0]) if last else 'never'}")
    if rng:
        print(f"data: {_fmt_time(rng[0])} .. {_fmt_time(rng[1])}")
    return 0


async def _live(args) -> int:
    from .whoop5 import FrameError, decode_frame

    def on_frame(raw: bytes) -> None:
        if raw[8] != 40:
            return
        try:
            d = decode_frame(raw)
        except FrameError:
            return
        rr = " ".join(str(x) for x in d.get("rr_ms") or [])
        print(f"{time.strftime('%H:%M:%S')}  {d.get('heart_rate')} bpm  rr {rr}", flush=True)

    try:
        async with strap.connect(args.scan_timeout, args.pairing_timeout) as link:
            link.listeners.append(on_frame)
            link.hr_listeners.append(lambda hr, rr: print(f"{time.strftime('%H:%M:%S')}  {hr} bpm  rr {rr}", flush=True))
            if not await link.subscribe_standard_hr():
                await link.send(3, b"\x01")  # TOGGLE_REALTIME_HR on
            print(f"streaming from {link.name} for {args.seconds}s (Ctrl-C to stop)")
            try:
                await asyncio.sleep(args.seconds)
            finally:
                await link.send(3, b"\x00")
    except strap.error_types() as e:
        return _fail(args, *strap.describe_error(e))
    return 0


def _report(args) -> int:
    store = Store(args.db)
    days = compute_days(store, args.days)
    if args.json:
        emit(document("report", days_requested=args.days, days=[d.row() for d in days]))
        return 0
    cols = [("date", 10), ("sleep_start", 5), ("sleep_end", 5), ("asleep_h", 5), ("sleep_perf", 5), ("hrv_ms", 6),
            ("resting_hr", 5), ("recovery", 5), ("strain", 6), ("steps", 6), ("skin_temp_c", 6), ("spo2_pct", 5),
            ("source", 6)]
    heads = ["date", "sleep", "wake", "slept", "sleep%", "HRV", "RHR", "recov", "strain", "steps", "skin°C", "SpO2", "from"]
    print("  ".join(h.rjust(w) for h, (_, w) in zip(heads, cols)))
    for d in days:
        row = d.row()
        print("  ".join(("-" if row[c] is None else str(row[c])).rjust(w) for c, w in cols))
    print("\nfrom: strap = estimated on this Mac; whoop = WHOOP's own score, from your imported export.")
    print("Recovery needs about a week of nights to settle (imported nights count toward it).")
    return 0


def _import(args) -> int:
    from .whoop_export import ExportError, import_export

    store = Store(args.db)
    try:
        result = import_export(store, args.path)
    except ExportError as e:
        return _fail(args, "bad_export", str(e))
    except OSError as e:
        return _fail(args, "os_error", f"couldn't read the export: {e}")
    finally:
        store.close()
    c = result.counts
    if args.json:
        counts = {k: c.get(k, 0) for k in ("cycles", "sleeps", "workouts", "journal")}
        emit(document("import", counts=counts, first_date=result.first, last_date=result.last))
        return 0
    print(f"imported {c.get('cycles', 0)} days ({result.first} .. {result.last}), {c.get('sleeps', 0)} sleeps, "
          f"{c.get('workouts', 0)} workouts, {c.get('journal', 0)} journal answers")
    print("Days the strap has no night for now show WHOOP's own scores, and those nights seed your recovery baseline.")
    return 0


def _export(args) -> int:
    store = Store(args.db)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    days = compute_days(store, args.days)
    with open(out / "daily.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(days[0].row()) if days else ["date"])
        w.writeheader()
        for d in days:
            w.writerow(d.row())
    start = int(time.time()) - args.days * 86400
    with open(out / "seconds.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["unix_s", "heart_rate", "rr_ms", "skin_temp_c", "spo2_percent", "band_state", "steps"])
        for s in store.samples(start, int(time.time()) + 86400):
            w.writerow([s.t, s.hr, " ".join(map(str, s.rr)), s.skin_c, s.spo2, s.state, s.steps])
    print(f"wrote {out / 'daily.csv'} and {out / 'seconds.csv'}")
    return 0


def _summarize(args) -> int:
    from .summarize import summarize

    store = Store(args.db)
    days = compute_days(store, args.days)
    print(summarize(days, model=args.model))
    return 0


def _web(args) -> int:
    from .web import serve

    try:
        serve(args.db, host=args.host, port=args.port, demo_mode=args.demo, open_browser=not args.no_open)
    except OSError as e:
        print(f"couldn't start the dashboard on {args.host}:{args.port}: {e.strerror or e}. Try --port.", file=sys.stderr)
        return 2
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


def _mcp(args) -> int:
    try:
        from .mcp_server import serve
    except ImportError as e:
        if (e.name or "").split(".")[0] not in ("mcp", "mcp_types"):
            raise
        return _fail(args, "missing_extra", "the MCP server needs the optional extra: run `uv sync --extra mcp`")
    serve(args.db)
    return 0


def _add_agent_arguments(sub) -> None:
    """--json, non-interactive time limits, and the doctor and mcp commands."""
    for name in ("sync", "status", "report", "import"):
        sub.choices[name].add_argument("--json", action="store_true",
                                       help="print one JSON document instead of text (see docs/json.md)")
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
    sub.add_parser("mcp", help="MCP server on stdio, so an AI agent can use your data (needs --extra mcp)")


def main(argv: list[str] | None = None) -> int:
    from .summarize import DEFAULT_MODEL

    ap = argparse.ArgumentParser(prog="offbeat", description="Offbeat: use your WHOOP 5.0 / MG strap on your Mac, offline.")
    ap.add_argument("--db", default=str(DEFAULT_DB), help=f"SQLite database (default: {DEFAULT_DB})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sync", help="download stored history from the strap into the local database")
    p.add_argument("--max-minutes", type=float, default=60)
    sub.add_parser("status", help="battery, firmware, unsynced hours, and database info")
    p = sub.add_parser("live", help="stream live heart rate")
    p.add_argument("--seconds", type=float, default=60)
    p = sub.add_parser("report", help="daily sleep, HRV, resting HR, recovery and strain")
    p.add_argument("--days", type=int, default=7)
    p = sub.add_parser("import", help="import the data export WHOOP emailed you (my_whoop_data_*.zip)")
    p.add_argument("path", help="the .zip, or the folder you unzipped it into")
    p = sub.add_parser("export", help="write daily.csv and seconds.csv (for pandas / Hugging Face datasets)")
    p.add_argument("--out", default="export")
    p.add_argument("--days", type=int, default=30)
    p = sub.add_parser("summarize", help="written summary of recent days from a local Hugging Face model")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p = sub.add_parser("web", help="open the dashboard in your browser (served from this Mac only)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1", help="interface to listen on (default: this Mac only)")
    p.add_argument("--demo", action="store_true", help="show made-up data, to preview before your first sync")
    p.add_argument("--no-open", action="store_true", help="don't open a browser tab")
    _add_agent_arguments(sub)
    args = ap.parse_args(argv)

    try:
        return _run(args)
    except KeyboardInterrupt:
        return 130
    except sqlite3.Error as e:
        return _fail(args, "database_error", f"database {args.db}: {e}. Run `uv run offbeat doctor`.")
    except OSError as e:
        return _fail(args, "os_error", str(e))
    except Exception as e:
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
    return {"report": _report, "export": _export, "summarize": _summarize, "web": _web, "import": _import,
            "doctor": _doctor, "mcp": _mcp}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
