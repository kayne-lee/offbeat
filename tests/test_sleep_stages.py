"""Sleep stages on synthetic nights. Nothing here comes from a real person."""
import datetime as dt
import json
import math
import random
import threading
import urllib.error
import urllib.request

import pytest

from offbeat import metrics
from offbeat import sleep_stages as ss
from offbeat.store import Sample, Store

LOCAL = dt.datetime.now().astimezone().tzinfo
WAKE_DATE = dt.date(2026, 12, 2)


def synth_night(start: int, hours: float = 7.0, seed: int = 1, motion: bool = True, hr: bool = True) -> list[Sample]:
    """Made-up per-second records with sleep-like structure: 90-minute cycles, deep sleep early with low and
    steady heart rate, REM late with higher and more variable heart rate, short awakenings with movement."""
    r = random.Random(seed)
    out = []
    wake_left = 0
    level = 56.0
    for i in range(int(hours * 3600)):
        minutes = i / 60
        cycle, phase = divmod(minutes, 90)
        if wake_left == 0 and r.random() < 1 / 2400:
            wake_left = r.randint(60, 400)
        if wake_left:
            wake_left -= 1
            stage = "wake"
        elif 0.15 <= phase / 90 < 0.15 + max(0.0, 0.45 - 0.12 * cycle):
            stage = "deep"
        elif phase / 90 > 1 - min(0.45, 0.1 + 0.08 * cycle):
            stage = "rem"
        else:
            stage = "light"
        target = {"wake": 68, "light": 56, "deep": 50, "rem": 60}[stage]
        level += (target - level) * 0.01 + r.gauss(0, 0.3 if stage != "rem" else 0.8)
        bpm = round(level)
        accel = abs(r.gauss(0, 0.002)) + (r.random() * 0.08 if stage == "wake" and r.random() < 0.5 else 0)
        beat = round(60000 / bpm)
        out.append(Sample(start + i, bpm if hr else None, (beat, beat + r.randint(-20, 20)) if hr else (), 34.0, 97,
                          "SLEEP", None, accel if motion else None))
    return out


def save(store: Store, samples: list[Sample]) -> None:
    with store.db:
        store.db.executemany("INSERT INTO biometrics VALUES (?,?,?,?,?,?,?,?,?,?)",
                             [(s.t, 0, s.hr, json.dumps(list(s.rr)), s.skin_c, s.spo2, s.state, "still", s.steps, s.accel)
                              for s in samples])


def night_start(date: dt.date, tz=LOCAL) -> int:
    return int(dt.datetime.combine(date - dt.timedelta(days=1), dt.time(23), tz).timestamp())


def logpost(samples: list[Sample]) -> list[list[float]]:
    return ss.night_logpost(samples, samples[0].t, samples[-1].t)


# --- features and inference ---------------------------------------------------------------------------------------

def test_model_file_matches_code():
    model = ss.load_model()
    assert tuple(model["stages"]) == ss.STAGES and tuple(model["features"]) == ss.FEATURES
    assert len(model["coef"]) == 4 and all(len(c) == len(ss.FEATURES) for c in model["coef"])
    assert "Attribution" in model["training"]["licence"]


def test_hypnogram_shape():
    samples = synth_night(1_800_000_000)
    epochs = ss.hypnogram(logpost(samples), samples[0].t)
    assert len(epochs) == 7 * 3600 // 30
    assert [e["t"] for e in epochs[:3]] == [samples[0].t, samples[0].t + 30, samples[0].t + 60]
    assert {e["stage"] for e in epochs} <= set(ss.STAGES)
    assert len({e["stage"] for e in epochs}) >= 3  # a structured night is not one flat stage
    assert all(abs(sum(e["p"]) - 1) < 0.01 for e in epochs)
    totals = ss.totals_h(epochs)
    assert abs(sum(totals.values()) - 7) < 0.05


def test_deterministic():
    samples = synth_night(1_800_000_000, seed=5)
    a = ss.hypnogram(logpost(samples), samples[0].t)
    b = ss.hypnogram(ss.night_logpost(list(samples), samples[0].t, samples[-1].t), samples[0].t)
    assert a == b


def test_motion_scale_does_not_matter():
    """Features are ranks within the night, so motion in other units gives the same stages."""
    samples = synth_night(1_800_000_000, seed=2)
    scaled = [Sample(s.t, s.hr, s.rr, s.skin_c, s.spo2, s.state, s.steps, s.accel * 9.81) for s in samples]
    assert ss.decode(logpost(samples), ss.load_model()) == ss.decode(logpost(scaled), ss.load_model())


def test_missing_data_gives_nothing():
    t0 = 1_800_000_000
    assert ss.night_logpost(synth_night(t0, motion=False), t0, t0 + 7 * 3600 - 1) is None
    assert ss.night_logpost(synth_night(t0, hr=False), t0, t0 + 7 * 3600 - 1) is None
    assert ss.night_logpost(synth_night(t0, hours=0.4), t0, t0 + 1440) is None  # under 30 minutes
    # heart rate in only the first third of the night is not enough
    patchy = [s if s.t < t0 + 7 * 1200 else Sample(s.t, None, (), None, None, "SLEEP", None, s.accel)
              for s in synth_night(t0)]
    assert ss.night_logpost(patchy, t0, t0 + 7 * 3600 - 1) is None


def test_rr_only_heart_rate_is_used():
    t0 = 1_800_000_000
    rr_only = [Sample(s.t, None, s.rr, s.skin_c, s.spo2, s.state, s.steps, s.accel) for s in synth_night(t0)]
    hr, _ = ss.strap_series(rr_only, t0, t0 + 10)
    assert all(v is not None and 40 < v < 90 for v in hr)
    assert ss.night_logpost(rr_only, t0, t0 + 7 * 3600 - 1) is not None


def test_feature_helpers():
    assert ss._rank([3, 1, 2]) == [1.0, 0.0, 0.5]
    assert ss._rank([5, 5, 5]) == [0.5, 0.5, 0.5]
    assert ss._fill([None, 1.0, None, 3.0, None]) == [1.0, 1.0, 2.0, 3.0, 3.0]
    assert ss._gauss([2.0] * 10, 2.0) == pytest.approx([2.0] * 10)


# --- personalisation ----------------------------------------------------------------------------------------------

def history(n: int, shares=(0.05, 0.45, 0.30, 0.20), start=dt.date(2026, 6, 1)) -> dict[str, list[float]]:
    return {(start + dt.timedelta(days=i)).isoformat(): [s * 480 for s in shares] for i in range(n)}


def test_personalisation_shifts_proportions_toward_history():
    model = ss.load_model()
    nights = [(f"2026-11-{i + 1:02d}", logpost(synth_night(1_800_000_000 + i * 86400, seed=10 + i)))
              for i in range(6)]
    target_deep = 0.30
    p = ss.personalise(nights, history(20), model)
    assert p.used, p.reason
    assert p.offsets[2] > 0  # deep favoured
    assert p.heldout_error_personal < p.heldout_error_default

    def deep_share(offsets):
        stages = [s for _, lp in nights for s in ss.decode(lp, model, offsets)]
        return ss.proportions(stages)[2]

    before, after = deep_share(None), deep_share(p.offsets)
    assert abs(after - target_deep) < abs(before - target_deep)
    # the hypnogram carries the personalised probabilities too
    epochs = ss.hypnogram(nights[0][1], 0, p, model)
    assert ss.proportions([ss.STAGES.index(e["stage"]) for e in epochs]) != \
        ss.proportions(ss.decode(nights[0][1], model))


def test_personalisation_needs_enough_history():
    model = ss.load_model()
    nights = [("2026-11-01", logpost(synth_night(1_800_000_000)))]
    p = ss.personalise(nights, history(3), model)
    assert not p.used and "WHOOP" in p.reason and p.offsets == [0.0] * 4
    p = ss.personalise(nights, history(10), model)
    assert not p.used and "strap nights" in p.reason and p.target is not None


def test_whoop_history_skips_naps(tmp_path):
    store = Store(tmp_path / "t.db")
    row = {"Wake onset": "2026-11-02 07:00:00", "Nap": "false", "Awake duration (min)": "30",
           "Light sleep duration (min)": "200", "Deep (SWS) duration (min)": "100", "REM duration (min)": "110"}
    nap = dict(row, **{"Wake onset": "2026-11-03 15:00:00", "Nap": "true"})
    store.save_whoop_rows("sleeps", [("a", row), ("b", nap)])
    assert ss.whoop_history(store) == {"2026-11-02": [30.0, 200.0, 100.0, 110.0]}


# --- Day totals and the endpoint ----------------------------------------------------------------------------------

def test_day_gets_stage_totals(tmp_path):
    store = Store(tmp_path / "t.db")
    save(store, synth_night(night_start(WAKE_DATE, dt.timezone.utc)))
    d = metrics.compute_days(store, days=1, tz=dt.timezone.utc, today=WAKE_DATE)[0]
    assert d.stages_by == "model"
    assert abs(d.wake_h + d.light_h + d.deep_h + d.rem_h - 7) < 0.05
    assert d.deep_h > 0 and d.rem_h > 0


def test_day_without_motion_has_no_stages(tmp_path):
    store = Store(tmp_path / "t.db")
    save(store, synth_night(night_start(WAKE_DATE, dt.timezone.utc), motion=False))
    d = metrics.compute_days(store, days=1, tz=dt.timezone.utc, today=WAKE_DATE)[0]
    assert d.asleep_h is not None and d.stages_by is None and d.deep_h is None


def test_whoop_day_carries_whoop_stages():
    from offbeat.whoop_export import cycle_to_day

    d = cycle_to_day({"Cycle start time": "2026-11-01 22:00:00", "Wake onset": "2026-11-02 07:00:00",
                      "Light sleep duration (min)": "240", "Deep (SWS) duration (min)": "90",
                      "REM duration (min)": "120", "Awake duration (min)": "30"})
    assert (d.wake_h, d.light_h, d.deep_h, d.rem_h, d.stages_by) == (0.5, 4.0, 1.5, 2.0, "whoop")


@pytest.fixture
def server(tmp_path):
    from http.server import ThreadingHTTPServer

    from offbeat.web.server import App, _handler

    def start(demo: bool = False):
        db = tmp_path / "t.db"
        store = Store(db)
        save(store, synth_night(night_start(WAKE_DATE)))
        store.close()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(App(str(db), demo)))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return f"http://127.0.0.1:{httpd.server_port}"

    servers = []
    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def get(url: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_stages_endpoint(server):
    base = server()
    status, body = get(f"{base}/api/stages?date={WAKE_DATE}")
    assert status == 200
    assert body["stages"] == list(ss.STAGES) and body["epoch_s"] == 30
    assert len(body["epochs"]) == 7 * 3600 // 30
    assert body["epochs"][0]["t"] == body["start"] == night_start(WAKE_DATE)
    assert set(body["totals_h"]) == set(ss.STAGES)
    assert body["model"]["personalised"] is False
    assert body["personalisation"]["whoop_nights"] == 0 and not body["personalisation"]["used"]

    status, body = get(f"{base}/api/stages?date=2026-11-20")
    assert status == 200 and body["epochs"] == [] and body["reason"]

    status, body = get(f"{base}/api/stages?date=not-a-date")
    assert status == 400
    status, body = get(f"{base}/api/stages")
    assert status == 400


def test_stages_endpoint_demo(server):
    base = server(demo=True)
    status, body = get(f"{base}/api/stages?date={WAKE_DATE}")
    assert status == 200 and body["epochs"] and body["model"]["name"] == "demo"
    assert {e["stage"] for e in body["epochs"]} == set(ss.STAGES)
    assert math.isclose(sum(body["totals_h"].values()), len(body["epochs"]) / 120, abs_tol=0.05)
