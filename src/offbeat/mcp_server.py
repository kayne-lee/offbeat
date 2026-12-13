"""`offbeat mcp`: an MCP server over stdio, so an agent can answer questions from the local database.

Needs the optional extra: uv sync --extra mcp. Stdout carries the protocol, so nothing here prints. Anything that
uses Bluetooth runs the CLI in a child process: a macOS permission crash or a hung dialog then fails one tool call
instead of taking the server down.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import __version__, data, strap
from .journal import compute_journal_impacts, load_entries, log_entry
from .jsonout import timestamp
from .life import build_life_overview
from .metrics import compute_days
from .store import Store
from .whoop_export import ExportError, import_export

MAX_DAYS = 180  # about as much as fits in one tool reply
NO_DATA = "No data yet: call sync_strap, or import_whoop_export with the .zip WHOOP emailed."

INSTRUCTIONS = """\
Offbeat holds one person's WHOOP 5.0/MG data in a database on this Mac. Use get_days for "how did I sleep this week?",
get_day for "why was my recovery low?" (it has the previous days' average, heart rate, workouts and journal),
get_life_overview for Offbeat Life analytics (Health Monitor, Offbeat Age, VO2 max, stress, HR zones, sleep coach),
get_workouts for detected/imported workouts, get_period_report for weekly/monthly comparisons, and
get_journal_impact / log_journal_entry for habit logging and OLS impact analysis.
Units: asleep_h and sleep_need_h are hours; hrv_ms is RMSSD; resting_hr and max_hr are bpm; recovery and sleep_perf
are 0-100; strain is 0-21. Each day's `source` is "strap" (estimated by Offbeat) or "whoop" (WHOOP's own score from an
imported export); the two resting-HR scales differ by about 4-5 bpm. null means not recorded: don't fill it in.
These are estimates, not medical advice. The data is private health data: don't write it into files, commits or
other services unless the user asks."""

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def _reply(value: dict) -> str:
    return json.dumps(value, separators=(",", ":"))


async def run_cli(db: str, args: list[str], timeout: float) -> dict:
    """Run an offbeat command with --json in a child process and return its document."""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "offbeat.cli", "--db", db, *args, "--json",
        stdin=asyncio.subprocess.DEVNULL,  # our stdin is the MCP connection
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.TimeoutError:
        raise ToolError(f"`offbeat {args[0]}` didn't finish within {timeout:.0f}s and was stopped. Run `offbeat doctor`.")
    finally:
        if process.returncode is None:  # timed out or the client cancelled the call
            process.kill()
            await process.wait()
    try:
        return json.loads(out.decode().strip().splitlines()[-1])
    except (ValueError, IndexError):
        if process.returncode < 0 or process.returncode == 134:
            raise ToolError(strap.CRASH_MESSAGE)
        last = (err.decode(errors="replace").strip().splitlines() or ["no output"])[-1]
        raise ToolError(f"`offbeat {args[0]}` failed: {last}")


def build_server(db: str | Path) -> MCPServer:
    db = str(Path(db).expanduser())
    server = MCPServer("offbeat", instructions=INSTRUCTIONS, version=__version__, log_level="WARNING")
    strap_lock = asyncio.Lock()  # the strap talks to one connection at a time

    def tool(annotations: ToolAnnotations):
        # text only: our own compact JSON, rather than the SDK's indented copy (a day of heart rate is long)
        return server.tool(annotations=annotations, structured_output=False)

    def read(function, *args):
        try:
            return function(*args)
        except (ValueError, OverflowError, sqlite3.Error) as e:
            raise ToolError(f"{type(e).__name__}: {e}")

    @tool(ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
    async def get_status(include_strap: bool = False) -> str:
        """What is in the local database: last sync, date range and row counts.

        With include_strap=true it also TALKS TO THE STRAP over Bluetooth (battery, firmware, unsynced hours). That
        takes up to a couple of minutes, needs the strap nearby and not connected to a phone, and macOS may pair
        with it. It downloads and deletes nothing."""
        reply = {"database": read(data.database_info, db), "strap": None, "strap_error": None}
        if include_strap:
            async with strap_lock:
                result = await run_cli(db, ["status"], strap.SCAN_TIMEOUT + strap.PAIRING_TIMEOUT + 90)
            reply["strap"] = result.get("strap")
            reply["strap_error"] = result.get("error")
        return _reply(reply)

    @tool(READ_ONLY)
    def get_days(days: int = 7, end_date: str | None = None) -> str:
        """Daily sleep, HRV, resting heart rate, recovery, strain and steps for `days` days (1-180), oldest first,
        ending today or on end_date (YYYY-MM-DD). For longer histories, call again with an earlier end_date.
        Read-only."""
        end = read(dt.date.fromisoformat, end_date) if end_date else None
        rows = read(data.days, db, max(1, min(MAX_DAYS, days)), end)
        has_data = any(r["source"] for r in rows)
        note = None if has_data else NO_DATA if not data.database_info(db)["exists"] else "No data in these days."
        return _reply({"today": dt.date.today().isoformat(), "days": rows, "note": note})

    @tool(READ_ONLY)
    def get_day(date: str, heart_rate_step_minutes: int = 1) -> str:
        """Everything about one day (date as YYYY-MM-DD, the morning you woke up): its metrics, the average of the
        14 days before it, per-minute heart rate from 20:00 the previous evening to midnight, and imported workouts
        and journal answers. Raise heart_rate_step_minutes (e.g. 5 or 15) for a shorter reply. Read-only."""
        return _reply(read(data.day_detail, db, date, heart_rate_step_minutes))

    @tool(READ_ONLY)
    def query_whoop_records(kind: str, start: str | None = None, end: str | None = None, limit: int = 50) -> str:
        """Rows from the imported WHOOP export, with WHOOP's own column names. kind is cycles, sleeps (stage
        durations), workouts or journal. start and end are YYYY-MM-DD, inclusive. Returns the newest `limit` matches.
        Read-only; empty until an export has been imported."""
        return _reply(read(data.records, db, kind, start, end, min(limit, 500)))

    @tool(READ_ONLY)
    def query_database(sql: str, limit: int = 200) -> str:
        """Run one read-only SQLite SELECT against the database; writes are refused. At most 1000 rows.

        Tables: biometrics(unix_s, record_index, heart_rate, rr_ms JSON, skin_temp_c, spo2_percent, band_state,
        activity, steps cumulative counter, dyn_accel_g), one row per second; syncs(started_at, ended_at, chunks,
        records, complete); whoop_export(kind, key, data JSON, imported_at); frames(hash, packet_type, layout, unix_s,
        raw, received_at). Times are Unix seconds. Daily scores are computed, not stored: use get_days for those.
        biometrics is large, so filter on unix_s and aggregate."""
        return _reply(read(data.query, db, sql, limit))

    @tool(ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False))
    async def sync_strap(max_minutes: float = 10) -> str:
        """TALKS TO THE STRAP over Bluetooth and WRITES to the database: downloads its stored history. The strap then
        DELETES what it handed over (only after Offbeat has saved it), so the WHOOP app will never see that data.
        Needs the strap nearby and not connected to a phone. Runs for up to max_minutes (1-60); if `complete` is
        false, call again to continue. Only call it when the user wants to sync."""
        minutes = max(1.0, min(60.0, max_minutes))
        async with strap_lock:
            result = await run_cli(db, ["sync", "--max-minutes", str(minutes)],
                                   minutes * 60 + strap.SCAN_TIMEOUT + strap.PAIRING_TIMEOUT + 120)
        if not result.get("ok"):
            error = result.get("error") or {}
            raise ToolError(f"{error.get('code', 'error')}: {error.get('message', 'sync failed')}")
        return _reply(result)

    @tool(ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
    def import_whoop_export(path: str) -> str:
        """WRITES to the database: imports the data export WHOOP emailed (my_whoop_data_*.zip, or its unzipped
        folder) from an absolute path (or ~/...) on this Mac. Importing the same export again replaces rows rather than
        duplicating."""
        try:
            store = Store(db)
            try:
                result = import_export(store, path)
            finally:
                store.close()
        except (ExportError, OSError, ValueError, sqlite3.Error) as e:
            raise ToolError(str(e))
        return _reply({"counts": result.counts, "first_date": result.first, "last_date": result.last,
                       "imported_at": timestamp(dt.datetime.now().timestamp())})

    @tool(READ_ONLY)
    def get_life_overview(days: int = 30, date: str | None = None, wake_time: str | None = None) -> str:
        """Offbeat Life analytics: Health Monitor (5 vitals vs 28-day personal normal), VO2 max, Offbeat Age /
        Pace of Aging, HR zones, calories, intraday stress, sleep coach, strain target, workouts, journal, and cycle.
        Optional date (YYYY-MM-DD) and wake_time (HH:MM). Read-only."""
        if date is not None:
            read(dt.date.fromisoformat, date)
        if not Path(db).is_file():
            return _reply({"available": False, "date": date, "note": NO_DATA})

        def _load():
            with Store(db, readonly=True) as store:
                return build_life_overview(store, days_count=max(1, min(MAX_DAYS, days)), date=date,
                                           wake_time=wake_time)

        return _reply(read(_load))

    @tool(READ_ONLY)
    def get_journal_impact(days: int = 90) -> str:
        """OLS regression estimates of how logged habits affect next-day recovery, HRV, sleep, and resting HR,
        with 95% confidence intervals, plus recent journal entries. Read-only."""
        if not Path(db).is_file():
            return _reply({"entries_count": 0, "recent_entries": [], "impact": {"behaviors": []}, "note": NO_DATA})

        def _load():
            with Store(db, readonly=True) as store:
                entries = load_entries(store)
                day_rows = compute_days(store, max(14, min(365, days)), include_stages=False)
                return {
                    "entries_count": len(entries),
                    "recent_entries": entries[-30:],
                    "impact": compute_journal_impacts(entries, day_rows),
                }

        return _reply(read(_load))

    @tool(ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
    def log_journal_entry(behavior: str, value: bool, date: str | None = None, notes: str | None = None) -> str:
        """WRITES to the database: logs or updates one daily journal behavior (e.g. alcohol, late_caffeine,
        meditation, or a custom name) as true/false for date (YYYY-MM-DD, default today)."""
        target_date = date or dt.date.today().isoformat()
        try:
            with Store(db) as store:
                saved = log_entry(store, target_date, behavior, bool(value), notes)
        except (ValueError, OSError, sqlite3.Error) as e:
            raise ToolError(str(e))
        return _reply(saved)

    @tool(READ_ONLY)
    def get_workouts(days: int = 30) -> str:
        """Auto-detected strap workouts and imported WHOOP workouts over the last `days` days (1-180), newest first,
        with sport classification, duration, HR, zones, strain, and calories. Read-only."""
        n = max(1, min(MAX_DAYS, days))
        if not Path(db).is_file():
            return _reply({"days": n, "workouts": [], "note": NO_DATA})

        def _load():
            cutoff = (dt.date.today() - dt.timedelta(days=n - 1)).isoformat()
            with Store(db, readonly=True) as store:
                ov = build_life_overview(store, days_count=n)
                return {"days": n, "workouts": [w for w in ov["workouts"] if (w.get("date") or "") >= cutoff]}

        return _reply(read(_load))

    @tool(READ_ONLY)
    def get_period_report(period: str = "weekly") -> str:
        """Weekly (7d vs prior 7d) or monthly (30d vs prior 30d) performance comparison report across recovery, HRV,
        resting HR, sleep, consistency, strain, steps, calories, VO2 max, and workouts. Read-only."""
        if period not in ("weekly", "monthly"):
            raise ToolError("ValueError: period must be 'weekly' or 'monthly'")
        if not Path(db).is_file():
            return _reply({"period": period, "available": False, "note": NO_DATA})

        def _load():
            with Store(db, readonly=True) as store:
                return build_life_overview(store, days_count=60)["reports"][period]

        return _reply(read(_load))

    return server


def serve(db: str | Path) -> None:
    build_server(db).run("stdio")
