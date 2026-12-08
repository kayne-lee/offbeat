Set up Offbeat on this machine and verify everything works.

1. Run `uv sync` (or `uv sync --extra mcp` if the user also wants the MCP server).
2. Run `uv run offbeat doctor --json` and inspect every check.
3. If any check has status `fail` or `warn`, explain what is needed using its `fix` guidance:
   - For macOS Bluetooth permission issues, guide the user to System Settings → Privacy & Security → Bluetooth.
   - For strap visibility or pairing issues, walk the user through freeing the strap from their phone, putting it on the charger until it flashes blue, and running `uv run offbeat status`.
4. Offer to either sync the strap (`uv run offbeat sync --json`), import a WHOOP data export (`uv run offbeat import <zip> --json`), or preview the dashboard in demo mode (`uv run offbeat web --demo --no-open`).
5. Never print or upload private health values when reporting diagnostics.
