Sync the user's WHOOP 5.0 / MG strap into the local Offbeat database and summarize what arrived.

1. Check environment readiness first with `uv run offbeat doctor --json` (or `get_status(check_strap=True)` if the Offbeat MCP server is connected).
2. If Bluetooth permission is missing or the strap is not visible/paired, explain the exact fix steps from `doctor` before attempting to sync.
3. Run the sync using either the `sync_strap` MCP tool or `uv run offbeat sync --json`.
4. Report how many chunks/records were saved, whether sync completed, and (if new nights arrived) show a brief summary of the latest day from `get_days(days=3)` or `uv run offbeat report --days 3 --json`.
5. Keep all health data strictly local to this conversation; never write it to repo files.
