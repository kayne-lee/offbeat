"""Synthetic tests for multi-sport activity detection, classification, personal templates, and feedback."""
from __future__ import annotations

import datetime as dt
import json
import math
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from offbeat.activities import (
    PersonalSportModel,
    SPORT_CATALOG,
    classify_activity,
    extract_activity_features,
    load_activity_feedback,
    merge_activities,
    restore_activity,
    save_activity_feedback,
)
from offbeat.fitness import detect_workouts
from offbeat.profile import UserProfile
from offbeat.store import Sample, Store
from offbeat.web.server import App, _handler

UTC = dt.timezone.utc


def _synth_session(
    start_ts: int,
    duration_min: int,
    *,
    hr_base: int,
    hr_amp: int = 0,
    spm: int = 0,
    spm_bursty: bool = False,
    activity: str = "still",
    accel_base: float = 0.05,
    accel_spike: float = 0.0,
    grav_omega: float = 0.0,
    temp_start: float = 33.5,
    temp_end: float = 33.5,
) -> list[Sample]:
    """Generate synthetic 1 Hz samples for a single workout session."""
    n = duration_min * 60
    samples: list[Sample] = []
    steps = 0.0
    for i in range(n):
        minute = i // 60
        hr = hr_base + (hr_amp if (minute % 2 == 0) else -hr_amp)
        cur_spm = spm * (1.8 if (spm_bursty and minute % 2 == 0) else (0.2 if spm_bursty else 1.0))
        steps += cur_spm / 60.0
        # Periodic spike every 15 s when accel_spike > 0
        acc = accel_spike if (accel_spike > 0 and i % 15 == 0) else accel_base
        gx = math.cos(grav_omega * i) if grav_omega > 0 else 0.0
        gy = math.sin(grav_omega * i) if grav_omega > 0 else 0.0
        gz = 0.9 if grav_omega == 0 else 0.3
        temp = temp_start + (temp_end - temp_start) * (i / max(1, n - 1))
        samples.append(Sample(
            t=start_ts + i,
            hr=max(45, hr),
            rr=(int(60000 / max(45, hr)),),
            skin_c=round(temp, 2),
            spo2=None,
            state="WAKE",
            steps=int(steps) % 65536,
            activity=activity,
            dyn_accel_g=acc,
            gravity_x=gx,
            gravity_y=gy,
            gravity_z=gz,
            cadence_raw=int(cur_spm),
        ))
    return samples


def test_sport_catalog_has_25_plus_sports():
    assert len(SPORT_CATALOG) >= 25
    for expected in ("Running", "Walking", "Cycling", "Volleyball", "Basketball", "Weightlifting", "Yoga", "Sauna"):
        assert expected in SPORT_CATALOG


def test_zero_shot_classifier_separates_core_archetypes():
    t0 = int(dt.datetime(2026, 5, 10, 17, 0, tzinfo=UTC).timestamp())

    # Running: high steady HR, high steady cadence, run activity_class
    run_s = _synth_session(t0, 30, hr_base=160, hr_amp=1, spm=160, activity="run", accel_base=0.55)
    run_clf = classify_activity(extract_activity_features(run_s, 195, 52, tz=UTC))
    assert run_clf["sport"] == "Running"
    assert len(run_clf["candidates"]) == 3

    # Cycling: sustained high HR, near-zero steps, low wrist gravity change
    cyc_s = _synth_session(t0, 40, hr_base=145, hr_amp=2, spm=4, activity="still", accel_base=0.09, grav_omega=0.04)
    cyc_clf = classify_activity(extract_activity_features(cyc_s, 195, 52, tz=UTC))
    assert cyc_clf["sport"] in ("Cycling", "Spin")

    # Weightlifting / Strength: moderate oscillating HR, low steps, bursty peak-g + wrist rotation
    lift_s = _synth_session(
        t0, 45, hr_base=116, hr_amp=7, spm=18, spm_bursty=True, activity="still",
        accel_base=0.12, accel_spike=0.55, grav_omega=0.22,
    )
    lift_clf = classify_activity(extract_activity_features(lift_s, 195, 52, tz=UTC))
    assert lift_clf["sport"] in ("Weightlifting", "Strength Trainer", "Functional Fitness")

    # Sauna: elevated HR, near-zero motion, +1.8 C skin temp rise
    sauna_s = _synth_session(
        t0, 20, hr_base=112, hr_amp=1, spm=0, activity="still",
        accel_base=0.01, grav_omega=0.01, temp_start=33.5, temp_end=35.3,
    )
    sauna_clf = classify_activity(extract_activity_features(sauna_s, 195, 52, tz=UTC))
    assert sauna_clf["sport"] == "Sauna"

    # Table Tennis: moderate-low HR (~85 bpm) with high wrist acceleration & rotation
    tt_s = _synth_session(
        t0, 35, hr_base=85, hr_amp=4, spm=35, spm_bursty=True, activity="still",
        accel_base=0.30, accel_spike=1.20, grav_omega=0.36,
    )
    tt_clf = classify_activity(extract_activity_features(tt_s, 195, 52, tz=UTC))
    assert tt_clf["sport"] == "Table Tennis"

    # Low-strain daily movement (~88 bpm, 15 min) must NOT trigger false-positive auto-detection
    chore_s = _synth_session(t0, 15, hr_base=88, hr_amp=2, spm=45, activity="walk", accel_base=0.22)
    assert detect_workouts(chore_s, UserProfile(birth_year=1996, sex="male"), 195, 52, tz=UTC) == []


def test_few_shot_personal_volleyball_adaptation(tmp_path):
    """After confirming 3 Volleyball sessions on Tuesday evenings, a similar court session ranks Volleyball #1."""
    store = Store(tmp_path / "vb.db")
    # Build 3 confirmed Tuesday 19:00 Volleyball sessions
    for week in range(3):
        t = int(dt.datetime(2026, 5, 5 + 7 * week, 19, 0, tzinfo=UTC).timestamp())  # Tuesdays
        s = _synth_session(
            t, 60, hr_base=138, hr_amp=6, spm=65, spm_bursty=True, activity="still",
            accel_base=0.28, accel_spike=1.15, grav_omega=0.26,
        )
        feat = extract_activity_features(s, 195, 52, tz=UTC)
        save_activity_feedback(store, f"strap:{t}", "confirmed", label="Volleyball", features=feat.to_dict())

    personal = PersonalSportModel.from_store(store)
    # New Tuesday 19:00 court session
    t_new = int(dt.datetime(2026, 5, 26, 19, 0, tzinfo=UTC).timestamp())
    s_new = _synth_session(
        t_new, 55, hr_base=136, hr_amp=6, spm=62, spm_bursty=True, activity="still",
        accel_base=0.29, accel_spike=1.10, grav_omega=0.25,
    )
    res = classify_activity(extract_activity_features(s_new, 195, 52, tz=UTC), personal=personal)
    assert res["sport"] == "Volleyball"
    assert res["candidates"][0]["source"] == "personal"
    assert "Volleyball sessions you labelled" in res["reason"]
    store.close()


def test_dismiss_false_positive_and_merge_spans(tmp_path):
    store = Store(tmp_path / "fb.db")
    profile = UserProfile(birth_year=1996, sex="male", height_cm=180.0, weight_kg=75.0)
    t0 = int(dt.datetime(2026, 5, 10, 10, 0, tzinfo=UTC).timestamp())
    # Two sessions separated by 12 minutes (> max_gap_min=4)
    s1 = _synth_session(t0, 15, hr_base=148, spm=150, activity="run", accel_base=0.50)
    gap = _synth_session(t0 + 15 * 60, 12, hr_base=72, spm=0, activity="still", accel_base=0.02)
    s2 = _synth_session(t0 + 27 * 60, 15, hr_base=146, spm=148, activity="run", accel_base=0.48)
    samples = s1 + gap + s2

    ws = detect_workouts(samples, profile, 195, 52, tz=UTC)
    assert len(ws) == 2

    # Dismissing the second hides it
    save_activity_feedback(store, ws[1]["id"], "dismissed")
    ws_after_dismiss = detect_workouts(samples, profile, 195, 52, tz=UTC, feedback=load_activity_feedback(store))
    assert len(ws_after_dismiss) == 1
    assert ws_after_dismiss[0]["id"] == ws[0]["id"]

    # Merging both combines them into one confirmed span
    merge_activities(
        store,
        [ws[0]["id"], ws[1]["id"]],
        start_ts=ws[0]["start_ts"],
        end_ts=ws[1]["end_ts"],
        label="Running",
        features=ws[0]["features"],
    )
    ws_merged = detect_workouts(samples, profile, 195, 52, tz=UTC, feedback=load_activity_feedback(store))
    assert len(ws_merged) == 1
    assert ws_merged[0]["duration_min"] == 42
    assert ws_merged[0]["feedback_status"] == "confirmed"
    store.close()


def _strength_sets(t0: int, sets: int, *, set_min: int = 4, rest_min: int = 5, rest_hr: int = 86) -> list[Sample]:
    """Sets at ~125 bpm with wrist bursts, separated by rests where HR stays well above resting."""
    out: list[Sample] = []
    t = t0
    for i in range(sets):
        out += _synth_session(t, set_min, hr_base=125, hr_amp=4, spm=15, spm_bursty=True,
                              accel_base=0.15, accel_spike=0.6, grav_omega=0.25)
        t += set_min * 60
        if i < sets - 1:
            out += _synth_session(t, rest_min, hr_base=rest_hr, hr_amp=2, spm=5, accel_base=0.04)
            t += rest_min * 60
    return out


def test_strength_session_with_rests_between_sets_is_one_workout():
    profile = UserProfile(birth_year=1996, sex="male", height_cm=180.0, weight_kg=75.0)
    t0 = int(dt.datetime(2026, 5, 10, 14, 0, tzinfo=UTC).timestamp())
    samples = _strength_sets(t0, 4)  # 4 x 4 min sets, 5 min rests: no single fragment reaches 15 min
    ws = detect_workouts(samples, profile, 195, 52, tz=UTC)
    assert len(ws) == 1
    assert ws[0]["start_ts"] == t0
    assert ws[0]["duration_min"] == 4 * 4 + 3 * 5


def test_rest_bridge_needs_elevated_hr_and_short_gap():
    profile = UserProfile(birth_year=1996, sex="male", height_cm=180.0, weight_kg=75.0)
    t0 = int(dt.datetime(2026, 5, 10, 14, 0, tzinfo=UTC).timestamp())
    # Back to near resting between bursts: separate short efforts, not a workout.
    assert detect_workouts(_strength_sets(t0, 4, rest_hr=66), profile, 195, 52, tz=UTC) == []
    # Rests longer than the bridge limit: not joined either.
    assert detect_workouts(_strength_sets(t0, 4, rest_min=12), profile, 195, 52, tz=UTC) == []


def test_rest_bridge_keeps_ids_the_person_already_touched(tmp_path):
    store = Store(tmp_path / "fb.db")
    profile = UserProfile(birth_year=1996, sex="male", height_cm=180.0, weight_kg=75.0)
    t0 = int(dt.datetime(2026, 5, 10, 14, 0, tzinfo=UTC).timestamp())
    warmup = _synth_session(t0, 4, hr_base=125, hr_amp=4, spm=15, spm_bursty=True,
                            accel_base=0.15, accel_spike=0.6, grav_omega=0.25)
    rest = _synth_session(t0 + 4 * 60, 5, hr_base=88, hr_amp=2, spm=5, accel_base=0.04)
    main_t = t0 + 9 * 60
    main = _synth_session(main_t, 20, hr_base=128, hr_amp=4, spm=15, spm_bursty=True,
                          accel_base=0.15, accel_spike=0.6, grav_omega=0.25)
    samples = warmup + rest + main
    save_activity_feedback(store, f"strap:{main_t}", "confirmed", label="Strength Trainer")
    ws = detect_workouts(samples, profile, 195, 52, tz=UTC, feedback=load_activity_feedback(store))
    assert [w["id"] for w in ws] == [f"strap:{main_t}"]
    assert ws[0]["label"] == "Strength Trainer"
    store.close()


def test_restore_undoes_a_dismissal(tmp_path):
    store = Store(tmp_path / "fb.db")
    profile = UserProfile(birth_year=1996, sex="male", height_cm=180.0, weight_kg=75.0)
    t0 = int(dt.datetime(2026, 5, 10, 10, 0, tzinfo=UTC).timestamp())
    samples = _synth_session(t0, 20, hr_base=148, spm=150, activity="run", accel_base=0.50)
    wid = detect_workouts(samples, profile, 195, 52, tz=UTC)[0]["id"]
    save_activity_feedback(store, wid, "dismissed", label="Running")
    assert detect_workouts(samples, profile, 195, 52, tz=UTC, feedback=load_activity_feedback(store)) == []
    assert restore_activity(store, wid)["status"] == "restored"
    assert [w["id"] for w in detect_workouts(samples, profile, 195, 52, tz=UTC,
                                             feedback=load_activity_feedback(store))] == [wid]
    with pytest.raises(ValueError):
        restore_activity(store, wid)  # nothing left to undo
    store.close()


def _gym_session(start_ts: int, minutes: int = 32) -> list[Sample]:
    """Strength session as a wrist sees it on a gym floor: walking between stations, lots of wrist motion."""
    return _synth_session(start_ts, minutes, hr_base=114, hr_amp=5, spm=45, spm_bursty=True, activity="walk",
                          accel_base=0.30, accel_spike=1.1, grav_omega=0.40)


def _whoop_workout(start: str, sport: str, avg_hr: int, max_hr: int, minutes: int) -> tuple[str, dict]:
    return (f"{start}|{sport}", {"Workout start time": start, "Activity name": sport, "Average HR (bpm)": str(avg_hr),
                                 "Max HR (bpm)": str(max_hr), "Duration (min)": str(minutes)})


def test_strap_labels_outweigh_whoop_hr_only_profiles(tmp_path):
    """WHOOP-logged lifting (long, low average HR) must not hide what the person's labelled strap sessions show,
    and an HR-only WHOOP profile (Hiking) must not win on heart rate alone."""
    store = Store(tmp_path / "p.db")
    rows = [_whoop_workout(f"2026-04-{d:02d} 14:00:00", "Strength Trainer", 90, 130, 200) for d in range(1, 29)]
    rows += [_whoop_workout(f"2026-03-{d:02d} 14:00:00", "Hiking", 113, 130, 30) for d in range(1, 21)]
    store.save_whoop_rows("workouts", rows)
    day = int(dt.datetime(2026, 5, 4, 14, 0, tzinfo=UTC).timestamp())
    for i in range(2):  # two labelled gym sessions on the strap
        t = day + i * 86400
        feat = extract_activity_features(_gym_session(t), 195, 50, tz=UTC)
        save_activity_feedback(store, f"strap:{t}", "confirmed", label="Strength Trainer",
                               start_ts=t, end_ts=t + 32 * 60, features=feat.to_dict())
    model = PersonalSportModel.from_store(store)
    assert model.templates["Strength Trainer"].strap_count == 2
    assert model.templates["Strength Trainer"].avg_hr > 105  # from the strap sessions, not WHOOP's 90

    new = extract_activity_features(_gym_session(day + 3 * 86400, 30), 195, 50, tz=UTC)
    clf = classify_activity(new, personal=model)
    assert clf["sport"] == "Strength Trainer"
    assert "you labelled" in clf["reason"]
    store.close()


def test_same_session_confirmed_twice_counts_once(tmp_path):
    store = Store(tmp_path / "p.db")
    t = int(dt.datetime(2026, 5, 4, 14, 0, tzinfo=UTC).timestamp())
    feat = extract_activity_features(_gym_session(t), 195, 50, tz=UTC).to_dict()
    save_activity_feedback(store, f"strap:{t}", "confirmed", label="Strength Trainer",
                           start_ts=t, end_ts=t + 40 * 60, features=feat)
    save_activity_feedback(store, f"strap:{t + 300}", "confirmed", label="Strength Trainer",
                           start_ts=t + 300, end_ts=t + 32 * 60, features=feat)
    assert PersonalSportModel.from_store(store).templates["Strength Trainer"].strap_count == 1
    store.close()


def test_restore_keeps_a_label_the_person_gave(tmp_path):
    from offbeat.fitness import save_workout_label

    store = Store(tmp_path / "p.db")
    t = int(dt.datetime(2026, 5, 4, 14, 0, tzinfo=UTC).timestamp())
    feat = extract_activity_features(_gym_session(t), 195, 50, tz=UTC).to_dict()
    wid = f"strap:{t}"
    save_workout_label(store, wid, "Strength Trainer")
    save_activity_feedback(store, wid, "confirmed", label="Strength Trainer", start_ts=t, end_ts=t + 1920,
                           features=feat)
    save_activity_feedback(store, wid, "dismissed")
    assert restore_activity(store, wid)["label"] == "Strength Trainer"
    fb = load_activity_feedback(store)[wid]
    assert fb["status"] == "confirmed" and fb["features"] == feat
    assert PersonalSportModel.from_store(store).templates["Strength Trainer"].strap_count == 1
    store.close()


def test_http_day_activities_and_feedback_endpoint(tmp_path):
    db = tmp_path / "srv.db"
    store = Store(db)
    t0 = int(dt.datetime(2026, 5, 10, 14, 0, tzinfo=UTC).timestamp())
    sess = _synth_session(t0, 20, hr_base=155, spm=158, activity="run", accel_base=0.55)
    with store.db:
        store.db.executemany(
            "INSERT INTO biometrics VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(s.t, i, s.hr, json.dumps(list(s.rr)), s.skin_c, s.spo2, s.state, s.activity, s.steps, s.dyn_accel_g)
             for i, s in enumerate(sess)],
        )
    store.close()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(App(str(db), False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        with urllib.request.urlopen(f"{base}/api/day?date=2026-05-10") as r:
            day_data = json.loads(r.read())
        assert len(day_data["activities"]) == 1
        act = day_data["activities"][0]
        assert act["label"] == "Running"
        assert len(day_data["sport_catalog"]) >= 25

        # Relabel via /api/workouts/feedback
        req = urllib.request.Request(
            f"{base}/api/workouts/feedback",
            data=json.dumps({
                "action": "relabel",
                "workout_id": act["id"],
                "label": "Soccer",
                "start_ts": act["start_ts"],
                "end_ts": act["end_ts"],
                "features": act["features"],
            }).encode(),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req) as r:
            assert r.status == 200
            fb = json.loads(r.read())
            assert fb["label"] == "Soccer" and fb["status"] == "confirmed"

        # Verify persisted relabel on next GET /api/day
        with urllib.request.urlopen(f"{base}/api/day?date=2026-05-10") as r:
            day_data2 = json.loads(r.read())
        assert day_data2["activities"][0]["label"] == "Soccer"
        assert day_data2["activities"][0]["feedback_status"] == "confirmed"

        # Dismiss, then Undo (restore) brings it back
        def post_fb(payload: dict) -> dict:
            r = urllib.request.Request(f"{base}/api/workouts/feedback", data=json.dumps(payload).encode(),
                                       method="POST", headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(r) as resp:
                return json.loads(resp.read())

        def day_ids() -> list[str]:
            with urllib.request.urlopen(f"{base}/api/day?date=2026-05-10") as resp:
                return [a["id"] for a in json.loads(resp.read())["activities"]]

        post_fb({"action": "dismiss", "workout_id": act["id"], "label": "Soccer"})
        assert day_ids() == []
        assert post_fb({"action": "restore", "workout_id": act["id"]})["status"] == "restored"
        assert day_ids() == [act["id"]]

        # Cross-origin POST is refused with 403
        bad = urllib.request.Request(
            f"{base}/api/workouts/feedback",
            data=json.dumps({"action": "dismiss", "workout_id": act["id"]}).encode(),
            method="POST",
            headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
        )
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(bad)
        assert e.value.code == 403
    finally:
        httpd.shutdown()
        httpd.server_close()
