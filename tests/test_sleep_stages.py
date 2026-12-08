"""Tests for pure-Python sleep-stage inference, missing-data handling, and personalisation.

All tests use constructed synthetic data (no real user health data).
"""
from __future__ import annotations

import datetime as dt
import json
import math
import random

import pytest

from offbeat import metrics
from offbeat.sleep_stages import (
    EPOCH_SECONDS,
    MIN_PERSONAL_NIGHTS,
    STAGES,
    load_default_model,
    personal_priors_from_rows,
    personal_priors_from_store,
    stage_night,
)
from offbeat.store import Sample, Store
from offbeat.whoop_export import cycle_to_day

UTC = dt.timezone.utc


def synthetic_night(
    start: dt.datetime | None = None,
    hours: float = 8.0,
    *,
    include_rr: bool = True,
    include_motion: bool = True,
    constant: bool = False,
) -> list[Sample]:
    """Build a deterministic synthetic night with wake, deep-like, light-like and REM-like segments."""
    t0 = int((start or dt.datetime(2026, 12, 1, 23, 0, tzinfo=UTC)).timestamp())
    n_sec = int(hours * 3600)
    rng = random.Random(20261201)
    samples: list[Sample] = []

    for i in range(n_sec):
        h = i / 3600.0
        if constant:
            hr_val = 60.0
            rr: tuple[int, ...] = (1000, 1000) if include_rr else ()
            dyn: float | None = 0.0 if include_motion else None
        else:
            # Structured synthetic physiology across an 8-hour night
            if h < 0.25 or (4.5 <= h < 4.75) or h >= hours - 0.25:
                # Wake onset, brief mid-night wakefulness, and morning awakening
                hr_val = 74.0 + 4.0 * math.sin(i / 25.0) + rng.gauss(0.0, 1.5)
                dyn_val = 0.008 + abs(rng.gauss(0.10, 0.06))
                state = "SLEEP"  # strap band_state can remain SLEEP during brief in-bed wake
            elif 0.35 <= h < 1.55 or 2.1 <= h < 2.8:
                # Early deep-like sleep: low, steady HR and near-floor stillness
                hr_val = 49.5 + 0.6 * math.sin(i / 180.0) + rng.gauss(0.0, 0.25)
                dyn_val = 0.0075 + abs(rng.gauss(0.0, 0.0005))
                state = "SLEEP"
            elif (3.2 <= h < 4.0) or (5.2 <= h < 6.1) or (6.6 <= h < 7.4):
                # Later REM-like periods: higher phasic HR variability while remaining still
                hr_val = 59.0 + 5.5 * math.sin(i / 45.0) + 2.5 * math.sin(i / 19.0) + rng.gauss(0.0, 1.2)
                dyn_val = 0.0078 + abs(rng.gauss(0.0, 0.0012))
                state = "SLEEP"
            else:
                # Light-like sleep: intermediate HR and occasional mild shifts
                hr_val = 55.5 + 2.0 * math.sin(i / 90.0) + rng.gauss(0.0, 0.6)
                dyn_val = 0.008 + (0.03 if (i % 420) < 4 else abs(rng.gauss(0.0, 0.0015)))
                state = "SLEEP"

            hr_val = max(42.0, min(115.0, hr_val))
            beat_ms = int(round(60000.0 / hr_val))
            rr = (beat_ms,) if include_rr else ()
            dyn = round(dyn_val, 5) if include_motion else None

        samples.append(
            Sample(
                t=t0 + i,
                hr=int(round(hr_val)),
                rr=rr,
                skin_c=34.0,
                spo2=97,
                state="SLEEP" if constant else state,
                steps=0,
                activity="still",
                dyn_accel_g=dyn,
            )
        )
    return samples


def _whoop_sleep_row(wake_min: float, light_min: float, deep_min: float, rem_min: float, nap: bool = False) -> dict:
    return {
        "Sleep onset": "2026-11-01 23:00:00",
        "Wake onset": "2026-11-02 07:00:00",
        "Awake duration (min)": str(wake_min),
        "Light sleep duration (min)": str(light_min),
        "Deep (SWS) duration (min)": str(deep_min),
        "REM duration (min)": str(rem_min),
        "Nap": "true" if nap else "false",
    }


def _insert_samples(store: Store, samples: list[Sample]) -> None:
    rows = [
        (s.t, idx, s.hr, json.dumps(list(s.rr)), s.skin_c, s.spo2, s.state, s.activity, s.steps, s.dyn_accel_g)
        for idx, s in enumerate(samples)
    ]
    with store.db:
        store.db.executemany("INSERT INTO biometrics VALUES (?,?,?,?,?,?,?,?,?,?)", rows)


def test_stage_night_shape_totals_and_sanity():
    samples = synthetic_night(hours=8.0)
    res = stage_night(samples)
    assert res is not None
    assert len(res.epochs) == 8 * 120  # 960 thirty-second epochs
    assert res.sleep_start == samples[0].t
    assert res.sleep_end == samples[-1].t + 1
    assert res.personalized is False
    assert res.model == "default"
    assert res.personal_nights == 0

    for idx, ep in enumerate(res.epochs):
        assert ep.t == samples[0].t + idx * EPOCH_SECONDS
        assert ep.stage in STAGES
        assert set(ep.probs) == set(STAGES)
        assert all(0.0 <= v <= 1.0 for v in ep.probs.values())
        assert sum(ep.probs.values()) == pytest.approx(1.0, abs=1e-3)

    assert set(res.totals_min) == set(STAGES)
    assert sum(res.totals_min.values()) == pytest.approx(480.0, abs=1e-6)
    assert len({ep.stage for ep in res.epochs}) >= 2

    # Wake probability during the moving high-HR burst (4.5-4.75 h) exceeds calm early sleep (0.5-1.25 h)
    calm_wake_p = [ep.probs["wake"] for ep in res.epochs[60:150]]
    burst_wake_p = [ep.probs["wake"] for ep in res.epochs[540:570]]
    assert sum(burst_wake_p) / len(burst_wake_p) > sum(calm_wake_p) / len(calm_wake_p)


def test_stage_night_is_deterministic_and_order_independent():
    samples = synthetic_night(hours=4.0)
    r1 = stage_night(samples)
    r2 = stage_night(samples)
    assert r1 is not None and r1 == r2

    shuffled = list(samples)
    random.Random(99).shuffle(shuffled)
    assert stage_night(shuffled) == r1


def test_missing_data_returns_none():
    assert stage_night([]) is None
    assert stage_night(synthetic_night(hours=0.25)) is None  # shorter than 30 minutes
    assert stage_night(synthetic_night(hours=6.0, include_rr=False)) is None
    assert stage_night(synthetic_night(hours=6.0, include_motion=False)) is None

    # Artifact-only R-R intervals (out-of-range or >20% beat jumps)
    base = synthetic_night(hours=2.0)
    artifact_rr = [
        Sample(s.t, s.hr, (500, 1500), s.skin_c, s.spo2, s.state, s.steps, s.activity, s.dyn_accel_g)
        for s in base
    ]
    assert stage_night(artifact_rr) is None

    # Sparse R-R coverage (only 25% of the night has R-R, below MIN_RR_COVERAGE)
    sparse_rr = [
        Sample(s.t, s.hr, s.rr if i < len(base) // 4 else (), s.skin_c, s.spo2, s.state, s.steps, s.activity, s.dyn_accel_g)
        for i, s in enumerate(base)
    ]
    assert stage_night(sparse_rr) is None

    # Sparse motion coverage (only 25% of the night has dyn_accel_g, below MIN_MOTION_COVERAGE)
    sparse_mot = [
        Sample(s.t, s.hr, s.rr, s.skin_c, s.spo2, s.state, s.steps, s.activity, s.dyn_accel_g if i < len(base) // 4 else None)
        for i, s in enumerate(base)
    ]
    assert stage_night(sparse_mot) is None


def test_constant_signal_does_not_divide_by_zero():
    samples = synthetic_night(hours=3.0, constant=True)
    res = stage_night(samples)
    assert res is not None
    assert len(res.epochs) == 360
    assert sum(res.totals_min.values()) == pytest.approx(180.0, abs=1e-6)
    for ep in res.epochs:
        assert all(math.isfinite(v) for v in ep.probs.values())


def test_personalization_threshold_and_nap_filtering():
    base_prior = load_default_model()["hmm"]["prior"]

    # Too few nights -> falls back to None
    few = [_whoop_sleep_row(30, 240, 90, 120) for _ in range(MIN_PERSONAL_NIGHTS - 1)]
    assert personal_priors_from_rows(few, base_prior) is None

    # Naps and short/corrupt rows are excluded
    with_naps = (
        [_whoop_sleep_row(30, 240, 90, 120, nap=False) for _ in range(MIN_PERSONAL_NIGHTS - 2)]
        + [_whoop_sleep_row(5, 30, 10, 5, nap=True) for _ in range(20)]
        + [_whoop_sleep_row(10, 40, 10, 10, nap=False) for _ in range(5)]  # < 120 min total
    )
    assert personal_priors_from_rows(with_naps, base_prior) is None

    valid = [_whoop_sleep_row(30, 210, 120, 120) for _ in range(MIN_PERSONAL_NIGHTS)]
    p = personal_priors_from_rows(valid, base_prior)
    assert p is not None
    assert p.nights == MIN_PERSONAL_NIGHTS
    assert sum(p.priors) == pytest.approx(1.0, abs=1e-9)


def test_personalization_shifts_stage_proportions():
    base_prior = load_default_model()["hmm"]["prior"]
    samples = synthetic_night(hours=8.0)

    deep_heavy = personal_priors_from_rows(
        [_whoop_sleep_row(20, 200, 210, 50) for _ in range(30)], base_prior,
    )
    rem_heavy = personal_priors_from_rows(
        [_whoop_sleep_row(20, 200, 30, 230) for _ in range(30)], base_prior,
    )
    assert deep_heavy is not None and rem_heavy is not None

    default_res = stage_night(samples)
    deep_res = stage_night(samples, personal_priors=deep_heavy)
    rem_res = stage_night(samples, personal_priors=rem_heavy)
    assert default_res is not None and deep_res is not None and rem_res is not None

    assert deep_res.personalized is True and deep_res.model == "personalized" and deep_res.personal_nights == 30
    assert rem_res.personalized is True and rem_res.model == "personalized"

    # Deep-heavy user history pushes deep minutes & mean deep probability up relative to default and REM-heavy
    assert deep_res.totals_min["deep"] > default_res.totals_min["deep"] > rem_res.totals_min["deep"]
    assert rem_res.totals_min["rem"] > default_res.totals_min["rem"] > deep_res.totals_min["rem"]

    mean_p = lambda res, k: sum(e.probs[k] for e in res.epochs) / len(res.epochs)
    assert mean_p(deep_res, "deep") > mean_p(default_res, "deep") > mean_p(rem_res, "deep")
    assert mean_p(rem_res, "rem") > mean_p(default_res, "rem") > mean_p(deep_res, "rem")


def test_compute_days_integrates_stages_and_personalization(tmp_path):
    store = Store(tmp_path / "t.db")
    night = dt.datetime(2026, 12, 1, 23, 0, tzinfo=UTC)
    _insert_samples(store, synthetic_night(night, hours=8.0))

    day_default = metrics.compute_days(store, days=1, tz=UTC, today=dt.date(2026, 12, 2))[0]
    assert day_default.stages_model == "default"
    assert day_default.wake_min is not None and day_default.light_min is not None
    assert day_default.deep_min is not None and day_default.rem_min is not None
    assert (day_default.wake_min + day_default.light_min + day_default.deep_min + day_default.rem_min) == pytest.approx(480.0)

    # Import 15 WHOOP sleeps -> compute_days switches to personalized priors
    whoop_rows = [(f"k{i}", _whoop_sleep_row(20, 210, 180, 70)) for i in range(15)]
    store.save_whoop_rows("sleeps", whoop_rows)
    assert personal_priors_from_store(store) is not None
    day_pers = metrics.compute_days(store, days=1, tz=UTC, today=dt.date(2026, 12, 2))[0]
    assert day_pers.stages_model == "personalized"
    assert day_pers.deep_min >= day_default.deep_min


def test_compute_days_omits_stages_when_motion_missing(tmp_path):
    store = Store(tmp_path / "t.db")
    night = dt.datetime(2026, 12, 1, 23, 0, tzinfo=UTC)
    _insert_samples(store, synthetic_night(night, hours=8.0, include_motion=False))

    day = metrics.compute_days(store, days=1, tz=UTC, today=dt.date(2026, 12, 2))[0]
    assert day.asleep_h == 8.0 and day.hrv_ms is not None
    assert day.wake_min is None and day.light_min is None and day.deep_min is None and day.rem_min is None
    assert day.stages_model is None


def test_whoop_cycle_populates_stage_totals():
    row = {
        "Cycle start time": "2026-12-01 23:00:00",
        "Sleep onset": "2026-12-01 23:00:00",
        "Wake onset": "2026-12-02 07:00:00",
        "Asleep duration (min)": "440",
        "Awake duration (min)": "40",
        "Light sleep duration (min)": "220",
        "Deep (SWS) duration (min)": "100",
        "REM duration (min)": "120",
    }
    d = cycle_to_day(row)
    assert d is not None
    assert (d.wake_min, d.light_min, d.deep_min, d.rem_min, d.stages_model) == (40.0, 220.0, 100.0, 120.0, "whoop")
