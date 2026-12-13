# Offbeat

[![CI](https://github.com/kayne-lee/offbeat/actions/workflows/ci.yml/badge.svg)](https://github.com/kayne-lee/offbeat/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/offbeat.svg)](https://pypi.org/project/offbeat/)
[![npm](https://img.shields.io/npm/v/getoffbeat.svg)](https://www.npmjs.com/package/getoffbeat)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](pyproject.toml)
[![macOS](https://img.shields.io/badge/platform-macOS-lightgrey.svg)](#compatibility)

**Website:** [getoffbeat.vercel.app](https://getoffbeat.vercel.app/) · **Live demo:** [getoffbeat.vercel.app/demo](https://getoffbeat.vercel.app/demo/) · **Community:** [GitHub Discussions](https://github.com/kayne-lee/offbeat/discussions)

Keep using your **WHOOP 5.0 / MG** strap after the membership ends. Offbeat syncs the strap to your Mac over
Bluetooth, stores everything in a local SQLite database, and works out sleep, sleep stages, HRV, resting heart rate,
recovery, strain, VO₂ max, Offbeat Age, stress, and habit impact on your machine. No account, no subscription, no
cloud. You can bring in the history WHOOP lets you export, browse it all in a local dashboard, connect an AI agent
over MCP, or hand it to a local Hugging Face model for a written summary.

<picture>
  <source srcset="site/assets/dashboard-dark.webp" media="(prefers-color-scheme: dark)">
  <img src="site/assets/dashboard-light.webp" alt="The Offbeat dashboard showing recovery, strain, sleep, HRV and a day of heart rate (demo data)">
</picture>

> [!IMPORTANT]
> Unofficial and not affiliated with WHOOP, Inc. Not a medical device. The scores are estimates, not WHOOP's.
> Read [DISCLAIMER.md](DISCLAIMER.md). Status: **alpha**. Questions, ideas, or strap/firmware reports? Join
> [GitHub Discussions](https://github.com/kayne-lee/offbeat/discussions) (or open an
> [issue](https://github.com/kayne-lee/offbeat/issues) for bugs).

## Install

Requires macOS, Python 3.10+ and [uv](https://docs.astral.sh/uv/).

Preview the dashboard with zero install in your browser at **[getoffbeat.vercel.app/demo](https://getoffbeat.vercel.app/demo/)**, or run it locally in one command:

```bash
uvx offbeat web --demo       # via uv (Python)
npx getoffbeat web --demo    # via npm launcher
```

Install the `offbeat` CLI globally:

```bash
uv tool install offbeat
offbeat doctor
```

Or clone the repo (for development, local AI agents, or optional extras):

```bash
git clone https://github.com/kayne-lee/offbeat
cd offbeat
uv sync                 # add --extra ml for the Hugging Face summary, or --extra mcp for MCP
```

The first time you connect, macOS asks for Bluetooth permission for your terminal app. Allow it
(System Settings → Privacy & Security → Bluetooth).

Prefer a native macOS menu bar & desktop app (macOS 14+, SwiftUI)? See [macos/README.md](macos/README.md) to build, run, or package `Offbeat-macOS.dmg`.

## Pair the strap

The strap shares data only with a device it is paired with, and it talks to one device at a time.

1. **Free it from your phone.** Turn off Bluetooth on the phone, or quit the WHOOP app (and NOOP). Deleting the
   app isn't enough on its own: the strap still remembers the phone.
2. **Put it in pairing mode.** Take the strap off, wait for the green lights underneath to go out, and put it on
   its charger. It's ready when it flashes **blue**. If it doesn't, tap the top of the strap a few times.
3. **While it flashes blue, run `offbeat status`.** macOS pairs in the background without showing a
   prompt; Offbeat retries for 45 seconds while that happens. When it works you'll see the battery level,
   firmware and hours of unsynced data.

If the strap never flashes blue, open the WHOOP app once, unpair the strap there (usually under Device Settings → Advanced),
and try again. If System Settings → Bluetooth lists the strap but it won't connect, choose **Forget This Device**
and repeat step 2.

## Use

```bash
offbeat status       # battery, firmware, hours of unsynced data
offbeat sync         # download history from the strap
offbeat report       # last 7 days in the terminal (--period weekly|monthly for rollups)
offbeat web          # dashboard in your browser (--demo previews it with made-up data)
offbeat life         # Health Monitor, VO2 max, Offbeat Age, Stress, Sleep Coach, HR zones & calories
offbeat profile      # local age/sex/height/weight/wake-time profile for Life metrics
offbeat workouts     # auto-detected & imported workouts (--set-label ID LABEL to rename)
offbeat journal      # log habits (yes/no) and estimate next-day impact with 95% CIs
offbeat cycle status # opt-in menstrual cycle & skin-temp shift insights
offbeat import my_whoop_data_YYYY_MM_DD.zip   # bring in the export WHOOP emailed you
offbeat calibrate    # tune recovery to your imported WHOOP export
offbeat live         # live heart rate
offbeat alarm show   # haptic smart alarm over BLE (`alarm set 07:00`, `alarm off`)
offbeat export       # daily.csv + seconds.csv (`--format tcx` or `--format apple-health-json`)
offbeat summarize    # written summary from a local Hugging Face model (install with `uv tool install 'offbeat[ml]'`)
```

*(If running from a cloned repo instead of `uv tool install offbeat`, prefix commands with `uv run`.)*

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

### Personal recovery model

The default recovery formula comes from [wearable5.0](https://github.com/LeonardSEO/wearable5.0), which fitted
one logistic curve to one person's data. If you have imported your WHOOP export (`offbeat import`), you can refit
that model to your own history:

```bash
offbeat calibrate
```

- **How it fits:** Recovery is modeled on the same logistic scale (`100 / (1 + exp(-z))`) from three relative
  inputs: `log(HRV / your baseline)`, `resting HR - your baseline`, and `sleep performance - your mean`. Each
  day's baselines come only from up to 30 earlier days (no look-ahead). Fitting uses pure-Python iteratively
  reweighted least squares (IRLS) with a ridge penalty pulling toward the wearable5.0 coefficients, so small
  histories stay close to the default while longer histories adapt to your own sensitivity.
- **Validation and fallback:** `calibrate` trains on the earlier ~80% of complete imported days and checks error
  (MAE) and correlation against the default formula on the held-back last ~20%. The personal model is saved as
  active only when you have at least 21 complete days and it beats the default on those held-back days;
  otherwise Offbeat keeps the default formula active.
- **Strap vs WHOOP measurements:** The strap's resting HR reads ~4.6 bpm below WHOOP's (`STRAP_RHR_OFFSET`), so
  strap resting HR is shifted onto WHOOP's scale before scoring (and before updating the rolling baseline, which
  avoids a step change when transitioning from an export to the strap). If you also have at least 5 nights
  recorded by both the strap and your WHOOP export, `calibrate` estimates both the resting HR offset and the
  HRV scale factor from that overlap; without overlapping nights, the resting HR offset uses the published
  single-wearer value and any HRV or sleep-performance shift between WHOOP and the strap remains unverified
  until the baseline window fills with strap nights.
- **Tracking:** Each computed day carries a `recovery_model` field (`"personal"`, `"default"`, or `"whoop"`), and
  `GET /api/recovery-model` exposes the fitted status and validation numbers.

## Your normal

`offbeat report` marks values that are unusual **for you**. These are observations about your own data, not a
medical diagnosis, and nothing here has been checked against records of real illness.

```
      date  sleep   wake  slept  sleep%     HRV    RHR  recov  strain   steps  skin°C   SpO2    from
2026-12-06  23:27  06:42   6.68     84    54.2   54.9     61     7.3    6247   33.98     96   strap
2026-12-07  02:40↑ 05:17   6.02     71    46.6   62.0↑    26     9.0    6917   34.99↑    97   strap  !
```

(Illustrative numbers.) `↑` and `↓` mean higher or lower than your normal (for sleep start, later or earlier).
`!` marks a **body strain** day, explained under the table.

**How it works**

- Your normal for a metric is the **median of the previous 28 days**. The day being judged, and anything after
  it, is never included. Nothing is marked until 14 of those days have a value.
- The usual spread around it is the **MAD** (median absolute deviation, times 1.4826), which a few odd nights
  barely move ([Leys et al. 2013](https://doi.org/10.1016/j.jesp.2013.03.013)). Each metric has a minimum spread,
  so a very steady stretch doesn't turn a tiny change into an alarm.
- A value is **unusual** when it is at least 2 spreads from your normal. Even purely random noise gets about
  1 value in 13 marked (measured on synthetic data), so one arrow on its own means little.
- Metrics: HRV (compared on a log scale), resting heart rate, skin temperature, SpO₂, sleep duration, sleep start
  (around the clock, so 23:50 and 00:10 are 20 minutes apart), strain, steps, and respiratory rate (imported
  days only). Strain and steps are skipped for today and for strap days with under 18 hours of data.
- **Strap and WHOOP days are never mixed.** A day is compared only with earlier days from the same source,
  because the two measure differently (WHOOP's resting heart rate reads about 4–5 bpm higher). So after you
  switch from an imported history to the strap, markers start again once the strap has 14 days.

**Body strain** means that on the same night your skin temperature was raised and, with it, your resting heart
rate was raised or your HRV lowered (each by at least 1.5 spreads). Wearable studies of infection report these
changes: heart rate up and HRV down ([Natarajan et al. 2020](https://doi.org/10.1038/s41746-020-00363-7)),
resting heart rate up before symptoms ([Mishra et al. 2020](https://doi.org/10.1038/s41551-020-00640-6)),
skin temperature up with fever ([Smarr et al. 2020](https://doi.org/10.1038/s41598-020-78355-6)), and better
detection when temperature is included ([Mason et al. 2022](https://doi.org/10.1038/s41598-022-07314-0)). Alcohol,
stress and travel can set off the same kind of alert
([Alavi et al. 2022](https://doi.org/10.1038/s41591-021-01593-2)). The thresholds are Offbeat's own simple
choices, not those studies' algorithms.

The same numbers are served as JSON by `offbeat web` at `/api/normals?days=14` (value, baseline, difference, z
score and flags for each day) and surfaced in the dashboard.

## Use it with an AI agent

Open the cloned folder in Claude Code, Codex, Gemini CLI, Cursor, Aider or another coding agent and say "set this up
and sync my strap". [AGENTS.md](AGENTS.md) tells it how. You still do the physical pairing steps above.

```bash
offbeat doctor          # what's ready, what isn't, and how to fix it
offbeat report --json   # also: status, sync, import, doctor, life (schema: docs/json.md)
```

To let an agent answer "how did I sleep this week?" or "why was my recovery low?" from your database, connect
Offbeat's [MCP](https://modelcontextprotocol.io) server. In Claude Code:

```bash
claude mcp add offbeat -- uvx --from 'offbeat[mcp]' offbeat mcp
```

Other MCP clients take the same command; see [AGENTS.md](AGENTS.md#connect-the-mcp-server). Its tools read your
days, query the database, import an export and sync the strap.

> [!NOTE]
> Offbeat uploads nothing, but whatever an agent reads (through these tools or the terminal) is sent to that agent's
> model provider. Connect one only if you're comfortable with that, or use a local model.

## What you get

| Metric | How it is computed |
|---|---|
| Sleep / wake time, hours asleep | The strap's own SLEEP band state, longest period ending that day |
| HRV | RMSSD of the strap's R-R intervals in 5-minute windows across sleep (median), with artifact filtering |
| Resting HR | Lowest 5-minute mean heart rate during sleep |
| Skin temperature, SpO₂ | Medians during sleep (SpO₂ is experimental) |
| Sleep need, sleep performance | 8 h baseline plus strain-driven need; performance formula from wearable5.0 |
| Recovery | HRV against your own baseline, sleep performance and resting HR (wearable5.0's model). Needs about a week of nights, or an imported export |
| Strain | Exponentially weighted minutes above 94 bpm (wearable5.0's model). Reads low on weight-training days |
| Steps, max HR | From the per-second records |
| Sleep stages (wake, light, deep, REM) | 30-second hypnogram from R-R heart rate, dynamic acceleration and time since sleep onset; personalised to your WHOOP sleep history when available |
| Health Monitor | 5 vitals (HRV, resting HR, skin temp, SpO₂, respiratory rate) checked against your rolling 28-day normal |
| VO₂ max & Offbeat Age | Non-exercise VO₂ max estimate (Uth 2004 / Tanaka 2001) + transparent biological-age offset and Pace of Aging from published mortality hazard ratios |
| Stress Monitor & Strain Coach | Intraday 0–3 physiological stress (HR/HRV vs baseline, excluding physical activity) and daily strain target from recovery |
| HR Zones, Calories & Workouts | Karvonen/HRmax 5-zone minutes, Mifflin–St Jeor BMR + Keytel HR active calories, and auto-detected strap workouts |
| Sleep Coach & Habit Journal | Rolling sleep debt, bedtime planner (peak / perform / get by), and OLS habit-impact regression with 95% confidence intervals |
| Reports & Cycle Insights | Weekly/monthly rollups (`report --period`) and opt-in cycle phase & skin-temperature shift tracking (`cycle`) |

<picture>
  <source srcset="site/assets/life-dark.webp" media="(prefers-color-scheme: dark)">
  <img src="site/assets/life-light.webp" alt="Offbeat Life showing Health Monitor, VO2 max, Offbeat Age, Stress Monitor, Sleep Coach and Habit Journal (demo data)">
</picture>

WHOOP computes its official scores on its servers, so nobody outside WHOOP has the exact formulas. The
[wearable5.0](https://github.com/LeonardSEO/wearable5.0) project fitted these against WHOOP's own numbers for one
wearer; expect them to be close, not identical.

Every raw frame from the strap is also kept (`frames` table), including optical (PPG), accelerometer and
gyroscope records, so you can recompute anything later.

### Sleep stages

For strap nights that include both beat-to-beat R-R intervals and dynamic acceleration (`dyn_accel_g`), Offbeat
estimates 30-second sleep stages (`wake`, `light`, `deep`, `rem`), populates nightly totals (`wake_min`,
`light_min`, `deep_min`, `rem_min`) on each day, and exposes the per-epoch hypnogram at
`GET /api/stages?date=YYYY-MM-DD`. Nights without R-R or motion data gracefully omit stage estimates.

- **Method & citation.** Features and architecture follow
  [Walch et al. (2019)](https://doi.org/10.1093/sleep/zsz180), *Sleep stage prediction with raw acceleration and
  photoplethysmography heart rate data derived from a consumer wearable device*, *SLEEP*, 42(12), zsz180.
  Per-epoch features combine within-night normalised heart rate and Difference-of-Gaussians heart-rate variability
  (derived from artifact-filtered R-R intervals), stillness-floor-subtracted Gaussian-smoothed dynamic acceleration,
  and time-since-onset homeostatic/circadian proxies. A compact 3-member MLP ensemble `(32, 16)` followed by a
  4-state forward-backward HMM runs in pure Python (~0.1 s per night) from the shipped 45 KB
  [`src/offbeat/models/sleep_stages.json`](src/offbeat/models/sleep_stages.json) with no extra runtime
  dependencies.
- **Training data & licence.** Trained offline by [`tools/train_sleep_stages.py`](tools/train_sleep_stages.py)
  (`uv sync --extra train && uv run python tools/train_sleep_stages.py`), which downloads the open-access PhysioNet
  dataset on demand (never committed to the repo). Contains information from
  [Motion and heart rate from a wrist-worn wearable and labeled sleep from polysomnography](https://physionet.org/content/sleep-accel/1.0.0/)
  (Walch, 2019, v1.0.0, DOI `10.13026/hmhs-py35`), which is made available under the
  [ODC Attribution License (ODC-By v1.0)](https://opendatacommons.org/licenses/by/1-0/). See
  [`src/offbeat/models/SLEEP_STAGES_LICENSE.md`](src/offbeat/models/SLEEP_STAGES_LICENSE.md) for full licence notes.
- **Evaluation (31-subject Leave-One-Subject-Out cross-validation, 26,766 PSG epochs).** Every model, scaler and
  HMM transition matrix is fitted strictly on the 30 training subjects and scored on the held-out subject: the shipped
  3×MLP `(32, 16)` + HMM achieves **68.7% accuracy** *(median 69.9%)*, **Cohen's κ = 0.477**, and **Macro-F1 = 0.617**
  (vs. 55.2% / κ = 0.000 majority-class baseline).

  <details>
  <summary>Detailed 31-subject LOSO cross-validation tables &amp; confusion matrix</summary>

  | Model | Accuracy | Cohen's κ | Macro-F1 |
  |---|---:|---:|---:|
  | Majority-class baseline (always `light`) | 55.2% | 0.000 | 0.178 |
  | Raw 3×MLP `(32, 16)` | 67.9% | 0.450 | 0.608 |
  | **3×MLP `(32, 16)` + HMM (shipped default)** | **68.7%** *(median 69.9%)* | **0.477** *(median 0.477)* | **0.617** |

  Per-stage performance of the shipped default model (31-subject LOSO CV):

  | Stage | One-vs-rest acc | Precision | Recall | F1 | True % | Predicted % | Epochs |
  |---|---:|---:|---:|---:|---:|---:|---:|
  | Wake | 93.0% | 71.6% | 37.4% | 0.491 | 9.1% | 4.7% | 2,427 |
  | Light (N1+N2) | 71.3% | 72.1% | 78.2% | 0.750 | 55.2% | 59.8% | 14,771 |
  | Deep (N3+N4) | 88.2% | 57.2% | 57.4% | 0.573 | 13.8% | 13.8% | 3,685 |
  | REM | 84.9% | 65.9% | 64.8% | 0.654 | 22.0% | 21.6% | 5,883 |

  Confusion matrix (rows = PSG truth, columns = predicted):

  | True \ Pred | Wake | Light | Deep | REM |
  |---|---:|---:|---:|---:|
  | **Wake** | 907 | 1,136 | 91 | 293 |
  | **Light** | 302 | 11,549 | 1,371 | 1,549 |
  | **Deep** | 7 | 1,433 | 2,115 | 130 |
  | **REM** | 50 | 1,900 | 120 | 3,813 |

  </details>

- **Personalisation.** When you have at least 7 imported non-nap nights from `offbeat import`, Offbeat computes your
  empirical stage proportions (shrunk toward the population prior with a 10-night pseudo-count) and adjusts the
  per-epoch posteriors via Bayes class-prior adjustment (Saerens et al., 2002). Because WHOOP exports contain only
  nightly stage totals and no per-epoch polysomnography labels, individual nights cannot be epoch-validated this
  way — only long-run nightly stage proportions are aligned to your own history. With fewer than 7 nights, Offbeat
  falls back to the population defaults.
- **Limits.** The model was trained on 31 Apple Watch + in-lab PSG recordings and transferred to WHOOP 5.0 1 Hz
  biometrics (we subtract each night's 10th-percentile acceleration floor and resample R-R HR to a matching 5-second
  grid, but cross-device and cohort differences remain). Wrist PPG and motion cannot measure brain waves (EEG) or
  eye movements (EOG): Cohen's κ ≈ 0.48 is typical of open wrist-only methods and well below clinical PSG
  inter-rater agreement (~0.80). Lying still while awake is often scored as light sleep (wake recall 37.4%). Not a
  medical device.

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

## Compatibility

| Target | Status | Notes |
|---|---|---|
| **WHOOP 5.0 / MG** | Supported (alpha) | Tested over Bluetooth on macOS; please open a compatibility report with your firmware version |
| **WHOOP 4.0** | Not supported | Uses a different Bluetooth protocol |
| **macOS (Apple Silicon & Intel)** | Supported | CoreBluetooth via `bleak`; tested on Python 3.10–3.13 |
| **Linux / Windows** | Experimental | BlueZ (Linux / Raspberry Pi) & WinRT (Windows); OS-aware DB paths & pairing errors — see [docs/linux-windows-ble.md](docs/linux-windows-ble.md) |

## FAQ

- **Does it work with WHOOP 4.0?** No — WHOOP 4.0 uses a different BLE protocol. Offbeat targets WHOOP 5.0 / MG.
- **Can I use Offbeat alongside the official WHOOP app?** Not simultaneously. The strap talks to one paired device at a time and deletes history once acknowledged, so whichever app syncs first gets the data.
- **Will using Offbeat affect my WHOOP account?** Offbeat never talks to WHOOP's servers, never sends credentials, and only sends read and acknowledge commands over local Bluetooth to hardware you own. See [DISCLAIMER.md](DISCLAIMER.md).
- **Does it work on Linux or Windows?** Experimental support is available via BlueZ on Linux/Raspberry Pi and WinRT on Windows — see [docs/linux-windows-ble.md](docs/linux-windows-ble.md). macOS remains the primary verified platform.
- **Can I export to Strava, Garmin, Intervals.icu, or Apple Health?** Yes: `offbeat export --format tcx` writes standard TCX v2 XML workouts with 1 Hz HR, and `offbeat export --format apple-health-json` pairs with an Apple Shortcuts recipe ([docs/apple-health-shortcut.md](docs/apple-health-shortcut.md)).
- **What happens to data on the strap when I sync?** Offbeat writes each chunk to SQLite *before* acknowledging it, and the strap frees that chunk once acknowledged. Always sync into your real database, never a throwaway `/tmp` file.

## Roadmap

Open hardware and product work is tracked in [GitHub Issues](https://github.com/kayne-lee/offbeat/issues) and [docs/ble-research.md](docs/ble-research.md), including:

- **Reliability & dashboard polish:** SQLite WAL/migrations & `/api/life` caching ([#33](https://github.com/kayne-lee/offbeat/issues/33)), BLE timeout/disconnect hardening ([#34](https://github.com/kayne-lee/offbeat/issues/34)), responsive nav + dark/light theme toggle ([#35](https://github.com/kayne-lee/offbeat/issues/35)), and `LifeHub` interactive charts + shareable daily card ([#36](https://github.com/kayne-lee/offbeat/issues/36)).
- **Daily-driver comfort:** macOS `launchd` background auto-sync & SQLite backups ([#38](https://github.com/kayne-lee/offbeat/issues/38)), plus expanded MCP tools for Offbeat Life ([#37](https://github.com/kayne-lee/offbeat/issues/37)).
- **Hardware & ecosystem:** Haptic smart alarm (`SET_ALARM_TIME`), MG ECG strip capture, Linux/Windows BLE support, and TCX / Apple Health exports ([#39](https://github.com/kayne-lee/offbeat/issues/39)).

## Caveats

- If the WHOOP app (or NOOP) syncs the strap first, that data is gone from the strap before Offbeat sees it.
- Firmware updates could change the protocol. Without a membership the official app is unlikely to update the
  strap, but don't pair it with the official app if Offbeat is working for you.
- Live heart rate uses an unverified toggle command; it may not work on every firmware.
- WHOOP 4.0 straps use a different protocol and are not supported.

## Development

```bash
uv sync
uv run pytest                  # add --extra mcp to include the MCP server's tests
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
([src/offbeat/whoop5/LICENSE](src/offbeat/whoop5/LICENSE)). The shipped sleep-stage model weights are derived from
the PhysioNet `sleep-accel` dataset under ODC-By v1.0
([src/offbeat/models/SLEEP_STAGES_LICENSE.md](src/offbeat/models/SLEEP_STAGES_LICENSE.md)). The bundled DM Sans and
Google Sans Code fonts are under the SIL Open Font License ([frontend/public/fonts/](frontend/public/fonts)).
