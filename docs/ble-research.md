# WHOOP 5.0 / MG BLE Protocol Research Spike (Group B)

> **Scope & Safety:** Pure static analysis of the vendored protocol schema (`src/offbeat/whoop5/whoop5_protocol.json`),
> decoder (`src/offbeat/whoop5/decode.py`), BLE transport (`src/offbeat/ble.py`), and public community reverse-engineering
> documentation (`LeonardSEO/wearable5.0`, `ryanbr/noop`, `b-nnett/goose`, `Johga/Gadgetbridgefork`). **No experimental
> BLE commands were sent to any strap during this spike.**
>
> **Medical Disclaimer:** All items below are engineering feasibility assessments. Nothing in Offbeat is a medical
> device or diagnostic tool; any future ECG, blood pressure trend, or rhythm-irregularity feature must carry explicit
> non-diagnostic warnings and opt-in guards.

---

## Executive Summary

| # | WHOOP Life Feature | Feasibility over BLE | Hardware / Protocol Evidence | Recommended Next Step |
|---|---|---|---|---|
| **15** | **ECG / Heart Screener** (MG only) | **High (MG hardware only)** | Commands `124`/`125`/`139` (Labrador), Device Config `enable_raw_data_w_ecg`, Records **R16** (raw 18-bit ECG + lead I/Q) & **R17** (filtered i16 ECG) already decoded in `decode.py` | Split into opt-in follow-up issue: safe toggle + 30 s capture + strip viewer (explicitly non-diagnostic) |
| **16** | **Blood Pressure Insights (beta)** | **Medium-Low (research only)** | Optical PPG waveforms exist in **R20** (5×50 i32 dual-slot blocks), **R22** (queued channel v9), **R26** (compact 24-delta window, already emitted by default); commands `107`/`108`/`153`. No cuffless single-site PPG BP equation is clinically validated without frequent cuff recalibration | Keep as research-only follow-up; store/inspect existing R26 frames first before enabling R20 |
| **17** | **Haptic Smart Alarm** | **High** | Commands `66` (`SET_ALARM_TIME`), `67` (`GET_ALARM_TIME`), `68` (`RUN_ALARM`), `69` (`DISABLE_ALARM`), `19` (`RUN_HAPTIC_PATTERN_MAVERICK`), `79` (`RUN_HAPTICS_PATTERN`), `122` (`STOP_HAPTICS`); Events `56–60`, `100` | Split into follow-up issue paired with #5 (sleep stages); needs controlled hardware verification of `66`/`69` revision payloads |
| **18** | **Irregular Rhythm Notifications** | **Buildable now (research-only, opt-in)** | Beat-to-beat R-R intervals in milliseconds already stored in `biometrics.rr_ms` (from **R18** historical + packet `40` realtime) | Research-only follow-up using open RR-irregularity indices (e.g. Shannon entropy / RMSSD-to-mean / Poincaré); strictly opt-in and non-diagnostic |
| **19** | **Strength Trainer / Muscular Load** | **Medium (requires R21 / IMU stream)** | 6-axis IMU (100 Hz, 16-bit accel + gyro) available via **R21** (`1244 B`) and packets `51`/`52` (`REALTIME_IMU_DATA_STREAM` / `HISTORICAL_IMU_DATA_STREAM`), toggled by commands `105`/`106`/`154`. Standard R18 only carries scalar `dynamic_accel_g` + 3-axis gravity | Feasible for rep-counting / velocity proxy during user-started strength sessions via packet `51` (`TOGGLE_IMU_MODE`), not passively from R18 alone |

---

## Transport Baseline (`src/offbeat/ble.py`)

WHOOP 5.0 / MG (family **MAVERICK**, Ambiq Apollo4 Blue MCU, Maxim optical AFE, TDK 6-axis IMU) exposes GATT service
`fd4b0001-cce1-4033-93ce-002d5875f58a` with four primary characteristics:

- `fd4b0002` — `TO_STRAP` (Format-1 COMMAND frames, packet type `35`, CRC16-Modbus header + CRC32 body)
- `fd4b0003` — `FROM_STRAP` command responses (packet type `36`)
- `fd4b0004` — `FROM_STRAP` events (packet type `48`)
- `fd4b0005` — `FROM_STRAP` data records (packet types `40`, `43`, `47`, `49`, `51`, `52`)

`src/offbeat/ble.py` currently enforces a strict read-only/sync `ALLOWED_COMMANDS` allow-list:
`{3, 20, 22, 23, 26, 34, 145, 147}` (realtime HR, history sync/ack, battery, data range, hello, clock).
None of the destructive commands (`whoop5_protocol.json` → `commands.destructive`: trim, reboot, firmware load,
certificates, lock) are ever permitted. Every Group B capability that requires toggling a sensor or alarm would need
an explicit, individually audited addition to `ALLOWED_COMMANDS` with hardware-verified request payloads.

---

## Detailed Findings by Item

### 15. ECG / Heart Screener (WHOOP MG only)

**Protocol & Decoder Evidence (`whoop5_protocol.json`, `decode.py`, `tests/synth.py`):**
- **Hardware prerequisite:** Only WHOOP **MG** includes clasp/case ECG electrodes; standard WHOOP 5.0 lacks ECG electrodes.
- **Commands identified (evidence: `apk`, `noop`):**
  - `124`: `TOGGLE_LABRADOR_DATA_GENERATION` ("Labrador" is the firmware codename for the ECG subsystem)
  - `125`: `TOGGLE_LABRADOR_RAW_SAVE`
  - `139`: `TOGGLE_LABRADOR_FILTERED`
  - Device Config key index `6`: `enable_raw_data_w_ecg` (via `SET_DEVICE_CONFIG_VALUE`, cmd `119`)
- **Record formats already decoded in `src/offbeat/whoop5/decode.py` (evidence: `noop`, `corpus`):**
  - **Layout 16 (`ecg_raw`, 1,584 bytes):**
    - Status header (`[21..33]`): `quality`, `state_bits`, `classifier_result`, `classifier_state`, `progress`, `flags4`, `hr_related`, `hr_related_b`, `hrv_related`, `sample_count`.
    - Up to **500 samples** at offset `34`, packed as 3 bytes each: signed 18-bit two's-complement ADC values (`((b0 & 0x03) << 16) | (b1 << 8) | b2`) plus two per-sample flag bits (`flag6`, `flag7`).
    - Lead impedance I/Q arrays (`lead_count` at `1534`, up to 11 `i16` pairs at `1535` and `1557`) for electrode contact detection.
  - **Layout 17 (`ecg_filtered`, 240 bytes):**
    - Same status header as R16, plus up to **100 signed 16-bit filtered ECG samples** at offset `34`. Emitted as packet type `43` (`REALTIME_RAW_DATA`) during live capture or `47` (`HISTORICAL_DATA`) if saved.
- **What is still unknown before implementation:**
  - Exact request argument bytes for commands `124`, `125`, and `139` (not yet listed in `whoop5_protocol.json` `request_bodies`, likely `[0x01, on_u8]` similar to `107`/`108`, but must be verified against `noop` / APK static analysis before ever sending).
  - Exact mapping of `classifier_result` / `classifier_state` enum integers (though Offbeat should NOT rely on or present unverified diagnostic rhythm labels anyway).
  - Exact ADC scale factor (µV/LSB) and sampling rate (typically 250–500 Hz given 100 filtered samples per packet / 500 raw samples per packet).
- **Verdict:** **Feasible on MG straps.** Best split into a dedicated follow-up issue that: (1) confirms cmd `124`/`139` args via APK/noop, (2) captures a 30-second R17 filtered strip to SQLite, (3) renders a clean lead-I waveform strip with HR and explicit *"Not a medical diagnosis / not FDA-cleared"* banner.

---

### 16. Blood Pressure Insights (PPG Waveform & Cuff Calibration)

**Protocol & Decoder Evidence (`whoop5_protocol.json`, `decode.py`):**
- **Optical PPG records already defined & decoded:**
  - **Layout 26 (`compact_optical_window`, 88 bytes, evidence: `noop`):** 24 signed 16-bit cumulative deltas from a `u32` base plus `motion_summary`, `on_wrist_raw`, `acceptance_raw`. Notice in `feature_flags.official_app_values`: `disable_pip_r26_packets = "2"` (off), meaning the strap **already emits R26 frames during normal history sync** (they are currently stored in the `frames` table in `store.py`!).
  - **Layout 20 (`optical_blocks`, 2,140 bytes, evidence: `noop`, `corpus`):** 5 blocks × up to 50 `i32` samples across two optical slots (`slot_a`, `slot_b`) with LED drive, detector, range, and offset metadata. Controlled by commands `107` (`ENABLE_OPTICAL_DATA`, args `[0x01, on]`), `108` (`TOGGLE_OPTICAL_MODE`, args `[0x01, on]`), and `153` (`TOGGLE_PERSISTENT_R20`).
  - **Layout 22 (`queued_channel_record`, 188 bytes, evidence: `noop`):** `v9` inner format carries 49 cumulative deltas per channel. Official app enables `enable_r22_v4_packets = "1"` via `SET_FF_VALUE` (`120`).
- **Physiological & Validation Caveats:**
  - Single-site wrist PPG cannot measure absolute blood pressure directly; published pulse-wave-analysis (PWA) models estimate *relative* changes in systolic/diastolic pressure from PPG morphology (second-derivative APG ratios, reflection index, pulse arrival/width features) calibrated against recent upper-arm oscillometric cuff measurements.
  - Peer-reviewed evaluations (e.g., Mukkamala et al. 2021, *Hypertension* 78:254–264; IEEE 1708a standard) emphasize that single-site PPG BP estimates drift significantly over days/weeks, are confounded by skin temperature, posture, and vasoconstriction, and require frequent cuff recalibration.
- **Verdict:** **Protocol access to raw PPG is feasible (R26 already arrives; R20 can be enabled), but clinical reliability is low.** Do NOT ship an uncalibrated BP number. If pursued in a follow-up issue: (1) decode and inspect stored R26 PPG waveforms first, (2) allow users to log cuff readings, (3) research whether R20/R26 waveform quality supports a strictly labeled *"experimental relative trend only, requires regular cuff calibration, not medical advice"* beta.

---

### 17. Haptic Smart Alarm

**Protocol & Decoder Evidence (`whoop5_protocol.json`):**
- **Alarm & Haptic Commands (evidence: `apk`, `noop`):**
  - `66` (`SET_ALARM_TIME`) — request bodies statically read from app 5.473.0:
    - `rev1`: `[0x01][alarmTime u32][field u16]`
    - `rev4`: `[0x04][strapAlarmId u8][alarmTime u32][field u16][AlarmHapticsPattern (12 bytes: waveformEffect1..8 u8, loopControlForEffects u16, overallWaveformLoopControl u8, alarmDurationInSeconds u8)]`
  - `67` (`GET_ALARM_TIME`) — `[revision u8][, alarmId u8]`
  - `68` (`RUN_ALARM`) — `[revision u8][, strapAlarmId u8]`
  - `69` (`DISABLE_ALARM`) — `[revision u8][, alarmId u8 (0xFF = all)]`
  - `19` (`RUN_HAPTIC_PATTERN_MAVERICK`) — MAVERICK-specific haptic trigger
  - `79` (`RUN_HAPTICS_PATTERN`) — `[patternId u8][numberOfLoops u8][0x00, 0x00, 0x00]`
  - `80` (`GET_ALL_HAPTICS_PATTERN`)
  - `122` (`STOP_HAPTICS`)
- **Firmware Events confirming execution (packet `48`, evidence: `apk`):**
  - `56` `STRAP_DRIVEN_ALARM_SET`, `57` `STRAP_DRIVEN_ALARM_EXECUTED`, `58` `APP_DRIVEN_ALARM_EXECUTED`, `59` `STRAP_DRIVEN_ALARM_DISABLED`, `60` `HAPTICS_FIRED`, `100` `HAPTICS_TERMINATED`.
- **How Smart Wake-in-Light-Sleep would work:**
  1. **Strap-driven fixed alarm:** Mac sends `SET_ALARM_TIME (66)` with a target Unix timestamp (`alarmTime u32`); strap fires autonomously even if the Mac sleeps or disconnects.
  2. **Smart wake window (paired with #5 sleep stages):** Requires the Mac to stay connected over BLE during the wake window (e.g., 30 min before latest wake), stream realtime HR/RR (`TOGGLE_REALTIME_HR`, cmd `3`), detect light sleep / arousal transition, and send `RUN_ALARM (68)` or `RUN_HAPTICS_PATTERN (79)` — with a fallback strap-driven alarm set via `66` at the end of the window in case BLE drops!
- **Verdict:** **Highly feasible.** Split into a follow-up issue: start with read-only `GET_ALARM_TIME (67)` + safe `RUN_HAPTICS_PATTERN (79)` test on a real strap, then wire `SET_ALARM_TIME (66)` / `DISABLE_ALARM (69)` and integrate with #5's sleep-stage classifier.

---

### 18. Irregular Rhythm Notifications (from R-R Intervals)

**Protocol & Data Evidence (`store.py`, `whoop5_protocol.json`):**
- **No new BLE commands needed:** R18 historical records already capture beat-to-beat R-R intervals in **milliseconds** (`rr_offset = 24`, up to 4 beats/second, verified beat-for-beat against standard `0x2A37` in `whoop5_protocol.json`), persisted in `biometrics.rr_ms`.
- **Algorithmic Feasibility:**
  - Published open screening metrics on wearable R-R series (e.g., Dash et al. 2009 *Ann Biomed Eng* 37:1701–1709 combining RMSSD, turning point ratio, and Shannon entropy; McManus et al. 2013 *Heart Rhythm* 10:315–319) can flag sustained non-periodic R-R irregularity during stillness/sleep (`band_state in ("SLEEP", "STILL")` and `dyn_accel_g < 0.05` to suppress motion artifacts).
  - High false-positive risk from ectopic beats (PACs/PVCs), PPG motion, and missed beats — requires multi-window confirmation (e.g. ≥ 5 of 6 consecutive 2-minute quiet windows exceeding threshold).
- **Verdict:** **Buildable now without BLE changes, strictly as an opt-in research feature.** Because rhythm notifications touch clinical territory (AFib screening is regulated as SaMD), keep it strictly opt-in, disabled by default, framed purely as *"high beat-to-beat irregularity observed in quiet periods (research metric, NOT a medical or arrhythmia diagnosis)"*, and tracked in a dedicated follow-up issue.

---

### 19. Strength Trainer / Muscular Load (6-Axis IMU)

**Protocol & Decoder Evidence (`whoop5_protocol.json`, `decode.py`):**
- **What standard R18 already gives us:**
  - Scalar `dynamic_accel_g` (`f32` at offset `41`), 3-axis gravity vector `gravity_x/y/z_g` (`f32` at `45`, `49`, `53`), `step_counter`, `cadence_raw`, and `activity_class` (`0=still, 1=walk, 2=run`) at **1 Hz**.
  - 1 Hz scalar dynamic acceleration is enough to detect movement vs stillness and rough workout periods (implemented in `fitness.py`), **not** enough to resolve individual weightlifting reps, concentric velocity, or muscular tension.
- **What the strap supports when enabled (evidence: `apk`, `noop`):**
  - **Layout 21 (`imu_six_axis`, 1,244 bytes):** Up to 100 samples/packet of 3-axis accelerometer (`i16`, candidate scale `0.000244140625 g/LSB` = ±8g range) + 3-axis gyroscope (`i16`, candidate scale `0.06103515625 dps/LSB` = ±2000 dps range) at **~100 Hz**!
  - **Packets `51` (`REALTIME_IMU_DATA_STREAM`) and `52` (`HISTORICAL_IMU_DATA_STREAM`):** Already decoded in `decode.py:_imu_stream()`.
  - **Commands:** `106` (`TOGGLE_IMU_MODE`), `105` (`TOGGLE_IMU_MODE_HISTORICAL`), `154` (`TOGGLE_PERSISTENT_R21`).
- **Feasibility & Tradeoffs:**
  - Enabling persistent R21 (`154`) 24/7 would increase strap flash usage and BLE sync time dramatically (~1,244 bytes/sec vs 124 bytes/sec for R18 — 10× bandwidth).
  - Instead, a **session-scoped Strength Mode** (user starts a workout in Offbeat → Mac sends `TOGGLE_IMU_MODE (106)` on → records 100 Hz 6-axis IMU via packet `51` → turns off when done) is practical and mirrors how WHOOP's Strength Trainer requires starting a strength session.
  - From 100 Hz accel+gyro + user-entered exercise/load/sets, Offbeat could compute rep counts (peak/zero-crossing detection on principal axis), concentric peak/mean velocity (barbell/wrist velocity integration over rep window), and a transparent volume-load + intensity score (combining cardio HR strain with mechanical tonnage).
- **Verdict:** **Feasible for user-initiated sessions via `TOGGLE_IMU_MODE (106)` + packet `51`.** Split into a follow-up issue once command `106` args and `candidate_scale` (`±8g`, `±2000 dps`, `100 Hz`) are confirmed on hardware.

---

## Summary of Recommended Follow-Up Issues

1. **Haptic Smart Alarm (cmds `66`/`67`/`68`/`69`/`79`)** — highest practical user value, pairs directly with #5 sleep stages.
2. **MG ECG 30 s Strip Capture (cmds `124`/`139`, R17/R16)** — decoder already exists; needs MG command args confirmation + non-diagnostic strip viewer.
3. **Session-Scoped Strength Trainer (cmd `106`, packet `51` 100 Hz IMU)** — decoder already exists; needs hardware scale validation + rep/velocity estimator.
4. **Opt-In RR-Interval Irregularity Research Panel** — zero BLE changes required; needs careful non-diagnostic UX and synthetic arrhythmia/ectopic testing.
5. **Raw PPG Inspection (R26 / R20)** — start by decoding already-captured R26 frames in `frames` table before considering any cuff-calibrated BP trend research.
