import datetime as dt
import json
import math
import random
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from test_metrics import fill
from test_whoop_export import cycle, make_zip

from offbeat import cli, metrics
from offbeat.personal_recovery import (
    BASELINE_WINDOW,
    PRIOR_WEIGHTS,
    build_features,
    calibrate,
    fit_from_days,
    fit_irls,
    load_recovery_model,
)
from offbeat.store import Store
from offbeat.web.server import App, _handler
from offbeat.whoop_export import import_export

UTC = dt.timezone.utc


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z)) if z >= 0 else math.exp(z) / (1.0 + math.exp(z))


def _synthetic_personal_cycles(
    n_days: int,
    weights: tuple[float, float, float, float],
    *,
    start_date: dt.date = dt.date(2026, 1, 1),
    base_hrv: float = 65.0,
    base_rhr: float = 54.0,
    base_perf: float = 84.0,
    seed: int = 42,
    noise_z: float = 0.05,
) -> list[dict[str, str]]:
    rng = random.Random(seed)
    hist: list[tuple[float, float, float]] = []
    rows: list[dict[str, str]] = []
    for i in range(n_days):
        day = start_date + dt.timedelta(days=i)
        hrv = round(max(20.0, base_hrv * math.exp(rng.gauss(0, 0.22))), 1)
        rhr = round(max(38.0, base_rhr + rng.gauss(0, 2.5)), 1)
        perf = round(max(40.0, min(100.0, base_perf + rng.gauss(0, 10.0))), 0)
        x = build_features(hist, hrv, perf, rhr, BASELINE_WINDOW)
        z = sum(wi * xi for wi, xi in zip(weights, x)) + rng.gauss(0, noise_z)
        rec = round(max(1.0, min(99.0, 100.0 * _sigmoid(z))))
        rows.append(
            cycle(
                f"{day - dt.timedelta(days=1)} 23:00:00",
                f"{day - dt.timedelta(days=1)} 23:00:00",
                f"{day} 07:00:00",
                str(int(rec)),
                str(hrv),
                str(rhr),
                "10.0",
                "450",
                perf=int(perf),
            )
        )
        hist.append((hrv, perf, rhr))
    return rows


def test_calibrate_recovers_known_coefficients_and_activates(tmp_path):
    w_true = (0.45, 3.8, 0.45, -0.24)
    cycles = _synthetic_personal_cycles(150, w_true, seed=11, noise_z=0.04)
    store = Store(tmp_path / "t.db")
    import_export(store, make_zip(tmp_path, cycles))

    model = calibrate(store, tz=UTC)
    assert model.active is True
    assert model.days_used == 150
    assert model.train_days == 120
    assert model.test_days == 30
    assert model.personal_mae is not None and model.default_mae is not None
    assert model.personal_mae < model.default_mae
    assert model.personal_corr is not None and model.personal_corr > 0.95
    for got, want, tol in zip(model.weights, w_true, (0.08, 0.35, 0.08, 0.04)):
        assert abs(got - want) < tol, f"got {model.weights}, expected {w_true}"

    loaded = load_recovery_model(store)
    assert loaded == model
    store.close()


def test_falls_back_to_default_with_too_little_data(tmp_path):
    store = Store(tmp_path / "empty.db")
    empty_model = calibrate(store, tz=UTC)
    assert empty_model.active is False
    assert empty_model.days_used == 0
    assert empty_model.weights == PRIOR_WEIGHTS
    store.close()

    small_store = Store(tmp_path / "small.db")
    cycles = _synthetic_personal_cycles(12, (0.4, 3.5, 0.4, -0.2), seed=3)
    import_export(small_store, make_zip(tmp_path, cycles))
    small_model = calibrate(small_store, tz=UTC)
    assert small_model.active is False
    assert small_model.days_used == 12
    assert small_model.weights == PRIOR_WEIGHTS

    # Strap night still falls back to default recovery_estimate.
    fill(small_store, dt.datetime(2026, 1, 13, 23, 0, tzinfo=UTC), 8 * 3600, "SLEEP", 50)
    days = metrics.compute_days(small_store, days=2, tz=UTC, today=dt.date(2026, 1, 14))
    assert days[-1].source == "strap"
    assert days[-1].recovery is not None
    assert days[-1].recovery_model == "default"
    small_store.close()


def test_falls_back_when_default_formula_wins(tmp_path):
    # Data generated directly by wearable5.0's default formula with matching wearer profile.
    rng = random.Random(123)
    hist: list[tuple[float, float]] = []
    cycles = []
    start = dt.date(2026, 1, 1)
    for i in range(100):
        day = start + dt.timedelta(days=i)
        hrv = round(103.0 * math.exp(rng.gauss(0, 0.22)), 1)
        rhr = round(60.0 + rng.gauss(0, 2.0), 1)
        perf = round(max(40.0, min(100.0, 85.0 + rng.gauss(0, 8.0))), 0)
        rec = round(metrics.recovery_estimate(hist, hrv, perf, rhr))
        cycles.append(
            cycle(
                f"{day - dt.timedelta(days=1)} 23:00:00",
                f"{day - dt.timedelta(days=1)} 23:00:00",
                f"{day} 07:00:00",
                str(int(rec)),
                str(hrv),
                str(rhr),
                "10.0",
                "460",
                perf=int(perf),
            )
        )
        hist.append((hrv, perf))

    store = Store(tmp_path / "w5.db")
    import_export(store, make_zip(tmp_path, cycles))
    model = calibrate(store, tz=UTC)
    assert model.days_used == 100
    assert model.default_mae is not None and model.personal_mae is not None
    assert model.default_mae <= model.personal_mae
    assert model.active is False
    assert model.weights == PRIOR_WEIGHTS
    store.close()


def test_regularization_stays_near_prior_with_few_samples():
    rng = random.Random(9)
    xs = [(1.0, rng.gauss(0, 0.2), rng.gauss(0, 1.0), rng.gauss(0, 2.0)) for _ in range(5)]
    ys = [0.2] * 5
    w_small = fit_irls(xs, ys)
    w_large = fit_irls(xs * 40, ys * 40)
    # With 5 rows, slopes remain anchored closer to PRIOR_WEIGHTS than with 200 rows.
    dist_small = sum((a - b) ** 2 for a, b in zip(w_small[1:], PRIOR_WEIGHTS[1:]))
    dist_large = sum((a - b) ** 2 for a, b in zip(w_large[1:], PRIOR_WEIGHTS[1:]))
    assert dist_small < dist_large


def test_no_lookahead_in_baselines_and_compute_days(tmp_path):
    days_clean = [
        metrics.Day(
            date=(dt.date(2026, 1, 1) + dt.timedelta(days=i)).isoformat(),
            hrv_ms=60.0 + (i % 7) * 3.0,
            resting_hr=54.0 + (i % 5) * 0.8,
            sleep_perf=80.0 + (i % 4) * 4.0,
            recovery=55.0 + (i % 6) * 5.0,
            source="whoop",
        )
        for i in range(60)
    ]
    days_corrupt_tail = [
        metrics.Day(
            date=d.date,
            hrv_ms=d.hrv_ms * 4.0 if i >= 45 else d.hrv_ms,
            resting_hr=d.resting_hr + 25.0 if i >= 45 else d.resting_hr,
            sleep_perf=15.0 if i >= 45 else d.sleep_perf,
            recovery=5.0 if i >= 45 else d.recovery,
            source="whoop",
        )
        for i, d in enumerate(days_clean)
    ]

    # Causal feature extraction for days < 45 must be invariant to future corruption.
    hist_a: list[tuple[float, float, float]] = []
    hist_b: list[tuple[float, float, float]] = []
    for i in range(45):
        fa = build_features(hist_a, days_clean[i].hrv_ms, days_clean[i].sleep_perf, days_clean[i].resting_hr)
        fb = build_features(hist_b, days_corrupt_tail[i].hrv_ms, days_corrupt_tail[i].sleep_perf,
                            days_corrupt_tail[i].resting_hr)
        assert fa == fb
        hist_a.append((days_clean[i].hrv_ms, days_clean[i].sleep_perf, days_clean[i].resting_hr))
        hist_b.append((days_corrupt_tail[i].hrv_ms, days_corrupt_tail[i].sleep_perf, days_corrupt_tail[i].resting_hr))

    # compute_days also uses strictly causal history (adding future strap nights must not alter past nights).
    w_true = (0.5, 3.6, 0.35, -0.22)
    cycles = _synthetic_personal_cycles(50, w_true, start_date=dt.date(2026, 1, 1), seed=7, noise_z=0.02)
    store = Store(tmp_path / "causal.db")
    import_export(store, make_zip(tmp_path, cycles))
    model = calibrate(store, tz=UTC)
    assert model.active is True

    # Two strap nights: day 2026-02-20 (normal) and day 2026-02-21 (wildly perturbed).
    fill(store, dt.datetime(2026, 2, 19, 23, 0, tzinfo=UTC), 8 * 3600, "SLEEP", 50, rr=(1000, 1060))
    day_before = metrics.compute_days(store, days=5, tz=UTC, today=dt.date(2026, 2, 20))[-1]

    fill(store, dt.datetime(2026, 2, 20, 23, 0, tzinfo=UTC), 8 * 3600, "SLEEP", 90, rr=(1000, 1180))
    both = metrics.compute_days(store, days=6, tz=UTC, today=dt.date(2026, 2, 21))
    day_same = next(d for d in both if d.date == "2026-02-20")

    assert day_before.recovery == day_same.recovery
    assert day_before.recovery_model == "personal" and day_same.recovery_model == "personal"
    assert both[-1].recovery_model == "personal"
    assert any(d.recovery_model == "whoop" for d in both if d.source == "whoop")

    # Sanity-check fit_from_days keeps test metrics untouched even if exported days are re-checked.
    m1 = fit_from_days(days_clean, now=0.0)
    assert m1.days_used == 60
    store.close()


def test_source_shift_handles_rhr_offset_and_calibrates_from_overlap(tmp_path):
    # Strap nights with overlapping WHOOP export nights where RHR diff = +5.5 bpm and HRV ratio = 1.25.
    w_true = (0.4, 3.6, 0.4, -0.22)
    start = dt.date(2026, 1, 1)
    cycles = _synthetic_personal_cycles(60, w_true, start_date=start, base_hrv=50.0, base_rhr=57.5, seed=21, noise_z=0.02)

    # Without overlap, calibrate uses default STRAP_RHR_OFFSET and hrv_scale = 1.0.
    store_no_overlap = Store(tmp_path / "no_ov.db")
    import_export(store_no_overlap, make_zip(tmp_path, cycles))
    m_def = calibrate(store_no_overlap, tz=UTC)
    assert m_def.overlap_days == 0
    assert m_def.rhr_offset == metrics.STRAP_RHR_OFFSET and m_def.rhr_offset_source == "default"
    assert m_def.hrv_scale == 1.0 and m_def.hrv_scale_source == "default"
    store_no_overlap.close()

    # Now add 6 overlapping strap nights matching the last 6 cycle dates with exact known shift.
    store_ov = Store(tmp_path / "ov.db")
    import_export(store_ov, make_zip(tmp_path, cycles))
    for c in cycles[-6:]:
        wake_date = dt.date.fromisoformat(c["Wake onset"][:10])
        whoop_hrv = float(c["Heart rate variability (ms)"])
        whoop_rhr = float(c["Resting heart rate (bpm)"])
        strap_hrv = whoop_hrv / 1.25
        strap_rhr = round(whoop_rhr - 5.5)
        # Alternate RR diffs = strap_hrv so rmssd returns strap_hrv directly.
        diff = round(strap_hrv)
        rr = (1000, 1000 + diff)
        night_start = dt.datetime.combine(wake_date - dt.timedelta(days=1), dt.time(23, 0), UTC)
        fill(store_ov, night_start, 8 * 3600, "SLEEP", strap_rhr, rr=rr)

    m_cal = calibrate(store_ov, tz=UTC)
    assert m_cal.overlap_days == 6
    assert m_cal.rhr_offset_source == "calibrated"
    assert m_cal.hrv_scale_source == "calibrated"
    assert abs(m_cal.rhr_offset - 5.5) < 0.7
    assert abs(m_cal.hrv_scale - 1.25) < 0.08
    store_ov.close()

    # Transition continuity: switching from WHOOP (RHR ~57.5) to strap (RHR ~52.9) applies STRAP_RHR_OFFSET
    # so recovery stays near baseline instead of jumping up as if RHR dropped by 4.6 bpm.
    store_tr = Store(tmp_path / "tr.db")
    tr_cycles = _synthetic_personal_cycles(50, w_true, start_date=start, base_hrv=60.0, base_rhr=57.5, seed=33, noise_z=0.01)
    import_export(store_tr, make_zip(tmp_path, tr_cycles))
    m_tr = calibrate(store_tr, tz=UTC)
    assert m_tr.active is True
    last_whoop_day = dt.date.fromisoformat(tr_cycles[-1]["Wake onset"][:10])
    next_day = last_whoop_day + dt.timedelta(days=1)
    strap_rhr = round(57.5 - metrics.STRAP_RHR_OFFSET)
    fill(store_tr, dt.datetime.combine(last_whoop_day, dt.time(23, 0), UTC), 8 * 3600, "SLEEP", strap_rhr, rr=(1000, 1060))
    computed = metrics.compute_days(store_tr, days=2, tz=UTC, today=next_day)
    strap_day = computed[-1]
    assert strap_day.source == "strap" and strap_day.recovery_model == "personal"
    expected_baseline_rec = round(100.0 * _sigmoid(m_tr.weights[0]))
    assert abs(strap_day.recovery - expected_baseline_rec) <= 8
    store_tr.close()


def test_cli_and_web_api_endpoints(tmp_path, capsys):
    db = tmp_path / "cli.db"
    today = dt.date.today()
    start = today - dt.timedelta(days=60)
    cycles = _synthetic_personal_cycles(60, (0.45, 3.8, 0.4, -0.22), start_date=start, seed=5, noise_z=0.03)
    store = Store(db)
    import_export(store, make_zip(tmp_path, cycles))
    local_tz = dt.datetime.now().astimezone().tzinfo
    night = dt.datetime.combine(today - dt.timedelta(days=1), dt.time(23, 0), local_tz)
    fill(store, night, 8 * 3600, "SLEEP", 50, rr=(1000, 1060))
    store.close()

    # Before calibration, /api/recovery-model reports default and /api/summary shows default for strap night.
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(App(str(db), demo_mode=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        with urllib.request.urlopen(base + "/api/recovery-model") as r:
            pre = json.loads(r.read())
        assert pre["active"] is False and pre["model"] == "default"
        with urllib.request.urlopen(base + "/api/summary?days=7") as r:
            _ = json.loads(r.read())  # warm cache

        assert cli.main(["--db", str(db), "calibrate"]) == 0
        out = capsys.readouterr().out
        assert "Personal recovery calibration" in out
        assert "active model:  personal" in out

        assert cli.main(["--db", str(db), "calibrate", "--json"]) == 0
        parsed = json.loads(capsys.readouterr().out)
        assert parsed["active"] is True and parsed["days_used"] == 60

        with urllib.request.urlopen(base + "/api/recovery-model") as r:
            post = json.loads(r.read())
        assert post["active"] is True and post["model"] == "personal"

        # Cache invalidated after calibration: strap day uses personal model now.
        with urllib.request.urlopen(base + "/api/summary?days=7") as r:
            summary = json.loads(r.read())
        strap_rows = [d for d in summary["days"] if d["source"] == "strap"]
        assert strap_rows and strap_rows[-1]["recovery_model"] == "personal"
    finally:
        httpd.shutdown()
        httpd.server_close()

    # Demo mode endpoint returns demo=True, active=False.
    httpd_demo = ThreadingHTTPServer(("127.0.0.1", 0), _handler(App(str(db), demo_mode=True)))
    threading.Thread(target=httpd_demo.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd_demo.server_port}/api/recovery-model") as r:
            demo_info = json.loads(r.read())
        assert demo_info == {"demo": True, "active": False, "model": "default", "reason": "demo mode"}
    finally:
        httpd_demo.shutdown()
        httpd_demo.server_close()
