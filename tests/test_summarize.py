"""Unit tests for enriched local LLM summaries (no ML model download required)."""
import datetime as dt

from agent_data import export_zip, synced_db
from offbeat.baselines import assess
from offbeat.cli import main
from offbeat.journal import log_entry
from offbeat.metrics import Day
from offbeat.store import Store
from offbeat.summarize import build_prompt, summarize, table


def _day(offset: int, **kw) -> Day:
    date = (dt.date(2026, 3, 1) + dt.timedelta(days=offset)).isoformat()
    base = dict(
        date=date,
        asleep_h=7.5,
        sleep_perf=85.0,
        hrv_ms=70.0,
        resting_hr=52.0,
        skin_temp_c=33.2,
        recovery=78.0,
        strain=10.5,
        steps=8500,
        coverage_h=24.0,
        source="strap",
        deep_min=95.4,
        rem_min=110.2,
        light_min=244.4,
        wake_min=18.0,
    )
    base.update(kw)
    return Day(**base)


def test_table_includes_sleep_stages():
    days = [_day(0), _day(1, deep_min=None, rem_min=None, light_min=None, wake_min=None)]
    tsv = table(days)
    header, row0, row1 = tsv.splitlines()
    cols = header.split("\t")
    for col in ("deep_min", "rem_min", "light_min", "wake_min"):
        assert col in cols
    vals0 = dict(zip(cols, row0.split("\t")))
    vals1 = dict(zip(cols, row1.split("\t")))
    assert vals0["deep_min"] == "95" and vals0["rem_min"] == "110" and vals0["light_min"] == "244" and vals0["wake_min"] == "18"
    assert vals1["deep_min"] == "-" and vals1["rem_min"] == "-"


def test_build_prompt_includes_flags_workouts_and_journal():
    # 15 steady days followed by an anomalous day triggering body_strain + unusual readings.
    history = [_day(i) for i in range(15)] + [
        _day(15, skin_temp_c=34.2, resting_hr=61.0, hrv_ms=42.0, recovery=31.0)
    ]
    normals = assess(history, today=dt.date(2026, 3, 20))
    workouts = [{"date": "2026-03-16", "label": "Running", "duration_min": 42, "avg_hr": 158, "strain": 14.2}]
    journal = [{"date": "2026-03-15", "behavior": "alcohol", "label": "Alcohol", "value": True, "notes": "2 beers"}]

    prompt = build_prompt(history[-3:], normals=normals[-3:], workouts=workouts, journal=journal)
    assert "Baseline flags & unusual readings:" in prompt
    assert "[body strain]" in prompt
    assert "Skin temperature" in prompt and "Resting heart rate" in prompt
    assert "Recent workouts:" in prompt and "Running (42 min, avg HR 158 bpm, strain 14.2)" in prompt
    assert "Recent journal entries:" in prompt and "Alcohol = yes (2 beers)" in prompt


def test_summarize_passes_enriched_prompt_to_generator():
    captured = {}

    def fake_generate(messages, max_new_tokens=300, do_sample=False):
        captured["prompt"] = messages[0]["content"]
        return [{"generated_text": [*messages, {"role": "assistant", "content": "- Solid recovery today."}]}]

    out = summarize(
        [_day(0)],
        generate=fake_generate,
        workouts=[{"date": "2026-03-01", "label": "Cycling", "duration_min": 50, "avg_hr": 142, "strain": 12.1}],
        journal=[{"date": "2026-03-01", "behavior": "meditation", "label": "Meditation", "value": True}],
    )
    assert out == "- Solid recovery today."
    assert "Cycling (50 min" in captured["prompt"]
    assert "Meditation = yes" in captured["prompt"]
    assert "deep_min\trem_min\tlight_min\twake_min" in captured["prompt"]


def test_cli_summarize_wires_enriched_context(tmp_path, capsys, monkeypatch):
    db = synced_db(tmp_path)
    zpath, yesterday = export_zip(tmp_path)
    assert main(["--db", str(db), "import", str(zpath)]) == 0
    two_days_ago = (dt.date.today() - dt.timedelta(days=2)).isoformat()
    with Store(db) as store:
        log_entry(store, yesterday, "magnesium", True)
        store.save_whoop_rows("workouts", [(f"{two_days_ago} 17:00:00", {
            "Cycle start time": f"{two_days_ago} 07:00:00",
            "Workout start time": f"{two_days_ago} 17:00:00",
            "Workout end time": f"{two_days_ago} 17:45:00",
            "Duration (min)": "45",
            "Activity name": "Running",
            "Activity Strain": "13.2",
            "Average HR (bpm)": "155",
            "Max HR (bpm)": "176",
        })])

    seen = {}

    def fake_summarize(days, model=None, normals=None, workouts=None, journal=None):
        seen["days"] = days
        seen["normals"] = normals
        seen["workouts"] = workouts
        seen["journal"] = journal
        return "- Stubbed summary"

    import offbeat.summarize as mod
    monkeypatch.setattr(mod, "summarize", fake_summarize)
    capsys.readouterr()
    assert main(["--db", str(db), "summarize", "--days", "7"]) == 0
    assert capsys.readouterr().out.strip() == "- Stubbed summary"
    assert len(seen["days"]) == 7
    assert len(seen["normals"]) == 7
    assert isinstance(seen["workouts"], list) and len(seen["workouts"]) >= 1
    assert any(e["behavior"] == "magnesium" for e in seen["journal"])
