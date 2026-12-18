# `--json` output

`doctor`, `status`, `sync`, `report`, `day`, `import`, `backup` and `schedule` emit a versioned single-line JSON envelope (`schema_version: 1`).
`live --json` emits newline-delimited JSON (NDJSON) events flushed per line.
Additional analytics and Life commands (`calibrate`, `profile`, `life`, `workouts`, `journal`, `cycle`, and
`report --period weekly|monthly`) also accept `--json` and emit their domain JSON object directly. Anything else goes
to stderr. A mistake in the arguments themselves is reported by the usual usage message on stderr, with no document.

Current envelope `schema_version`: **1**. Within a version, keys may be added; they are not removed, renamed or retyped.

## Versioned envelope (`doctor`, `status`, `sync`, `report`, `day`, `import`, `backup`, `schedule`)

| Key | Type | |
|---|---|---|
| `schema_version` | int | |
| `command` | string | `doctor`, `status`, `sync`, `report`, `day`, `import`, `backup`, or `schedule` |
| `ok` | bool | |
| `error` | `null` or `{"code", "message"}` | `message` is one line saying what to do |

A command's own keys are present even when it fails (`null`, empty or zero).

Exit codes: 0 ok; 1 `doctor` found a blocker; 2 error; 130 interrupted.

Error codes: `strap_not_found`, `strap_not_paired`, `strap_timeout`, `bluetooth_off`, `bluetooth_denied`,
`bluetooth_unavailable`, `bluetooth_error`, `bad_export`, `sync_locked`, `backup_error`, `schedule_error`,
`database_error`, `os_error`, `internal_error`.

Timestamps are ISO 8601 in local time with the UTC offset, such as `2026-01-31T07:15:00-05:00`.

## `doctor`

`checks`: list of `{"id", "status", "message", "fix"}`. `status` is `ok`, `warn`, `fail` or `skip`; only `fail`
makes `ok` false (and `error` stays `null`). `fix` is a string or `null`. Ids: `python`, `platform`, `uv`,
`bluetooth`, `strap_visible`, `strap_paired`, `database`, `dashboard`, `extra_mcp`, `extra_ml`.
Messages are for reading, not parsing. They contain counts, never health values.

## `status`

`strap`: `null` with `--offline` or on error, otherwise

| Key | Type | |
|---|---|---|
| `name` | string or null | |
| `battery_pct` | number or null | `null` when the strap didn't report it |
| `firmware` | string or null | |
| `unsynced_hours` | number or null | history still on the strap |
| `memory_days` | int or null | how much the strap can hold |

`database` (also present when the strap can't be reached):

| Key | Type |
|---|---|
| `path` | string |
| `exists` | bool |
| `last_sync`, `data_start`, `data_end` | timestamp or null (`last_sync` is the last completed sync; `data_*` cover strap records, not imports) |
| `counts` | `{biometric_records, raw_frames, syncs, whoop_cycles, whoop_sleeps, whoop_workouts, whoop_journal}` |

## `sync`

| Key | Type | |
|---|---|---|
| `strap_name` | string or null | |
| `complete` | bool | `false`: stopped early, run sync again |
| `chunks` | int | |
| `new_records` | int | per-second records not seen before |
| `seconds` | number or null | |
| `newest_record` | timestamp or null | |
| `skipped` | string (optional) | `"already_running"` when `--skip-if-locked` skips an overlapping sync |
| `backup` | object (optional) | present when `--backup-dir` is passed (backup result, `{"skipped": "no_new_records"}`, or `{"error": ...}`) |

While `sync --json` runs, progress is written to stderr as NDJSON lines (flushed per line); stdout still holds the single
document above:
- `{"type": "sync_progress", "phase": "connected", "strap_name": string|null}`
- `{"type": "sync_progress", "phase": "downloading", "chunks": int, "records": int, "newest": unix_seconds|null}` (`newest` is the newest record timestamp in Unix seconds)

## `report`

`days_requested`: int. `days`: list, oldest first, ending today, one entry per date whether or not there is data.

| Key | Type | |
|---|---|---|
| `date` | `YYYY-MM-DD` | the morning you woke up |
| `sleep_start`, `sleep_end` | `HH:MM` or null | |
| `asleep_h`, `sleep_need_h` | hours or null | |
| `hrv_ms` | number or null | RMSSD during sleep |
| `resting_hr`, `max_hr` | bpm or null | |
| `skin_temp_c`, `spo2_pct` | number or null | |
| `sleep_perf`, `recovery` | 0-100 or null | |
| `strain` | 0-21 or null | |
| `steps` | int or null | |
| `coverage_h` | hours or null | strap data recorded that day |
| `source` | `"strap"`, `"whoop"` or null | computed by Offbeat, from a WHOOP export, or no data |

With `--with-normals`, an additional `"normals"` list (same length and order as `days`) is included with 28-day personal baseline comparisons (`{date, source, metrics, flags}`).

## `day`

`offbeat day YYYY-MM-DD --json` returns detailed intraday series, sleep stages, and detected activities for one date:

| Key | Type | |
|---|---|---|
| `date` | `YYYY-MM-DD` | requested date |
| `minutes` | list of `{t, hr, state}` | per-minute heart rate from 20:00 the prior evening through midnight |
| `activities` | list of objects | auto-detected strap workouts for that date |
| `sport_catalog` | list of strings | supported sport labels |
| `stages` | object or null | 30-second hypnogram (`available`, `personalized`, `model`, `epoch_seconds`, `totals_min`, `epochs`) |

## `live --json` (NDJSON stream)

Emits one JSON object per line, flushed immediately:
- State events: `{"type": "state", "phase": "connecting"|"streaming"|"stopped"|"failed", "running": bool, "strap_name"?: string, "error"?: {"code", "message"}}`
- Heart-rate readings: `{"type": "hr", "t": number, "bpm": int, "rr_ms": [int, ...]}`

## `import`

`counts`: `{cycles, sleeps, workouts, journal}` (rows read from the export) or `null` on error.
`first_date`, `last_date`: `YYYY-MM-DD` or null.

## `backup`

| Key | Type | |
|---|---|---|
| `path` | string or null | path to the newly written SQLite snapshot |
| `size_bytes` | int or null | size of the snapshot in bytes |
| `kept` | int or null | total snapshots retained in `--out` after rotation |
| `pruned` | list of strings | paths of older snapshots removed by rotation |
| `created_at` | timestamp or null | |
| `integrity_ok` | bool | result of `PRAGMA quick_check` on the snapshot |

## `schedule`

`action`: `"install"`, `"status"`, or `"uninstall"`. Additional fields depend on the action (`installed`, `loaded`,
`sync`, `web`, `lock`, `uninstalled`, `removed`).

---

## Direct JSON commands (`calibrate`, `profile`, `life`, `workouts`, `journal`, `cycle`, `report --period`)

These commands print their JSON object directly (pretty-printed) without the `schema_version` envelope.

### `calibrate`

Returns the fitted personal recovery model status and validation metrics: `active` (bool), `n_total`, `n_train`,
`n_val`, `val_mae_personal`, `val_mae_default`, `val_r_personal`, `val_r_default`, `rhr_offset`, `hrv_scale`,
`coefficients`, and `reason`.

### `profile`

Returns the local user profile: `birth_year`, `effective_age`, `sex`, `height_cm`, `weight_kg`, `bmi`, `bmr_kcal`,
`max_hr`, `sleep_baseline_h`, `wake_time`, `cycle_tracking`, and `empty` (bool).

### `life`

Returns the full Offbeat Life overview for `date`:
- `health_monitor`: `status_summary`, `vitals` (list of 5 vitals with `value`, `baseline`, `status`), `flags`
- `vo2_max`: `available`, `value`, `category`, `delta_30d`, `method_note`
- `healthspan`: `available`, `offbeat_age`, `chronological_age`, `age_offset_years`, `pace_of_aging`, `factors`
- `strain_target`, `calories`, `hr_zones`, `stress`, `sleep_coach`, `workouts`, `reports`, `cycle`

### `report --period weekly|monthly`

Returns a period rollup: `period`, `start_date`, `end_date`, `previous_start`, `previous_end`, `days_with_data`,
`recovery_zones` (`{green, yellow, red}`), `metrics` (each with `current`, `previous`, `delta`), and `disclaimer`.

### `workouts`

- Default: list of detected and imported workouts (`id`, `date`, `start`, `end`, `duration_min`, `avg_hr`, `max_hr`,
  `strain`, `calories_kcal`, `label`, `source`).
- With `--set-label ID LABEL`: `{"workout_id", "label"}`.
- With `--confirm ID` / `--dismiss ID` / `--restore ID`: feedback record (`{"workout_id", "status", ...}`).

### `journal`

- `journal log BEHAVIOR yes|no`: `{"date", "behavior", "label", "value", "notes", "source"}`.
- `journal list`: `{"entries": [...], "catalog": [...]}`.
- `journal impact`: `{"behaviors": [...], "min_group_n", "min_total_n", "disclaimer"}` with next-day OLS effect
  estimates and 95% confidence intervals (`recovery`, `hrv_ms`, `asleep_h`).

### `cycle`

- `cycle status`: `enabled`, `available`, `cycle_day`, `phase`, `phase_note`, `last_period_start`, `avg_cycle_length`,
  `predicted_next_period`, `temp_shift_date`, `follicular_temp_c`, `latest_temp_c`, `disclaimer`.
- `cycle log YYYY-MM-DD`: `{"start_date", "notes"}`.
