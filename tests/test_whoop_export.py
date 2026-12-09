import csv
import datetime as dt
import io
import zipfile

import pytest

from offbeat import metrics
from offbeat.store import Store
from offbeat.whoop_export import ExportError, import_export, whoop_days

UTC = dt.timezone.utc

CYCLE_COLS = ["Cycle start time", "Cycle end time", "Cycle timezone", "Recovery score %", "Resting heart rate (bpm)",
              "Heart rate variability (ms)", "Skin temp (celsius)", "Blood oxygen %", "Day Strain", "Energy burned (cal)",
              "Max HR (bpm)", "Average HR (bpm)", "Sleep onset", "Wake onset", "Sleep performance %",
              "Respiratory rate (rpm)", "Asleep duration (min)", "In bed duration (min)", "Light sleep duration (min)",
              "Deep (SWS) duration (min)", "REM duration (min)", "Awake duration (min)", "Sleep need (min)",
              "Sleep debt (min)", "Sleep efficiency %", "Sleep consistency %"]


def cycle(start, onset, wake, recovery, hrv, rhr, strain, asleep_min, perf=80):
    return {"Cycle start time": start, "Cycle end time": "", "Cycle timezone": "UTC-05:00", "Recovery score %": recovery,
            "Resting heart rate (bpm)": rhr, "Heart rate variability (ms)": hrv, "Skin temp (celsius)": "33.9",
            "Blood oxygen %": "96.5", "Day Strain": strain, "Energy burned (cal)": "2100", "Max HR (bpm)": "160",
            "Average HR (bpm)": "70", "Sleep onset": onset, "Wake onset": wake, "Sleep performance %": perf,
            "Respiratory rate (rpm)": "14.1", "Asleep duration (min)": asleep_min, "In bed duration (min)": "",
            "Light sleep duration (min)": "", "Deep (SWS) duration (min)": "", "REM duration (min)": "",
            "Awake duration (min)": "", "Sleep need (min)": "480", "Sleep debt (min)": "", "Sleep efficiency %": "",
            "Sleep consistency %": ""}


def make_zip(tmp_path, cycles, extra=None):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CYCLE_COLS)
    w.writeheader()
    w.writerows(cycles)
    path = tmp_path / "my_whoop_data.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("physiological_cycles.csv", buf.getvalue())
        z.writestr("workouts.csv", "Cycle start time,Workout start time,Activity name\n2026-12-01 23:10:00,2026-12-02 18:00:00,Running\n")
        for name, text in (extra or {}).items():
            z.writestr(name, text)
    return path


CYCLES = [
    # a night that starts before midnight belongs to the day you wake up
    cycle("2026-12-01 23:10:00", "2026-12-01 23:10:00", "2026-12-02 07:05:00", "64", "61", "51", "11.8", "420"),
    cycle("2026-12-03 00:40:00", "2026-12-03 00:40:00", "2026-12-03 08:00:00", "38", "48", "55", "", "400"),
]


def test_import_maps_cycles_to_wake_dates(tmp_path):
    store = Store(tmp_path / "t.db")
    result = import_export(store, make_zip(tmp_path, CYCLES))
    assert result.counts == {"cycles": 2, "workouts": 1}
    days = whoop_days(store)
    assert set(days) == {"2026-12-02", "2026-12-03"}
    d = days["2026-12-02"]
    assert (d.sleep_start, d.sleep_end, d.asleep_h) == ("23:10", "07:05", 7.0)
    assert (d.recovery, d.hrv_ms, d.resting_hr, d.strain, d.sleep_need_h, d.source) == (64, 61, 51, 11.8, 8.0, "whoop")
    assert days["2026-12-03"].strain is None  # blank in the export stays blank


def test_reimport_does_not_duplicate(tmp_path):
    store = Store(tmp_path / "t.db")
    path = make_zip(tmp_path, CYCLES)
    import_export(store, path)
    import_export(store, path)
    assert len(store.whoop_rows("cycles")) == 2


def test_unzipped_folder_works(tmp_path):
    folder = tmp_path / "export"
    folder.mkdir()
    with zipfile.ZipFile(make_zip(tmp_path, CYCLES)) as z:
        z.extractall(folder)
    store = Store(tmp_path / "t.db")
    assert import_export(store, folder).counts["cycles"] == 2


def test_rejects_other_files(tmp_path):
    store = Store(tmp_path / "t.db")
    other = tmp_path / "notes.zip"
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("notes.txt", "hello")
    with pytest.raises(ExportError):
        import_export(store, other)
    with pytest.raises(ExportError):
        import_export(store, tmp_path / "missing.zip")


def test_imported_days_fill_gaps_and_seed_recovery(tmp_path):
    from test_metrics import fill

    store = Store(tmp_path / "t.db")
    # ten imported nights, then one night recorded by the strap
    rows = []
    for i in range(10):
        day = dt.date(2026, 11, 21) + dt.timedelta(days=i)
        rows.append(cycle(f"{day - dt.timedelta(days=1)} 23:00:00", f"{day - dt.timedelta(days=1)} 23:00:00",
                          f"{day} 07:00:00", "70", "40", "52", "10.0", "480", perf=90))
    import_export(store, make_zip(tmp_path, rows))
    fill(store, dt.datetime(2026, 11, 30, 23, 0, tzinfo=UTC), 8 * 3600, "SLEEP", 52)

    days = metrics.compute_days(store, days=3, tz=UTC, today=dt.date(2026, 12, 2))
    by_date = {d.date: d for d in days}
    assert by_date["2026-11-30"].source == "whoop" and by_date["2026-11-30"].recovery == 70
    strap = by_date["2026-12-01"]
    assert strap.source == "strap" and strap.hrv_ms == 40
    # Same HRV as the imported baseline, so recovery is ordinary, not skewed by the population prior.
    seeded = strap.recovery
    unseeded = metrics.compute_days(store, days=3, tz=UTC, today=dt.date(2026, 12, 2), imported={})
    assert seeded is not None and seeded > {d.date: d for d in unseeded}["2026-12-01"].recovery
    assert by_date["2026-12-02"].source is None


def test_read_export_enforces_streaming_cap_on_zip_and_multiple_files(tmp_path):
    from offbeat.whoop_export import ExportSizeError, read_export

    path = tmp_path / "bomb.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("physiological_cycles.csv", "Cycle start time,Recovery score %,Heart rate variability (ms)\n" + ("a" * 50_000))

    # Single entry exceeding cap is rejected during streaming decompression.
    with pytest.raises(ExportSizeError):
        read_export(path, max_unzipped=10_000)

    # Cumulative cap across multiple CSVs is also enforced.
    multi = tmp_path / "multi.zip"
    with zipfile.ZipFile(multi, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("physiological_cycles.csv", "Cycle start time,Recovery score %,Heart rate variability (ms)\n" + ("a" * 6_000))
        z.writestr("workouts.csv", "Cycle start time,Workout start time,Activity name\n" + ("b" * 6_000))
    with pytest.raises(ExportSizeError):
        read_export(multi, max_unzipped=10_000)
