"""Sleep stages (wake / light / deep / REM) per 30-second epoch, from heart rate and wrist motion.

Method: the feature set of Walch et al. (2019), *Sleep stage prediction with raw acceleration and
photoplethysmography heart rate data derived from a consumer wearable device*, SLEEP 42(12), zsz180
(https://doi.org/10.1093/sleep/zsz180): motion, heart-rate level and variability, and time since the start of the
night, classified per epoch. It is reimplemented here from the paper, with every feature taken relative to the
same night (ranks and robust z-scores), so that a model trained on Apple Watch data transfers to the strap without
calibrating one sensor against the other. A multinomial logistic regression gives each epoch's stage
probabilities and a 4-state hidden Markov model (Viterbi) turns them into a hypnogram.

The parameters in sleep_stages_model.json were fitted by tools/train_sleep_stages.py on the PhysioNet dataset
"Motion and heart rate from a wrist-worn wearable and labeled sleep from polysomnography" (Walch 2019,
https://doi.org/10.13026/hmhs-py35), which is available under the Open Data Commons Attribution License v1.0.
Contains information from that database. See docs/sleep-stages.md for the evaluation and its limits.

Personalisation: when you've imported a WHOOP export, the model's stage priors are shifted (a constant added to
each stage's log-probability) so that the stage proportions of your strap nights match your own WHOOP history.
It is kept only if it brings later, held-back nights closer to that history than the published model does.
That checks nightly totals, never individual epochs: there are no per-epoch labels for your nights.

Inference is pure Python with no dependencies.
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import math
import statistics
import threading
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

STAGES = ("wake", "light", "deep", "rem")
EPOCH_S = 30
MIN_EPOCHS = 60          # a night shorter than 30 minutes gets no stages
MIN_COVERAGE = 0.5       # at least half the epochs must have heart rate and half must have motion
MODEL_PATH = Path(__file__).with_name("sleep_stages_model.json")

# personalisation needs this much history before it is even tried
MIN_WHOOP_NIGHTS = 7
MIN_STRAP_NIGHTS = 4
MAX_STRAP_NIGHTS = 30
HISTORY_NIGHTS = 90

FEATURES = (
    "hr_rank",          # epoch heart rate, ranked within the night (0 = lowest, 1 = highest)
    "hr_z",             # epoch heart rate relative to the night's median, in units of its 10-90 % spread
    "hr_slow_rank",     # 10-minute-smoothed heart rate, ranked
    "hr_var_rank",      # local (±2.5 min) variability of band-passed heart rate, ranked (Walch's HR feature)
    "hr_var_z",         # same variability relative to the night's median variability (log scale)
    "motion_rank",      # epoch motion, ranked
    "motion_smooth",    # motion smoothed over about a minute, ranked
    "motion_window",    # most motion in the 10 minutes around the epoch, ranked
    "since_move",       # time since the last epoch in the night's top 10 % of motion (log, 0-1)
    "until_move",       # time until the next such epoch (log, 0-1)
    "hours",            # hours since the start of the night / 8 (Walch's time feature)
    "night_frac",       # fraction of the night elapsed
    "night_frac2",      # its square (deep sleep is front-loaded, REM back-loaded)
)


# --- small numeric helpers (pure Python) ------------------------------------------------------------------------

def _rank(xs: Sequence[float]) -> list[float]:
    """Mid-rank of each value scaled to 0..1. Ties share a rank, so a constant signal ranks 0.5 everywhere."""
    n = len(xs)
    if n < 2:
        return [0.5] * n
    order = sorted(range(n), key=xs.__getitem__)
    out = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        r = (i + j) / 2 / (n - 1)
        for k in range(i, j + 1):
            out[order[k]] = r
        i = j + 1
    return out


def _quantile(sorted_xs: Sequence[float], q: float) -> float:
    pos = q * (len(sorted_xs) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_xs) - 1)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (pos - lo)


def _gauss(xs: Sequence[float], sigma: float) -> list[float]:
    """Gaussian smoothing, renormalised at the edges."""
    half = max(1, int(3 * sigma))
    w = [math.exp(-0.5 * (k / sigma) ** 2) for k in range(-half, half + 1)]
    n = len(xs)
    out = []
    for i in range(n):
        lo, hi = max(0, i - half), min(n, i + half + 1)
        s = ws = 0.0
        for j in range(lo, hi):
            wj = w[j - i + half]
            s += wj * xs[j]
            ws += wj
        out.append(s / ws)
    return out


def _local_std(xs: Sequence[float], half: int) -> list[float]:
    n = len(xs)
    out = []
    for i in range(n):
        seg = xs[max(0, i - half):min(n, i + half + 1)]
        m = sum(seg) / len(seg)
        out.append(math.sqrt(sum((v - m) ** 2 for v in seg) / len(seg)))
    return out


def _fill(xs: list[float | None]) -> list[float]:
    """Fill gaps by linear interpolation between the nearest known values (nearest value at the edges)."""
    known = [i for i, v in enumerate(xs) if v is not None]
    out: list[float] = []
    for i, v in enumerate(xs):
        if v is not None:
            out.append(v)
            continue
        k = bisect.bisect_left(known, i)
        if k == 0:
            out.append(xs[known[0]])
        elif k == len(known):
            out.append(xs[known[-1]])
        else:
            a, b = known[k - 1], known[k]
            out.append(xs[a] + (xs[b] - xs[a]) * (i - a) / (b - a))
    return out


def _log_softmax(z: Sequence[float]) -> list[float]:
    m = max(z)
    lse = m + math.log(sum(math.exp(v - m) for v in z))
    return [v - lse for v in z]


# --- features -----------------------------------------------------------------------------------------------------

def _epoch_means(per_second: Sequence[float | None], n_epochs: int) -> list[float | None]:
    out: list[float | None] = []
    for e in range(n_epochs):
        vals = [v for v in per_second[e * EPOCH_S:(e + 1) * EPOCH_S] if v is not None]
        out.append(sum(vals) / len(vals) if vals else None)
    return out


def _move_distance(moving: list[bool], reverse: bool) -> list[float]:
    """Epochs since (or until) the last moving epoch, as log1p(minutes) scaled so 60 minutes or more is 1."""
    n = len(moving)
    idx = range(n - 1, -1, -1) if reverse else range(n)
    out = [0.0] * n
    last = None
    for i in idx:
        if moving[i]:
            last = i
        minutes = 60.0 if last is None else abs(i - last) * EPOCH_S / 60
        out[i] = min(1.0, math.log1p(minutes) / math.log1p(60))
    return out


def epoch_features(hr: Sequence[float | None], motion: Sequence[float | None]) -> list[list[float]] | None:
    """Feature rows, one per 30-second epoch, from per-second heart rate (bpm) and motion (any unit).

    Both lists start at the beginning of the night and have one entry per second (None where there is no
    reading). Motion can be in any unit that grows with movement: only its order within the night is used.
    Returns None when the night is too short or more than half of it lacks heart rate or motion."""
    n = min(len(hr), len(motion)) // EPOCH_S
    if n < MIN_EPOCHS:
        return None
    hr_e = _epoch_means(hr, n)
    mo_e = _epoch_means(motion, n)
    if sum(v is not None for v in hr_e) < MIN_COVERAGE * n or sum(v is not None for v in mo_e) < MIN_COVERAGE * n:
        return None
    hr_f = _fill(hr_e)
    mo_f = _fill(mo_e)

    hr_s = _gauss(hr_f, 1.0)
    srt = sorted(hr_s)
    med, spread = _quantile(srt, 0.5), max(_quantile(srt, 0.9) - _quantile(srt, 0.1), 1.0)
    hr_rank = _rank(hr_s)
    hr_z = [(v - med) / spread for v in hr_s]
    hr_slow = _gauss(hr_f, 10.0)
    hr_slow_rank = _rank(hr_slow)
    band = [a - b for a, b in zip(hr_s, hr_slow)]
    hr_var = _local_std(band, 5)
    hr_var_rank = _rank(hr_var)
    log_var = [math.log(v + 0.1) for v in hr_var]
    lv_med = statistics.median(log_var)
    hr_var_z = [v - lv_med for v in log_var]

    mo_rank = _rank(mo_f)
    mo_smooth = _rank(_gauss(mo_f, 2.0))
    mo_window = [max(mo_rank[max(0, i - 10):i + 11]) for i in range(n)]
    moving = [r >= 0.9 for r in mo_rank]
    if len(set(mo_f)) == 1:  # a perfectly still (or flat) signal has no movements at all
        moving = [False] * n
    since = _move_distance(moving, reverse=False)
    until = _move_distance(moving, reverse=True)

    rows = []
    for i in range(n):
        frac = i / (n - 1)
        rows.append([hr_rank[i], hr_z[i], hr_slow_rank[i], hr_var_rank[i], hr_var_z[i],
                     mo_rank[i], mo_smooth[i], mo_window[i], since[i], until[i],
                     min(i * EPOCH_S / 3600 / 8, 1.5), frac, frac * frac])
    return rows


# --- the model ----------------------------------------------------------------------------------------------------

@lru_cache(maxsize=4)
def load_model(path: str | None = None) -> dict:
    with open(path or MODEL_PATH) as f:
        model = json.load(f)
    if tuple(model["stages"]) != STAGES or tuple(model["features"]) != FEATURES:
        raise ValueError(f"{path or MODEL_PATH} was trained for different stages or features")
    return model


def log_posteriors(rows: list[list[float]], model: dict) -> list[list[float]]:
    """log P(stage | features) for each epoch, from the published model."""
    mean, scale, coef, b = model["mean"], model["scale"], model["coef"], model["intercept"]
    out = []
    for x in rows:
        z = [(v - m) / s for v, m, s in zip(x, mean, scale)]
        out.append(_log_softmax([b[k] + sum(c * v for c, v in zip(coef[k], z)) for k in range(len(STAGES))]))
    return out


def decode(logpost: list[list[float]], model: dict, offsets: Sequence[float] | None = None) -> list[int]:
    """Most likely stage sequence. offsets are added to each stage's log-probability (personalisation)."""
    off = offsets or [0.0] * len(STAGES)
    hmm = model.get("hmm")
    if not hmm:
        return [max(range(len(STAGES)), key=lambda k: lp[k] + off[k]) for lp in logpost]
    K = len(STAGES)
    # hybrid HMM: posterior / prior^w is a scaled likelihood. w = 1 is the textbook choice; a smaller w, picked by
    # cross-validation, keeps more of the prior and stops the decoder over-calling the rarer stages.
    w = hmm.get("prior_weight", 1.0)
    prior = [math.log(p) for p in model["class_prior"]]
    log_t = [[math.log(p) for p in row] for row in hmm["transitions"]]
    start = [math.log(p) for p in hmm["start"]]
    emit = [[lp[k] - w * prior[k] + off[k] for k in range(K)] for lp in logpost]
    score = [start[k] + emit[0][k] for k in range(K)]
    back: list[list[int]] = []
    for e in emit[1:]:
        ptr, new = [], []
        for k in range(K):
            j = max(range(K), key=lambda j: score[j] + log_t[j][k])
            ptr.append(j)
            new.append(score[j] + log_t[j][k] + e[k])
        back.append(ptr)
        score = new
    path = [max(range(K), key=score.__getitem__)]
    for ptr in reversed(back):
        path.append(ptr[path[-1]])
    return path[::-1]


def posteriors(logpost: list[list[float]], offsets: Sequence[float] | None = None) -> list[list[float]]:
    off = offsets or [0.0] * len(STAGES)
    return [[math.exp(v) for v in _log_softmax([a + b for a, b in zip(lp, off)])] for lp in logpost]


def proportions(stages: Sequence[int]) -> list[float]:
    n = max(len(stages), 1)
    return [sum(1 for s in stages if s == k) / n for k in range(len(STAGES))]


# --- strap nights -------------------------------------------------------------------------------------------------

def strap_series(samples, start: int, end: int) -> tuple[list[float | None], list[float | None]]:
    """Per-second heart rate and motion for [start, end] from store Samples.

    Heart rate is the strap's own value, or 60000 / mean R-R when only R-R intervals were recorded.
    Motion is the strap's dynamic acceleration (g)."""
    n = end - start + 1
    hr_sum = [0.0] * n
    hr_n = [0] * n
    mo_sum = [0.0] * n
    mo_n = [0] * n
    for s in samples:
        i = s.t - start
        if not 0 <= i < n:
            continue
        h = s.hr
        if not h and s.rr:
            beats = [r for r in s.rr if 300 <= r <= 2000]
            h = 60000 / (sum(beats) / len(beats)) if beats else None
        if h and 25 <= h <= 220:
            hr_sum[i] += h
            hr_n[i] += 1
        a = getattr(s, "accel", None)
        if a is not None and a >= 0:
            mo_sum[i] += a
            mo_n[i] += 1
    return ([hr_sum[i] / hr_n[i] if hr_n[i] else None for i in range(n)],
            [mo_sum[i] / mo_n[i] if mo_n[i] else None for i in range(n)])


_night_cache: OrderedDict = OrderedDict()
_night_lock = threading.Lock()


def night_logpost(samples, start: int, end: int, model: dict | None = None,
                  cache_key: tuple | None = None) -> list[list[float]] | None:
    """Per-epoch log-posteriors for one night, or None when it lacks heart-rate or motion data."""
    model = model or load_model()
    if cache_key is not None:
        with _night_lock:
            if cache_key in _night_cache:
                _night_cache.move_to_end(cache_key)
                return _night_cache[cache_key]
    hr, motion = strap_series(samples, start, end)
    rows = epoch_features(hr, motion)
    out = log_posteriors(rows, model) if rows is not None else None
    if cache_key is not None:
        with _night_lock:
            _night_cache[cache_key] = out
            while len(_night_cache) > 128:
                _night_cache.popitem(last=False)
    return out


def _ts(day: dt.date, hour: int, tz) -> int:
    return int(dt.datetime.combine(day, dt.time(hour), tz).timestamp())


def main_sleep(store, date: dt.date, tz) -> tuple[int, int, list] | None:
    """The night that compute_days treats as this date's main sleep: (start, end, samples)."""
    from .metrics import sleep_periods

    window = store.samples(_ts(date - dt.timedelta(days=1), 12, tz), _ts(date, 18, tz))
    periods = [p for p in sleep_periods(window) if p[1] >= _ts(date, 0, tz)]
    if not periods:
        return None
    a, b = max(periods, key=lambda p: p[1] - p[0])
    return a, b, [s for s in window if a <= s.t <= b]


def _cache_key(store, a: int, b: int, samples: list) -> tuple:
    return (str(getattr(store, "path", "")), a, b, len(samples), samples[-1].t if samples else None)


# --- personalisation ----------------------------------------------------------------------------------------------

def _num(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def whoop_history(store, limit: int = HISTORY_NIGHTS) -> dict[str, list[float]]:
    """Stage minutes (wake, light, deep, REM) of each imported WHOOP main sleep, by the date you woke up."""
    out: dict[str, list[float]] = {}
    for row in store.whoop_rows("sleeps"):
        if str(row.get("Nap", "")).lower() == "true":
            continue
        mins = [_num(row.get(c)) for c in ("Awake duration (min)", "Light sleep duration (min)",
                                           "Deep (SWS) duration (min)", "REM duration (min)")]
        date = (row.get("Wake onset") or "")[:10]
        if len(date) != 10 or any(m is None for m in mins) or sum(mins) < 60:
            continue
        if date not in out or sum(mins) > sum(out[date]):
            out[date] = mins
    return dict(sorted(out.items())[-limit:])


def _shares(mins: Sequence[float]) -> list[float]:
    total = sum(mins)
    return [m / total for m in mins]


@dataclass
class Personal:
    """How the published model is adjusted for one person (offsets are 0 when it isn't)."""
    offsets: list[float] = field(default_factory=lambda: [0.0] * len(STAGES))
    used: bool = False
    reason: str = "no WHOOP history imported"
    whoop_nights: int = 0
    strap_nights: int = 0
    target: list[float] | None = None            # your WHOOP stage shares (wake, light, deep, REM)
    heldout_nights: int = 0
    heldout_error_default: float | None = None   # mean |stage share - your history| on held-back nights
    heldout_error_personal: float | None = None

    def row(self) -> dict:
        return asdict(self)


def fit_offsets(nights: list[list[list[float]]], target: Sequence[float], model: dict) -> list[float]:
    """Offsets for each stage's log-probability so the decoded stage shares of these nights match target."""
    K = len(STAGES)
    eps = 1e-3
    off = [math.log(max(t, eps)) - math.log(p) for t, p in zip(target, model["class_prior"])]
    off = [o - off[1] for o in off]  # light is the reference

    def shares(decoder) -> list[float]:
        counts = [0] * K
        for lp in nights:
            for s in decoder(lp):
                counts[s] += 1
        total = max(sum(counts), 1)
        return [c / total for c in counts]

    def argmax(lp):
        return [max(range(K), key=lambda k: e[k] + off[k]) for e in lp]

    def full(lp):
        return decode(lp, model, off)

    # cheap epoch-wise passes first, then a few passes through the real decoder
    for decoder, steps, rate in ((argmax, 25, 0.7), (full, 6, 0.5)):
        best, best_err = list(off), math.inf
        for _ in range(steps):
            q = shares(decoder)
            err = sum(abs(a - b) for a, b in zip(q, target))
            if err < best_err:
                best, best_err = list(off), err
            if err < 0.01:
                break
            off = [o + rate * (math.log(max(t, eps)) - math.log(max(p, eps))) for o, t, p in zip(off, target, q)]
            off = [o - off[1] for o in off]
        off = best
    return [round(o, 4) for o in off]


def personalise(nights: list[tuple[str, list[list[float]]]], history: dict[str, list[float]],
                model: dict | None = None) -> Personal:
    """Fit stage offsets on older strap nights, keep them only if they help on the newest ones.

    nights: (date, per-epoch log-posteriors) of strap nights, oldest first. history: WHOOP stage minutes by date.
    The check compares each held-back night's stage shares with that night's WHOOP stages when WHOOP has the
    same date, otherwise with the average of your WHOOP history."""
    model = model or load_model()
    p = Personal(whoop_nights=len(history), strap_nights=len(nights))
    if len(history) < MIN_WHOOP_NIGHTS:
        p.reason = f"needs {MIN_WHOOP_NIGHTS} imported WHOOP nights with stages (have {len(history)})"
        return p
    target = [statistics.fmean(col) for col in zip(*(_shares(m) for m in history.values()))]
    p.target = [round(t, 4) for t in target]
    if len(nights) < MIN_STRAP_NIGHTS:
        p.reason = f"needs {MIN_STRAP_NIGHTS} strap nights with heart rate and motion (have {len(nights)})"
        return p

    split = len(nights) - max(1, len(nights) // 3)
    fit, held = nights[:split], nights[split:]
    off = fit_offsets([lp for _, lp in fit], target, model)

    def err(offsets) -> float:
        errs = []
        for date, lp in held:
            want = _shares(history[date]) if date in history else target
            errs.append(sum(abs(a - b) for a, b in zip(proportions(decode(lp, model, offsets)), want)) / len(STAGES))
        return statistics.fmean(errs)

    p.heldout_nights = len(held)
    p.heldout_error_default = round(err(None), 4)
    p.heldout_error_personal = round(err(off), 4)
    if p.heldout_error_personal < p.heldout_error_default:
        p.offsets = fit_offsets([lp for _, lp in nights], target, model)
        p.used = True
        p.reason = "matches your WHOOP stage history better on held-back nights"
    else:
        p.reason = "didn't beat the published model on held-back nights"
    return p


_personal_cache: dict = {}
_personal_lock = threading.Lock()


def strap_nights(store, tz, until: dt.date, max_nights: int = MAX_STRAP_NIGHTS) -> list[tuple[str, list[list[float]]]]:
    """(date, log-posteriors) of the most recent strap main sleeps up to `until`, oldest first."""
    from .metrics import sleep_periods
    from .store import Sample

    start = _ts(until - dt.timedelta(days=max_nights + 15), 12, tz)
    end = _ts(until, 18, tz)
    sleep_ts = [t for (t,) in store.db.execute(
        "SELECT unix_s FROM biometrics WHERE band_state = 'SLEEP' AND unix_s >= ? AND unix_s < ? ORDER BY unix_s",
        (start, end))]
    periods = sleep_periods([Sample(t, None, (), None, None, "SLEEP", None) for t in sleep_ts])
    by_date: dict[dt.date, tuple[int, int]] = {}
    for a, b in periods:
        end = dt.datetime.fromtimestamp(b, tz)
        if end.hour >= 18:  # compute_days never takes a sleep that ends in the evening as a main sleep
            continue
        d = end.date()
        if d not in by_date or b - a > by_date[d][1] - by_date[d][0]:
            by_date[d] = (a, b)
    out = []
    for d in sorted(by_date)[-max_nights:]:
        if d > until:
            continue
        a, b = by_date[d]
        samples = store.samples(a, b + 1)
        lp = night_logpost(samples, a, b, cache_key=_cache_key(store, a, b, samples))
        if lp is not None:
            out.append((d.isoformat(), lp))
    return out


def personal_for(store, tz=None, today: dt.date | None = None) -> Personal:
    """Personalisation for the person whose data is in this store, cached until new data arrives."""
    tz = tz or dt.datetime.now().astimezone().tzinfo
    today = today or dt.datetime.now(tz).date()
    key = (str(getattr(store, "path", "")), store.time_range(), tuple(store.whoop_import_stamp()), today, str(tz))
    with _personal_lock:
        if key in _personal_cache:
            return _personal_cache[key]
    history = whoop_history(store)
    nights = strap_nights(store, tz, today) if len(history) >= MIN_WHOOP_NIGHTS else []
    p = personalise(nights, history)
    with _personal_lock:
        _personal_cache.clear()
        _personal_cache[key] = p
    return p


# --- public entry points ------------------------------------------------------------------------------------------

def hypnogram(logpost: list[list[float]], start: int, personal: Personal | None = None,
              model: dict | None = None) -> list[dict]:
    """[{t, stage, p}] per 30-second epoch; p holds the (personalised) probabilities of wake, light, deep, REM."""
    model = model or load_model()
    off = personal.offsets if personal and personal.used else None
    path = decode(logpost, model, off)
    probs = posteriors(logpost, off)
    return [{"t": start + i * EPOCH_S, "stage": STAGES[s], "p": [round(v, 3) for v in pr]}
            for i, (s, pr) in enumerate(zip(path, probs))]


def totals_h(epochs: list[dict]) -> dict[str, float]:
    return {s: round(sum(1 for e in epochs if e["stage"] == s) * EPOCH_S / 3600, 2) for s in STAGES}


def night_stages(store, samples, start: int, end: int, personal: Personal | None = None) -> list[dict]:
    """Hypnogram of one strap night, or [] when it lacks heart-rate or motion data."""
    lp = night_logpost(samples, start, end, cache_key=_cache_key(store, start, end, samples))
    return hypnogram(lp, start, personal) if lp is not None else []


def add_stages(store, nights, tz, today: dt.date) -> None:
    """Fill the stage totals of strap Days in place. nights: (day, start, end, samples) of each main sleep."""
    personal = personal_for(store, tz, today)
    for day, a, b, samples in nights:
        epochs = night_stages(store, samples, a, b, personal)
        if not epochs:
            continue
        t = totals_h(epochs)
        day.wake_h, day.light_h, day.deep_h, day.rem_h = t["wake"], t["light"], t["deep"], t["rem"]
        day.stages_by = "personal" if personal.used else "model"


def stages_for_date(store, date: dt.date, tz=None, today: dt.date | None = None) -> dict:
    """The hypnogram of a date's main strap sleep, for /api/stages."""
    tz = tz or dt.datetime.now().astimezone().tzinfo
    model = load_model()
    out = {"date": date.isoformat(), "epoch_s": EPOCH_S, "stages": list(STAGES), "start": None, "end": None,
           "epochs": [], "totals_h": None, "reason": None,
           "model": {"name": model["name"], "version": model["version"], "personalised": False}}
    night = main_sleep(store, date, tz)
    if night is None:
        out["reason"] = "no strap sleep on this date"
        return out
    a, b, samples = night
    out["start"], out["end"] = a, b
    personal = personal_for(store, tz, today)
    epochs = night_stages(store, samples, a, b, personal)
    if not epochs:
        out["reason"] = "this night lacks heart-rate or motion data"
        return out
    out["epochs"] = epochs
    out["totals_h"] = totals_h(epochs)
    out["model"]["personalised"] = personal.used
    out["personalisation"] = personal.row()
    return out
