"""Turn the daily metrics into a short written summary with a local Hugging Face model.

Needs the `ml` extra: uv sync --extra ml. The model is downloaded once from the Hugging Face Hub and then runs
locally (Apple Silicon GPU through PyTorch's MPS backend when available). Your data never leaves the Mac.
"""
from __future__ import annotations

from .metrics import Day

DEFAULT_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"

PROMPT = """You are a concise, careful fitness coach. Below are daily metrics from a wrist strap, newest last.
Recovery and sleep performance are 0-100 estimates, strain is 0-21, HRV is RMSSD in ms.
Write at most 5 short bullet points: how last night compares with the person's own recent baseline,
any trend worth noticing, and one practical suggestion for today. Do not give medical advice.

{table}
"""


def table(days: list[Day]) -> str:
    cols = ["date", "asleep_h", "sleep_perf", "hrv_ms", "resting_hr", "recovery", "strain", "steps", "skin_temp_c"]
    lines = ["\t".join(cols)]
    for d in days:
        row = d.row()
        lines.append("\t".join("-" if row[c] is None else str(row[c]) for c in cols))
    return "\n".join(lines)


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


def summarize(days: list[Day], model: str = DEFAULT_MODEL, max_new_tokens: int = 300, generate=None) -> str:
    generate = generate or load(model)
    messages = [{"role": "user", "content": PROMPT.format(table=table(days))}]
    out = generate(messages, max_new_tokens=max_new_tokens, do_sample=False)
    return out[0]["generated_text"][-1]["content"].strip()
