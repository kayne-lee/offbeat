"""Synthetic series only: every number here is made up."""
import datetime as dt

from offbeat import cli, metrics
from offbeat.baselines import MIN_DAYS, WINDOW_DAYS, assess, respiratory_rates
from offbeat.metrics import Day
from offbeat.store import Store
from offbeat.whoop_export import import_export

START = dt.date(2026, 1, 1)
LATER = dt.date(2027, 1, 1)  # a "today" after every synthetic day, so each one counts as complete


def series(n, source="strap", start=START, **changes):
    """n steady days with a little night-to-night variation. Keyword values replace every day's value."""
    out = []
    for i in range(n):
        wobble = (-1, 0, 1)[i % 3]
        fields = dict(hrv_ms=60.0 + 2 * wobble, resting_hr=50.0 + wobble, skin_temp_c=34.0 + 0.1 * wobble,
                      spo2_pct=96.0, asleep_h=7.5 + 0.2 * wobble, sleep_start=f"23:{10 + 5 * wobble:02d}",
                      strain=10.0 + wobble, steps=8000 + 500 * wobble, coverage_h=23.5)
        fields.update(changes)
        out.append(Day((start + dt.timedelta(days=i)).isoformat(), source=source, **fields))
    return out


def last(days, **kw):
    return assess(days, today=LATER, **kw)[-1]


def test_nothing_reported_before_enough_history():
    out = assess(series(MIN_DAYS) + series(1, start=START + dt.timedelta(days=MIN_DAYS), resting_hr=90.0), today=LATER)
    for day in out[:MIN_DAYS]:
        assert all(m["z"] is None and m["baseline"] is None and not m["unusual"] for m in day["metrics"].values())
        assert day["flags"] == []
    first = out[MIN_DAYS]["metrics"]["resting_hr"]
    assert first["n"] == MIN_DAYS and first["baseline"] == 50 and first["unusual"]


def test_baseline_ignores_outliers():
    days = series(21)
    for i in (3, 9, 15):
        days[i].resting_hr = 120.0
    today = series(1, start=START + dt.timedelta(days=21), resting_hr=55.0)
    m = last(days + today)["metrics"]["resting_hr"]
    assert 49 <= m["baseline"] <= 51
    assert m["unusual"] and m["note"] == "higher than your normal"


def test_no_look_ahead():
    days = series(40)
    before = assess(days[:25], today=LATER)
    for d in days[25:]:
        d.resting_hr, d.skin_temp_c, d.hrv_ms = 95.0, 37.0, 15.0
    assert assess(days, today=LATER)[:25] == before
    # and the scored day itself is not part of its own baseline
    assert assess(days, today=LATER)[25]["metrics"]["resting_hr"]["baseline"] == 50


def test_only_the_previous_window_counts():
    old = series(20, resting_hr=70.0)
    recent = series(WINDOW_DAYS, start=START + dt.timedelta(days=20))
    today = series(1, start=START + dt.timedelta(days=20 + WINDOW_DAYS))
    m = last(old + recent + today)["metrics"]["resting_hr"]
    assert m["n"] == WINDOW_DAYS and m["baseline"] == 50
    # after a long gap the old days no longer count
    assert last(series(30) + series(1, start=START + dt.timedelta(days=90)))["metrics"]["resting_hr"]["n"] == 0


def test_temperature_and_resting_hr_rise_flags_body_strain():
    quiet = assess(series(30), today=LATER)
    assert not any(d["flags"] for d in quiet)
    assert not any(m["unusual"] for d in quiet for m in d["metrics"].values())

    sick = series(1, start=START + dt.timedelta(days=30), skin_temp_c=34.8, resting_hr=57.0)
    day = last(series(30) + sick)
    (flag,) = day["flags"]
    assert flag["id"] == "body_strain" and flag["signals"] == ["skin_temp_c", "resting_hr"]
    assert "than your normal" in flag["text"] and "not a diagnosis" in flag["text"]
    assert day["metrics"]["skin_temp_c"]["direction"] == day["metrics"]["resting_hr"]["direction"] == "above"


def test_body_strain_needs_temperature_and_a_heart_signal():
    def flags(**changes):
        return last(series(30) + series(1, start=START + dt.timedelta(days=30), **changes))["flags"]

    assert flags(skin_temp_c=34.8) == []
    assert flags(resting_hr=57.0) == []
    assert flags(hrv_ms=40.0) == []
    assert flags(skin_temp_c=33.2, resting_hr=57.0) == []  # a colder night is not a signal
    assert flags(hrv_ms=40.0, resting_hr=57.0) == []  # both from the same heartbeats, no temperature rise
    assert flags(skin_temp_c=34.8, hrv_ms=80.0) == []
    assert flags(skin_temp_c=34.8, hrv_ms=40.0)[0]["signals"] == ["skin_temp_c", "hrv_ms"]
    assert len(flags(hrv_ms=40.0, skin_temp_c=34.8, resting_hr=57.0)[0]["signals"]) == 3


def test_flat_history_does_not_make_small_changes_extreme():
    days = series(20, spo2_pct=96.0) + series(1, start=START + dt.timedelta(days=20), spo2_pct=95.0)
    m = last(days)["metrics"]["spo2_pct"]
    assert m["z"] == -1.0 and m["direction"] == "below" and not m["unusual"]


def test_sleep_start_wraps_around_midnight():
    days = series(20)
    for i, d in enumerate(days):
        d.sleep_start = ("23:50", "00:00", "00:10")[i % 3]
    near = last(days + series(1, start=START + dt.timedelta(days=20), sleep_start="00:20"))["metrics"]["sleep_start"]
    assert near["baseline"] == "00:00" and near["delta"] == 20 and not near["unusual"]
    early = last(days + series(1, start=START + dt.timedelta(days=20), sleep_start="21:30"))["metrics"]["sleep_start"]
    assert early["delta"] == -150 and early["note"] == "earlier than your normal"


def test_each_source_has_its_own_baseline():
    imported = series(30, source="whoop", resting_hr=55.0, coverage_h=None)
    strap = series(MIN_DAYS + 1, start=START + dt.timedelta(days=30))
    out = assess(imported + strap, today=LATER)
    first_strap = out[30]["metrics"]["resting_hr"]
    assert first_strap["n"] == 0 and first_strap["z"] is None  # not compared with WHOOP's scale
    assert out[-1]["metrics"]["resting_hr"]["baseline"] == 50
    assert out[29]["metrics"]["resting_hr"]["baseline"] == 55


def test_unfinished_and_partly_recorded_days_have_no_strain_or_steps():
    days = series(20) + series(1, start=START + dt.timedelta(days=20), strain=1.0, steps=200, coverage_h=5.0)
    m = last(days)["metrics"]
    assert "strain" not in m and "steps" not in m and "resting_hr" in m

    days = series(21)
    today = dt.date.fromisoformat(days[-1].date)
    m = assess(days, today=today)[-1]["metrics"]
    assert "strain" not in m and "steps" not in m and "resting_hr" in m


def cycle_rows(n, last_rate):
    rows = []
    for i in range(n):
        wake = START + dt.timedelta(days=i)
        rows.append({"Cycle start time": f"{wake - dt.timedelta(days=1)} 23:00:00",
                     "Sleep onset": f"{wake - dt.timedelta(days=1)} 23:00:00", "Wake onset": f"{wake} 07:00:00",
                     "Recovery score %": "60", "Heart rate variability (ms)": "60", "Asleep duration (min)": "450",
                     "Respiratory rate (rpm)": str(last_rate if i == n - 1 else 14.0 + (i % 3) * 0.2)})
    return rows


def test_respiratory_rate_comes_from_the_export(tmp_path):
    store = Store(tmp_path / "t.db")
    store.save_whoop_rows("cycles", [(r["Cycle start time"], r) for r in cycle_rows(20, 17.5)])
    today = START + dt.timedelta(days=19)
    days = metrics.compute_days(store, days=20, tz=dt.timezone.utc, today=today)
    m = assess(days, respiratory_rates(store), today=today)[-1]["metrics"]["respiratory_rate"]
    assert m["value"] == 17.5 and m["baseline"] == 14.2 and m["note"] == "higher than your normal"


def test_lead_days_do_not_change_scores(tmp_path):
    store = Store(tmp_path / "t.db")
    store.save_whoop_rows("cycles", [(r["Cycle start time"], r) for r in cycle_rows(60, 14.0)])
    args = dict(tz=dt.timezone.utc, today=START + dt.timedelta(days=59))
    plain = metrics.compute_days(store, 7, **args)
    led = metrics.compute_days(store, 7, lead=WINDOW_DAYS, **args)
    assert len(led) == 7 + WINDOW_DAYS and led[WINDOW_DAYS:] == plain


def test_report_marks_unusual_days(tmp_path, capsys):
    today = dt.date.today()
    rows = []
    for i in range(25):
        wake = today - dt.timedelta(days=24 - i)
        odd = i == 24
        rows.append({"Cycle start time": f"{wake - dt.timedelta(days=1)} 23:00:00",
                     "Wake onset": f"{wake} 07:00:00", "Asleep duration (min)": "450",
                     "Recovery score %": "60", "Heart rate variability (ms)": "60", "Resting heart rate (bpm)": "60" if odd else "50",
                     "Skin temp (celsius)": "35.1" if odd else "34.0",
                     "Respiratory rate (rpm)": "18.0" if odd else "14.0"})
    store = Store(tmp_path / "t.db")
    import_export(store, _folder(tmp_path, rows))
    store.close()

    assert cli.main(["--db", str(tmp_path / "t.db"), "report", "--days", "3"]) == 0
    out = capsys.readouterr().out
    row = next(line for line in out.splitlines() if line.startswith(today.isoformat() + " "))
    assert "60.0↑" in row and "35.1↑" in row and row.endswith(" !")
    assert f"{today}  Respiratory rate higher than your normal." in out
    assert f"{today}  Skin temperature higher and resting heart rate higher than your normal." in out
    assert "not a diagnosis" in out
    assert len([line for line in out.splitlines() if line[:2] == "20" and "whoop" in line]) == 3


def _folder(tmp_path, rows):
    folder = tmp_path / "export"
    folder.mkdir()
    cols = list(rows[0])
    text = "\n".join([",".join(cols)] + [",".join(r[c] for c in cols) for r in rows])
    (folder / "physiological_cycles.csv").write_text(text, encoding="utf-8")
    return folder
