# Contributing to Offbeat

Thanks for wanting to improve Offbeat! For a deeper architecture overview and agent conventions, also read [AGENTS.md](AGENTS.md).

## Ground Rules

- **Never commit health data.** Never include SQLite databases (`*.db`), CSV exports, WHOOP export zips, or real biometric JSON in commits, issues, or PRs. Tests use synthetic data only (`tests/synth.py`, `tests/agent_data.py`, `offbeat web --demo`).
- **Keep the core pure Python.** The only required runtime dependency is `bleak`. Optional features belong in `[project.optional-dependencies]` and are imported lazily.
- **Protect the strap.** Never add Bluetooth commands outside `ALLOWED_COMMANDS` in `src/offbeat/ble.py` without explicit hardware verification and read/ack-only safety review. Always persist a history chunk to SQLite **before** acknowledging it to the strap.
- **Keep the built dashboard in sync.** If you edit anything in `frontend/`, rebuild and commit `src/offbeat/web/static/` — CI fails if they differ.

## Local Setup

```bash
uv sync
uv run pytest -q                # offline suite (no strap or Bluetooth required)
uv run --extra mcp pytest -q    # include MCP server tests
```

### Dashboard development

```bash
uv run offbeat web --demo --no-open        # API on http://127.0.0.1:8765
cd frontend && npm ci && npm run dev       # Vite dev server on :5173
cd frontend && npm run build               # refresh src/offbeat/web/static/ before committing
```

## Opening a PR

1. Branch off `main` with a clear branch name.
2. Keep commits focused and incremental.
3. Add or update unit tests in `tests/` for any behavior change.
4. Fill out the PR checklist and link the issue being addressed.
