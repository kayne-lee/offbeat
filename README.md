# Offbeat

**Website:** [getoffbeat.vercel.app](https://getoffbeat.vercel.app/)

Keep using your **WHOOP 5.0 / MG** strap after the membership ends. Offbeat syncs the strap to your Mac over
Bluetooth, stores everything in a local SQLite database, and works out sleep, HRV, resting heart rate, recovery
and strain on your machine. No account, no subscription, no cloud. You can bring in the history WHOOP lets you
export, browse it all in a local dashboard, and hand it to a local Hugging Face model for a written summary.

<picture>
  <source srcset="site/assets/dashboard-dark.webp" media="(prefers-color-scheme: dark)">
  <img src="site/assets/dashboard-light.webp" alt="The Offbeat dashboard showing recovery, strain, sleep, HRV and a day of heart rate (demo data)">
</picture>

> [!IMPORTANT]
> Unofficial and not affiliated with WHOOP, Inc. Not a medical device. The scores are estimates, not WHOOP's.
> Read [DISCLAIMER.md](DISCLAIMER.md). Status: **alpha**. Please report how it behaves with your strap and
> firmware version.

## Install

Requires macOS, Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/kayne-lee/offbeat
cd offbeat
uv sync                 # add --extra ml for the Hugging Face summary
```

The first time you connect, macOS asks for Bluetooth permission for your terminal app. Allow it
(System Settings → Privacy & Security → Bluetooth).

## Pair the strap

The strap shares data only with a device it is paired with, and it talks to one device at a time.

1. **Free it from your phone.** Turn off Bluetooth on the phone, or quit the WHOOP app (and NOOP). Deleting the
   app isn't enough on its own: the strap still remembers the phone.
2. **Put it in pairing mode.** Take the strap off, wait for the green lights underneath to go out, and put it on
   its charger. It's ready when it flashes **blue**. If it doesn't, tap the top of the strap a few times.
3. **While it flashes blue, run `uv run offbeat status`.** macOS pairs in the background without showing a
   prompt; Offbeat retries for 45 seconds while that happens. When it works you'll see the battery level,
   firmware and hours of unsynced data.

If the strap never flashes blue, open the WHOOP app once, unpair the strap there (usually under Device Settings → Advanced),
and try again. If System Settings → Bluetooth lists the strap but it won't connect, choose **Forget This Device**
and repeat step 2.

## Use

```bash
uv run offbeat status       # battery, firmware, hours of unsynced data
uv run offbeat sync         # download history from the strap
uv run offbeat report       # last 7 days in the terminal
uv run offbeat web          # dashboard in your browser (--demo previews it with made-up data)
uv run offbeat import my_whoop_data_YYYY_MM_DD.zip   # bring in the export WHOOP emailed you
uv run offbeat calibrate    # fit recovery to your own WHOOP history (after an import)
uv run offbeat live         # live heart rate
uv run offbeat export       # daily.csv + seconds.csv for your own analysis
uv run offbeat summarize    # written summary from a local Hugging Face model (needs --extra ml)
```

The strap holds about three weeks of data, so syncing once a day (or even once a week) loses nothing.
The database lives at `~/Library/Application Support/offbeat/offbeat.db` (change it with `--db` or
`OFFBEAT_DB`).

Example `report` output (illustrative numbers):

```
      date  sleep   wake  slept  sleep%     HRV    RHR  recov  strain   steps  skin°C   SpO2    from
2026-12-06  00:12  08:31    7.8      84    58.0   53.0     61     9.2       -   34.02  96.80   whoop
2026-12-07  23:41  07:12   6.98      81    61.2   51.0     64    11.8    9420   33.91     96   strap
```

`from` says where a day's numbers came from: `strap` is computed by Offbeat from the strap's records, `whoop` is
WHOOP's own score from an imported export.

### Dashboard

`offbeat web` serves a dashboard from your Mac at `http://127.0.0.1:8765/`: today's scores and heart rate, trends
over a week to a year against your own average, and every night in a list you can filter by recovery. Its
**Sync strap** button runs a sync, so you don't need the terminal day to day. It listens on this Mac only,
bundles its fonts, and makes no requests to the internet.

### Your WHOOP history

Before your membership ended you could request a data export from WHOOP (it arrives as
`my_whoop_data_YYYY_MM_DD.zip`). `offbeat import` loads it: WHOOP's own recovery, HRV, resting heart rate, sleep
and strain for every day, plus sleeps (with stages), workouts and journal answers.

- Nights the strap didn't record show WHOOP's scores, marked as coming from WHOOP.
- Those nights count toward your recovery baseline, so recovery from the strap is meaningful from the first night
  instead of after a week.
- Importing the same export again replaces rows rather than duplicating them.
- The export has no minute-by-minute heart rate or steps, so imported days don't have those.
- WHOOP's resting heart rate reads about 4–5 bpm higher than the strap's, so expect a small step in that chart
  where one source hands over to the other.

### Recovery fitted to you

Out of the box, recovery uses one fixed formula that [wearable5.0](https://github.com/LeonardSEO/wearable5.0)
fitted on one person. If you have imported a WHOOP export, `offbeat calibrate` fits that formula to you instead,
using WHOOP's own recovery score for each of your days as the answer to aim for.

- **What it looks at.** The same three things as the default: your HRV compared with your recent HRV, how your
  sleep performance compares with your recent average, and your resting heart rate compared with your recent
  resting heart rate. "Recent" means the 30 nights *before* the day being scored, never that day or later ones.
- **How it learns.** It starts from the default formula's weights and moves them towards what fits your history.
  With a few weeks of data it stays close to the default; with months of data it is mostly your own. How far it
  is allowed to move is itself chosen on your data.
- **When it is used.** It learns from your earlier days (about 80 %) and is scored on your most recent days
  (about 20 %), which it never saw. Only if it is closer to WHOOP's scores there than the default formula is it
  switched on. With fewer than 40 days it is not used at all. Either way, `calibrate` prints the days used, the
  mean error of both on those recent days, and which one is active.
- **Where it applies.** Recovery for nights the strap records. Imported days keep WHOOP's own score. Each day's
  `recovery_model` says which produced it: `default`, `personal` or `whoop`.
- **Strap vs WHOOP readings.** The model learns from WHOOP's measurements but is then fed the strap's. The strap's
  resting heart rate reads about 4–5 bpm lower, and its HRV may differ too. Once there are at least 5 nights in
  both your export and your strap data, `calibrate` measures both differences and corrects for them; until then
  it assumes 4.6 bpm and no HRV difference, and says so. Because everything is compared with your recent nights,
  a steady difference mostly cancels out after a few weeks on the strap, but the first weeks after switching
  are the least certain.

Run `offbeat calibrate` again after each new import. `--dry-run` shows the report without changing anything.
The fitted model is stored in your database (`recovery_model` table) and shown at `/api/recovery-model`.

## What you get

| Metric | How it is computed |
|---|---|
| Sleep / wake time, hours asleep | The strap's own SLEEP band state, longest period ending that day |
| HRV | RMSSD of the strap's R-R intervals in 5-minute windows across sleep (median), with artifact filtering |
| Resting HR | Lowest 5-minute mean heart rate during sleep |
| Skin temperature, SpO₂ | Medians during sleep (SpO₂ is experimental) |
| Sleep need, sleep performance | 8 h baseline plus strain-driven need; performance formula from wearable5.0 |
| Recovery | HRV against your own baseline, sleep performance and resting HR (wearable5.0's model, or [fitted to you](#recovery-fitted-to-you)). Needs about a week of nights, or an imported export |
| Strain | Exponentially weighted minutes above 94 bpm (wearable5.0's model). Reads low on weight-training days |
| Steps, max HR | From the per-second records |

WHOOP computes its official scores on its servers, so nobody outside WHOOP has the exact formulas. The
[wearable5.0](https://github.com/LeonardSEO/wearable5.0) project fitted these against WHOOP's own numbers for one
wearer; expect them to be close, not identical.

Every raw frame from the strap is also kept (`frames` table), including optical (PPG), accelerometer and
gyroscope records, so you can recompute anything later.

## Hugging Face

- `offbeat summarize` runs a small instruction model (default `Qwen/Qwen2.5-1.5B-Instruct`, change with
  `--model`) on your Mac, using the Apple GPU when available. Nothing is uploaded.
- `offbeat export` writes CSVs you can load with `datasets.load_dataset("csv", data_files=...)` or pandas, for
  your own models. The raw PPG and motion frames in the database are the input for PPG foundation models such as
  PaPaGei or Pulse-PPG.

## How it works

1. Connects to the strap's Bluetooth service (pairing first, if the Mac isn't paired yet) and sends `GET_HELLO`.
2. Requests stored history. The strap sends it in chunks, each ending with a token.
3. Each chunk is written to SQLite **before** Offbeat acknowledges the token, because the strap deletes what
   is acknowledged. An interrupted sync loses nothing: unacknowledged data is sent again next time.
4. Only read and acknowledge commands can be sent. Every command the protocol marks as destructive is blocked in
   code (`ALLOWED_COMMANDS` in [`ble.py`](src/offbeat/ble.py)).

The protocol decoder in [`src/offbeat/whoop5`](src/offbeat/whoop5) is vendored unchanged from
[LeonardSEO/wearable5.0](https://github.com/LeonardSEO/wearable5.0) (MIT). Credit also to
[b-nnett/goose](https://github.com/b-nnett/goose) and [ryanbr/noop](https://github.com/ryanbr/noop), whose
reverse-engineering work that library builds on.

## Caveats

- If the WHOOP app (or NOOP) syncs the strap first, that data is gone from the strap before Offbeat sees it.
- Firmware updates could change the protocol. Without a membership the official app is unlikely to update the
  strap, but don't pair it with the official app if Offbeat is working for you.
- Live heart rate uses an unverified toggle command; it may not work on every firmware.
- WHOOP 4.0 straps use a different protocol and are not supported.

## Development

```bash
uv sync
uv run pytest
```

| Folder | What's in it |
|---|---|
| [`src/offbeat/`](src/offbeat) | The Python package: Bluetooth link, sync, metrics, import, CLI |
| [`src/offbeat/web/`](src/offbeat/web) | The local server behind `offbeat web`, and the built dashboard in `static/` |
| [`frontend/`](frontend) | The dashboard's source: React + TypeScript, built with Vite |
| [`site/`](site) | The landing page: plain static HTML |

The dashboard build is committed to `src/offbeat/web/static/`, so `offbeat web` needs no Node. CI fails if it
doesn't match `frontend/`. To work on the dashboard:

```bash
uv run offbeat web --demo --no-open        # API on :8765
cd frontend && npm install && npm run dev  # page on :5173 with live reload, calling that API
npm run build                              # refresh src/offbeat/web/static/ before committing
```

The landing page deploys to Vercel automatically when `main` changes (the Vercel project's root directory is
`site/`). To deploy by hand, run `vercel deploy --prod` from the repo root.

## License

MIT, see [LICENSE](LICENSE). The vendored decoder keeps its own MIT license
([src/offbeat/whoop5/LICENSE](src/offbeat/whoop5/LICENSE)). The bundled DM Sans and Google Sans Code fonts are
under the SIL Open Font License ([frontend/public/fonts/](frontend/public/fonts)).
