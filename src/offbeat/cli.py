"""offbeat command line."""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import sys
import time
from pathlib import Path

from . import jsonout
from .metrics import compute_days
from .store import DEFAULT_DB, Store

PAGES_PER_HOUR = 245  # wearable5.0 FINDINGS: the strap writes ~245 history pages an hour


def _fmt_time(t: int | float | None) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M") if t else "-"


async def _sync(args) -> int:
    from .ble import PAIRING_WAIT, StrapError, StrapLink
    from .sync import HistorySync

    pair_timeout = 0.0 if args.no_pair_wait else PAIRING_WAIT
    store = Store(args.db)
    try:
        async with StrapLink(scan_timeout=args.timeout, pair_timeout=pair_timeout, quiet=args.json) as link:
            if not args.json:
                print(f"connected to {link.name}")
            await link.request(145, b"\x01")  # GET_HELLO, as the official app does first

            def progress(chunks: int, records: int, newest: int | None) -> None:
                print(f"\r  {chunks} chunks, {records} new records, up to {_fmt_time(newest)}", end="", flush=True)

            sync = HistorySync(store, link.send, None if args.json else progress)
            link.listeners.append(sync.feed)
            result = await sync.run(idle_seconds=args.idle_seconds, max_seconds=args.max_minutes * 60)
            if args.json:
                jsonout.emit(jsonout.sync_payload(
                    args.db,
                    strap_name=link.name,
                    chunks=result.chunks,
                    records=result.records,
                    complete=result.complete,
                    seconds=result.seconds,
                    newest=sync.newest,
                ))
            else:
                print()
                state = "complete" if result.complete else "stopped early (run sync again to continue)"
                print(f"sync {state}: {result.records} new records in {result.seconds:.0f}s")
    except StrapError as e:
        if args.json:
            jsonout.emit(jsonout.sync_payload(args.db, error=e))
        else:
            print(jsonout.single_line_error(e), file=sys.stderr)
        return 2
    finally:
        store.close()
    return 0


async def _status(args) -> int:
    from .ble import PAIRING_WAIT, StrapError, StrapLink

    strap_info: dict | None = None
    strap_err: StrapError | None = None
    if not args.offline:
        pair_timeout = 0.0 if args.no_pair_wait else PAIRING_WAIT
        try:
            async with StrapLink(scan_timeout=args.timeout, pair_timeout=pair_timeout, quiet=args.json) as link:
                hello = await link.request(145, b"\x01")
                f = (hello or {}).get("fields") or {}
                rng = await link.request(34, b"\x00", min_len=78)
                g = (rng or {}).get("fields") or {}
                battery_pct = round(f["battery_tenths"] / 10, 1) if f.get("battery_tenths") is not None else None
                firmware = (
                    f"{f['fw_major']}.{f['fw_minor']}.{f['fw_patch']}.{f['fw_build']}"
                    if f.get("fw_major") is not None
                    else None
                )
                pages_behind = g.get("pages_behind")
                total_pages = g.get("total_pages")
                strap_info = {
                    "connected": True,
                    "name": link.name,
                    "battery_pct": battery_pct,
                    "firmware": firmware,
                    "unsynced_hours": round(pages_behind / PAGES_PER_HOUR, 1) if pages_behind is not None else None,
                    "pages_behind": pages_behind,
                    "strap_memory_days": round(total_pages / PAGES_PER_HOUR / 24, 1) if total_pages else None,
                    "total_pages": total_pages,
                }
        except StrapError as e:
            strap_err = e

    db_info = jsonout.database_summary(args.db)
    if args.json:
        jsonout.emit(jsonout.status_payload(db_info, strap_info, error=strap_err))
        return 2 if strap_err else 0

    if strap_err is not None:
        print(jsonout.single_line_error(strap_err), file=sys.stderr)
        return 2

    if strap_info is not None:
        print(f"strap: {strap_info['name']}")
        if strap_info["battery_pct"] is not None:
            print(f"battery: {strap_info['battery_pct']:.0f}%")
        if strap_info["firmware"] is not None:
            print(f"firmware: {strap_info['firmware']}")
        if strap_info["unsynced_hours"] is not None:
            print(f"unsynced: ~{strap_info['unsynced_hours']:.1f} hours of data on the strap")
        if strap_info["strap_memory_days"] is not None:
            print(f"strap memory: ~{strap_info['strap_memory_days']:.0f} days")
    print(f"database: {db_info['path']}")
    print(f"last sync: {_fmt_time(db_info['last_sync_unix']) if db_info['last_sync_unix'] else 'never'}")
    if db_info["data_start_unix"] is not None and db_info["data_end_unix"] is not None:
        print(f"data: {_fmt_time(db_info['data_start_unix'])} .. {_fmt_time(db_info['data_end_unix'])}")
    return 0


async def _live(args) -> int:
    from .ble import PAIRING_WAIT, StrapError, StrapLink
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

    pair_timeout = 0.0 if args.no_pair_wait else PAIRING_WAIT
    try:
        async with StrapLink(scan_timeout=args.timeout, pair_timeout=pair_timeout) as link:
            link.listeners.append(on_frame)
            link.hr_listeners.append(lambda hr, rr: print(f"{time.strftime('%H:%M:%S')}  {hr} bpm  rr {rr}", flush=True))
            if not await link.subscribe_standard_hr():
                await link.send(3, b"\x01")  # TOGGLE_REALTIME_HR on
            print(f"streaming from {link.name} for {args.seconds}s (Ctrl-C to stop)")
            try:
                await asyncio.sleep(args.seconds)
            finally:
                await link.send(3, b"\x00")
    except StrapError as e:
        print(jsonout.single_line_error(e), file=sys.stderr)
        return 2
    return 0


def _report(args) -> int:
    store = Store(args.db)
    try:
        days = compute_days(store, args.days)
    finally:
        store.close()
    if args.json:
        jsonout.emit(jsonout.report_payload(args.db, args.days, [d.row() for d in days]))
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
    except (ExportError, OSError) as e:
        if args.json:
            jsonout.emit(jsonout.import_payload(args.db, args.path, error=e))
        else:
            print(jsonout.single_line_error(e), file=sys.stderr)
        return 2
    finally:
        store.close()
    if args.json:
        jsonout.emit(jsonout.import_payload(args.db, args.path, counts=result.counts, first=result.first, last=result.last))
        return 0
    c = result.counts
    print(f"imported {c.get('cycles', 0)} days ({result.first} .. {result.last}), {c.get('sleeps', 0)} sleeps, "
          f"{c.get('workouts', 0)} workouts, {c.get('journal', 0)} journal answers")
    print("Days the strap has no night for now show WHOOP's own scores, and those nights seed your recovery baseline.")
    return 0


async def _doctor(args) -> int:
    from .doctor import run_doctor

    report = await run_doctor(args.db, scan_timeout=args.scan_timeout, skip_bluetooth=args.no_bluetooth)
    if args.json:
        jsonout.emit(report.to_dict())
    else:
        print(report.format_human())
    return 0 if report.ok else 1


def _mcp(args) -> int:
    from .mcp_server import McpNotInstalledError, run_stdio

    try:
        return run_stdio(args.db)
    except McpNotInstalledError as e:
        print(jsonout.single_line_error(e), file=sys.stderr)
        return 2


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


def main(argv: list[str] | None = None) -> int:
    from .summarize import DEFAULT_MODEL

    ap = argparse.ArgumentParser(prog="offbeat", description="Offbeat: use your WHOOP 5.0 / MG strap on your Mac, offline.")
    ap.add_argument("--db", default=str(DEFAULT_DB), help=f"SQLite database (default: {DEFAULT_DB})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sync", help="download stored history from the strap into the local database")
    p.add_argument("--max-minutes", type=float, default=60)
    p.add_argument("--idle-seconds", type=float, default=15, help="stop if the strap sends no frames for this long")
    p.add_argument("--timeout", type=float, default=20, help="Bluetooth scan timeout in seconds")
    p.add_argument("--no-pair-wait", action="store_true", help="fail immediately instead of waiting for macOS pairing")
    p.add_argument("--json", action="store_true", help="emit final sync result as JSON")
    p = sub.add_parser("status", help="battery, firmware, unsynced hours, and database info")
    p.add_argument("--timeout", type=float, default=20, help="Bluetooth scan timeout in seconds")
    p.add_argument("--no-pair-wait", action="store_true", help="fail immediately instead of waiting for macOS pairing")
    p.add_argument("--offline", action="store_true", help="skip Bluetooth and report local database status only")
    p.add_argument("--json", action="store_true", help="emit status as JSON")
    p = sub.add_parser("live", help="stream live heart rate")
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--timeout", type=float, default=20, help="Bluetooth scan timeout in seconds")
    p.add_argument("--no-pair-wait", action="store_true", help="fail immediately instead of waiting for macOS pairing")
    p = sub.add_parser("report", help="daily sleep, HRV, resting HR, recovery and strain")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--json", action="store_true", help="emit report as JSON")
    p = sub.add_parser("import", help="import the data export WHOOP emailed you (my_whoop_data_*.zip)")
    p.add_argument("path", help="the .zip, or the folder you unzipped it into")
    p.add_argument("--json", action="store_true", help="emit import result as JSON")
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
    p = sub.add_parser("doctor", help="check Python, uv, Bluetooth, strap, database, dashboard, and optional extras")
    p.add_argument("--scan-timeout", type=float, default=5.0, help="Bluetooth scan duration in seconds")
    p.add_argument("--no-bluetooth", action="store_true", help="skip Bluetooth and strap checks")
    p.add_argument("--json", action="store_true", help="emit diagnostics as JSON")
    sub.add_parser("mcp", help="run the local MCP server over stdio (needs --extra mcp)")
    args = ap.parse_args(argv)

    if args.cmd == "sync":
        return asyncio.run(_sync(args))
    if args.cmd == "status":
        return asyncio.run(_status(args))
    if args.cmd == "doctor":
        return asyncio.run(_doctor(args))
    if args.cmd == "live":
        try:
            return asyncio.run(_live(args))
        except KeyboardInterrupt:
            return 0
    return {
        "report": _report,
        "export": _export,
        "summarize": _summarize,
        "web": _web,
        "import": _import,
        "mcp": _mcp,
    }[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
