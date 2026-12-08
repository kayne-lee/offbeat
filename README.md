# offbeat

**Website:** [offbeat-teal.vercel.app](https://offbeat-teal.vercel.app/)

Keep using your **WHOOP 5.0 / MG** strap after the membership ends. offbeat syncs the strap to your Mac over
Bluetooth, stores everything in a local SQLite database, and works out sleep, HRV, resting heart rate, recovery
and strain on your machine. No account, no subscription, no cloud. It can also hand your data to a local Hugging
Face model for a written summary.

> [!IMPORTANT]
> Unofficial and not affiliated with WHOOP, Inc. Not a medical device. The scores are estimates, not WHOOP's.
> Read [DISCLAIMER.md](DISCLAIMER.md). Status: **alpha**. The protocol layer is tested against synthetic frames;
> please report how it behaves with your strap and firmware version.

## Install

Requires macOS, Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/kayne-lee/offbeat
cd offbeat
uv sync                 # add --extra ml for the Hugging Face summary
```

The first time you connect, macOS asks for Bluetooth permission for your terminal app. Allow it
(System Settings → Privacy & Security → Bluetooth).

## Use

The strap talks to one device at a time. **Turn off Bluetooth on your phone** (or quit the WHOOP app and NOOP)
before running these commands.

```bash
uv run offbeat status       # battery, firmware, hours of unsynced data
uv run offbeat sync         # download history from the strap
uv run offbeat report       # last 7 days
uv run offbeat live         # live heart rate
uv run offbeat export       # daily.csv + seconds.csv for your own analysis
uv run offbeat summarize    # written summary from a local Hugging Face model (needs --extra ml)
uv run offbeat web          # dashboard in your browser (add --demo to preview with made-up data)
uv run offbeat import my_whoop_data_2026_12_08.zip   # bring in the export WHOOP emailed you
```

`offbeat import` loads the data export you can request from WHOOP (a year of WHOOP's own recovery, HRV, resting
HR, sleep and strain, plus sleeps, workouts and journal answers). Nights the strap didn't record show those
scores, marked as coming from WHOOP, and they seed your recovery baseline. Importing again is safe.

`offbeat web` serves the dashboard from your Mac at `http://127.0.0.1:8765/`: today's scores and heart rate,
trends against your own average, and every night in a list you can filter by recovery. It has a **Sync strap** button, so you don't
need the terminal day to day. It listens on this Mac only, bundles its fonts, and makes no requests to the internet.

Example `report` output (illustrative numbers):

```
      date  sleep   wake  slept  sleep%     HRV    RHR  recov  strain   steps  skin°C   SpO2
2026-12-07  23:41  07:12   6.98      81    61.2   51.0     64    11.8    9420   33.91     96
```

The strap holds about three weeks of data, so syncing once a day (or even once a week) loses nothing.
The database lives at `~/Library/Application Support/offbeat/offbeat.db` (change it with `--db` or
`OFFBEAT_DB`).

## What you get

| Metric | How it is computed |
|---|---|
| Sleep / wake time, hours asleep | The strap's own SLEEP band state, longest period ending that day |
| HRV | RMSSD of the strap's R-R intervals in 5-minute windows across sleep (median), with artifact filtering |
| Resting HR | Lowest 5-minute mean heart rate during sleep |
| Skin temperature, SpO₂ | Medians during sleep (SpO₂ is experimental) |
| Sleep need, sleep performance | 8 h baseline plus strain-driven need; performance formula from wearable5.0 |
| Recovery | HRV against your own baseline, sleep performance and resting HR (wearable5.0's model). Needs ~a week of nights |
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

1. Connects to the strap's Bluetooth service and sends `GET_HELLO`.
2. Requests stored history. The strap sends it in chunks, each ending with a token.
3. Each chunk is written to SQLite **before** offbeat acknowledges the token, because the strap deletes what
   is acknowledged. An interrupted sync loses nothing: unacknowledged data is sent again next time.
4. Only read and acknowledge commands can be sent. Every command the protocol marks as destructive is blocked in
   code (`ALLOWED_COMMANDS` in [`ble.py`](src/offbeat/ble.py)).

The protocol decoder in [`src/offbeat/whoop5`](src/offbeat/whoop5) is vendored unchanged from
[LeonardSEO/wearable5.0](https://github.com/LeonardSEO/wearable5.0) (MIT). Credit also to
[b-nnett/goose](https://github.com/b-nnett/goose) and [ryanbr/noop](https://github.com/ryanbr/noop), whose
reverse-engineering work that library builds on.

## Caveats

- If the WHOOP app (or NOOP) syncs the strap first, that data is gone from the strap before offbeat sees it.
- Firmware updates could change the protocol. Without a membership the official app is unlikely to update the
  strap, but don't pair it with the official app if offbeat is working for you.
- Live heart rate uses an unverified toggle command; it may not work on every firmware.
- WHOOP 4.0 straps use a different protocol and are not supported.

## Development

```bash
uv sync
uv run pytest
```

The dashboard is a React + TypeScript app built with Vite, in [`frontend/`](frontend). Its build is committed to
`src/offbeat/web/static/`, so `offbeat web` needs no Node. To work on it:

```bash
uv run offbeat web --demo --no-open      # API on :8765
cd frontend && npm install && npm run dev  # page on :5173 with live reload, calling that API
npm run build                            # refresh src/offbeat/web/static/ before committing
```

## License

MIT, see [LICENSE](LICENSE). The vendored decoder keeps its own MIT license
([src/offbeat/whoop5/LICENSE](src/offbeat/whoop5/LICENSE)).

The landing page in [`site/`](site) is plain static HTML, deployed to Vercel with `cd site && vercel deploy --prod`.
