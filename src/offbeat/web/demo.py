"""Made-up numbers for `offbeat web --demo`, so the dashboard can be previewed before the first sync.

Nothing here comes from a strap or a person; it is generated from a fixed seed."""
from __future__ import annotations

import datetime as dt
import math
import random

from ..metrics import Day


def days(n: int, today: dt.date | None = None) -> list[Day]:
    today = today or dt.date.today()
    out = []
    for i in range(n - 1, -1, -1):
        d = today - dt.timedelta(days=i)
        r = random.Random(d.toordinal())
        wave = math.sin(d.toordinal() / 4.3)
        asleep = round(max(4.8, min(9.2, 7.2 + 0.7 * wave + r.gauss(0, 0.5))), 2)
        hrv = round(max(28.0, 58 + 9 * wave + r.gauss(0, 6)), 1)
        rhr = round(max(44.0, 52 - 2.5 * wave + r.gauss(0, 1.5)), 1)
        strain = round(max(3.0, min(19.5, 11 + 3.5 * math.sin(d.toordinal() / 2.1) + r.gauss(0, 2))), 1)
        need = round(8 + max(0.0, strain - 10) * 0.08, 2)
        perf = round(max(40.0, min(100.0, 100 * asleep / need - r.uniform(0, 6))), 0)
        recovery = round(max(5.0, min(99.0, 50 + 2.2 * (hrv - 55) - 1.8 * (rhr - 52) + 0.3 * (perf - 85))), 0)
        start_min = 23 * 60 + 15 + r.randint(-50, 70)
        end_min = (start_min + int(asleep * 60 / 0.92)) % (24 * 60)
        out.append(Day(
            date=d.isoformat(),
            sleep_start=f"{start_min // 60 % 24:02d}:{start_min % 60:02d}",
            sleep_end=f"{end_min // 60:02d}:{end_min % 60:02d}",
            asleep_h=asleep, hrv_ms=hrv, resting_hr=rhr,
            skin_temp_c=round(33.9 + r.gauss(0, 0.15), 2), spo2_pct=float(r.choice([95, 96, 96, 97, 97, 98])),
            sleep_need_h=need, sleep_perf=perf, recovery=recovery, strain=strain,
            steps=int(max(1500, 8500 + 2500 * wave + r.gauss(0, 1800))), max_hr=int(150 + strain * 2 + r.randint(-6, 6)),
            coverage_h=round(23.2 + r.uniform(0, 0.8), 1), source="strap",
        ))
    return out


def minutes(date: str) -> list[dict]:
    """Per-minute heart rate and band state from 20:00 the evening before to midnight."""
    d = dt.date.fromisoformat(date)
    day = next((x for x in days(1, d)), None)
    r = random.Random(d.toordinal() * 7)
    start = dt.datetime.combine(d - dt.timedelta(days=1), dt.time(20))
    sh, sm = map(int, day.sleep_start.split(":"))
    eh, em = map(int, day.sleep_end.split(":"))
    sleep_a = dt.datetime.combine(d - dt.timedelta(days=1) if sh >= 12 else d, dt.time(sh, sm))
    sleep_b = dt.datetime.combine(d, dt.time(eh, em))
    workout = dt.datetime.combine(d, dt.time(17, 30))
    out, hr = [], 70.0
    for m in range(28 * 60):
        t = start + dt.timedelta(minutes=m)
        asleep = sleep_a <= t < sleep_b
        if asleep:
            depth = math.sin(math.pi * (t - sleep_a).total_seconds() / max(1, (sleep_b - sleep_a).total_seconds()))
            target = day.resting_hr + 6 - 5 * depth + 3 * math.sin(m / 23)
        elif workout <= t < workout + dt.timedelta(minutes=55):
            target = 128 + 28 * math.sin(math.pi * (t - workout).total_seconds() / 3300)
        else:
            target = 72 + 10 * math.sin(m / 37) + (12 if r.random() < 0.04 else 0)
        hr += (target - hr) * 0.25 + r.gauss(0, 1.6)
        out.append({"t": int(t.timestamp()), "hr": round(hr), "state": "SLEEP" if asleep else "WAKE"})
    return out


def _sleep_window(d: dt.date) -> tuple[dt.datetime, dt.datetime]:
    day = days(1, d)[0]
    sh, sm = map(int, day.sleep_start.split(":"))
    eh, em = map(int, day.sleep_end.split(":"))
    return (dt.datetime.combine(d - dt.timedelta(days=1) if sh >= 12 else d, dt.time(sh, sm)),
            dt.datetime.combine(d, dt.time(eh, em)))


def stages(date: str) -> dict:
    """A made-up hypnogram in the shape of /api/stages: 90-minute cycles, deep sleep early, REM late."""
    from ..sleep_stages import EPOCH_S, STAGES

    d = dt.date.fromisoformat(date)
    a, b = _sleep_window(d)
    r = random.Random(d.toordinal() * 13)
    epochs, wake_left = [], 0
    for i in range(int((b - a).total_seconds()) // EPOCH_S):
        minutes = i * EPOCH_S / 60
        cycle, phase = divmod(minutes, 90)
        deep, rem = max(0.0, 0.45 - 0.12 * cycle), min(0.45, 0.1 + 0.08 * cycle)
        if wake_left == 0 and r.random() < 0.006:
            wake_left = r.randint(1, 8)
        if wake_left:
            wake_left -= 1
            stage = "wake"
        elif minutes < 10 or phase / 90 < 0.15:
            stage = "light"
        elif phase / 90 < 0.15 + deep:
            stage = "deep"
        elif phase / 90 > 1 - rem:
            stage = "rem"
        else:
            stage = "light"
        epochs.append({"t": int(a.timestamp()) + i * EPOCH_S, "stage": stage,
                       "p": [1.0 if s == stage else 0.0 for s in STAGES]})
    totals = {s: round(sum(1 for e in epochs if e["stage"] == s) * EPOCH_S / 3600, 2) for s in STAGES}
    return {"date": date, "epoch_s": EPOCH_S, "stages": list(STAGES), "start": int(a.timestamp()),
            "end": int(b.timestamp()), "epochs": epochs, "totals_h": totals, "reason": None,
            "model": {"name": "demo", "version": 0, "personalised": False}}
