import datetime as dt
import json

from offbeat import metrics
from offbeat.store import Store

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


def test_sleep_periods_exact_gap_boundary():
    """A non-SLEEP gap of exactly max_gap_s seconds merges; max_gap_s + 1 splits."""
    S = metrics.Sample
    first = [S(t, 52, (1000,), 34.0, 97, "SLEEP", None) for t in range(0, 3600)]
    # 900 non-SLEEP seconds (3600..4499) followed by SLEEP at 4500
    gap_900 = [S(t, 58, (1000,), 34.0, None, "UP", None) for t in range(3600, 4500)]
    second_exact = [S(t, 52, (1000,), 34.0, 97, "SLEEP", None) for t in range(4500, 8100)]
    assert metrics.sleep_periods(first + gap_900 + second_exact, max_gap_s=900) == [(0, 8099)]

    # 901 non-SLEEP seconds (3600..4500) followed by SLEEP at 4501
    gap_901 = [S(t, 58, (1000,), 34.0, None, "UP", None) for t in range(3600, 4501)]
    second_over = [S(t, 52, (1000,), 34.0, 97, "SLEEP", None) for t in range(4501, 8101)]
    assert metrics.sleep_periods(first + gap_901 + second_over, max_gap_s=900) == [(0, 3599), (4501, 8100)]


def test_daily_rollup_merges_mid_night_up_gap_but_not_nap(tmp_path):
    """A mid-night UP awakening merges into one sleep (without counting UP as asleep),
    while a separate afternoon nap hours later stays distinct."""
    store = Store(tmp_path / "t.db")
    night = dt.datetime(2026, 12, 1, 23, 0, tzinfo=UTC)
    fill(store, night, 4 * 3600, "SLEEP", 52)
    fill(store, night + dt.timedelta(hours=4), 25 * 60, "UP", 58)
    fill(store, night + dt.timedelta(hours=4, minutes=25), 3 * 3600, "SLEEP", 51)
    fill(store, night + dt.timedelta(hours=7, minutes=25), 5 * 3600, "WAKE", 72)
    # Afternoon nap separated by 5 hours should not merge into main sleep
    fill(store, night + dt.timedelta(hours=12, minutes=25), 45 * 60, "SLEEP", 55)

    days = metrics.compute_days(store, days=1, tz=UTC, today=dt.date(2026, 12, 2))
    d = days[0]
    assert (d.sleep_start, d.sleep_end) == ("23:00", "06:24")
    assert d.asleep_h == 7.0  # 4h + 3h SLEEP; 25m UP excluded from asleep_h
    assert d.resting_hr == 51


def test_daily_rollup_includes_sleep_after_waking_and_falling_back_asleep(tmp_path):
    """A split night with a <2h wake gap keeps both sleep periods and their stages; a later nap stays separate."""
    store = Store(tmp_path / "t.db")
    night = dt.datetime(2026, 12, 1, 23, 0, tzinfo=UTC)
    fill(store, night, 4 * 3600, "SLEEP", 52)
    fill(store, night + dt.timedelta(hours=4), 90 * 60, "WAKE", 140, steps=100)
    second = night + dt.timedelta(hours=4, minutes=90)
    fill(store, second, 3 * 3600, "SLEEP", 51)
    fill(store, second + dt.timedelta(hours=3), 3 * 3600, "WAKE", 140, steps=100)

    d = metrics.compute_days(store, days=1, tz=UTC, today=dt.date(2026, 12, 2))[0]
    assert (d.sleep_start, d.sleep_end) == ("23:00", "07:29")
    assert d.asleep_h == 7.0

    from offbeat.data import build_day_stages
    stages = build_day_stages(store, "2026-12-02", tz=UTC)
    assert stages["available"] is True
    assert stages["epochs"][-1]["t"] >= int(second.timestamp())


def test_rr_beats_inserts_break_across_empty_rr_dropouts():
    S = metrics.Sample
    samples = [
        S(0, 60, (1000,), None, None, "SLEEP", None),
        *[S(t, 60, (), None, None, "SLEEP", None) for t in range(1, 10)],
        S(10, 60, (1020,), None, None, "SLEEP", None),
    ]
    assert metrics.rr_beats(samples) == [1000, 0, 1020]


def test_sleep_periods_exact_min_len():
    S = metrics.Sample
    samples = [S(t, 52, (1000,), 34.0, 97, "SLEEP", None) for t in range(1800)]
    assert metrics.sleep_periods(samples, min_len_s=1800) == [(0, 1799)]


def test_merged_sleep_excludes_awake_gap_from_nocturnal_vitals(tmp_path):
    store = Store(tmp_path / "t.db")
    night = dt.datetime(2026, 12, 1, 23, 0, tzinfo=UTC)
    fill(store, night, 3 * 3600, "SLEEP", 52, rr=(1000, 1040))
    # 30-min UP gap with much lower HR/different RR that should NOT contaminate nocturnal vitals
    fill(store, night + dt.timedelta(hours=3), 30 * 60, "UP", 40, rr=(1000, 1180))
    fill(store, night + dt.timedelta(hours=3, minutes=30), 3 * 3600, "SLEEP", 52, rr=(1000, 1040))

    d = metrics.compute_days(store, days=1, tz=UTC, today=dt.date(2026, 12, 2))[0]
    assert d.asleep_h == 6.0
    assert d.resting_hr == 52.0
    assert d.hrv_ms == 40.0


def test_default_recovery_history_bounded_to_30_days(tmp_path):
    store = Store(tmp_path / "t.db")
    today = dt.date(2026, 12, 10)
    imported = {}
    for i in range(60):
        d = (today - dt.timedelta(days=60 - i)).isoformat()
        # Early 30 days have very low HRV; recent 30 days have higher HRV
        hrv = 30.0 if i < 30 else 80.0
        imported[d] = metrics.Day(date=d, asleep_h=7.5, sleep_perf=85.0, hrv_ms=hrv, resting_hr=55.0, recovery=60.0, source="whoop")
    # Today is a strap night
    night = dt.datetime(2026, 12, 9, 23, 0, tzinfo=UTC)
    fill(store, night, 8 * 3600, "SLEEP", 50, rr=(1000, 1080))

    d_short = metrics.compute_days(store, days=7, tz=UTC, today=today, imported=imported)[-1]
    d_long = metrics.compute_days(store, days=55, tz=UTC, today=today, imported=imported)[-1]
    assert d_short.recovery == d_long.recovery


def test_whoop_export_num_rejects_non_finite():
    from offbeat.whoop_export import _int, _num
    assert _num("NaN") is None
    assert _num("inf") is None
    assert _num("-Infinity") is None
    assert _int("NaN") is None
    assert _int("42.6") == 43


def test_sleep_periods_bridges_quiescent_in_bed_up_gap_and_still_onset():
    """Real IMU data: a >1h quiescent UP dropout in bed bridges into one sleep, and contiguous STILL onset extends."""
    S = metrics.Sample
    # 45m STILL onset (t=0..2699), 2h SLEEP (2700..9899), 2h quiescent UP in bed (9900..17099), 1h SLEEP (17100..20699)
    still = [S(t, 52, (1150,), 33.5, None, "STILL", 0, "still", 0.012) for t in range(0, 2700)]
    sleep1 = [S(t, 52, (1150,), 33.5, 97, "SLEEP", 0, "still", 0.010) for t in range(2700, 9900)]
    up_bed = [S(t, 58, (1030,), 33.5, None, "UP", 0, "still", 0.025) for t in range(9900, 17100)]
    sleep2 = [S(t, 51, (1170,), 33.5, 97, "SLEEP", 0, "still", 0.010) for t in range(17100, 20700)]

    periods = metrics.sleep_periods(still + sleep1 + up_bed + sleep2)
    assert periods == [(0, 20699)]


def test_sleep_periods_does_not_bridge_active_wake_gap_before_nap():
    """Real IMU data: a 2h active WAKE gap with movement and steps must NOT merge a nap into main sleep."""
    S = metrics.Sample
    sleep1 = [S(t, 52, (1150,), 33.5, 97, "SLEEP", 0, "still", 0.010) for t in range(0, 7200)]
    awake = [S(t, 82, (730,), 33.0, None, "WAKE", (t - 7200) // 10, "walk", 0.18) for t in range(7200, 14400)]
    nap = [S(t, 55, (1090,), 33.5, 97, "SLEEP", 720, "still", 0.012) for t in range(14400, 18000)]

    periods = metrics.sleep_periods(sleep1 + awake + nap)
    assert periods == [(0, 7199), (14400, 17999)]
