# Offbeat — Agent Guide

Offbeat lets you keep using a **WHOOP 5.0 / MG** strap on macOS without a WHOOP subscription or cloud account. It syncs stored history over Bluetooth (`bleak`), saves raw frames and per-second biometrics in a local SQLite database, computes daily sleep, HRV, resting HR, recovery, and strain locally in pure Python, serves a local dashboard, and exposes an optional stdio MCP server.

> Unofficial and not affiliated with WHOOP, Inc. Not a medical device; strap-computed scores are local estimates (based on `wearable5.0`), not WHOOP's official numbers and not medical advice.

## Quick Start (Run First)

Requires macOS (for Bluetooth sync), Python 3.10+, and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                     # core install (no extra required deps)
uv sync --extra mcp         # optional: adds official MCP Python SDK for `offbeat mcp`
uv sync --extra ml          # optional: adds torch/transformers for `offbeat summarize`
```

Always start by running `doctor` to see what works, what is missing, and how to fix it:

```bash
uv run offbeat doctor               # human-readable diagnostics
uv run offbeat doctor --json        # structured JSON for agents
uv run offbeat doctor --no-bluetooth --json  # offline/CI check without BLE scan
```

`doctor` checks Python version, `uv`, Bluetooth availability/permission, strap visibility, strap pairing, database path and row counts (never health values), dashboard build, and optional extras. It exits `0` when nothing blocks use and `1` when a blocking issue is present.

## Running & Testing

```bash
uv run pytest -q                                # run test suite
uv run offbeat web --demo --no-open             # preview dashboard on http://127.0.0.1:8765/ (synthetic data)
uv run offbeat status --offline --json          # inspect local DB status without Bluetooth
uv run offbeat status --timeout 10 --no-pair-wait --json
uv run offbeat sync --timeout 15 --no-pair-wait --json
uv run offbeat report --days 14 --json
uv run offbeat import path/to/my_whoop_data.zip --json
```

All commands respect `--db <path>` (before the subcommand) or `OFFBEAT_DB`.

### Non-Interactive Flags

Every command that can prompt, open a browser, or block has non-interactive controls and single-line errors:

- `doctor`: `--scan-timeout 5`, `--no-bluetooth`, `--json`
- `status`: `--timeout 20`, `--no-pair-wait`, `--offline`, `--json`
- `sync`: `--timeout 20`, `--no-pair-wait`, `--max-minutes 60`, `--idle-seconds 15`, `--json`
- `live`: `--seconds 60`, `--timeout 20`, `--no-pair-wait`
- `web`: `--no-open`, `--demo`, `--port 8765`, `--host 127.0.0.1`
- `report`, `import`: `--json`

### JSON Output Schema (`--json`)

Supported by `doctor`, `status`, `report`, `import`, and `sync`. Human-readable output remains the default. Every JSON response is a single object on stdout:

```json
{
  "schema_version": 1,
  "command": "doctor | status | report | import | sync",
  "ok": true
}
```

When `ok` is `false`, an `"error": {"code": "...", "message": "..."}` object is included and the process exits non-zero (`1` for `doctor`, `2` for command/strap/import errors). Known error codes: `strap_not_found`, `strap_not_paired`, `strap_error`, `export_error`, `file_not_found`, `permission_error`, `io_error`.

Key command fields:
- `doctor`: `checks[]` with `{name, status ("ok"|"warn"|"fail"|"skip"), summary, details, fix}`.
- `status`: `strap` (`connected`, `name`, `battery_pct`, `firmware`, `unsynced_hours`, `pages_behind`, `strap_memory_days`, `total_pages`, or `null`) and `database` (`path`, `exists`, `last_sync`, `data_start`, `data_end`, `counts`).
- `report`: `days_requested`, `database`, `baseline`, `days[]` (one dict per `Day.row()`, `source` is `"strap"`, `"whoop"`, or `null`).
- `import`: `path`, `database`, `counts` (`cycles`, `sleeps`, `workouts`, `journal`), `first`, `last`.
- `sync`: `database`, `strap_name`, `chunks`, `records`, `complete`, `seconds`, `newest`, `newest_unix`.

## Project Layout

| Path | Purpose |
|---|---|
| `src/offbeat/cli.py` | Argparse CLI entry point (`offbeat`) |
| `src/offbeat/ble.py` | `StrapLink`, BLE scanning/pairing, `ALLOWED_COMMANDS` safety allow-list |
| `src/offbeat/sync.py` | `HistorySync` state machine (commits chunk to SQLite before acknowledging token) |
| `src/offbeat/store.py` | SQLite schema & `Store` (`frames`, `biometrics`, `whoop_export`, `syncs`) |
| `src/offbeat/metrics.py` | Pure-Python daily sleep, HRV (RMSSD), RHR, recovery, strain, steps (`Day`, `compute_days`) |
| `src/offbeat/whoop_export.py` | Importer for WHOOP `my_whoop_data_*.zip` exports |
| `src/offbeat/doctor.py` | Environment & strap diagnostics (`offbeat doctor`) |
| `src/offbeat/jsonout.py` | Versioned `--json` schemas and read-only SQLite count/summary helpers |
| `src/offbeat/mcp_server.py` | Stdio MCP server (`offbeat mcp`) and read-only query helpers |
| `src/offbeat/summarize.py` | Optional local Hugging Face text summary (`--extra ml`) |
| `src/offbeat/web/` | Stdlib local HTTP server (`server.py`), synthetic demo data (`demo.py`), built dashboard (`static/`) |
| `src/offbeat/whoop5/` | Vendored WHOOP 5.0 protocol decoder (from `wearable5.0`, MIT) |
| `frontend/` | Dashboard source (React + TypeScript + Vite) |
| `site/` | Static landing page |
| `tests/` | Pytest suite using synthetic data only |

## Conventions

- **Pure-Python scoring**: Keep `metrics.py` standard-library only (no numpy/scipy/pandas).
- **No new required dependencies**: Only `bleak` is required in `pyproject.toml`. Optional features belong in `[project.optional-dependencies]` (`mcp`, `ml`).
- **Committed dashboard build**: `src/offbeat/web/static/` is committed so `offbeat web` needs no Node. If you edit anything under `frontend/`, rebuild with `cd frontend && npm install && npm run build` and commit `src/offbeat/web/static/` (CI fails if they diverge).
- **Strap safety**: Never add destructive protocol commands to `ALLOWED_COMMANDS` in `src/offbeat/ble.py`. Never acknowledge a history chunk before committing it to SQLite (`sync.py` tests enforce this).
- **Stdio hygiene**: Never write human progress or debug text to `stdout` when `--json` is set or inside `offbeat mcp` (send notices to `stderr` or silence them).

## Pairing the Strap

The strap only shares data with one paired device at a time:

1. **Free it from the phone**: Turn off Bluetooth on the phone, or quit the WHOOP app (and NOOP).
2. **Enter pairing mode**: Take the strap off, wait for the green underside LEDs to turn off, put it on its charger until it flashes **blue** (tap the top a few times if needed).
3. **Pair from macOS**: While flashing blue, run `uv run offbeat status`. macOS pairs in the background (Offbeat retries for 45 seconds); accept any macOS Bluetooth prompt.
4. **If stuck**: Unpair inside the WHOOP app (Device Settings → Advanced), or choose **Forget This Device** in macOS System Settings → Bluetooth, then repeat step 2.

On first Bluetooth use, macOS prompts for Bluetooth permission for the terminal app (System Settings → Privacy & Security → Bluetooth).

## Privacy Rules

- The user's real SQLite database lives at `~/Library/Application Support/offbeat/offbeat.db` (overridable via `--db` or `OFFBEAT_DB`).
- **Never commit, upload, or paste real health data** into code, tests, commits, CI logs, issues, or PRs.
- **Never modify the user's real DB during development or testing.** Use synthetic data or copy the DB to a temp directory and pass `--db <copy>`.
- `offbeat doctor` prints counts only — never health metric values.

## MCP Server (`offbeat mcp`)

Install the optional MCP extra first:

```bash
uv sync --extra mcp
```

### Claude Code

```bash
claude mcp add offbeat -- uv run --directory /path/to/offbeat offbeat mcp
```

### Other MCP Clients (Codex, Cursor, Gemini CLI, Claude Desktop)

Add a stdio MCP server entry in your client's MCP configuration:

```json
{
  "mcpServers": {
    "offbeat": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/offbeat", "offbeat", "mcp"]
    }
  }
}
```

Pass `--db /custom/path.db` before `mcp` (or set `OFFBEAT_DB` in `env`) to point at a non-default database.

### Available MCP Tools

- **Read-only**:
  - `get_status(check_strap=False, scan_timeout=10.0)` — local DB status; set `check_strap=True` to also read strap battery/firmware/unsynced hours over Bluetooth
  - `get_days(days=7, end_date=None)` — daily metrics and baseline averages
  - `get_day(date, include_minutes=True)` — one day's summary, minute-by-minute HR & SLEEP/WAKE state, and imported WHOOP sleeps/workouts/journal
  - `query_metrics(start_date, end_date, min_recovery, max_recovery, min_strain, max_strain, source)` — filtered daily metrics + averages
  - `query_whoop_export(kind, start_date, end_date, limit)` — query imported `cycles`, `sleeps`, `workouts`, or `journal`
  - `query_sql(sql, limit)` — single read-only `SELECT`/`WITH` query (SQLite `mode=ro` + `PRAGMA query_only=ON`)
- **Writes / talks to strap** (only call when the user asks):
  - `sync_strap(max_minutes=15.0, scan_timeout=20.0, pair_timeout=45.0)` — syncs strap over Bluetooth into SQLite and acknowledges saved chunks (which trims acknowledged history from the strap)
  - `import_whoop_export(path)` — imports a WHOOP `.zip` or unzipped folder into SQLite (idempotent)
