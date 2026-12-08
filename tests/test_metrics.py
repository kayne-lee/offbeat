import datetime as dt
import json

from freestrap import metrics
from freestrap.store import Store

UTC = dt.timezone.utc


def fill(store: Store, start: dt.datetime, seconds: int, state: str, hr: int, rr=(1000, 1040), steps=None):
    t0 = int(start.timestamp())
    rows = []
    for i in range(seconds):
        rows.append((t0 + i, i, hr, json.dumps(list(rr)), 34.0, 97 if state == "SLEEP" else None, state, "still",
                     None if steps is None else (steps + i // 2) % 65536, 0.0))
    with store.db:
        store.db.executemany("INSERT INTO biometrics VALUES (?,?,?,?,?,?,?,?,?,?)", rows)


def test_rmssd():
    assert metrics.rmssd([1000, 1040] * 20) == 40
    assert metrics.rmssd([1000, 1040]) is None  # too few beats
    assert metrics.rmssd([1000, 2500, 1000] * 20) is None  # artifacts removed


def test_step_counter_wraps():
    S = metrics.Sample
    samples = [S(i, None, (), None, None, None, v) for i, v in enumerate([65530, 65534, 2, 10, 5000])]
    assert metrics.step_count(samples) == 4 + 4 + 8  # wrap counted, implausible jump ignored


def test_day_strain_matches_reference_values():
    assert metrics.day_strain([60.0] * 1440) == 0
    assert round(metrics.day_strain([150.0] * 60), 2) == round(0.78115 * (60 * 2.718281828459045 ** 3.25) ** 0.40855, 2)


def test_daily_rollup(tmp_path):
    store = Store(tmp_path / "t.db")
    night = dt.datetime(2026, 12, 1, 23, 0, tzinfo=UTC)
    fill(store, night, 8 * 3600, "SLEEP", 52)
    fill(store, night + dt.timedelta(hours=8), 3600, "WAKE", 140, steps=100)
    days = metrics.compute_days(store, days=1, tz=UTC, today=dt.date(2026, 12, 2))
    d = days[0]
    assert d.date == "2026-12-02"
    assert (d.sleep_start, d.sleep_end) == ("23:00", "06:59")
    assert d.asleep_h == 8.0
    assert d.hrv_ms == 40
    assert d.resting_hr == 52
    assert d.spo2_pct == 97 and d.skin_temp_c == 34.0
    assert d.sleep_need_h == 8.0 and d.sleep_perf is not None
    assert d.recovery is not None and 0 <= d.recovery <= 100
    assert d.strain > 0 and d.steps == 1799 and d.max_hr == 140
