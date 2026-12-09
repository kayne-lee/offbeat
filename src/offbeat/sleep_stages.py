"""Pure-Python sleep-stage inference (wake / light / deep / REM) in 30-second epochs.

Method inspired by Walch et al. (2019), "Sleep stage prediction with raw acceleration and
photoplethysmography heart rate data derived from a consumer wearable device", SLEEP 42(12), zsz180.

Trained offline (see tools/train_sleep_stages.py) on the PhysioNet Apple Watch + polysomnography
dataset (ODC-By v1.0, see src/offbeat/models/SLEEP_STAGES_LICENSE.md). Personalisation adjusts
stage class priors toward a user's imported WHOOP sleep history using Empirical Bayes shrinkage and
Bayes class-prior adjustment (Saerens et al., 2002).
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .store import Sample, Store

STAGES: tuple[str, str, str, str] = ("wake", "light", "deep", "rem")
EPOCH_SECONDS = 30
MIN_EPOCHS = 60            # require at least 30 minutes of sleep
MIN_RR_COVERAGE = 0.50     # at least half of 5-second bins must have clean R-R data
MIN_MOTION_COVERAGE = 0.50 # at least half of 5-second bins must have dynamic accel data
MIN_PERSONAL_NIGHTS = 7    # require at least a week of imported non-nap sleeps to personalise
PRIOR_SHRINKAGE_NIGHTS = 10.0

FEATURE_NAMES: tuple[str, ...] = (
    "hr_ep_z", "hr_5m_z", "hr_15m_z", "hr_diff_15m", "hr_5m_diff_30m", "hr_p10_5m", "hr_slope_5m",
    "dog_std_10m", "dog_mean_ep", "hr_std_5m", "hr_diff_rms_5m", "hr_std_2m",
    "m_ep_mean", "m_ep_max", "m_g50", "m_g180", "m_quiet_5m", "m_tsm", "m_ttm",
    "hrs_elapsed", "night_frac", "process_s", "cos_circadian", "sin_circadian",
    "rank_hr_5m", "rank_dog_std", "rank_hr_rms",
)

_WHOOP_STAGE_COLS: tuple[str, str, str, str] = (
    "Awake duration (min)",
    "Light sleep duration (min)",
    "Deep (SWS) duration (min)",
    "REM duration (min)",
)


def _gaussian_kernel(half_w: int, sigma_steps: float) -> tuple[float, ...]:
    ks = [math.exp(-0.5 * (i / sigma_steps) ** 2) for i in range(-half_w, half_w + 1)]
    s = sum(ks)
    return tuple(k / s for k in ks)


def _dog_kernel(half_w: int, s1_steps: float, s2_steps: float, alpha: float = 0.75) -> tuple[float, ...]:
    return tuple(
        math.exp(-0.5 * (i / s1_steps) ** 2) - alpha * math.exp(-0.5 * (i / s2_steps) ** 2)
        for i in range(-half_w, half_w + 1)
    )


# Precomputed Walch et al. (2019) kernels on 15s (HR DoG) and 5s (motion Gaussian) grids
_K_DOG_15S = _dog_kernel(19, 120.0 / 15.0, 600.0 / 15.0, 0.75)  # +-285 s at dt=15 s
_K_G50_5S = _gaussian_kernel(57, 50.0 / 5.0)                    # +-285 s, sigma=50 s at dt=5 s
_K_G180_5S = _gaussian_kernel(57, 180.0 / 5.0)                  # +-285 s, sigma=180 s at dt=5 s


@dataclass(frozen=True)
class EpochStage:
    """Predicted sleep stage and posterior probabilities for one 30-second epoch."""
    t: int
    stage: str
    probs: dict[str, float]


@dataclass(frozen=True)
class PersonalPriors:
    """User-specific stage priors shrunk toward the population training prior."""
    priors: tuple[float, float, float, float]
    raw_priors: tuple[float, float, float, float]
    nights: int


@dataclass(frozen=True)
class SleepStages:
    """Per-epoch hypnogram and nightly stage totals for one sleep period."""
    sleep_start: int
    sleep_end: int
    epochs: tuple[EpochStage, ...]
    totals_min: dict[str, float]
    personalized: bool
    model: str
    priors: dict[str, float]
    personal_nights: int = 0

    def to_dict(self, date: str) -> dict[str, Any]:
        return {
            "date": date,
            "available": True,
            "personalized": self.personalized,
            "model": self.model,
            "epoch_seconds": EPOCH_SECONDS,
            "sleep_start": self.sleep_start,
            "sleep_end": self.sleep_end,
            "totals_min": dict(self.totals_min),
            "priors": dict(self.priors),
            "personal_nights": self.personal_nights,
            "epochs": [
                {"t": e.t, "stage": e.stage, "probs": dict(e.probs)}
                for e in self.epochs
            ],
        }


# --- model loading ----------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def load_default_model() -> dict[str, Any]:
    """Load the shipped JSON model parameters from the package."""
    text = resources.files("offbeat.models").joinpath("sleep_stages.json").read_text(encoding="utf-8")
    return json.loads(text)


def load_model(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# --- signal processing helpers (pure Python, O(N)) --------------------------------------------------------------

def _percentile(sorted_vals: list[float], q: float) -> float:
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    if n == 1:
        return sorted_vals[0]
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _reflect_idx(i: int, n: int) -> int:
    if n <= 1:
        return 0
    while i < 0 or i >= n:
        if i < 0:
            i = -i
        if i >= n:
            i = 2 * (n - 1) - i
    return i


def _convolve_at(arr: list[float], kernel: tuple[float, ...], indices: list[int]) -> list[float]:
    n = len(arr)
    half = len(kernel) // 2
    if n <= 1:
        v = arr[0] if n == 1 else 0.0
        ksum = sum(kernel)
        return [v * ksum for _ in indices]
    padded = [arr[_reflect_idx(i, n)] for i in range(-half, n + half)]
    klen = len(kernel)
    out: list[float] = []
    for idx in indices:
        acc = 0.0
        for j in range(klen):
            acc += padded[idx + j] * kernel[j]
        out.append(acc)
    return out


def _pct_ranks(vals: list[float]) -> list[float]:
    n = len(vals)
    if n <= 1:
        return [0.5] * n
    order = sorted(range(n), key=vals.__getitem__)
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i + 1
        vi = vals[order[i]]
        while j < n and vals[order[j]] == vi:
            j += 1
        avg = 0.5 * (i + j - 1) / (n - 1)
        for k in range(i, j):
            ranks[order[k]] = avg
        i = j
    return ranks


def _prefix_sums(vals: list[float]) -> list[float]:
    ps = [0.0] * (len(vals) + 1)
    acc = 0.0
    for i, v in enumerate(vals):
        acc += v
        ps[i + 1] = acc
    return ps


def _interp_bins(values: list[float | None]) -> list[float]:
    """Linearly interpolate missing None entries, clamping edges to the nearest valid value."""
    valid = [i for i, v in enumerate(values) if v is not None]
    if not valid:
        return [0.0] * len(values)
    out = [0.0] * len(values)
    first = valid[0]
    fv = float(values[first])  # type: ignore[arg-type]
    for i in range(first + 1):
        out[i] = fv
    for a, b in zip(valid, valid[1:]):
        va = float(values[a])  # type: ignore[arg-type]
        vb = float(values[b])  # type: ignore[arg-type]
        span = b - a
        for i in range(a, b):
            out[i] = va + (vb - va) * ((i - a) / span)
        out[b] = vb
    last = valid[-1]
    lv = float(values[last])  # type: ignore[arg-type]
    for i in range(last, len(values)):
        out[i] = lv
    return out


# --- feature extraction (shared identically by training and inference) ------------------------------------------

def extract_features_from_grids(
    epoch_offsets_s: list[int],
    n_sec: int,
    hr_5s: list[float],
    dyn_5s_mean: list[float],
    dyn_5s_max: list[float],
    quiet_5s_frac: list[float],
    moved_5s: list[bool],
    mot_floor: float,
) -> list[list[float]]:
    """Compute the 27 per-epoch features from 5-second HR and motion grids.

    Both offline training (PhysioNet Apple Watch data) and runtime inference (WHOOP 5.0 strap
    samples) call this exact function so training and inference share identical features.
    """
    n_5s = len(hr_5s)
    n_15s = max(1, n_5s // 3)
    hr_15s = [
        (hr_5s[3 * i] + hr_5s[min(n_5s - 1, 3 * i + 1)] + hr_5s[min(n_5s - 1, 3 * i + 2)]) / 3.0
        for i in range(n_15s)
    ]

    # Within-night robust HR normalization (safe floor prevents zero-division on flat signals)
    hr_sorted = sorted(hr_5s)
    hr_med = _percentile(hr_sorted, 0.50)
    hr_p10 = _percentile(hr_sorted, 0.10)
    hr_iqr = _percentile(hr_sorted, 0.75) - _percentile(hr_sorted, 0.25)
    hr_scale = max(hr_iqr, 3.0)
    hr_norm = [(h - hr_med) / hr_scale for h in hr_5s]
    hr_p10_norm = [(h - hr_p10) / hr_scale for h in hr_5s]

    # Walch et al. (2019) Difference-of-Gaussians HR variability proxy
    hr_15s_mean = sum(hr_15s) / n_15s
    hr_15s_centered = [h - hr_15s_mean for h in hr_15s]
    hr_dog = _convolve_at(hr_15s_centered, _K_DOG_15S, list(range(n_15s)))
    dog_abs_sorted = sorted(abs(v) for v in hr_dog)
    dog_scale = max(_percentile(dog_abs_sorted, 0.90), 1.0)
    hr_dog_norm = [v / dog_scale for v in hr_dog]

    # Baseline-subtracted log-compressed dynamic acceleration (removes sensor noise floor)
    act_5s = [math.log1p(max(0.0, m - mot_floor) * 100.0) for m in dyn_5s_mean]
    act_max_5s = [math.log1p(max(0.0, m - mot_floor) * 100.0) for m in dyn_5s_max]

    # Time since previous / until next significant movement (hours, capped at 1 h)
    tsm_5s = [0.0] * n_5s
    last_m = 0
    for i in range(n_5s):
        if moved_5s[i]:
            last_m = i
        tsm_5s[i] = min((i - last_m) * 5.0 / 3600.0, 1.0)
    ttm_5s = [0.0] * n_5s
    next_m = n_5s - 1
    for i in range(n_5s - 1, -1, -1):
        if moved_5s[i]:
            next_m = i
        ttm_5s[i] = min((next_m - i) * 5.0 / 3600.0, 1.0)

    # Prefix sums for O(1) sliding window statistics
    ps_hr = _prefix_sums(hr_norm)
    ps_hr_p10 = _prefix_sums(hr_p10_norm)
    ps_act = _prefix_sums(act_5s)
    ps_quiet = _prefix_sums(quiet_5s_frac)
    hr_diff_sq = [0.0] + [(hr_5s[i] - hr_5s[i - 1]) ** 2 for i in range(1, n_5s)]
    ps_diff_sq = _prefix_sums(hr_diff_sq)
    ps_hr_raw = _prefix_sums(hr_5s)
    ps_hr_sq = _prefix_sums([h * h for h in hr_5s])
    ps_dog = _prefix_sums(hr_dog_norm)
    ps_dog_sq = _prefix_sums([v * v for v in hr_dog_norm])

    def wmean(ps: list[float], lo: int, hi: int) -> float:
        return (ps[hi] - ps[lo]) / max(1, hi - lo)

    def wstd(ps: list[float], ps2: list[float], lo: int, hi: int) -> float:
        cnt = hi - lo
        if cnt < 2:
            return 0.0
        m = (ps[hi] - ps[lo]) / cnt
        var = (ps2[hi] - ps2[lo]) / cnt - m * m
        return math.sqrt(var) if var > 0.0 else 0.0

    centers_5s = [min(n_5s - 1, max(0, (off + 15) // 5)) for off in epoch_offsets_s]
    m_g50_list = _convolve_at(act_5s, _K_G50_5S, centers_5s)
    m_g180_list = _convolve_at(act_5s, _K_G180_5S, centers_5s)

    dur = max(1800.0, float(n_sec))
    ep_hr_5m: list[float] = []
    ep_dog_std: list[float] = []
    ep_hr_rms: list[float] = []
    rows: list[list[float]] = []

    for idx_ep, off in enumerate(epoch_offsets_s):
        b0 = max(0, min(n_5s - 1, off // 5))
        b1 = max(b0 + 1, min(n_5s, (off + EPOCH_SECONDS) // 5))
        bc = centers_5s[idx_ep]

        w2_lo, w2_hi = max(0, bc - 12), min(n_5s, bc + 12)     # +-60 s
        w5_lo, w5_hi = max(0, bc - 30), min(n_5s, bc + 30)     # +-150 s
        w15_lo, w15_hi = max(0, bc - 90), min(n_5s, bc + 90)   # +-450 s
        w30_lo, w30_hi = max(0, bc - 180), min(n_5s, bc + 180) # +-900 s

        hr_ep_z = wmean(ps_hr, b0, b1)
        hr_5m_z = wmean(ps_hr, w5_lo, w5_hi)
        hr_15m_z = wmean(ps_hr, w15_lo, w15_hi)
        hr_30m_z = wmean(ps_hr, w30_lo, w30_hi)
        hr_diff_15m = hr_ep_z - hr_15m_z
        hr_5m_diff_30m = hr_5m_z - hr_30m_z
        hr_p10_5m = wmean(ps_hr_p10, w5_lo, w5_hi)
        mid = (w5_lo + w5_hi) // 2
        hr_slope_5m = wmean(ps_hr, mid, w5_hi) - wmean(ps_hr, w5_lo, mid)

        d0 = max(0, min(n_15s - 1, off // 15))
        d1 = max(d0 + 1, min(n_15s, (off + EPOCH_SECONDS) // 15))
        dc = min(n_15s - 1, max(0, (off + 15) // 15))
        dw_lo, dw_hi = max(0, dc - 19), min(n_15s, dc + 20)
        dog_std_10m = wstd(ps_dog, ps_dog_sq, dw_lo, dw_hi)
        dog_mean_ep = wmean(ps_dog, d0, d1)

        hr_std_5m = wstd(ps_hr_raw, ps_hr_sq, w5_lo, w5_hi) / hr_scale
        if w5_hi - w5_lo >= 2:
            diff_mean = max(0.0, (ps_diff_sq[w5_hi] - ps_diff_sq[w5_lo + 1]) / (w5_hi - w5_lo - 1))
            hr_diff_rms_5m = math.sqrt(diff_mean) / hr_scale
        else:
            hr_diff_rms_5m = 0.0
        hr_std_2m = wstd(ps_hr_raw, ps_hr_sq, w2_lo, w2_hi) / hr_scale

        m_ep_mean = wmean(ps_act, b0, b1)
        m_ep_max = max(act_max_5s[b0:b1])
        m_g50 = m_g50_list[idx_ep]
        m_g180 = m_g180_list[idx_ep]
        m_quiet_5m = wmean(ps_quiet, w5_lo, w5_hi)
        m_tsm = tsm_5s[bc]
        m_ttm = ttm_5s[bc]

        hrs = off / 3600.0
        frac = off / dur
        proc_s = math.exp(-hrs / 2.5)
        angle = (off - 5.0 * 3600.0) * 2.0 * math.pi / 86400.0
        cos_t = -math.cos(angle)
        sin_t = math.sin(angle)

        ep_hr_5m.append(hr_5m_z)
        ep_dog_std.append(dog_std_10m)
        ep_hr_rms.append(hr_diff_rms_5m)
        rows.append([
            hr_ep_z, hr_5m_z, hr_15m_z, hr_diff_15m, hr_5m_diff_30m, hr_p10_5m, hr_slope_5m,
            dog_std_10m, dog_mean_ep, hr_std_5m, hr_diff_rms_5m, hr_std_2m,
            m_ep_mean, m_ep_max, m_g50, m_g180, m_quiet_5m, m_tsm, m_ttm,
            hrs, frac, proc_s, cos_t, sin_t,
        ])

    r_hr = _pct_ranks(ep_hr_5m)
    r_dog = _pct_ranks(ep_dog_std)
    r_rms = _pct_ranks(ep_hr_rms)
    for i, row in enumerate(rows):
        row.extend([r_hr[i], r_dog[i], r_rms[i]])
    return rows


def _extract_clean_rr_beats(samples: list[Sample]) -> list[tuple[int, int]]:
    """Return (unix_s, rr_ms) beats that participate in at least one clean successive pair.

    Uses the same artifact criteria as metrics.rmssd: 300-2000 ms beats, <= 3 s record gaps,
    and <= 20% beat-to-beat jump.
    """
    stream: list[tuple[int, int] | None] = []
    prev_t: int | None = None
    for s in samples:
        if prev_t is not None and s.t - prev_t > 3:
            stream.append(None)
        for rr in s.rr:
            stream.append((s.t, rr))
        if s.rr:
            prev_t = s.t

    n = len(stream)
    keep = [False] * n
    for i in range(n - 1):
        a = stream[i]
        b = stream[i + 1]
        if a is None or b is None:
            continue
        ra, rb = a[1], b[1]
        if 300 <= ra <= 2000 and 300 <= rb <= 2000 and abs(rb - ra) <= 0.2 * ra:
            keep[i] = True
            keep[i + 1] = True
    return [stream[i] for i in range(n) if keep[i] and stream[i] is not None]  # type: ignore[misc]


def _samples_to_grids(samples: list[Sample]):
    """Convert per-second strap Sample records into 5-second HR (from R-R) and motion grids.

    Returns None when the night is too short or lacks sufficient R-R or motion data.
    """
    if not samples:
        return None
    if any(samples[i].t > samples[i + 1].t for i in range(len(samples) - 1)):
        samples = sorted(samples, key=lambda s: s.t)

    t_start = samples[0].t
    t_end = samples[-1].t + 1
    n_sec = t_end - t_start
    n_epochs = n_sec // EPOCH_SECONDS
    if n_epochs < MIN_EPOCHS:
        return None
    n_5s = max(1, (n_sec + 4) // 5)

    # 5-second HR derived strictly from clean R-R intervals
    clean_beats = _extract_clean_rr_beats(samples)
    hr_sums = [0.0] * n_5s
    hr_cnts = [0] * n_5s
    for t_b, rr_ms in clean_beats:
        b = (t_b - t_start) // 5
        if 0 <= b < n_5s:
            hr_sums[b] += 60000.0 / rr_ms
            hr_cnts[b] += 1

    rr_valid_bins = sum(1 for c in hr_cnts if c > 0)
    if rr_valid_bins / n_5s < MIN_RR_COVERAGE:
        return None
    hr_5s = _interp_bins([hr_sums[b] / hr_cnts[b] if hr_cnts[b] > 0 else None for b in range(n_5s)])

    # 5-second dynamic acceleration from dyn_accel_g
    dyn_bins: list[list[float]] = [[] for _ in range(n_5s)]
    all_dyn: list[float] = []
    for s in samples:
        v = s.dyn_accel_g
        if v is None or not math.isfinite(v) or v < 0.0:
            continue
        b = (s.t - t_start) // 5
        if 0 <= b < n_5s:
            dyn_bins[b].append(v)
            all_dyn.append(v)

    mot_valid_bins = sum(1 for vals in dyn_bins if vals)
    if mot_valid_bins / n_5s < MIN_MOTION_COVERAGE:
        return None

    all_dyn.sort()
    mot_floor = _percentile(all_dyn, 0.10)

    mean_raw: list[float | None] = [None] * n_5s
    max_raw: list[float | None] = [None] * n_5s
    quiet_raw: list[float | None] = [None] * n_5s
    moved_5s = [False] * n_5s
    for b, vals in enumerate(dyn_bins):
        if not vals:
            continue
        mean_raw[b] = sum(vals) / len(vals)
        max_raw[b] = max(vals)
        quiet_raw[b] = sum(1 for v in vals if max(0.0, v - mot_floor) < 0.01) / len(vals)
        moved_5s[b] = any((v - mot_floor) > 0.015 for v in vals)

    dyn_5s_mean = _interp_bins(mean_raw)
    dyn_5s_max = _interp_bins(max_raw)
    quiet_5s_frac = _interp_bins(quiet_raw)
    offsets = [i * EPOCH_SECONDS for i in range(n_epochs)]
    return t_start, t_end, n_sec, offsets, hr_5s, dyn_5s_mean, dyn_5s_max, quiet_5s_frac, moved_5s, mot_floor


# --- pure-Python MLP ensemble + HMM inference -------------------------------------------------------------------

def _softmax(logits: list[float]) -> list[float]:
    m = max(logits)
    exps = [math.exp(x - m) for x in logits]
    s = sum(exps)
    return [e / s for e in exps]


def _predict_mlp_member(x_scaled: list[float], member: dict[str, Any]) -> list[float]:
    weights = member["weights"]
    biases = member["biases"]
    n_layers = len(weights)
    h = x_scaled
    for layer_idx in range(n_layers):
        W = weights[layer_idx]  # shape: [in_dim][out_dim]
        b = biases[layer_idx]
        out_dim = len(b)
        nxt = list(b)
        for i, xi in enumerate(h):
            if xi == 0.0:
                continue
            wi = W[i]
            for j in range(out_dim):
                nxt[j] += xi * wi[j]
        if layer_idx < n_layers - 1:
            h = [v if v > 0.0 else 0.0 for v in nxt]
        else:
            h = _softmax(nxt)
    return h


def _predict_epoch_probs(features: list[list[float]], model: dict[str, Any]) -> list[list[float]]:
    mean = model["scaler"]["mean"]
    scale = model["scaler"]["scale"]
    members = model["members"]
    n_members = len(members)
    n_classes = len(STAGES)
    out: list[list[float]] = []
    for row in features:
        xs = [(row[i] - mean[i]) / scale[i] for i in range(len(mean))]
        if n_members == 1:
            out.append(_predict_mlp_member(xs, members[0]))
        else:
            acc = [0.0] * n_classes
            for m in members:
                p = _predict_mlp_member(xs, m)
                for c in range(n_classes):
                    acc[c] += p[c]
            out.append([v / n_members for v in acc])
    return out


def forward_backward_hmm(
    probs: list[list[float]],
    transition: list[list[float]],
    prior: list[float],
    emit_power: float = 0.30,
    prior_beta: float = 0.40,
) -> list[list[float]]:
    """Exact HMM forward-backward smoothing with tempered discriminative emissions."""
    n = len(probs)
    if n == 0:
        return []
    k = len(prior)
    eps = 1e-12
    inv_prior_pow = [(max(prior[c], eps) ** (-prior_beta)) for c in range(k)]

    lik: list[list[float]] = [
        [(max(probs[t][c], eps) * inv_prior_pow[c]) ** emit_power for c in range(k)]
        for t in range(n)
    ]

    # Forward pass (start from stationary prior to avoid edge bias on trimmed sleep windows)
    alpha: list[list[float]] = [[0.0] * k for _ in range(n)]
    a0 = [prior[c] * lik[0][c] for c in range(k)]
    s0 = sum(a0)
    alpha[0] = [v / s0 for v in a0] if s0 > 0.0 else [1.0 / k] * k

    for t in range(1, n):
        prev = alpha[t - 1]
        lt = lik[t]
        cur = [0.0] * k
        for c in range(k):
            acc = 0.0
            for p_idx in range(k):
                acc += prev[p_idx] * transition[p_idx][c]
            cur[c] = acc * lt[c]
        sc = sum(cur)
        alpha[t] = [v / sc for v in cur] if sc > 0.0 else [1.0 / k] * k

    # Backward pass
    beta: list[list[float]] = [[1.0] * k for _ in range(n)]
    for t in range(n - 2, -1, -1):
        nxt_b = beta[t + 1]
        nxt_l = lik[t + 1]
        prod = [nxt_b[c] * nxt_l[c] for c in range(k)]
        cur = [0.0] * k
        for i in range(k):
            ti = transition[i]
            acc = 0.0
            for j in range(k):
                acc += ti[j] * prod[j]
            cur[i] = acc
        sc = sum(cur)
        beta[t] = [v / sc for v in cur] if sc > 0.0 else [1.0 / k] * k

    post: list[list[float]] = []
    for t in range(n):
        p = [alpha[t][c] * beta[t][c] for c in range(k)]
        sp = sum(p)
        post.append([v / sp for v in p] if sp > 0.0 else [1.0 / k] * k)
    return post


# --- personalisation via class-prior adjustment (Saerens et al., 2002) ------------------------------------------

def _parse_float(val: Any) -> float | None:
    if val in (None, ""):
        return None
    try:
        x = float(val)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def personal_priors_from_rows(
    rows: list[dict[str, Any]],
    base_prior: tuple[float, float, float, float] | list[float],
    min_nights: int = MIN_PERSONAL_NIGHTS,
    shrinkage: float = PRIOR_SHRINKAGE_NIGHTS,
) -> PersonalPriors | None:
    """Estimate shrunk personal stage proportions from imported WHOOP sleep rows.

    Excludes naps (`Nap == true`) and nights shorter than 2 hours. Returns None when fewer than
    `min_nights` valid nights are available so inference falls back cleanly to population defaults.
    """
    totals = [0.0, 0.0, 0.0, 0.0]
    nights = 0
    for row in rows:
        if str(row.get("Nap", "")).strip().lower() == "true":
            continue
        vals = [_parse_float(row.get(col)) for col in _WHOOP_STAGE_COLS]
        if any(v is None or v < 0.0 for v in vals):
            continue
        night_sum = sum(v for v in vals if v is not None)
        if night_sum < 120.0:
            continue
        for i, v in enumerate(vals):
            totals[i] += float(v)  # type: ignore[arg-type]
        nights += 1

    if nights < min_nights:
        return None

    grand = sum(totals)
    if grand <= 0.0:
        return None

    # Clamp extreme zero-stage exports gently so no stage is permanently eliminated
    raw = [max(0.01, min(0.90, t / grand)) for t in totals]
    rs = sum(raw)
    raw = [v / rs for v in raw]

    shrunk = [
        (shrinkage * base_prior[i] + nights * raw[i]) / (shrinkage + nights)
        for i in range(4)
    ]
    ss = sum(shrunk)
    shrunk = [v / ss for v in shrunk]

    return PersonalPriors(
        priors=(shrunk[0], shrunk[1], shrunk[2], shrunk[3]),
        raw_priors=(raw[0], raw[1], raw[2], raw[3]),
        nights=nights,
    )


def personal_priors_from_store(
    store: Store,
    model: dict[str, Any] | None = None,
    min_nights: int = MIN_PERSONAL_NIGHTS,
) -> PersonalPriors | None:
    """Compute personal stage priors from WHOOP sleeps (falling back to cycles) in SQLite."""
    mdl = load_default_model() if model is None else model
    base_prior = mdl["hmm"]["prior"]
    priors = personal_priors_from_rows(store.whoop_rows("sleeps"), base_prior, min_nights=min_nights)
    if priors is not None:
        return priors
    return personal_priors_from_rows(store.whoop_rows("cycles"), base_prior, min_nights=min_nights)


def apply_prior_adjustment(
    probs: list[list[float]],
    base_prior: list[float] | tuple[float, ...],
    target_prior: list[float] | tuple[float, ...],
) -> list[list[float]]:
    """Adjust epoch posteriors to new stage priors via Bayes rule (Saerens et al., 2002)."""
    eps = 1e-6
    ratios = [max(target_prior[c], eps) / max(base_prior[c], eps) for c in range(len(STAGES))]
    out: list[list[float]] = []
    for p in probs:
        adj = [p[c] * ratios[c] for c in range(len(STAGES))]
        s = sum(adj)
        out.append([v / s for v in adj] if s > 0.0 else list(p))
    return out


# --- main inference entrypoint ----------------------------------------------------------------------------------

def stage_night(
    samples: list[Sample],
    personal_priors: PersonalPriors | None = None,
    model: dict[str, Any] | None = None,
) -> SleepStages | None:
    """Estimate 30-second sleep stages for one night of per-second strap samples.

    Returns None when the night is too short (< 30 min) or lacks sufficient R-R or motion data.
    """
    grids = _samples_to_grids(samples)
    if grids is None:
        return None
    t_start, t_end, n_sec, offsets, hr_5s, dyn_5s_mean, dyn_5s_max, quiet_5s_frac, moved_5s, mot_floor = grids

    mdl = load_default_model() if model is None else model
    features = extract_features_from_grids(
        offsets, n_sec, hr_5s, dyn_5s_mean, dyn_5s_max, quiet_5s_frac, moved_5s, mot_floor,
    )
    raw_probs = _predict_epoch_probs(features, mdl)

    hmm = mdl["hmm"]
    base_prior = hmm["prior"]
    probs = forward_backward_hmm(
        raw_probs,
        transition=hmm["transition"],
        prior=base_prior,
        emit_power=hmm.get("emit_power", 0.30),
        prior_beta=hmm.get("prior_beta", 0.40),
    )

    personalized = personal_priors is not None
    if personal_priors is not None:
        effective_prior = list(personal_priors.priors)
        probs = apply_prior_adjustment(probs, base_prior, effective_prior)
    else:
        effective_prior = list(base_prior)

    counts = [0, 0, 0, 0]
    epochs: list[EpochStage] = []
    for off, p in zip(offsets, probs):
        best = max(range(len(STAGES)), key=p.__getitem__)
        counts[best] += 1
        epochs.append(
            EpochStage(
                t=t_start + off,
                stage=STAGES[best],
                probs={STAGES[c]: round(p[c], 4) for c in range(len(STAGES))},
            )
        )

    totals_min = {STAGES[c]: round(counts[c] * (EPOCH_SECONDS / 60.0), 1) for c in range(len(STAGES))}
    return SleepStages(
        sleep_start=t_start,
        sleep_end=t_end,
        epochs=tuple(epochs),
        totals_min=totals_min,
        personalized=personalized,
        model="personalized" if personalized else "default",
        priors={STAGES[c]: round(effective_prior[c], 4) for c in range(len(STAGES))},
        personal_nights=personal_priors.nights if personal_priors is not None else 0,
    )
