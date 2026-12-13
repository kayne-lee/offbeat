# Apple Health Export & Shortcuts Recipe

Offbeat stays 100% local and has no iOS app or HealthKit daemon, so the cleanest way to bring your local Offbeat data into **Apple Health** is:

1. Export a flat JSON file with `offbeat export --format apple-health-json`.
2. Import it with a short **Apple Shortcuts** automation (on macOS or iOS via iCloud Drive).

## 1. Export Apple Health JSON

```bash
offbeat export --format apple-health-json --days 14 --out ~/Library/Mobile\ Documents/com~apple~CloudDocs/Offbeat
```

This writes `apple-health.json` (or pass `--out path/to/file.json` to write a specific filename) with three top-level arrays:

- `daily`: `date`, `resting_heart_rate_bpm`, `hrv_ms`, `oxygen_saturation_pct`, `skin_temperature_c`, `steps`, `max_hr_bpm`, `recovery_score`, `strain_score`.
- `sleep`: `date`, `start`, `end`, `asleep_minutes`, `sleep_performance_pct`, and `stages_minutes` (`wake`, `light`, `deep`, `rem`).
- `workouts`: `date`, `activity`, `start`, `end`, `duration_minutes`, `avg_hr_bpm`, `max_hr_bpm`, `calories_kcal`, `strain`.

> [!IMPORTANT]
> `apple-health.json` contains your personal health data. Keep it in a private folder (never commit or upload it).

## 2. Apple Shortcuts Recipe (iOS / iPadOS)

Apple Health's **Log Health Sample** and **Log Workout** actions run natively in the **Shortcuts** app on iPhone/iPad (reading the file synced via iCloud Drive):

1. Open **Shortcuts** on iPhone → **+** (New Shortcut) → name it **Import Offbeat to Health**.
2. **Get File** → pick `iCloud Drive/Offbeat/apple-health.json`.
3. **Get Dictionary from Input** (parses the JSON).
4. **Daily vitals** — **Get Dictionary Value** for key `daily` → **Repeat with Each**:
   - **Get Value** `resting_heart_rate_bpm` → if it has any value → **Log Health Sample**: Type = *Resting Heart Rate*, Value = value, Unit = *count/min*, Date = `Repeat Item`'s `date`.
   - **Get Value** `hrv_ms` → if it has any value → **Log Health Sample**: Type = *Heart Rate Variability*, Value = value, Unit = *ms*, Date = `Repeat Item`'s `date`.
   - **Get Value** `oxygen_saturation_pct` → if it has any value → **Log Health Sample**: Type = *Blood Oxygen*, Value = value, Unit = *%*, Date = `Repeat Item`'s `date`.
   - **Get Value** `steps` → if it has any value → **Log Health Sample**: Type = *Steps*, Value = value, Date = `Repeat Item`'s `date`.
5. **Sleep** — **Get Dictionary Value** for key `sleep` → **Repeat with Each**:
   - **Log Health Sample**: Type = *Sleep*, Value = *Asleep*, Start Date = `start`, End Date = `end`.
6. **Workouts** — **Get Dictionary Value** for key `workouts` → **Repeat with Each**:
   - **Log Workout**: Type = `activity` (or *Other*), Start Date = `start`, End Date = `end`, Calories = `calories_kcal`.
7. Optionally schedule it in **Shortcuts → Automation → Time of Day** (e.g. every morning at 09:00) after your Mac's `offbeat schedule` syncs.

> [!TIP]
> To avoid duplicate samples when running daily, export only the last 1–2 days (`--days 2`) or check the latest date already logged in Health before writing.

## Workouts to Strava, Garmin Connect & Intervals.icu (TCX)

For training platforms that accept standard workout files with 1 Hz heart rate:

```bash
offbeat export --format tcx --days 14 --out ./tcx_export
```

Upload the generated `.tcx` files directly to Strava, Garmin Connect, or Intervals.icu.
