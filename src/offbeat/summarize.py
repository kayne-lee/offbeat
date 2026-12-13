"""Turn the daily metrics into a short written summary with a local Hugging Face model.

Needs the `ml` extra: uv sync --extra ml. The model is downloaded once from the Hugging Face Hub and then runs
locally (Apple Silicon GPU through PyTorch's MPS backend when available). Your data never leaves the Mac.
"""
from __future__ import annotations

from .baselines import BY_KEY
from .metrics import Day

DEFAULT_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"

PROMPT = """You are a concise, careful fitness coach. Below are daily metrics from a wrist strap, newest last.
Recovery and sleep performance are 0-100 estimates, strain is 0-21, HRV is RMSSD in ms, sleep stages are minutes.
Write at most 5 short bullet points: how last night compares with the person's own recent baseline,
any trend or flag worth noticing, and one practical suggestion for today. Do not give medical advice.

{table}
"""

_STAGE_COLS = ("deep_min", "rem_min", "light_min", "wake_min")


def table(days: list[Day]) -> str:
    cols = ["date", "asleep_h", "sleep_perf", "deep_min", "rem_min", "light_min", "wake_min",
            "hrv_ms", "resting_hr", "recovery", "strain", "steps", "skin_temp_c"]
    lines = ["\t".join(cols)]
    for d in days:
        row = d.row()
        cells = []
        for c in cols:
            v = row[c]
            if v is None:
                cells.append("-")
            elif c in _STAGE_COLS:
                cells.append(str(round(v)))
            else:
                cells.append(str(v))
        lines.append("\t".join(cells))
    return "\n".join(lines)


def build_prompt(
    days: list[Day],
    *,
    normals: list[dict] | None = None,
    workouts: list[dict] | None = None,
    journal: list[dict] | None = None,
) -> str:
    """Build the coach prompt with daily metrics, baseline flags, workouts, and journal entries."""
    sections = [PROMPT.format(table=table(days)).rstrip()]

    if normals:
        flag_lines: list[str] = []
        for n in normals:
            date = n.get("date", "")
            for fl in n.get("flags") or []:
                flag_lines.append(f"- {date} [body strain]: {fl['text']}")
            for key, entry in (n.get("metrics") or {}).items():
                if entry.get("unusual"):
                    spec = BY_KEY.get(key)
                    label = spec.label if spec else key
                    unit = f" {spec.unit}" if (spec and spec.unit and spec.scale != "clock") else ""
                    base = entry.get("baseline")
                    base_str = f", normal {base}{unit}" if base is not None else ""
                    flag_lines.append(f"- {date}: {label} {entry['value']}{unit} ({entry.get('note') or 'unusual'}{base_str})")
        if flag_lines:
            sections.append("Baseline flags & unusual readings:\n" + "\n".join(flag_lines[-15:]))

    if workouts:
        w_lines = []
        for w in workouts[:10]:
            hr = f", avg HR {w['avg_hr']} bpm" if w.get("avg_hr") is not None else ""
            st = f", strain {w['strain']}" if w.get("strain") is not None else ""
            w_lines.append(f"- {w['date']}: {w['label']} ({w['duration_min']} min{hr}{st})")
        if w_lines:
            sections.append("Recent workouts:\n" + "\n".join(w_lines))

    if journal:
        j_lines = []
        for e in journal[-20:]:
            ans = "yes" if e.get("value") else "no"
            note = f" ({e['notes']})" if e.get("notes") else ""
            j_lines.append(f"- {e['date']}: {e.get('label') or e['behavior']} = {ans}{note}")
        if j_lines:
            sections.append("Recent journal entries:\n" + "\n".join(j_lines))

    return "\n\n".join(sections) + "\n"


def available() -> bool:
    """True when the `ml` extra is installed (checked without importing the heavy packages)."""
    from importlib.util import find_spec

    return find_spec("transformers") is not None and find_spec("torch") is not None


def load(model: str = DEFAULT_MODEL):
    """The text-generation pipeline. Downloads the model the first time, which can take a while."""
    try:
        import torch
        from transformers import pipeline
    except ImportError as e:  # pragma: no cover - depends on optional extra
        raise SystemExit(
            "summarize needs the ml extra: install with `pip install 'offbeat[ml]'` (or `uv tool install 'offbeat[ml]'`)"
        ) from e
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    return pipeline("text-generation", model=model, device=device, torch_dtype="auto")


def summarize(
    days: list[Day],
    model: str = DEFAULT_MODEL,
    max_new_tokens: int = 300,
    generate=None,
    *,
    normals: list[dict] | None = None,
    workouts: list[dict] | None = None,
    journal: list[dict] | None = None,
) -> str:
    generate = generate or load(model)
    messages = [{"role": "user", "content": build_prompt(days, normals=normals, workouts=workouts, journal=journal)}]
    out = generate(messages, max_new_tokens=max_new_tokens, do_sample=False)
    return out[0]["generated_text"][-1]["content"].strip()
