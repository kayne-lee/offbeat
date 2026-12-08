---
description: Summarise the last week of sleep, recovery and strain
---

Summarise my last 7 days of Offbeat data against my own recent baseline.

Use the `offbeat` MCP tools (`get_days` with 21 days) if they are connected; otherwise run
`uv run offbeat report --json --days 21`. Compare the last 7 days with the 14 before them for sleep hours, HRV,
resting heart rate, recovery and strain. Call out the best and worst night and a likely reason only where the data
supports one. Say which days are missing, and don't mix up `strap` and `whoop` resting heart rates (about 4-5 bpm
apart). Keep it short, don't give medical advice, and don't write the numbers to any file.
