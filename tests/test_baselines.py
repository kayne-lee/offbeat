import datetime as dt

from offbeat import baselines, cli
from offbeat.metrics import STRAP_RHR_OFFSET, Day
from offbeat.store import Store
from offbeat.whoop_export import import_export
from test_whoop_export import cycle, make_zip

DIAGNOSTIC_WORDS = ("covid", "flu", "infection", "infected", "sick", "illness", "disease", "fever", "diagnos")


def synth_day(index: int, *, start: dt.date = dt.date(2026, 11, 1), source: str | None = "strap", **overrides) -> Day:
    """Synthetic day with gentle deterministic variation around steady personal values."""
    d = start + dt.timedelta(days=index)
    jitter = (-2, -1, 0, 1, 2, -1, 1)[index % 7]
    mins = -10 + jitter * 8  # around 23:50, crossing midnight on +2 -> 00:06
    tot = mins % 1440
    defaults = dict(
        date=d.isoformat(),
        sleep_start=f"{tot // 60:02d}:{tot % 60:02d}",
        sleep_end="07:15",
        asleep_h=round(7.4 + jitter * 0.15, 2),
        hrv_ms=round(60.0 + jitter * 2.5, 1),
        resting_hr=round(51.0 - jitter * 0.6, 1),
        skin_temp_c=round(33.90 + jitter * 0.06, 2),
        spo2_pct=float(97 + (1 if jitter == 2 else -1 if jitter == -2 else 0)),
        sleep_need_h=8.0,
        sleep_perf=88.0,
        recovery=68.0,
        strain=round(11.0 + jitter * 0.8, 1),
        steps=8500 + jitter * 600,
        max_hr=155,
        coverage_h=23.8,
        source=source,
    )
    defaults.update(overrides)
    return Day(**defaults)


def test_nothing_reported_before_minimum_history():
    days = [synth_day(i) for i in range(10)]
    out = baselines.compute_baselines(days)
    # Days 0..6 have 0..6 prior observations (< MIN_DAYS = 7), so nothing is reported.
    for i in range(baselines.MIN_DAYS):
        assert out[i].flags == []
        for m, mn in out[i].metrics.items():
            assert mn.median is None and mn.mad is None and mn.z is None
            assert mn.direction is None and mn.unusual is False
            expected_n = 0 if m == "respiratory_rate" else i
            assert mn.n == expected_n

    # Day 7 has 7 prior days: every strap metric now reports a baseline and z-score.
    warm = out[baselines.MIN_DAYS]
    for m in ("hrv_ms", "resting_hr", "skin_temp_c", "spo2_pct", "asleep_h", "sleep_start", "strain", "steps"):
        mn = warm.metrics[m]
        assert mn.n == baselines.MIN_DAYS
        assert mn.median is not None and mn.mad is not None and mn.z is not None
        assert mn.direction in ("above", "below", "normal")


def test_baseline_ignores_single_extreme_outlier():
    clean = [synth_day(i) for i in range(15)]

    # Moving a high day arbitrarily far out (to 240 or 10,000) changes median and MAD by literally zero.
    wild_a = list(clean)
    wild_b = list(clean)
    wild_a[4] = synth_day(4, hrv_ms=240.0, resting_hr=4.0, skin_temp_c=38.40, asleep_h=18.0, strain=20.9, steps=85000)
    wild_b[4] = synth_day(4, hrv_ms=9999.0, resting_hr=1.0, skin_temp_c=99.0, asleep_h=99.0, strain=99.0, steps=999999)
    out_clean = baselines.compute_baselines(clean)[-1]
    out_a = baselines.compute_baselines(wild_a)[-1]
    out_b = baselines.compute_baselines(wild_b)[-1]
    for m in ("hrv_ms", "resting_hr", "skin_temp_c", "asleep_h", "strain", "steps"):
        assert out_a.metrics[m].median == out_clean.metrics[m].median == out_b.metrics[m].median
        assert out_a.metrics[m].mad == out_clean.metrics[m].mad == out_b.metrics[m].mad
        assert out_a.metrics[m].unusual is False

    # Even flipping a low day into an extreme opposite-side outlier keeps scale tight enough to catch real spikes
    # (unlike mean/SD, where a single 115 bpm RHR outlier would inflate SD >15 bpm and blind anomaly detection).
    flipped = list(clean)
    flipped[5] = synth_day(5, resting_hr=115.0, skin_temp_c=38.40)
    assert baselines.compute_baselines(flipped)[-1].flags == []
    spiked_after_outlier = baselines.compute_baselines(flipped + [synth_day(15, resting_hr=56.5, skin_temp_c=34.55)])[-1]
    assert any(f.kind == "body_strain" for f in spiked_after_outlier.flags)


def test_strict_no_look_ahead_and_rolling_window():
    prefix = [synth_day(i) for i in range(12)]
    future_spikes = prefix + [
        synth_day(i, resting_hr=95.0, skin_temp_c=37.5, hrv_ms=12.0, steps=40000)
        for i in range(12, 20)
    ]

    prefix_out = [x.row() for x in baselines.compute_baselines(prefix)]
    extended_out = [x.row() for x in baselines.compute_baselines(future_spikes)]
    assert extended_out[:12] == prefix_out

    # Passing days in reverse order still uses only strictly earlier calendar dates.
    reversed_out = {x.date: x.row() for x in baselines.compute_baselines(list(reversed(future_spikes)))}
    for row in prefix_out:
        assert reversed_out[row["date"]] == row

    # Older regime beyond the 28-day window drops out completely.
    old_regime = [synth_day(i, resting_hr=72.0) for i in range(10)]
    new_regime = [synth_day(10 + i) for i in range(29)]
    rolled = baselines.compute_baselines(old_regime + new_regime)[-1]
    assert rolled.metrics["resting_hr"].n == 28
    assert 50.0 <= rolled.metrics["resting_hr"].median <= 52.0


def test_injected_temp_and_rhr_rise_fires_body_strain_flag():
    days = [synth_day(i) for i in range(14)]
    # Day 14: skin temp and resting HR both rise well above personal normal.
    days.append(synth_day(14, skin_temp_c=34.55, resting_hr=56.5))
    out = baselines.compute_baselines(days)[-1]

    assert out.metrics["skin_temp_c"].z >= 2.0 and out.metrics["skin_temp_c"].direction == "above"
    assert out.metrics["resting_hr"].z >= 2.0 and out.metrics["resting_hr"].direction == "above"
    kinds = [f.kind for f in out.flags]
    assert kinds[0] == "body_strain"
    strain_flag = out.flags[0]
    assert strain_flag.metrics == ["skin_temp_c", "resting_hr"]
    assert "higher than your normal" in strain_flag.message
    assert "not a medical diagnosis" in strain_flag.message
    # Never phrase observations as a medical diagnosis (allow the explicit disclaimer phrase itself).
    without_disclaimer = strain_flag.message.replace("not a medical diagnosis", "")
    assert not any(w in without_disclaimer.lower() for w in DIAGNOSTIC_WORDS)


def test_body_strain_combinations_and_non_triggers():
    base = [synth_day(i) for i in range(14)]

    # Skin temp rise + HRV drop also fires body_strain.
    temp_hrv = baselines.compute_baselines(base + [synth_day(14, skin_temp_c=34.50, hrv_ms=42.0)])[-1]
    assert any(f.kind == "body_strain" and f.metrics == ["skin_temp_c", "hrv_ms"] for f in temp_hrv.flags)

    # RHR up + HRV down WITHOUT elevated skin temp (typical workout fatigue) does not fire body_strain.
    fatigue_only = baselines.compute_baselines(base + [synth_day(14, skin_temp_c=33.90, resting_hr=56.0, hrv_ms=42.0)])[-1]
    assert not any(f.kind == "body_strain" for f in fatigue_only.flags)

    # Older imported WHOOP cycles lacking skin_temp_c still fire body_strain on respiratory_rate + resting_hr.
    whoop_base = [synth_day(i, source="whoop", skin_temp_c=None, steps=None) for i in range(14)]
    resp = {d.date: 14.2 + (i % 3 - 1) * 0.2 for i, d in enumerate(whoop_base)}
    spiked = synth_day(14, source="whoop", skin_temp_c=None, steps=None, resting_hr=56.5)
    resp[spiked.date] = 16.4
    resp_out = baselines.compute_baselines(whoop_base + [spiked], resp_rates=resp)[-1]
    assert any(f.kind == "body_strain" and f.metrics == ["resting_hr", "respiratory_rate"] for f in resp_out.flags)


def test_sleep_start_wraps_cleanly_across_midnight():
    bedtimes = ["23:40", "23:50", "00:00", "00:10", "00:20"] * 2  # 10 nights centered on midnight
    days = [synth_day(i, sleep_start=bt) for i, bt in enumerate(bedtimes)]
    days.append(synth_day(10, sleep_start="00:05"))  # right near normal
    days.append(synth_day(11, sleep_start="02:15"))  # much later than normal
    days.append(synth_day(12, sleep_start="21:30"))  # much earlier than normal

    out = baselines.compute_baselines(days)
    normal_bt = out[10].metrics["sleep_start"]
    assert normal_bt.median_hhmm == "00:00"
    assert normal_bt.unusual is False

    late = out[11]
    assert late.metrics["sleep_start"].unusual is True and late.metrics["sleep_start"].direction == "above"
    assert any(f.message == "Sleep start later than your normal" for f in late.flags)

    early = out[12]
    assert early.metrics["sleep_start"].unusual is True and early.metrics["sleep_start"].direction == "below"
    assert any(f.message == "Sleep start earlier than your normal" for f in early.flags)


def test_mixed_whoop_and_strap_sources_align_resting_hr_offset():
    # 14 imported WHOOP nights (~4.6 bpm higher resting HR) followed by a strap night at the equivalent resting HR.
    whoop_history = [
        synth_day(i, source="whoop", resting_hr=round(51.0 - (-2, -1, 0, 1, 2, -1, 1)[i % 7] * 0.6 + STRAP_RHR_OFFSET, 1), steps=None)
        for i in range(14)
    ]
    handover_normal = synth_day(14, source="strap", resting_hr=51.0)
    handover_spike = synth_day(15, source="strap", resting_hr=57.0)

    out = baselines.compute_baselines(whoop_history + [handover_normal, handover_spike])
    first_strap = out[14].metrics["resting_hr"]
    assert first_strap.n == 14
    assert first_strap.median == 51.0
    assert first_strap.z == 0.0 and first_strap.unusual is False

    second_strap = out[15]
    assert second_strap.metrics["resting_hr"].unusual is True
    assert any(f.message == "Resting HR higher than your normal" for f in second_strap.flags)


def test_store_normals_and_cli_report_markers(tmp_path, capsys):
    db = tmp_path / "t.db"
    store = Store(db)

    # Fewer than 7 days: `offbeat report` prints no baseline notes or markers.
    short_rows = []
    for i in range(4):
        d = dt.date(2026, 11, 20) + dt.timedelta(days=i)
        short_rows.append(cycle(f"{d - dt.timedelta(days=1)} 23:30:00", f"{d - dt.timedelta(days=1)} 23:30:00",
                                f"{d} 07:00:00", "70", "60", "52", "10.0", "450"))
    import_export(store, make_zip(tmp_path, short_rows))
    store.close()

    assert cli.main(["--db", str(db), "report", "--days", "4"]) == 0
    early_stdout = capsys.readouterr().out
    assert "↑" not in early_stdout and "↓" not in early_stdout and "28-day normal" not in early_stdout

    # Full imported history up to today with an injected temp + RHR + respiratory-rate spike on the final day.
    today = dt.date.today()
    rows = []
    for i in range(14):
        d = today - dt.timedelta(days=14 - i)
        jitter = (i % 3 - 1)
        c = cycle(
            f"{d - dt.timedelta(days=1)} 23:30:00",
            f"{d - dt.timedelta(days=1)} 23:30:00",
            f"{d} 07:00:00",
            "72",
            str(60 + jitter * 2),
            str(52.0 + jitter * 0.5),
            "10.5",
            "450",
        )
        c["Skin temp (celsius)"] = f"{33.90 + jitter * 0.05:.2f}"
        c["Respiratory rate (rpm)"] = f"{14.2 + jitter * 0.2:.1f}"
        rows.append(c)

    spiked = cycle(
        f"{today - dt.timedelta(days=1)} 23:30:00",
        f"{today - dt.timedelta(days=1)} 23:30:00",
        f"{today} 07:00:00",
        "28",
        "42",
        "58.5",
        "10.5",
        "450",
    )
    spiked["Skin temp (celsius)"] = "34.60"
    spiked["Respiratory rate (rpm)"] = "16.8"
    rows.append(spiked)

    store = Store(db)
    import_export(store, make_zip(tmp_path, rows))
    normals = baselines.compute_normals(store, days=3, today=today)
    store.close()

    assert len(normals) == 3
    # Even the first of the 3 requested days is warm because compute_normals fetches prior window history.
    assert normals[0].metrics["hrv_ms"].n >= 12
    last = normals[-1]
    assert last.metrics["respiratory_rate"].unusual is True
    assert any(f.kind == "body_strain" for f in last.flags)

    assert cli.main(["--db", str(db), "report", "--days", "3"]) == 0
    stdout = capsys.readouterr().out
    assert "58.5↑" in stdout and "34.6↑" in stdout
    assert "  !" in stdout
    assert f"! {today.isoformat()}:" in stdout
    assert "Respiratory rate higher than your normal" in stdout
