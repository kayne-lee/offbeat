# `--json` output

`doctor`, `status`, `sync`, `report` and `import` accept `--json`. Stdout is then exactly one line holding one JSON
object; anything else goes to stderr. A mistake in the arguments themselves is reported by the usual usage message
on stderr, with no document.

Current `schema_version`: **1**. Within a version, keys may be added; they are not removed, renamed or retyped.

## Every document

| Key | Type | |
|---|---|---|
| `schema_version` | int | |
| `command` | string | `doctor`, `status`, `sync`, `report` or `import` |
| `ok` | bool | |
| `error` | `null` or `{"code", "message"}` | `message` is one line saying what to do |

A command's own keys are present even when it fails (`null`, empty or zero).

Exit codes: 0 ok; 1 `doctor` found a blocker; 2 error; 130 interrupted.

Error codes: `strap_not_found`, `strap_not_paired`, `strap_timeout`, `bluetooth_off`, `bluetooth_denied`,
`bluetooth_unavailable`, `bluetooth_error`, `bad_export`, `database_error`, `os_error`, `internal_error`.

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
| `last_sync`, `data_start`, `data_end` | timestamp or null (`data_*` cover strap records, not imports) |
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

## `import`

`counts`: `{cycles, sleeps, workouts, journal}` (rows read from the export) or `null` on error.
`first_date`, `last_date`: `YYYY-MM-DD` or null.
