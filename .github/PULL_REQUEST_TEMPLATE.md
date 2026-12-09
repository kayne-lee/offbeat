## Summary
- What changed and why?
- Closes #

## Checklist
- [ ] Pure-Python core preserved (no new required dependencies in `pyproject.toml`)
- [ ] No personal health data, `.db` files, CSV exports, or WHOOP zips included
- [ ] `uv run pytest -q` passes (and `uv run --extra mcp pytest -q` if MCP code changed)
- [ ] If `frontend/` changed: ran `cd frontend && npm run build` and committed updated `src/offbeat/web/static/`
- [ ] If BLE commands changed: verified against `ALLOWED_COMMANDS` in `src/offbeat/ble.py` (no destructive commands)
