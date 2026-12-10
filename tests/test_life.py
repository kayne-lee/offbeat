"""Synthetic-data tests for all WHOOP Life Group A features, CLI commands, and HTTP API endpoints."""
from __future__ import annotations

import datetime as dt
import json
import math
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from offbeat.baselines import assess
from offbeat.cli import main as cli_main
from offbeat.fitness import (
    daily_calories,
    detect_workouts,
    estimate_vo2_max,
    load_workout_labels,
    save_workout_label,
    strain_target,
    zone_boundaries,
    zones_from_samples,
)
from offbeat.healthspan import compute_healthspan
from offbeat.journal import compute_journal_impacts, load_entries, log_entry
from offbeat.life import (
    build_life_overview,
    compute_cycle_insights,
    health_monitor,
    load_period_starts,
    log_period_start,
    period_report,
)
from offbeat.metrics import Day
from offbeat.profile import UserProfile, load_profile, save_profile, update_profile
from offbeat.sleep_coach import nightly_respiratory_rate, sleep_coach, sleep_consistency_score
from offbeat.store import Sample, Store
from offbeat.stress import compute_day_stress
from offbeat.web.server import App, _handler


def _synth_days(n: int = 60, start: dt.date = dt.date(2026, 1, 1), rhr: float = 52.0, hrv: float = 65.0,
                asleep: float = 7.6, strain: float = 12.0, steps: int = 9000, skin: float = 33.8) -> list[Day]:
    out = []
    for i in range(n):
        d = start + dt.timedelta(days=i)
        out.append(Day(
            date=d.isoformat(),
            sleep_start="23:10",
            sleep_end="06:55",
            asleep_h=asleep,
            hrv_ms=hrv + (i % 5) - 2,
            resting_hr=rhr + ((i % 3) - 1) * 0.5,
            skin_temp_c=skin,
            spo2_pct=97.0,
            sleep_need_h=8.0,
            sleep_perf=92.0,
            recovery=72.0,
            strain=strain,
            steps=steps,
            max_hr=176 if i % 4 == 0 else 135,
            coverage_h=23.5,
            source="strap",
        ))
    return out


def _synth_rsa_sleep_samples(start_ts: int, duration_s: int = 900, target_rpm: float = 15.0) -> list[Sample]:
    """Generate synthetic SLEEP samples whose RR intervals are sinusoidally modulated at `target_rpm`."""
    f_hz = target_rpm / 60.0
    samples: list[Sample] = []
    t_beat = 0.0
    per_sec: dict[int, list[int]] = {}
    while t_beat < duration_s:
        # 60 bpm base (~1000 ms) modulated ±75 ms at respiratory frequency
        rr_ms = round(1000.0 + 75.0 * math.sin(math.tau * f_hz * t_beat))
        sec_idx = int(t_beat)
        per_sec.setdefault(sec_idx, []).append(rr_ms)
        t_beat += rr_ms / 1000.0
    for sec in range(duration_s):
        samples.append(Sample(
            t=start_ts + sec,
            hr=58,
            rr=tuple(per_sec.get(sec, ())),
            skin_c=33.9,
            spo2=97,
            state="SLEEP",
            steps=0,
            activity="still",
            dyn_accel_g=0.01,
        ))
    return samples


def _synth_day_samples(day: dt.date, tz=dt.timezone.utc) -> list[Sample]:
    """Full synthetic 24 h strap day: sleep 00:00-07:00, quiet morning, stressful midday, 30 min run 17:00-17:30."""
    base = int(dt.datetime.combine(day, dt.time(0), tz).timestamp())
    out: list[Sample] = []
    steps = 0
    for sec in range(0, 24 * 3600, 1):
        hour = sec / 3600.0
        if hour < 7.0:
            hr = 52
            rr = (1150,) if sec % 2 == 0 else (1140,)
            state, act, accel = "SLEEP", "still", 0.01
        elif 17.0 <= hour < 17.5:
            # 30-minute run
            hr = 165
            rr = (364, 364)
            state, act, accel = "WAKE", "run", 0.35
            steps = (steps + 2) % 65536
        elif 11.0 <= hour < 12.0:
            # Elevated non-active autonomic stress (high HR, low HRV, still)
            hr = 92
            rr = (650, 655)
            state, act, accel = "WAKE", "still", 0.02
        else:
            # Calm waking baseline (moderate HR, healthy HRV, still)
            hr = 64
            rr = (920,) if sec % 2 == 0 else (980,)
            state, act, accel = "WAKE", "still", 0.02
        out.append(Sample(base + sec, hr, rr, 33.8, 97 if state == "SLEEP" else None, state, steps, act, accel))
    return out


# --- 1. Profile -------------------------------------------------------------------------------------------------

def test_profile_empty_and_roundtrip(tmp_path):
    store = Store(tmp_path / "p.db")
    p0 = load_profile(store)
    assert p0.is_empty()
    assert p0.bmi() is None and p0.bmr_kcal() is None
    assert p0.max_hr_info([])["max_hr"] is None

    saved = update_profile(store, {"birth_year": 1990, "sex": "male", "height_cm": 180, "weight_kg": 75, "wake_time": "06:45"})
    assert saved.effective_age(dt.date(2026, 6, 1)) == 36
    assert saved.bmi() == 23.1
    assert saved.bmr_kcal(dt.date(2026, 6, 1)) == 1700.0
    assert saved.max_hr_info([], today=dt.date(2026, 6, 1))["source"] == "tanaka_2001"
    assert saved.max_hr_info([], today=dt.date(2026, 6, 1))["max_hr"] == round(208 - 0.7 * 36)

    # Credible observed max HR overrides Tanaka when >= 2 high-effort days exist.
    obs_info = saved.max_hr_info([192, 190, 140], today=dt.date(2026, 6, 1))
    assert obs_info["source"] == "observed" and obs_info["max_hr"] == 192

    # Validation errors
    with pytest.raises(ValueError):
        update_profile(store, {"sex": "invalid"})
    with pytest.raises(ValueError):
        update_profile(store, {"wake_time": "25:99"})
    with pytest.raises(ValueError):
        update_profile(store, {"unknown_field": 1})
    store.close()


# --- 2. VO2 Max -------------------------------------------------------------------------------------------------

def test_vo2_max_full_and_minimal_profile():
    days = _synth_days(30, rhr=50.0)
    full = UserProfile(birth_year=1992, sex="male", height_cm=178, weight_kg=74)
    res = estimate_vo2_max(days, full, today=dt.date(2026, 2, 1))
    assert res["available"] is True
    assert res["method"] == "nes_2011"
    assert 35.0 <= res["value"] <= 70.0
    assert res["uth_2004"] is not None and res["nes_2011"] is not None
    assert res["category"]["label"] in ("Below average", "Fair", "Good", "Excellent", "Superior")
    assert "not a clinical test" in res["disclaimer"].lower()

    # Empty profile still works via observed max HR + Uth (2004)!
    empty = UserProfile()
    res_empty = estimate_vo2_max(days, empty, today=dt.date(2026, 2, 1))
    assert res_empty["available"] is True
    assert res_empty["method"] == "uth_2004"

    # Empty profile + no credible max HR gracefully returns unavailable.
    low_hr_days = [Day(date=d.date, resting_hr=52.0, max_hr=120, source="strap") for d in days]
    res_none = estimate_vo2_max(low_hr_days, empty)
    assert res_none["available"] is False


# --- 3. Healthspan (Offbeat Age & Pace of Aging) ----------------------------------------------------------------

def test_healthspan_healthy_vs_unhealthy_and_pace():
    profile = UserProfile(birth_year=1986, sex="female", height_cm=166, weight_kg=60)
    today = dt.date(2026, 6, 1)
    healthy = _synth_days(60, rhr=48.0, asleep=7.6, steps=10500)
    h_res = compute_healthspan(
        healthy, profile,
        weekly_z13_min=240, weekly_z45_min=90, weekly_strength_min=60,
        prior_z13_min=160, prior_z45_min=40, prior_strength_min=30,
        today=today,
    )
    assert h_res["available"] is True
    assert h_res["chronological_age"] == 40
    assert h_res["age_offset_years"] < 0  # healthier than reference -> younger Offbeat Age
    assert h_res["offbeat_age"] < h_res["chronological_age"]
    assert h_res["pace_of_aging"] is not None and h_res["pace_of_aging"] < 1.0
    assert h_res["factors_used"] == 9

    sedentary = _synth_days(60, rhr=72.0, asleep=5.4, steps=2800)
    s_res = compute_healthspan(sedentary, profile, weekly_z13_min=40, weekly_z45_min=0, weekly_strength_min=0, today=today)
    assert s_res["available"] is True
    assert s_res["age_offset_years"] > h_res["age_offset_years"]

    # Empty profile still gives offset without chronological age.
    e_res = compute_healthspan(healthy, UserProfile(), today=today)
    assert e_res["available"] is True
    assert e_res["offbeat_age"] is None and e_res["age_offset_years"] is not None


# --- 4, 5, 8, 9. Zones, Calories, Strain Target, Workouts -------------------------------------------------------

def test_zones_calories_strain_and_workouts(tmp_path):
    profile = UserProfile(birth_year=1992, sex="male", height_cm=178, weight_kg=75)
    today = dt.date(2026, 5, 10)
    samples = _synth_day_samples(today)

    bounds = zone_boundaries(185, 56.0)
    assert bounds is not None and bounds["method"] == "karvonen_hrr"
    z = zones_from_samples(samples, bounds)
    assert z["available"] is True
    assert z["z4_5_min"] >= 25.0  # 30-min run at 158 bpm lands in Z4/Z5

    cal = daily_calories(samples, profile, rhr=56.0, steps=3600, today=today)
    assert cal["available"] is True
    assert cal["bmr_kcal"] > 1500
    assert cal["active_kcal"] > 200
    assert cal["total_kcal"] == cal["bmr_kcal"] + cal["active_kcal"]

    # Strain target across recovery zones
    assert strain_target(20)["zone"] == "red"
    assert strain_target(50)["zone"] == "yellow"
    st_g = strain_target(85, current_strain=16.5)
    assert st_g["zone"] == "green" and st_g["status"] == "in_target"

    # Workout auto-detection + persistent custom labeling
    store = Store(tmp_path / "w.db")
    detected = detect_workouts(samples, profile, hr_max=185, rhr=56.0, tz=dt.timezone.utc, today=today)
    assert len(detected) == 1
    w = detected[0]
    assert w["duration_min"] >= 28
    assert w["auto_label"] == "Running"
    assert w["calories_kcal"] > 200

    save_workout_label(store, w["id"], "Tempo Run")
    labels = load_workout_labels(store)
    detected2 = detect_workouts(samples, profile, hr_max=185, rhr=56.0, tz=dt.timezone.utc, labels=labels, today=today)
    assert detected2[0]["label"] == "Tempo Run" and detected2[0]["custom_label"] is True
    store.close()


# --- 6. Stress Monitor ------------------------------------------------------------------------------------------

def test_stress_monitor_excludes_activity_and_detects_arousal():
    today = dt.date(2026, 5, 10)
    samples = _synth_day_samples(today)
    days = _synth_days(20, start=today - dt.timedelta(days=19), rhr=52.0, hrv=70.0)
    normals = assess(days, today=today)
    res = compute_day_stress(samples, normals, days, today.isoformat())
    assert res["available"] is True
    assert res["activity_min"] >= 25  # 30-min run excluded as activity
    # Check midday stress hour (11:00-12:00 UTC) scored clearly higher than calm afternoon (14:00-15:00 UTC).
    base = int(dt.datetime.combine(today, dt.time(0), dt.timezone.utc).timestamp())
    midday = [p["score"] for p in res["points"] if p["score"] is not None and base + 11 * 3600 <= p["t"] < base + 12 * 3600]
    calm = [p["score"] for p in res["points"] if p["score"] is not None and base + 14 * 3600 <= p["t"] < base + 15 * 3600]
    assert midday and calm
    assert sum(midday) / len(midday) > sum(calm) / len(calm) + 0.8


# --- 7 & 10. Sleep Coach & Strap Respiratory Rate ---------------------------------------------------------------

def test_sleep_coach_and_rsa_respiratory_rate():
    # Regular short sleeper -> builds sleep debt, high consistency
    days = _synth_days(10, asleep=6.5, strain=14.0)
    profile = UserProfile(sleep_baseline_h=8.0, wake_time="06:30")
    sc = sleep_coach(days, profile)
    assert sc["debt_h"] > 2.0
    assert sc["tonight_need_h"] > 8.0
    assert sc["consistency"]["available"] is True and sc["consistency"]["score"] >= 95
    assert len(sc["plans"]) == 3 and sc["plans"][0]["goal"] == "peak"

    # Synthetic RR intervals modulated at 16.0 rpm -> RSA estimator recovers ~16.0 rpm
    sleep_samps = _synth_rsa_sleep_samples(1_790_000_000, duration_s=900, target_rpm=16.0)
    rpm = nightly_respiratory_rate(sleep_samps)
    assert rpm is not None and abs(rpm - 16.0) <= 0.6


# --- 11. Journal + Impact ---------------------------------------------------------------------------------------

def test_journal_impact_and_insufficient_data(tmp_path):
    store = Store(tmp_path / "j.db")
    start = dt.date(2026, 3, 1)
    days = []
    for i in range(30):
        d = start + dt.timedelta(days=i)
        # Alternate alcohol on even evenings -> next morning (odd days) has 20% lower recovery.
        alc_prev = (i % 2 == 1)
        days.append(Day(
            date=d.isoformat(),
            asleep_h=7.0 if alc_prev else 7.8,
            hrv_ms=48.0 if alc_prev else 68.0,
            resting_hr=56.0 if alc_prev else 51.0,
            recovery=50.0 if alc_prev else 75.0,
            strain=11.0,
            source="strap",
        ))
        if i < 29:
            log_entry(store, d.isoformat(), "alcohol", i % 2 == 0)
        if i < 4:
            log_entry(store, d.isoformat(), "sauna", True)

    entries = load_entries(store)
    impact = compute_journal_impacts(entries, days)
    by_key = {b["behavior"]: b for b in impact["behaviors"]}

    assert by_key["alcohol"]["status"] == "ok"
    rec_eff = by_key["alcohol"]["outcomes"]["recovery"]
    assert rec_eff["effect"] < -15.0 and rec_eff["significant"] is True

    # Sauna only has 4 entries -> explicitly insufficient_data
    assert by_key["sauna"]["status"] == "insufficient_data"
    store.close()


# --- 12, 13, 14. Reports, Health Monitor, Cycle Insights --------------------------------------------------------

def test_reports_health_monitor_and_cycle_insights(tmp_path):
    today = dt.date(2026, 5, 30)
    days = _synth_days(60, start=today - dt.timedelta(days=59), skin=33.7)
    # Inject a fever-like / body-strain spike on the last night AND luteal temp shift over last 5 nights.
    for i in range(-5, 0):
        days[i].skin_temp_c = 34.15
    days[-1].resting_hr = 61.0
    days[-1].hrv_ms = 34.0

    resp = {d.date: 15.0 for d in days}
    normals = assess(days, resp, today=today)
    hm = health_monitor(days, normals, resp)
    assert hm["available"] is True
    assert hm["out_of_range_count"] >= 1
    assert any(f["id"] == "body_strain" for f in hm["flags"])

    rep_w = period_report(days, "weekly")
    rep_m = period_report(days, "monthly")
    assert rep_w["span_days"] == 7 and rep_m["span_days"] == 30
    assert rep_w["metrics"]["recovery"]["current"] is not None

    # Cycle insights opt-in guard & biphasic shift detection
    store = Store(tmp_path / "c.db")
    off_profile = UserProfile(cycle_tracking=False)
    assert compute_cycle_insights(off_profile, [], days, today=today)["enabled"] is False

    on_profile = UserProfile(cycle_tracking=True)
    log_period_start(store, (today - dt.timedelta(days=48)).isoformat())
    log_period_start(store, (today - dt.timedelta(days=20)).isoformat())
    starts = load_period_starts(store)
    cyc = compute_cycle_insights(on_profile, starts, days, today=today)
    assert cyc["enabled"] is True and cyc["available"] is True
    assert cyc["avg_cycle_length"] == 28
    assert cyc["cycle_day"] == 21
    assert cyc["temp_shift_date"] is not None
    assert cyc["phase"] == "Luteal"
    assert "contraception" in cyc["disclaimer"].lower()
    store.close()


# --- CLI & HTTP API integration tests ---------------------------------------------------------------------------

def test_cli_life_commands(tmp_path, capsys):
    db = str(tmp_path / "cli.db")
    Store(db).close()

    assert cli_main(["--db", db, "profile", "--birth-year", "1991", "--sex", "female", "--height-cm", "168", "--weight-kg", "61", "--cycle-tracking", "--json"]) == 0
    prof = json.loads(capsys.readouterr().out)
    assert prof["birth_year"] == 1991 and prof["cycle_tracking"] is True

    assert cli_main(["--db", db, "journal", "log", "alcohol", "no", "--date", "2026-05-01", "--json"]) == 0
    j = json.loads(capsys.readouterr().out)
    assert j["behavior"] == "alcohol" and j["value"] is False

    assert cli_main(["--db", db, "cycle", "log", "2026-05-01", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["start_date"] == "2026-05-01"

    assert cli_main(["--db", db, "life", "--json"]) == 0
    ov = json.loads(capsys.readouterr().out)
    assert "vo2_max" in ov and "healthspan" in ov and "health_monitor" in ov

    assert cli_main(["--db", db, "report", "--period", "weekly", "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["period"] == "weekly"


@pytest.fixture
def life_server(tmp_path):
    started = []

    def start(demo: bool):
        db = tmp_path / f"srv_{demo}_{len(started)}.db"
        Store(db).close()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(App(str(db), demo)))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append(httpd)
        return f"http://127.0.0.1:{httpd.server_port}"

    yield start
    for h in started:
        h.shutdown()
        h.server_close()


def _http_json(url: str, method: str = "GET", body: dict | None = None, headers: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    with urllib.request.urlopen(req) as r:
        return r.status, json.loads(r.read())


def test_http_life_endpoints_and_same_origin(life_server):
    # Demo mode serves full populated Life overview and refuses POST writes with 409.
    demo_url = life_server(demo=True)
    status, ov = _http_json(demo_url + "/api/life?days=30")
    assert status == 200 and ov["demo"] is True
    assert ov["vo2_max"]["available"] is True
    assert ov["healthspan"]["available"] is True
    assert ov["stress"]["available"] is True
    assert ov["health_monitor"]["available"] is True
    assert ov["cycle"]["available"] is True
    assert len(ov["workouts"]) > 0

    for ep in ("/api/profile", "/api/journal", "/api/workouts/label", "/api/cycle"):
        with pytest.raises(urllib.error.HTTPError) as e:
            _http_json(demo_url + ep, method="POST", body={})
        assert e.value.code == 409

    # Non-demo mode enforces same-origin on every POST route and persists updates.
    live_url = life_server(demo=False)
    for ep in ("/api/profile", "/api/journal", "/api/workouts/label", "/api/cycle"):
        with pytest.raises(urllib.error.HTTPError) as e:
            _http_json(live_url + ep, method="POST", body={}, headers={"Origin": "https://evil.example"})
        assert e.value.code == 403

    status, p = _http_json(live_url + "/api/profile", method="POST", body={"birth_year": 1994, "height_cm": 175, "weight_kg": 70})
    assert status == 200 and p["bmi"] == 22.9

    status, j = _http_json(live_url + "/api/journal", method="POST", body={"date": "2026-05-05", "behavior": "meditation", "value": True})
    assert status == 200 and j["value"] is True

    status, wl = _http_json(live_url + "/api/workouts/label", method="POST", body={"workout_id": "strap:123", "label": "Track Intervals"})
    assert status == 200 and wl["label"] == "Track Intervals"

    status, cyc = _http_json(live_url + "/api/cycle", method="POST", body={"start_date": "2026-05-01"})
    assert status == 200 and cyc["start_date"] == "2026-05-01"

    status, rep = _http_json(live_url + "/api/reports?period=monthly")
    assert status == 200 and rep["period"] == "monthly"


def test_vo2_max_activity_index_aligns_with_rhr_gaps():
    today = dt.date(2026, 5, 30)
    profile = UserProfile(birth_year=1996, sex="male", height_cm=180.0, weight_kg=75.0)
    # 10 early gap days without RHR (low strain), followed by 20 active days with RHR (high strain)
    days = []
    for i in range(30):
        d = (today - dt.timedelta(days=29 - i)).isoformat()
        if i < 10:
            days.append(Day(date=d, strain=2.0, steps=1000, source="strap"))
        else:
            days.append(Day(date=d, resting_hr=50.0, strain=15.0, steps=12000, source="strap"))
    vo2_with_gaps = estimate_vo2_max(days, profile, today=today)
    vo2_without_gaps = estimate_vo2_max(days[10:], profile, today=today)
    assert vo2_with_gaps["value"] == vo2_without_gaps["value"]


def test_daily_calories_partial_day_bmr_matches_total():
    profile = UserProfile(birth_year=1996, sex="male", height_cm=180.0, weight_kg=75.0)
    # 2 hours of waking samples -> coverage_frac < 0.75 (partial day)
    t0 = 1_777_000_000
    samples = [Sample(t0 + i, 70, (), 34.0, None, "WAKE", None, "still", 0.01) for i in range(7200)]
    cal = daily_calories(samples, profile, rhr=52.0, steps=500, today=dt.date(2026, 5, 1))
    assert cal["partial"] is True
    assert cal["bmr_kcal"] + cal["active_kcal"] == cal["total_kcal"]


def test_strain_target_yellow_band_upper_bound():
    st = strain_target(66.9)
    assert st["zone"] == "yellow"
    assert 8.0 <= st["target_min"] <= 12.0
    assert st["target_max"] <= 14.5


def test_stress_anchor_normalizes_whoop_rhr_and_contained_workout():
    from offbeat.metrics import STRAP_RHR_OFFSET
    from offbeat.stress import _personal_anchor

    normals = [{"date": "2026-05-01", "source": "whoop", "metrics": {"resting_hr": {"baseline": 54.6}, "hrv_ms": {"baseline": 70.0}}}]
    rhr_b, hrv_b, _, _, src = _personal_anchor(normals, [], "2026-05-02")
    assert src == "personal_baseline"
    assert round(rhr_b, 1) == round(54.6 - STRAP_RHR_OFFSET, 1)
    assert hrv_b == 70.0

    # A 2-minute workout strictly contained inside a 5-minute bucket [t0, t0 + 300) must be excluded as activity
    t0 = 1_777_000_200  # aligned to 300s? align explicitly:
    t0 = (t0 // 300) * 300
    samples = [Sample(t0 + i, 65, (920,), 34.0, None, "WAKE", None, "still", 0.01) for i in range(300)]
    res = compute_day_stress(samples, normals, [], "2026-05-02", workout_spans=[(t0 + 60, t0 + 180)])
    assert res["activity_min"] == 5


def test_healthspan_pace_of_aging_uses_shared_factors():
    today = dt.date(2026, 5, 30)
    profile = UserProfile(birth_year=1996, sex="male", height_cm=180.0, weight_kg=75.0)
    # Identical sleep/RHR/strain across both 30-day halves, but steps only present in the second half
    days = []
    for i in range(60):
        d = (today - dt.timedelta(days=59 - i)).isoformat()
        days.append(Day(
            date=d,
            sleep_start="23:00",
            sleep_end="07:00",
            asleep_h=7.5,
            resting_hr=50.4 if i >= 30 else 55.0,
            strain=10.0,
            steps=10000 if i >= 30 else None,
            source="strap" if i >= 30 else "whoop",
        ))
    hs = compute_healthspan(days, profile, today=today)
    # Shared factors are identical across both windows -> no phantom Pace of Aging shift
    assert hs["pace_of_aging"] == 1.0


def test_period_report_normalizes_rhr_across_sources():
    today = dt.date(2026, 5, 14)
    days = []
    for i in range(14):
        d = (today - dt.timedelta(days=13 - i)).isoformat()
        if i < 7:
            # WHOOP week: 54.6 bpm
            days.append(Day(date=d, resting_hr=54.6, asleep_h=7.5, source="whoop"))
        else:
            # Strap week: 50.0 bpm (+4.6 offset == 54.6 on WHOOP scale -> 0.0 delta)
            days.append(Day(date=d, resting_hr=50.0, asleep_h=7.5, source="strap"))
    rep = period_report(days, "weekly")
    assert rep["metrics"]["resting_hr"]["delta"] == 0.0
