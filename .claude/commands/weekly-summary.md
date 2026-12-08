Summarize the user's sleep, HRV, resting HR, recovery, and strain over the past week against their personal baseline.

1. Fetch the last 14 days of data using the `get_days(days=14)` MCP tool (or `uv run offbeat report --days 14 --json`).
2. For any standout day (unusually low or high recovery, short sleep, or high strain), optionally inspect details with `get_day(date)` to check minute heart rate, workouts, or journal entries.
3. Present a concise summary covering:
   - Last 7 days vs. the prior week / baseline (sleep duration & performance, HRV, resting HR, recovery, strain).
   - Notable nights or trends worth watching (noting whether days are `strap` estimates or imported `whoop` scores).
   - 1–2 practical, non-medical observations.
4. Remind yourself: Offbeat scores are local estimates, not medical advice, and all health data must stay local (never save it into repo files).
