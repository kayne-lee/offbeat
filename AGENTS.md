# AGENTS.md

Instructions for coding agents (Claude Code, Codex, Gemini CLI, Cursor, Aider and others) working in this repo or
helping someone use it. People should start with [README.md](README.md).

Offbeat syncs a WHOOP 5.0 / MG strap to a Mac over Bluetooth, stores the data in local SQLite, and estimates sleep,
HRV, resting heart rate, recovery and strain on the machine. No account, no cloud. Python 3.10+, managed with
[uv](https://docs.astral.sh/uv/).

## Rules: privacy and the strap

- **Health data stays on this Mac.** The database is `~/Library/Application Support/offbeat/offbeat.db` (override
  with `--db` or `OFFBEAT_DB`). Never commit, upload, paste into an issue or PR, or log it, its exports, a WHOOP
  export zip, or `--json` / MCP output. `.gitignore` covers `*.db`, `*.csv` and `export/`, but not JSON or zips.
- Tests and examples use made-up data only (`tests/synth.py`, `tests/agent_data.py`, `offbeat web --demo`).
- To experiment with someone's real data, copy the database to a temporary folder and pass `--db <copy>`.
- **Only ever sync into the person's real database.** The strap deletes history once Offbeat has saved it, so
  `offbeat sync --db /tmp/anything.db` moves their only copy into that file. Never sync to "try something out".
- Don't add Bluetooth commands outside `ALLOWED_COMMANDS` in `src/offbeat/ble.py` (read and acknowledge only).

## Set up

```bash
uv sync                      # core; add --extra mcp (agent tools) or --extra ml (local written summary)
uv run offbeat doctor        # run this first: what's wrong and how to fix it
uv run pytest -q             # no strap or Bluetooth needed (MCP tests are skipped without the extra)
uv run --extra mcp pytest -q # every test
```

If uv is missing: https://docs.astral.sh/uv/getting-started/installation/.

`doctor` exits 0 when nothing blocks use (warnings are fine, such as no strap nearby) and 1 when something does.
`--no-bluetooth` skips Bluetooth entirely (CI, sandboxes, no one there to answer a permission dialog);
`--no-connect` looks for a strap without connecting to it.

Preview the dashboard with made-up data. It serves until stopped, so run it in the background:

```bash
uv run offbeat web --demo --no-open    # http://127.0.0.1:8765/  (--port if that one is taken)
```

## "Set this up and sync my strap"

1. `uv sync`, then `uv run offbeat doctor`. Fix every `fail`.
2. If the strap isn't visible or paired, the person has to do the physical steps below. Tell them, then wait.
3. `uv run offbeat status` to pair and confirm the connection.
4. `uv run offbeat sync` to download (it can take several minutes; rerun if it says it stopped early).
5. `uv run offbeat report`, or `uv run offbeat web` for the dashboard.
6. If they have WHOOP's data export: `uv run offbeat import <path to my_whoop_data_*.zip>`.

### Pairing the strap

The strap shares data only with a device it is paired with, and talks to one device at a time.

1. Turn off Bluetooth on the phone, or quit the WHOOP app (and NOOP). Deleting the app isn't enough on its own.
2. Take the strap off, wait for the green lights underneath to go out, and put it on its charger. It is ready when
   it flashes **blue** (tap the top a few times if it doesn't).
3. While it flashes blue, run `uv run offbeat status`. macOS pairs in the background; Offbeat retries for 45 s.

Never flashes blue: unpair it in the WHOOP app (Device Settings → Advanced). Listed in System Settings → Bluetooth
but won't connect: **Forget This Device** and repeat step 2.

The first Bluetooth use asks for permission for the app running the command. If a command dies with `Abort trap: 6`
(exit 134), or `doctor` reports no permission, that app (an IDE or agent app, often) can't ask for it: run the
command from Terminal.app, or allow the app under System Settings → Privacy & Security → Bluetooth. A sandboxed
agent shell may need permission to use Bluetooth at all.

## Running commands without a person

| Command | Notes |
|---|---|
| `doctor` | `--json`, `--no-bluetooth`, `--no-connect`, `--scan-timeout` |
| `status` | `--json`, `--offline` (database only), `--scan-timeout`, `--pairing-timeout` |
| `sync` | `--json`, `--max-minutes` (default 60), `--scan-timeout`, `--pairing-timeout`. See the rules above |
| `report` | `--json`, `--days` (default 7), `--period weekly\|monthly` |
| `calibrate` | `--json`; fits a personal recovery model from imported WHOOP history |
| `profile` | `--json`, `--age`, `--sex`, `--height-cm`, `--weight-kg`, `--max-hr`, `--wake-time`, `--cycle-tracking` |
| `life` | `--json`, `--days`, `--date`, `--wake`; VO2 max, Offbeat Age, HR zones, calories, stress, sleep coach, health monitor |
| `workouts` | `--json`, `--days`, `--set-label ID LABEL` |
| `journal` | `log BEHAVIOR yes\|no`, `list`, `impact` (all support `--json`) |
| `cycle` | `status`, `log YYYY-MM-DD` (opt-in via `profile --cycle-tracking`) |
| `import PATH` | `--json`. Importing the same export again replaces rows |
| `web` | serves until stopped; `--no-open`, `--port`, `--demo` |
| `live` | `--seconds` (default 60), `--scan-timeout`, `--pairing-timeout` |
| `export` | writes `daily.csv` and `seconds.csv` to `--out` (health data) |
| `backup` | `--out DIR`, `--keep N` (default 7), `--json`; online SQLite snapshot + rotation (health data) |
| `schedule` | `install\|status\|uninstall`, `--interval`, `--max-minutes`, `--with-web`, `--backup-dir`, `--json` (macOS `launchd`) |
| `summarize` | needs `--extra ml`; downloads a model the first time |
| `mcp` | needs `--extra mcp`; an MCP server on stdio, started by a client |

`--db` goes before the command: `uv run offbeat --db <path> report`. Errors are one line on stderr (in `--json`
mode, in the document). Exit codes: 0 ok, 1 `doctor` found a blocker, 2 error, 130 interrupted. The JSON schema is
in [docs/json.md](docs/json.md).

## Using the data

To answer questions ("how did I sleep this week?", "why was my recovery low?"), use the MCP tools if they are
connected; otherwise `uv run offbeat report --json --days 14`. Scores are estimates, not WHOOP's and not medical
advice. `source` says whether a day was computed from the strap or is WHOOP's own score from an export.

Whatever you read this way goes to your model provider. Offbeat itself uploads nothing; say so if the person asks.

### Connect the MCP server

Use the repo's absolute path for `<repo>`. Claude Code:

```bash
claude mcp add offbeat -- uv run --directory <repo> --extra mcp offbeat mcp
```

Clients configured with JSON (Claude Desktop, Cursor's `~/.cursor/mcp.json`, Gemini CLI's
`~/.gemini/settings.json`); use the full path from `which uv` if the client can't find `uv`:

```json
{"mcpServers": {"offbeat": {"command": "uv",
  "args": ["run", "--directory", "<repo>", "--extra", "mcp", "offbeat", "mcp"]}}}
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.offbeat]
command = "uv"
args = ["run", "--directory", "<repo>", "--extra", "mcp", "offbeat", "mcp"]
```

For another database, add `"--db", "<path>"` before the final `"mcp"`.

| Tool | Does |
|---|---|
| `get_status` | what the database holds; `include_strap=true` also **talks to the strap** |
| `get_days`, `get_day` | daily metrics; one day with baseline, per-minute heart rate, workouts, journal |
| `query_whoop_records`, `query_database` | export rows; one read-only SQL `SELECT` |
| `sync_strap` | **talks to the strap and writes**; the strap deletes what it hands over |
| `import_whoop_export` | **writes** to the database |

A sync can outlast a client's tool time limit: lower `max_minutes` and call again, or sync from the terminal.

## Project layout

| Path | What's in it |
|---|---|
| `src/offbeat/cli.py` | the commands (argparse) |
| `src/offbeat/ble.py`, `strap.py`, `sync.py` | Bluetooth link; status/sync and error messages; history state machine |
| `src/offbeat/store.py` | SQLite schema and access |
| `src/offbeat/metrics.py` | daily scoring (`Day`, `compute_days`) |
| `src/offbeat/whoop_export.py` | WHOOP data-export import |
| `src/offbeat/doctor.py`, `jsonout.py` | `doctor`; the `--json` documents |
| `src/offbeat/data.py`, `mcp_server.py` | read access for agents; the MCP server |
| `src/offbeat/web/` | dashboard server (stdlib, `/api/*`) and its built page in `static/` |
| `src/offbeat/whoop5/` | protocol decoder, vendored unchanged (don't edit) |
| `frontend/` | dashboard source (React + TypeScript, Vite) |
| `site/` | landing page |
| `tests/` | pytest, synthetic data |

## Conventions

- Scoring is pure Python. The core package has one dependency, `bleak`: don't add required ones. Optional features
  go in an extra, imported only where used.
- A chunk of history is saved to SQLite **before** it is acknowledged to the strap. Keep that order.
- The built dashboard is committed. After changing `frontend/`, run `npm run build` there (after `npm ci`) and commit
  `src/offbeat/web/static/`; CI fails if they differ. `npm run dev` serves it with live reload against
  `uv run offbeat web --demo --no-open`.
- `--json` documents: add keys freely; removing, renaming or retyping one means raising `SCHEMA_VERSION`.
- Anything an agent runs needs a non-interactive path, a time limit, and a one-line error that says what to do.
- Keep CLI output readable for people by default.
