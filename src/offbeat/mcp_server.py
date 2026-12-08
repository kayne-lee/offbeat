"""Stdio MCP server exposing local Offbeat health data and strap operations to AI agents.

Requires the optional ``mcp`` extra: ``uv sync --extra mcp``.
Core tool logic lives in ``OffbeatTools`` so it can be unit-tested without the MCP SDK
installed, while ``build_server`` wires those methods into the official ``mcp`` 2.x
``MCPServer`` with explicit ``ToolAnnotations`` and stdio transport.
"""
from __future__ import annotations

import datetime as dt
import re
import sqlite3
import statistics
from pathlib import Path
from typing import Any

from . import jsonout
from .metrics import compute_days
from .store import DEFAULT_DB, Store

PAGES_PER_HOUR = 245
MAX_DAYS = 400
MAX_QUERY_LIMIT = 500
VALID_EXPORT_KINDS = ("cycles", "sleeps", "workouts", "journal")

SERVER_INSTRUCTIONS = (
    "Offbeat manages local WHOOP 5.0 / MG strap data stored in SQLite on this Mac. "
    "All data is private and local — never upload or share it externally. "
    "Daily recovery, sleep performance, and strain computed from the strap are local estimates, "
    "not official WHOOP scores and not medical advice. "
    "Use read-only tools (get_status, get_days, get_day, query_metrics, query_whoop_export, query_sql) "
    "to answer questions; only call sync_strap or import_whoop_export when the user asks to sync or import."
)


class McpNotInstalledError(RuntimeError):
    """Raised when `offbeat mcp` is invoked without the optional `mcp` extra."""


def _row_date(kind: str, row: dict[str, Any]) -> str | None:
    if kind in ("cycles", "sleeps"):
        raw = row.get("Wake onset") or row.get("Cycle start time") or ""
    elif kind == "workouts":
        raw = row.get("Workout start time") or row.get("Cycle start time") or ""
    else:
        raw = row.get("Cycle start time") or ""
    return raw[:10] if len(raw) >= 10 else None


def _parse_iso_date(value: str, field_name: str = "date") -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError as e:
        raise ValueError(f"Invalid {field_name} '{value}': expected ISO format YYYY-MM-DD.") from e


def _strip_leading_sql_comments(sql: str) -> str:
    s = sql.lstrip()
    while True:
        if s.startswith("--"):
            nl = s.find("\n")
            s = "" if nl == -1 else s[nl + 1 :].lstrip()
        elif s.startswith("/*"):
            end = s.find("*/")
            if end == -1:
                return ""
            s = s[end + 2 :].lstrip()
        else:
            return s


def _validate_readonly_sql(sql: str) -> str:
    cleaned = sql.strip()
    if not cleaned:
        raise ValueError("SQL query must not be empty.")
    # Allow a single optional trailing semicolon, but reject multi-statement scripts.
    body = cleaned[:-1].strip() if cleaned.endswith(";") else cleaned
    if ";" in body:
        raise ValueError("Only a single read-only SELECT statement is allowed.")
    head = _strip_leading_sql_comments(body)
    m = re.match(r"([A-Za-z]+)", head)
    keyword = m.group(1).upper() if m else ""
    if keyword not in ("SELECT", "WITH", "EXPLAIN"):
        raise ValueError(f"Only read-only SELECT/WITH queries are allowed (got '{keyword or 'unknown'}').")
    return body


def _json_safe_cell(val: Any) -> Any:
    if isinstance(val, memoryview):
        val = val.tobytes()
    if isinstance(val, bytes):
        return val.hex() if len(val) <= 32 else f"<{len(val)} bytes blob>"
    return val


def _minute_series(store: Store, day: dt.date, tz) -> list[dict[str, Any]]:
    start = int(dt.datetime.combine(day - dt.timedelta(days=1), dt.time(20), tz).timestamp())
    end = int(dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), tz).timestamp())
    samples = store.samples(start, end)
    buckets: dict[int, list] = {}
    for s in samples:
        buckets.setdefault(s.t // 60 * 60, []).append(s)
    minutes: list[dict[str, Any]] = []
    for t in sorted(buckets):
        group = buckets[t]
        hrs = [s.hr for s in group if s.hr]
        is_sleep = sum(1 for s in group if s.state == "SLEEP") > len(group) / 2
        minutes.append({
            "t": t,
            "time": dt.datetime.fromtimestamp(t, tz).strftime("%Y-%m-%d %H:%M"),
            "hr": round(statistics.mean(hrs)) if hrs else None,
            "state": "SLEEP" if is_sleep else "WAKE",
        })
    return minutes


class OffbeatTools:
    """Core tool implementations bound to a local SQLite database path."""

    def __init__(
        self,
        db_path: str | Path = DEFAULT_DB,
        *,
        tz=None,
        today: dt.date | None = None,
    ) -> None:
        self.db_path = Path(db_path).expanduser()
        self._tz = tz
        self._today = today

    def _effective_tz(self):
        return self._tz or dt.datetime.now().astimezone().tzinfo

    def _effective_today(self) -> dt.date:
        return self._today or dt.datetime.now(self._effective_tz()).date()

    async def get_status(self, check_strap: bool = False, scan_timeout: float = 10.0) -> dict[str, Any]:
        """Return local database status and optionally query the WHOOP strap over Bluetooth."""
        db_info = jsonout.database_summary(self.db_path)
        strap_info: dict[str, Any] | None = None
        if check_strap:
            from .ble import StrapError, StrapLink

            try:
                async with StrapLink(scan_timeout=scan_timeout, pair_timeout=0, quiet=True) as link:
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
                strap_info = {"connected": False, "error": jsonout.error_obj(e)}
        return {"ok": True, "database": db_info, "strap": strap_info}

    def get_days(self, days: int = 7, end_date: str | None = None) -> dict[str, Any]:
        """Compute daily sleep, HRV, resting HR, recovery, strain, and steps for recent days."""
        n = max(1, min(MAX_DAYS, int(days)))
        end = _parse_iso_date(end_date, "end_date") if end_date else self._effective_today()
        if not self.db_path.is_file():
            return {
                "days_requested": n,
                "end_date": end.isoformat(),
                "baseline": jsonout.baseline_stats([]),
                "days": [],
            }
        store = Store(self.db_path)
        try:
            computed = compute_days(store, n, tz=self._effective_tz(), today=end)
            rows = [d.row() for d in computed]
        finally:
            store.close()
        return {
            "days_requested": n,
            "end_date": end.isoformat(),
            "baseline": jsonout.baseline_stats(rows),
            "days": rows,
        }

    def get_day(self, date: str, include_minutes: bool = True) -> dict[str, Any]:
        """Return one day's metrics, minute-by-minute heart rate/sleep state, and imported WHOOP details."""
        d = _parse_iso_date(date, "date")
        iso = d.isoformat()
        if not self.db_path.is_file():
            return {
                "date": iso,
                "summary": None,
                "minutes": [],
                "minute_count": 0,
                "sleeps": [],
                "workouts": [],
                "journal": [],
            }
        tz = self._effective_tz()
        store = Store(self.db_path)
        try:
            day_row = compute_days(store, 1, tz=tz, today=d)[0].row()
            minutes = _minute_series(store, d, tz) if include_minutes else []
            sleeps = [r for r in store.whoop_rows("sleeps") if _row_date("sleeps", r) == iso]
            workouts = [r for r in store.whoop_rows("workouts") if _row_date("workouts", r) == iso]
            journal = [r for r in store.whoop_rows("journal") if _row_date("journal", r) == iso]
        finally:
            store.close()
        return {
            "date": iso,
            "summary": day_row,
            "minutes": minutes,
            "minute_count": len(minutes),
            "sleeps": sleeps,
            "workouts": workouts,
            "journal": journal,
        }

    async def sync_strap(
        self,
        max_minutes: float = 15.0,
        scan_timeout: float = 20.0,
        pair_timeout: float = 45.0,
        idle_seconds: float = 15.0,
    ) -> dict[str, Any]:
        """Connect to the WHOOP strap over Bluetooth, download history to SQLite, and acknowledge saved chunks."""
        from .ble import StrapError, StrapLink
        from .sync import HistorySync

        store = Store(self.db_path)
        try:
            async with StrapLink(scan_timeout=scan_timeout, pair_timeout=pair_timeout, quiet=True) as link:
                await link.request(145, b"\x01")  # GET_HELLO
                sync = HistorySync(store, link.send)
                link.listeners.append(sync.feed)
                result = await sync.run(idle_seconds=idle_seconds, max_seconds=max_minutes * 60)
                return jsonout.sync_payload(
                    self.db_path,
                    strap_name=link.name,
                    chunks=result.chunks,
                    records=result.records,
                    complete=result.complete,
                    seconds=result.seconds,
                    newest=sync.newest,
                )
        except StrapError as e:
            return jsonout.sync_payload(self.db_path, error=e)
        finally:
            store.close()

    def import_whoop_export(self, path: str) -> dict[str, Any]:
        """Import a WHOOP data export (.zip or unzipped folder) into the local SQLite database."""
        from .whoop_export import ExportError, import_export

        store = Store(self.db_path)
        try:
            result = import_export(store, path)
            return jsonout.import_payload(
                self.db_path,
                path,
                counts=result.counts,
                first=result.first,
                last=result.last,
            )
        except (ExportError, OSError) as e:
            return jsonout.import_payload(self.db_path, path, error=e)
        finally:
            store.close()

    def query_metrics(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        min_recovery: float | None = None,
        max_recovery: float | None = None,
        min_strain: float | None = None,
        max_strain: float | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        """Read-only filter over computed daily metrics by date range, recovery, strain, or source."""
        end = _parse_iso_date(end_date, "end_date") if end_date else self._effective_today()
        start = _parse_iso_date(start_date, "start_date") if start_date else (end - dt.timedelta(days=29))
        if start > end:
            raise ValueError(f"start_date ({start}) must be on or before end_date ({end}).")
        if source is not None and source not in ("strap", "whoop"):
            raise ValueError("source must be 'strap' or 'whoop'.")
        span = (end - start).days + 1
        if span > MAX_DAYS:
            raise ValueError(f"Date range spans {span} days; maximum is {MAX_DAYS} days.")

        if not self.db_path.is_file():
            rows: list[dict[str, Any]] = []
        else:
            store = Store(self.db_path)
            try:
                all_rows = [d.row() for d in compute_days(store, span, tz=self._effective_tz(), today=end)]
            finally:
                store.close()
            rows = []
            for r in all_rows:
                if r.get("source") is None:
                    continue
                if source is not None and r.get("source") != source:
                    continue
                if min_recovery is not None and (r.get("recovery") is None or r["recovery"] < min_recovery):
                    continue
                if max_recovery is not None and (r.get("recovery") is None or r["recovery"] > max_recovery):
                    continue
                if min_strain is not None and (r.get("strain") is None or r["strain"] < min_strain):
                    continue
                if max_strain is not None and (r.get("strain") is None or r["strain"] > max_strain):
                    continue
                rows.append(r)

        return {
            "count": len(rows),
            "filters": {
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "min_recovery": min_recovery,
                "max_recovery": max_recovery,
                "min_strain": min_strain,
                "max_strain": max_strain,
                "source": source,
            },
            "averages": jsonout.baseline_stats(rows),
            "days": rows,
        }

    def query_whoop_export(
        self,
        kind: str,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Read-only query over imported WHOOP export tables: cycles, sleeps, workouts, or journal."""
        if kind not in VALID_EXPORT_KINDS:
            raise ValueError(f"Invalid kind '{kind}': choose one of {', '.join(VALID_EXPORT_KINDS)}.")
        s_iso = _parse_iso_date(start_date, "start_date").isoformat() if start_date else None
        e_iso = _parse_iso_date(end_date, "end_date").isoformat() if end_date else None
        cap = max(1, min(MAX_QUERY_LIMIT, int(limit)))

        if not self.db_path.is_file():
            return {"kind": kind, "total_matched": 0, "returned": 0, "truncated": False, "rows": []}

        store = Store(self.db_path)
        try:
            all_rows = store.whoop_rows(kind)
        finally:
            store.close()

        matched: list[dict[str, Any]] = []
        for r in all_rows:
            rd = _row_date(kind, r)
            if s_iso and (rd is None or rd < s_iso):
                continue
            if e_iso and (rd is None or rd > e_iso):
                continue
            matched.append(r)

        subset = matched[:cap]
        return {
            "kind": kind,
            "total_matched": len(matched),
            "returned": len(subset),
            "truncated": len(matched) > cap,
            "rows": subset,
        }

    def query_sql(self, sql: str, limit: int = 100) -> dict[str, Any]:
        """Execute a strictly read-only SQL SELECT query against the local Offbeat SQLite database."""
        stmt = _validate_readonly_sql(sql)
        cap = max(1, min(MAX_QUERY_LIMIT, int(limit)))
        if not self.db_path.is_file():
            return {
                "columns": [],
                "rows": [],
                "row_count": 0,
                "truncated": False,
                "note": f"Database does not exist yet at {self.db_path}.",
            }
        conn = jsonout.open_readonly(self.db_path)
        try:
            cur = conn.execute(stmt)
            cols = [d[0] for d in (cur.description or ())]
            fetched = cur.fetchmany(cap + 1)
            truncated = len(fetched) > cap
            rows = [
                {col: _json_safe_cell(val) for col, val in zip(cols, row)}
                for row in fetched[:cap]
            ]
        except sqlite3.Error as e:
            raise ValueError(f"SQLite read-only query failed: {jsonout.single_line_error(e)}") from e
        finally:
            conn.close()
        return {
            "columns": cols,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
        }


def build_server(db_path: str | Path = DEFAULT_DB, *, tools: OffbeatTools | None = None):
    """Build an official MCP ``MCPServer`` exposing Offbeat's tools over stdio."""
    try:
        from mcp.server.mcpserver import MCPServer
        from mcp.types import ToolAnnotations
    except ImportError as e:
        raise McpNotInstalledError("MCP server needs the mcp extra: run 'uv sync --extra mcp'") from e

    tk = tools or OffbeatTools(db_path)
    server = MCPServer("offbeat", instructions=SERVER_INSTRUCTIONS)

    read_only = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
    status_ann = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
    sync_ann = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
    import_ann = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

    @server.tool(
        name="get_status",
        description=(
            "Read local Offbeat database status (path, row counts, last sync, data time range). "
            "Set check_strap=True to ALSO connect to the WHOOP strap over Bluetooth (read-only) "
            "to inspect battery percentage, firmware version, and unsynced hours."
        ),
        annotations=status_ann,
    )
    async def get_status(check_strap: bool = False, scan_timeout: float = 10.0) -> dict[str, Any]:
        return await tk.get_status(check_strap=check_strap, scan_timeout=scan_timeout)

    @server.tool(
        name="get_days",
        description=(
            "Read-only. Return daily health metrics (sleep start/end, hours asleep, sleep performance, "
            "HRV, resting HR, recovery, strain, steps, max HR, skin temp, SpO2, source) and baseline "
            "averages for the last `days` days (1..400, optional ISO `end_date` YYYY-MM-DD)."
        ),
        annotations=read_only,
    )
    def get_days(days: int = 7, end_date: str | None = None) -> dict[str, Any]:
        return tk.get_days(days=days, end_date=end_date)

    @server.tool(
        name="get_day",
        description=(
            "Read-only. Return full details for one ISO date (YYYY-MM-DD): daily summary metrics, "
            "minute-by-minute heart rate and SLEEP/WAKE state (when include_minutes=True), plus "
            "any imported WHOOP sleep stages, workouts, and journal entries for that date."
        ),
        annotations=read_only,
    )
    def get_day(date: str, include_minutes: bool = True) -> dict[str, Any]:
        return tk.get_day(date=date, include_minutes=include_minutes)

    @server.tool(
        name="sync_strap",
        description=(
            "WRITES TO LOCAL DATABASE AND TALKS TO BLUETOOTH STRAP. Connects to a paired WHOOP 5.0/MG "
            "strap over Bluetooth, downloads stored history into the local SQLite database, and "
            "acknowledges each saved chunk back to the strap (which causes the strap to trim "
            "acknowledged history from its onboard memory; chunks are always saved to SQLite first). "
            "Only call when the user explicitly wants to sync their strap."
        ),
        annotations=sync_ann,
    )
    async def sync_strap(
        max_minutes: float = 15.0,
        scan_timeout: float = 20.0,
        pair_timeout: float = 45.0,
    ) -> dict[str, Any]:
        return await tk.sync_strap(
            max_minutes=max_minutes,
            scan_timeout=scan_timeout,
            pair_timeout=pair_timeout,
        )

    @server.tool(
        name="import_whoop_export",
        description=(
            "WRITES TO LOCAL DATABASE. Imports a WHOOP data export (.zip file or unzipped folder "
            "containing physiological_cycles.csv and optional sleeps/workouts/journal CSVs) into the "
            "local SQLite database. Idempotent: re-importing replaces matching rows without duplicating."
        ),
        annotations=import_ann,
    )
    def import_whoop_export(path: str) -> dict[str, Any]:
        return tk.import_whoop_export(path=path)

    @server.tool(
        name="query_metrics",
        description=(
            "Read-only query helper. Filter computed daily metrics by date range (start_date/end_date "
            "YYYY-MM-DD), min/max recovery, min/max strain, or source ('strap' or 'whoop'), returning "
            "matching days and summary averages."
        ),
        annotations=read_only,
    )
    def query_metrics(
        start_date: str | None = None,
        end_date: str | None = None,
        min_recovery: float | None = None,
        max_recovery: float | None = None,
        min_strain: float | None = None,
        max_strain: float | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        return tk.query_metrics(
            start_date=start_date,
            end_date=end_date,
            min_recovery=min_recovery,
            max_recovery=max_recovery,
            min_strain=min_strain,
            max_strain=max_strain,
            source=source,
        )

    @server.tool(
        name="query_whoop_export",
        description=(
            "Read-only query helper. Query imported WHOOP export rows by kind ('cycles', 'sleeps', "
            "'workouts', or 'journal'), optionally filtered by start_date/end_date (YYYY-MM-DD) and "
            "capped by limit (1..500)."
        ),
        annotations=read_only,
    )
    def query_whoop_export(
        kind: str,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        return tk.query_whoop_export(kind=kind, start_date=start_date, end_date=end_date, limit=limit)

    @server.tool(
        name="query_sql",
        description=(
            "Read-only SQL query helper. Execute a single SELECT/WITH query against the local Offbeat "
            "SQLite database (tables: biometrics, frames, whoop_export, syncs) in strict SQLite "
            "read-only mode (mode=ro, PRAGMA query_only=ON). Binary blobs are summarized safely."
        ),
        annotations=read_only,
    )
    def query_sql(sql: str, limit: int = 100) -> dict[str, Any]:
        return tk.query_sql(sql=sql, limit=limit)

    return server


def run_stdio(db_path: str | Path = DEFAULT_DB) -> int:
    """Run the Offbeat MCP server over stdio."""
    server = build_server(db_path)
    server.run(transport="stdio")
    return 0
