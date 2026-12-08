"""offbeat command line."""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import json
import sys
import time
from pathlib import Path

from .baselines import WINDOW_DAYS, assess, marker, report_notes, respiratory_rates
from .metrics import compute_days
from .store import DEFAULT_DB, Store

PAGES_PER_HOUR = 245  # wearable5.0 FINDINGS: the strap writes ~245 history pages an hour


def _fmt_time(t: int | float | None) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M") if t else "-"


async def _sync(args) -> int:
    from .ble import StrapError, StrapLink
    from .sync import HistorySync

    store = Store(args.db)
    try:
        async with StrapLink() as link:
            print(f"connected to {link.name}")
            await link.request(145, b"\x01")  # GET_HELLO, as the official app does first

            def progress(chunks: int, records: int, newest: int | None) -> None:
                print(f"\r  {chunks} chunks, {records} new records, up to {_fmt_time(newest)}", end="", flush=True)

            sync = HistorySync(store, link.send, progress)
            link.listeners.append(sync.feed)
            result = await sync.run(max_seconds=args.max_minutes * 60)
            print()
            state = "complete" if result.complete else "stopped early (run sync again to continue)"
            print(f"sync {state}: {result.records} new records in {result.seconds:.0f}s")
    except StrapError as e:
        print(e, file=sys.stderr)
        return 2
    finally:
        store.close()
    return 0


async def _status(args) -> int:
    from .ble import StrapError, StrapLink

    try:
        async with StrapLink() as link:
            print(f"strap: {link.name}")
            hello = await link.request(145, b"\x01")
            f = (hello or {}).get("fields") or {}
            if f.get("battery_tenths") is not None:
                print(f"battery: {f['battery_tenths'] / 10:.0f}%")
            if f.get("fw_major") is not None:
                print(f"firmware: {f['fw_major']}.{f['fw_minor']}.{f['fw_patch']}.{f['fw_build']}")
            rng = await link.request(34, b"\x00", min_len=78)
            g = (rng or {}).get("fields") or {}
            if g.get("pages_behind") is not None:
                print(f"unsynced: ~{g['pages_behind'] / PAGES_PER_HOUR:.1f} hours of data on the strap")
            if g.get("total_pages"):
                print(f"strap memory: ~{g['total_pages'] / PAGES_PER_HOUR / 24:.0f} days")
    except StrapError as e:
        print(e, file=sys.stderr)
        return 2
    store = Store(args.db)
    last = store.last_sync()
    rng = store.time_range()
    print(f"database: {store.path}")
    print(f"last sync: {_fmt_time(last[0]) if last else 'never'}")
    if rng:
        print(f"data: {_fmt_time(rng[0])} .. {_fmt_time(rng[1])}")
    return 0


async def _live(args) -> int:
    from .ble import StrapError, StrapLink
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
        async with StrapLink() as link:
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
        print(e, file=sys.stderr)
        return 2
    return 0


def _report(args) -> int:
    if getattr(args, "period", None):
        from .life_cli import cmd_period_report
        return cmd_period_report(args)
    store = Store(args.db)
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


def _import(args) -> int:
    from .whoop_export import ExportError, import_export

    store = Store(args.db)
    try:
        result = import_export(store, args.path)
    except (ExportError, OSError) as e:
        print(e, file=sys.stderr)
        return 2
    finally:
        store.close()
    c = result.counts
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


def _calibrate(args) -> int:
    from .personal_recovery import calibrate, format_report

    store = Store(args.db)
    try:
        model = calibrate(store)
        db_path = str(store.path)
    finally:
        store.close()
    if args.json:
        print(json.dumps(model.to_dict(), indent=2))
    else:
        print(format_report(model, db_path=db_path))
    return 0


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
    p.add_argument("--period", choices=("weekly", "monthly"), default=None, help="weekly or monthly comparison report")
    p.add_argument("--json", action="store_true", help="print weekly/monthly report as JSON")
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

    p = sub.add_parser("workouts", help="auto-detected and imported workouts (with optional label editing)")
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--set-label", nargs=2, metavar=("WORKOUT_ID", "LABEL"), default=None)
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

    args = ap.parse_args(argv)

    if args.cmd == "sync":
        return asyncio.run(_sync(args))
    if args.cmd == "status":
        return asyncio.run(_status(args))
    if args.cmd == "live":
        try:
            return asyncio.run(_live(args))
        except KeyboardInterrupt:
            return 0
    if args.cmd in ("profile", "life", "workouts", "journal", "cycle"):
        from .life_cli import cmd_cycle, cmd_journal, cmd_life, cmd_profile, cmd_workouts
        return {"profile": cmd_profile, "life": cmd_life, "workouts": cmd_workouts,
                "journal": cmd_journal, "cycle": cmd_cycle}[args.cmd](args)
    return {"report": _report, "export": _export, "summarize": _summarize, "web": _web, "import": _import,
            "calibrate": _calibrate}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
