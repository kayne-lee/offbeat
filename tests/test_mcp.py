"""Tests for Offbeat MCP tools (direct calls + in-memory official MCP client when installed)."""
from __future__ import annotations

import asyncio
import datetime as dt
import json

import pytest
import synth

import offbeat.ble as ble
from offbeat import cli
from offbeat.mcp_server import McpNotInstalledError, OffbeatTools, build_server
from offbeat.store import Store
from offbeat.whoop_export import import_export
from test_cli_json import FakeStrapLink
from test_metrics import fill
from test_sync import history_end, r18_at
from test_whoop_export import CYCLES, make_zip

UTC = dt.timezone.utc


def _seed_db(tmp_path):
    db = tmp_path / "mcp.db"
    store = Store(db)
    try:
        # Imported WHOOP cycles (2026-12-02, 2026-12-03) + extra sleeps & journal
        extra = {
            "sleeps.csv": (
                "Cycle start time,Sleep onset,Wake onset,Light sleep duration (min),Deep (SWS) duration (min),REM duration (min)\n"
                "2026-12-01 23:10:00,2026-12-01 23:10:00,2026-12-02 07:05:00,210,100,110\n"
            ),
            "journal_entries.csv": (
                "Cycle start time,Question text,Answered yes\n"
                "2026-12-02 23:00:00,Had caffeine late?,false\n"
            ),
        }
        import_export(store, make_zip(tmp_path, CYCLES, extra=extra))

        # Strap data for 2026-12-04 (sleep 23:00..07:00 + 30 min awake)
        night = dt.datetime(2026, 12, 3, 23, 0, tzinfo=UTC)
        fill(store, night, 8 * 3600, "SLEEP", 52)
        fill(store, night + dt.timedelta(hours=8), 1800, "WAKE", 135, steps=500)

        # One raw frame so query_sql blob handling can be verified
        frame = r18_at(int(night.timestamp()), 1, hr=52)
        store.commit_chunk([(frame, {"packet_type": 47, "layout": 18, "unix_s": int(night.timestamp())})])
    finally:
        store.close()
    return db


def test_mcp_tools_get_status_and_days_and_day(tmp_path):
    empty_db = tmp_path / "none.db"
    empty_tools = OffbeatTools(empty_db, tz=UTC, today=dt.date(2026, 12, 4))
    st = asyncio.run(empty_tools.get_status(check_strap=False))
    assert st["ok"] is True and st["database"]["exists"] is False and st["strap"] is None
    assert not empty_db.exists()
    assert empty_tools.get_days(days=5)["days"] == []
    assert empty_tools.get_day("2026-12-04")["summary"] is None

    db = _seed_db(tmp_path)
    tools = OffbeatTools(db, tz=UTC, today=dt.date(2026, 12, 4))

    status = asyncio.run(tools.get_status(check_strap=False))
    assert status["database"]["exists"] is True
    assert status["database"]["counts"]["whoop_cycles"] == 2
    assert status["database"]["counts"]["biometrics"] > 0

    days_res = tools.get_days(days=3, end_date="2026-12-04")
    assert len(days_res["days"]) == 3
    by_date = {d["date"]: d for d in days_res["days"]}
    assert by_date["2026-12-02"]["source"] == "whoop"
    assert by_date["2026-12-03"]["source"] == "whoop"
    assert by_date["2026-12-04"]["source"] == "strap"
    assert by_date["2026-12-04"]["asleep_h"] == 8.0
    assert days_res["baseline"]["hrv_ms"] is not None

    # get_day includes minute-by-minute HR for strap day
    day_strap = tools.get_day("2026-12-04", include_minutes=True)
    assert day_strap["summary"]["source"] == "strap"
    assert day_strap["minute_count"] > 480
    assert any(m["state"] == "SLEEP" and m["hr"] == 52 for m in day_strap["minutes"])
    assert any(m["state"] == "WAKE" and m["hr"] == 135 for m in day_strap["minutes"])
    assert "time" in day_strap["minutes"][0]

    day_no_min = tools.get_day("2026-12-04", include_minutes=False)
    assert day_no_min["minutes"] == [] and day_no_min["minute_count"] == 0

    # get_day returns imported sleeps & workouts for imported day
    day_whoop = tools.get_day("2026-12-02")
    assert day_whoop["summary"]["source"] == "whoop"
    assert len(day_whoop["sleeps"]) == 1
    assert len(day_whoop["workouts"]) == 1


def test_mcp_tools_sync_and_import_and_strap_status(tmp_path, monkeypatch, capsys):
    db = tmp_path / "write.db"
    tools = OffbeatTools(db, tz=UTC, today=dt.date(2026, 12, 4))

    # import_whoop_export
    zpath = make_zip(tmp_path, CYCLES)
    imp = tools.import_whoop_export(str(zpath))
    assert imp["ok"] is True and imp["counts"]["cycles"] == 2
    bad_imp = tools.import_whoop_export(str(tmp_path / "missing.zip"))
    assert bad_imp["ok"] is False and bad_imp["error"]["code"] == "export_error"

    # sync_strap with mocked StrapLink — must not write anything to stdout
    frames = [
        r18_at(1_790_000_000, 1, hr=60),
        history_end(b"TOKEN123"),
        synth.short_metadata(3),
    ]
    monkeypatch.setattr(ble, "StrapLink", lambda **_kw: FakeStrapLink(sync_frames=frames))
    sync_res = asyncio.run(tools.sync_strap(max_minutes=1, idle_seconds=1))
    assert sync_res["ok"] is True and sync_res["chunks"] == 1 and sync_res["records"] == 1 and sync_res["complete"] is True
    assert capsys.readouterr().out == ""

    # get_status(check_strap=True)
    st = asyncio.run(tools.get_status(check_strap=True))
    assert st["strap"]["connected"] is True and st["strap"]["battery_pct"] == 82.5

    # StrapNotFound handled cleanly
    monkeypatch.setattr(ble, "StrapLink", lambda **_kw: FakeStrapLink(error=ble.StrapNotFound("No strap found.")))
    st_err = asyncio.run(tools.get_status(check_strap=True))
    assert st_err["strap"]["connected"] is False and st_err["strap"]["error"]["code"] == "strap_not_found"


def test_mcp_tools_query_helpers_and_readonly_sql(tmp_path):
    db = _seed_db(tmp_path)
    tools = OffbeatTools(db, tz=UTC, today=dt.date(2026, 12, 4))

    # query_metrics filtering
    low_rec = tools.query_metrics(start_date="2026-12-01", end_date="2026-12-04", max_recovery=50)
    assert low_rec["count"] == 1 and low_rec["days"][0]["date"] == "2026-12-03"

    strap_only = tools.query_metrics(start_date="2026-12-01", end_date="2026-12-04", source="strap")
    assert strap_only["count"] == 1 and strap_only["days"][0]["date"] == "2026-12-04"

    with pytest.raises(ValueError):
        tools.query_metrics(start_date="2026-12-05", end_date="2026-12-01")
    with pytest.raises(ValueError):
        tools.query_metrics(source="invalid")

    # query_whoop_export
    workouts = tools.query_whoop_export("workouts", start_date="2026-12-01", end_date="2026-12-05")
    assert workouts["returned"] == 1 and workouts["rows"][0]["Activity name"] == "Running"
    with pytest.raises(ValueError):
        tools.query_whoop_export("unknown_kind")

    # query_sql: SELECT & WITH allowed, blobs serialized safely, limit enforced
    res = tools.query_sql("SELECT band_state, COUNT(*) AS n FROM biometrics GROUP BY band_state ORDER BY band_state")
    assert res["columns"] == ["band_state", "n"]
    assert {r["band_state"]: r["n"] for r in res["rows"]} == {"SLEEP": 28800, "WAKE": 1800}

    blob_res = tools.query_sql("SELECT hash, raw FROM frames", limit=5)
    assert blob_res["row_count"] == 1
    assert isinstance(blob_res["rows"][0]["hash"], str)
    assert "bytes blob" in blob_res["rows"][0]["raw"]
    # Must be JSON-serializable
    json.dumps(blob_res)

    trunc = tools.query_sql("SELECT unix_s FROM biometrics", limit=3)
    assert trunc["row_count"] == 3 and trunc["truncated"] is True

    # Write / DDL / multi-statement SQL must be rejected
    for bad_sql in (
        "DELETE FROM biometrics",
        "DROP TABLE frames",
        "INSERT INTO syncs VALUES (1,2,3,4,1)",
        "SELECT 1; DELETE FROM biometrics",
        "PRAGMA writable_schema = ON",
        "",
    ):
        with pytest.raises(ValueError):
            tools.query_sql(bad_sql)


def test_mcp_in_memory_protocol_client(tmp_path):
    """End-to-end MCP protocol round-trip using the official SDK's in-memory Client."""
    mcp = pytest.importorskip("mcp")
    db = _seed_db(tmp_path)
    tools = OffbeatTools(db, tz=UTC, today=dt.date(2026, 12, 4))
    server = build_server(db, tools=tools)

    async def exercise():
        async with mcp.Client(server, raise_exceptions=True) as client:
            listed = await client.list_tools()
            by_name = {t.name: t for t in listed.tools}
            assert set(by_name) == {
                "get_status",
                "get_days",
                "get_day",
                "sync_strap",
                "import_whoop_export",
                "query_metrics",
                "query_whoop_export",
                "query_sql",
            }
            # Read-only annotations vs write/Bluetooth descriptions
            for ro_name in ("get_status", "get_days", "get_day", "query_metrics", "query_whoop_export", "query_sql"):
                assert by_name[ro_name].annotations.read_only_hint is True
            assert by_name["sync_strap"].annotations.read_only_hint is False
            assert "WRITES" in (by_name["sync_strap"].description or "")
            assert "Bluetooth" in (by_name["sync_strap"].description or "")
            assert by_name["import_whoop_export"].annotations.read_only_hint is False
            assert "WRITES" in (by_name["import_whoop_export"].description or "")

            # Invoke read-only tools over MCP protocol
            st = await client.call_tool("get_status", {"check_strap": False})
            st_data = st.structured_content or json.loads(st.content[0].text)
            assert st_data["ok"] is True and st_data["database"]["counts"]["whoop_cycles"] == 2

            days = await client.call_tool("get_days", {"days": 3, "end_date": "2026-12-04"})
            days_data = days.structured_content or json.loads(days.content[0].text)
            assert len(days_data["days"]) == 3

            day = await client.call_tool("get_day", {"date": "2026-12-04", "include_minutes": True})
            day_data = day.structured_content or json.loads(day.content[0].text)
            assert day_data["summary"]["source"] == "strap" and day_data["minute_count"] > 480

            q = await client.call_tool("query_sql", {"sql": "SELECT COUNT(*) AS n FROM whoop_export"})
            q_data = q.structured_content or json.loads(q.content[0].text)
            assert q_data["rows"][0]["n"] == 5

    asyncio.run(exercise())


def test_cli_mcp_missing_extra_prints_single_line_error(monkeypatch, capsys):
    import offbeat.mcp_server as ms

    def fake_run(_db):
        raise McpNotInstalledError("MCP server needs the mcp extra: run 'uv sync --extra mcp'")

    monkeypatch.setattr(ms, "run_stdio", fake_run)
    rc = cli.main(["mcp"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "uv sync --extra mcp" in err
    assert len(err.strip().splitlines()) == 1
