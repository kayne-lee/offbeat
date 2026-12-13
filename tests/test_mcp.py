"""The MCP server on synthetic data, through the SDK's own client. Skipped without the `mcp` extra."""
import asyncio
import datetime as dt
import json
import sys

import pytest

pytest.importorskip("mcp", reason="needs the mcp extra: uv run --extra mcp pytest")

from mcp import Client, StdioServerParameters  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from agent_data import export_zip, synced_db  # noqa: E402
from offbeat import mcp_server  # noqa: E402
from offbeat.cli import main  # noqa: E402

TOOLS = {"get_status", "get_days", "get_day", "query_whoop_records", "query_database", "sync_strap",
         "import_whoop_export", "get_life_overview", "get_journal_impact", "log_journal_entry",
         "get_workouts", "get_period_report"}


def call(db, name, arguments=None):
    """(is_error, parsed JSON or error text)"""
    async def go():
        async with Client(mcp_server.build_server(db)) as client:
            return await client.call_tool(name, arguments or {})

    result = asyncio.run(go())
    text = result.content[0].text
    return result.is_error, text if result.is_error else json.loads(text)


def ok(db, name, arguments=None):
    is_error, value = call(db, name, arguments)
    assert not is_error, value
    return value


def test_tools_say_what_they_touch(tmp_path):
    async def go():
        async with Client(mcp_server.build_server(tmp_path / "t.db")) as client:
            return {t.name: t for t in (await client.list_tools()).tools}, client.instructions

    tools, instructions = asyncio.run(go())
    assert set(tools) == TOOLS and "private" in instructions
    for name in ("get_days", "get_day", "query_whoop_records", "query_database",
                 "get_life_overview", "get_journal_impact", "get_workouts", "get_period_report"):
        assert tools[name].annotations.read_only_hint is True
    for name in ("sync_strap", "import_whoop_export", "get_status", "log_journal_entry"):
        assert tools[name].annotations.read_only_hint is False
    assert tools["sync_strap"].annotations.destructive_hint is True
    assert "TALKS TO THE STRAP" in tools["sync_strap"].description and "DELETES" in tools["sync_strap"].description
    assert "TALKS TO THE STRAP" in tools["get_status"].description
    assert "WRITES" in tools["import_whoop_export"].description
    assert "WRITES" in tools["log_journal_entry"].description


def test_status_days_and_day(tmp_path):
    db = synced_db(tmp_path)
    today = dt.date.today().isoformat()
    status = ok(db, "get_status")
    assert status["strap"] is None and status["database"]["counts"]["biometric_records"] == 7800

    days = ok(db, "get_days", {"days": 3})
    assert len(days["days"]) == 3 and days["days"][-1]["resting_hr"] == 52 and days["note"] is None

    assert len(ok(db, "get_days", {"days": 999})["days"]) == 180
    earlier = ok(db, "get_days", {"days": 2, "end_date": "2020-01-02"})
    assert [d["date"] for d in earlier["days"]] == ["2020-01-01", "2020-01-02"] and "No data" in earlier["note"]

    day = ok(db, "get_day", {"date": today})
    assert day["day"]["date"] == today and day["baseline_previous_days"]["days_with_data"] == 1  # yesterday evening
    rows = day["heart_rate"]["rows"]
    assert len(rows) == 130  # two hours asleep and ten minutes awake, one row a minute
    assert rows[0][1:] == [52, "S"] and rows[-1][1:] == [90, "W"]
    assert len(ok(db, "get_day", {"date": today, "heart_rate_step_minutes": 10})["heart_rate"]["rows"]) == 13


def test_no_database_yet(tmp_path):
    db = tmp_path / "none.db"
    assert "No data yet" in ok(db, "get_days")["note"]
    assert ok(db, "get_day", {"date": "2026-01-02"})["day"] is None
    assert ok(db, "query_whoop_records", {"kind": "sleeps"})["records"] == []
    assert ok(db, "get_status")["database"]["exists"] is False
    assert ok(db, "get_life_overview")["available"] is False
    assert ok(db, "get_journal_impact")["entries_count"] == 0
    assert ok(db, "get_workouts")["workouts"] == []
    assert ok(db, "get_period_report", {"period": "weekly"})["available"] is False
    assert call(db, "query_database", {"sql": "SELECT 1"})[0]
    assert not db.exists()  # reading never creates one


def test_import_then_read(tmp_path):
    db = tmp_path / "t.db"
    path, yesterday = export_zip(tmp_path)
    assert ok(db, "import_whoop_export", {"path": str(path)})["counts"] == {"cycles": 1, "workouts": 1, "journal": 1}
    day = ok(db, "get_day", {"date": yesterday})
    assert day["day"]["source"] == "whoop" and day["day"]["recovery"] == 70
    assert day["journal"][0]["Question text"] == "Synthetic question?"
    journal = ok(db, "query_whoop_records", {"kind": "journal"})
    assert journal["matched"] == 1
    assert ok(db, "query_whoop_records", {"kind": "journal", "start": "2999-01-01"})["matched"] == 0
    is_error, message = call(db, "import_whoop_export", {"path": str(tmp_path / "missing.zip")})
    assert is_error and "not a WHOOP export" in message


def test_bad_arguments(tmp_path):
    db = synced_db(tmp_path)
    assert call(db, "get_day", {"date": "yesterday"})[0]
    assert call(db, "query_whoop_records", {"kind": "frames"})[0]


def test_query_reads(tmp_path):
    db = synced_db(tmp_path)
    got = ok(db, "query_database", {"sql": "SELECT band_state, COUNT(*) AS n FROM biometrics GROUP BY 1 ORDER BY 1"})
    assert got == {"columns": ["band_state", "n"], "rows": [["SLEEP", 7200], ["WAKE", 600]], "truncated": False}
    got = ok(db, "query_database", {"sql": "SELECT unix_s FROM biometrics", "limit": 5})
    assert len(got["rows"]) == 5 and got["truncated"] is True


@pytest.mark.parametrize("sql", [
    "DELETE FROM biometrics",
    "DROP TABLE syncs",
    "INSERT INTO syncs VALUES (0, 0, 0, 0, 0)",
    "UPDATE biometrics SET heart_rate = 0",
    "ATTACH DATABASE 'other.db' AS other",
    "PRAGMA journal_mode = WAL",
    "CREATE TEMP TABLE t (a)",
    "SELECT 1; DELETE FROM biometrics",
    "",
])
def test_query_cannot_write(tmp_path, monkeypatch, sql):
    monkeypatch.chdir(tmp_path)
    db = synced_db(tmp_path)
    before = db.read_bytes()
    assert call(db, "query_database", {"sql": sql})[0]
    assert db.read_bytes() == before and not (tmp_path / "other.db").exists()


def test_endless_query_is_stopped(tmp_path, monkeypatch):
    from offbeat import data

    monkeypatch.setattr(data, "QUERY_SECONDS", 0.2)
    sql = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT COUNT(*) FROM c"
    is_error, message = call(synced_db(tmp_path), "query_database", {"sql": sql})
    assert is_error and "interrupted" in message


def test_sync_goes_through_the_cli(tmp_path, monkeypatch):
    seen = []

    async def run_cli(db, args, timeout):
        seen.append(args)
        return {"ok": True, "complete": True, "new_records": 2}

    monkeypatch.setattr(mcp_server, "run_cli", run_cli)
    assert ok(tmp_path / "t.db", "sync_strap", {"max_minutes": 999})["new_records"] == 2
    assert seen == [["sync", "--max-minutes", "60.0"]]

    async def not_found(db, args, timeout):
        return {"ok": False, "error": {"code": "strap_not_found", "message": "No strap found."}}

    monkeypatch.setattr(mcp_server, "run_cli", not_found)
    is_error, message = call(tmp_path / "t.db", "sync_strap")
    assert is_error and "strap_not_found: No strap found." in message
    status = ok(tmp_path / "t.db", "get_status", {"include_strap": True})
    assert status["strap_error"]["code"] == "strap_not_found"


def test_run_cli_with_a_real_child(tmp_path):
    doc = asyncio.run(mcp_server.run_cli(str(synced_db(tmp_path)), ["status", "--offline"], 60))
    assert doc["ok"] and doc["database"]["counts"]["syncs"] == 1


def test_a_killed_bluetooth_child_is_explained(tmp_path, monkeypatch):
    class Killed:
        returncode = -6

        async def communicate(self):
            return b"", b""

    async def spawn(*args, **kwargs):
        return Killed()

    monkeypatch.setattr(mcp_server.asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(ToolError, match="Bluetooth permission"):
        asyncio.run(mcp_server.run_cli(str(tmp_path / "t.db"), ["sync"], 5))


def test_over_stdio(tmp_path):
    """`offbeat mcp` as a client launches it: nothing but the protocol may reach stdout."""
    server = StdioServerParameters(command=sys.executable,
                                   args=["-m", "offbeat.cli", "--db", str(synced_db(tmp_path)), "mcp"])

    async def go():
        async with Client(server, read_timeout_seconds=60) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            status = await client.call_tool("get_status", {})
            return names, json.loads(status.content[0].text)

    names, status = asyncio.run(go())
    assert names == TOOLS and status["database"]["counts"]["syncs"] == 1


def test_without_the_extra_the_command_says_how_to_get_it(tmp_path, capsys, monkeypatch):
    monkeypatch.delitem(sys.modules, "offbeat.mcp_server")
    monkeypatch.setitem(sys.modules, "mcp.server", None)
    assert main(["--db", str(tmp_path / "t.db"), "mcp"]) == 2
    assert "offbeat[mcp]" in capsys.readouterr().err


def test_life_workouts_journal_and_period_tools(tmp_path):
    db = synced_db(tmp_path)
    path, yesterday = export_zip(tmp_path)
    ok(db, "import_whoop_export", {"path": str(path)})

    ov = ok(db, "get_life_overview", {"days": 14})
    for key in ("health_monitor", "vo2_max", "healthspan", "hr_zones", "calories", "stress", "sleep_coach",
                "strain_target", "workouts", "journal", "reports", "cycle"):
        assert key in ov
    assert call(db, "get_life_overview", {"date": "not-a-date"})[0]

    saved = ok(db, "log_journal_entry", {"behavior": "alcohol", "value": False, "date": yesterday, "notes": "dry"})
    assert saved["behavior"] == "alcohol" and saved["value"] is False and saved["notes"] == "dry"
    assert call(db, "log_journal_entry", {"behavior": "   ", "value": True})[0]
    assert call(db, "log_journal_entry", {"behavior": "alcohol", "value": True, "date": "bad-date"})[0]

    ji = ok(db, "get_journal_impact", {"days": 90})
    assert ji["entries_count"] >= 2
    assert any(e["behavior"] == "alcohol" and e["date"] == yesterday for e in ji["recent_entries"])
    assert "behaviors" in ji["impact"]

    from offbeat.store import Store

    two_days_ago = (dt.date.today() - dt.timedelta(days=2)).isoformat()
    with Store(db) as store:
        store.save_whoop_rows("workouts", [(f"{two_days_ago} 17:00:00", {
            "Cycle start time": f"{two_days_ago} 07:00:00",
            "Workout start time": f"{two_days_ago} 17:00:00",
            "Workout end time": f"{two_days_ago} 17:45:00",
            "Duration (min)": "45",
            "Activity name": "Running",
            "Activity Strain": "13.2",
            "Average HR (bpm)": "155",
            "Max HR (bpm)": "176",
        })])

    wk = ok(db, "get_workouts", {"days": 30})
    assert wk["days"] == 30 and any(w["label"] == "Running" and w["date"] == two_days_ago for w in wk["workouts"])
    wk_short = ok(db, "get_workouts", {"days": 1})
    assert wk_short["days"] == 1 and not any(w["date"] == two_days_ago for w in wk_short["workouts"])

    weekly = ok(db, "get_period_report", {"period": "weekly"})
    monthly = ok(db, "get_period_report", {"period": "monthly"})
    assert weekly["period"] == "weekly" and "metrics" in weekly and "recovery_zones" in weekly
    assert monthly["period"] == "monthly" and monthly["span_days"] == 30
    assert call(db, "get_period_report", {"period": "yearly"})[0]


def test_mcp_config_cli(tmp_path, capsys, monkeypatch):
    custom_db = tmp_path / "custom.db"
    assert main(["--db", str(custom_db), "mcp", "config"]) == 0
    out = capsys.readouterr().out
    for label in ("Claude Code", "Claude Desktop", "Cursor", "Codex", "Gemini CLI"):
        assert label in out
    assert "claude mcp add offbeat --" in out
    assert "[mcp_servers.offbeat]" in out
    assert str(custom_db.resolve()) in out

    assert main(["--db", str(custom_db), "mcp", "config", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["ok"] is True and doc["command"] == "mcp_config"
    assert set(doc["clients"]) == {"claude_code", "claude_desktop", "cursor", "codex", "gemini_cli"}
    assert "--db" in doc["args"] and str(custom_db.resolve()) in doc["args"] and doc["args"][-1] == "mcp"

    # Works even without the optional `mcp` extra installed.
    monkeypatch.setitem(sys.modules, "mcp.server", None)
    assert main(["mcp", "config", "--json"]) == 0
    default_doc = json.loads(capsys.readouterr().out)
    assert "--db" not in default_doc["args"] and default_doc["args"][-1] == "mcp"
