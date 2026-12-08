---
description: Sync the WHOOP strap into the local Offbeat database
---

Sync the strap, following the rules in AGENTS.md.

1. Run `uv run offbeat doctor`. If anything says `fail`, or the strap isn't visible or paired, tell me what to do
   and stop.
2. Run `uv run offbeat sync --json` against my real database (no `--db`). It can take several minutes, so give it a
   long time limit or run it in the background.
3. Tell me in a sentence or two how many new records arrived and up to when. If `complete` is false, run it again.
   On an error, tell me what its message says to do.
