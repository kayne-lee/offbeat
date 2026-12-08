"""Personal recovery model. All data here is synthetic (random draws from a fixed seed)."""
import datetime as dt
import json
import math
import random

import pytest

from offbeat import metrics
from offbeat import personal_recovery as pr
from offbeat.store import Store
from offbeat.web.server import App
from offbeat.whoop_export import import_export, whoop_days
from test_metrics import fill
from test_whoop_export import cycle, make_zip

UTC = dt.timezone.utc
TRUE_W = [0.4, 3.6, 0.45, -0.25]  # a made-up "personal" model, well away from wearable5.0's


def synth_nights(n: int, seed: int = 7) -> list[tuple[float, float, float]]:
    rng = random.Random(seed)
    return [(50 * math.exp(rng.gauss(0, 0.25)), min(100, max(40, rng.gauss(82, 9))), 56 + rng.gauss(0, 3))
            for _ in range(n)]


def true_recovery(nights, w=TRUE_W):
    x = pr.feature_rows(nights, rhr_fallback=56)
    return [100 / (1 + math.exp(-sum(a * b for a, b in zip(w, row)))) for row in x]


def import_synthetic(tmp_path, nights, labels, start=dt.date(2026, 1, 1)):
    rows = []
    for i, ((hrv, sleep, rhr), rec) in enumerate(zip(nights, labels)):
        day = start + dt.timedelta(days=i)
        prev = day - dt.timedelta(days=1)
        rows.append(cycle(f"{prev} 23:00:00", f"{prev} 23:00:00", f"{day} 07:00:00", repr(rec), repr(hrv), repr(rhr),
                          "10.0", "480", perf=repr(sleep)))
    store = Store(tmp_path / "t.db")
    import_export(store, make_zip(tmp_path, rows))
    return store


def test_fit_recovers_known_coefficients():
    nights = synth_nights(800)
    x = pr.feature_rows(nights, rhr_fallback=56)
    y = true_recovery(nights)
    w = pr.fit(x, y, prior=pr.prior_coefficients(56), prior_days=1)
    assert w == pytest.approx(TRUE_W, abs=0.03)


def test_few_days_stay_close_to_the_default():
    prior = pr.prior_coefficients(56)
    unseen = pr.feature_rows(synth_nights(200, seed=99), 56)[30:]
    as_default = pr._predict(prior, unseen)

    def gap(w):  # mean distance from the default formula's predictions, in recovery points
        return sum(abs(a - b) for a, b in zip(pr._predict(w, unseen), as_default)) / len(unseen)

    def fitted(n):
        nights = synth_nights(n)
        return pr.fit(pr.feature_rows(nights, 56), true_recovery(nights), prior=prior, prior_days=30)

    full = gap(TRUE_W)
    assert gap(fitted(8)) < 0.35 * full
    assert gap(fitted(8)) < gap(fitted(60)) < gap(fitted(800))
    assert gap(fitted(800)) > 0.9 * full


def test_baselines_never_look_ahead():
    nights = synth_nights(60)
    before = pr.feature_rows(nights, rhr_fallback=56)
    changed = nights[:40] + [(h * 3, 20.0, r + 30) for h, _, r in nights[40:]]
    after = pr.feature_rows(changed, rhr_fallback=56)
    assert after[:40] == before[:40]  # changing later days leaves earlier days' features alone
    assert after[40] != before[40]
    # and a day's baseline is exactly the window of days before it
    hrv_base, sleep_mean, rhr_base = pr.baselines(nights[:35], 56)
    window = nights[35 - pr.BASELINE_DAYS:35]
    assert sleep_mean == pytest.approx(sum(s for _, s, _ in window) / len(window))
    assert rhr_base == pytest.approx(sum(r for _, _, r in window) / len(window))
    assert pr.baselines([], 56)[1:] == (None, 56)


def test_too_little_data_falls_back_to_default(tmp_path):
    nights = synth_nights(25)
    store = import_synthetic(tmp_path, nights, [round(v) for v in true_recovery(nights)])
    m = pr.calibrate(store)
    assert not m.active and m.coefficients is None and m.days_used == 25
    assert "not enough" in m.reason
    pr.save(store, m)
    assert pr.active_model(store) is None


def test_calibrate_activates_when_personal_wins_and_compute_days_uses_it(tmp_path):
    nights = synth_nights(200)
    store = import_synthetic(tmp_path, nights, [round(v) for v in true_recovery(nights)])
    m = pr.calibrate(store)
    assert m.active and m.days_used == 200 and m.personal.days == 40 and m.train_days == 160
    assert m.personal.mae < m.default.mae and m.personal.mae < 2
    assert m.coefficients == pytest.approx(TRUE_W, abs=0.15)
    assert m.rhr_offset == metrics.STRAP_RHR_OFFSET and m.rhr_offset_source == "assumed"
    pr.save(store, m)
    assert pr.active_model(store).coefficients == m.coefficients
    assert "active: personal" in pr.report(m)

    # one strap night after the imported ones
    last = dt.date(2026, 1, 1) + dt.timedelta(days=199)
    fill(store, dt.datetime.combine(last, dt.time(23), UTC), 6 * 3600, "SLEEP", 52)
    today = last + dt.timedelta(days=1)
    days = {d.date: d for d in metrics.compute_days(store, days=3, tz=UTC, today=today)}
    strap = days[today.isoformat()]
    assert strap.source == "strap" and strap.recovery_model == "personal" and strap.recovery is not None
    assert days[last.isoformat()].recovery_model == "whoop"
    default = {d.date: d for d in metrics.compute_days(store, days=3, tz=UTC, today=today, model=None)}
    assert default[today.isoformat()].recovery_model == "default"


def test_calibrate_keeps_default_when_it_does_better(tmp_path):
    # labels made by the default formula itself: the personal model can't beat a perfect fit
    nights = synth_nights(120)
    labels = [pr.default_score(nights[:i], nights[i]) for i in range(len(nights))]
    store = import_synthetic(tmp_path, nights, labels)
    m = pr.calibrate(store)
    assert m.default.mae < 0.01 and not m.active
    assert pr.PersonalRecoveryModel.from_json(json.loads(json.dumps(m.to_json()))) == m


def test_source_shift_measured_from_overlapping_nights(tmp_path):
    # strap nights read HRV 40 ms and RHR 52 bpm; WHOOP's export says 48 ms and 57 bpm for the same nights
    store = import_synthetic(tmp_path, [(48.0, 85.0, 57.0)] * 6, [60] * 6, start=dt.date(2026, 3, 2))
    for i in range(6):
        fill(store, dt.datetime(2026, 3, 1, 23, tzinfo=UTC) + dt.timedelta(days=i), 2 * 3600, "SLEEP", 52)
    shift = pr.source_shift(store, whoop_days(store), tz=UTC)
    assert shift["overlap_nights"] >= pr.MIN_OVERLAP_NIGHTS
    assert shift["rhr_offset"] == pytest.approx(5.0) and shift["rhr_offset_source"] == "measured"
    assert shift["hrv_ratio"] == pytest.approx(1.2) and shift["hrv_ratio_source"] == "measured"


def test_api_reports_model(tmp_path):
    db = tmp_path / "t.db"
    Store(db).close()
    app = App(str(db), demo_mode=False)
    assert app.recovery_model() == {"calibrated": False}
    s = Store(db)
    pr.save(s, pr.PersonalRecoveryModel(active=False, reason="test"))
    s.close()
    out = app.recovery_model()
    assert out["calibrated"] and out["active"] is False and out["reason"] == "test"
