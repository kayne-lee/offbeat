"""Personal recovery model refitted to a user's imported WHOOP export.

Uses the same logistic link and relative features as wearable5.0's default formula
(`metrics.recovery_estimate`), with strictly causal rolling baselines (no look-ahead)
and IRLS regularized toward wearable5.0's coefficients as a ridge prior.
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import math
import statistics
import time
from dataclasses import dataclass

from .metrics import (
    STRAP_RHR_OFFSET,
    Day,
    main_sleep_samples,
    nightly_hrv,
    recovery_estimate,
    resting_hr,
)
from .store import Sample, Store
from .whoop_export import whoop_days

BASELINE_WINDOW = 30
MIN_CALIBRATION_DAYS = 21
TEST_FRACTION = 0.2
MIN_OVERLAP_DAYS = 5
WARMUP_SKIP_DAYS = 7

# Prior from wearable5.0 re/score_formulas.py (MIT):
# z = w0 + w1 * log(hrv / hrv_base) + w2 * (sleep_perf - sleep_base) / 10 + w3 * (rhr - rhr_base)
PRIOR_WEIGHTS: tuple[float, float, float, float] = (1.57883, 2.45494, 0.20044, -0.11481)

# Ridge penalties on (w - PRIOR_WEIGHTS), scaled for feature variances:
# log(hrv/base) ~ 0.04, (sleep-base)/10 ~ 1.5, rhr-base ~ 6.
RIDGE_PENALTIES: tuple[float, float, float, float] = (0.1, 0.15, 0.5, 1.0)

MODEL_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS recovery_model (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    active      INTEGER NOT NULL,
    data        TEXT NOT NULL,
    updated_at  REAL NOT NULL
)
"""


def _sigmoid(z: float) -> float:
    if z >= 0:
        if z > 500:
            return 1.0
        return 1.0 / (1.0 + math.exp(-z))
    if z < -500:
        return 0.0
    ez = math.exp(z)
    return ez / (1.0 + ez)


def _softplus(z: float) -> float:
    if z >= 30:
        return z
    if z <= -30:
        return math.exp(z)
    return math.log1p(math.exp(z))


def _solve_linear(matrix: list[list[float]], rhs: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting for small dense systems."""
    k = len(rhs)
    aug = [row[:] + [b] for row, b in zip(matrix, rhs)]
    for col in range(k):
        piv = max(range(col, k), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        if abs(aug[col][col]) < 1e-12:
            continue
        for r in range(col + 1, k):
            factor = aug[r][col] / aug[col][col]
            for c in range(col, k + 1):
                aug[r][c] -= factor * aug[col][c]
    sol = [0.0] * k
    for r in range(k - 1, -1, -1):
        rem = aug[r][k] - sum(aug[r][c] * sol[c] for c in range(r + 1, k))
        sol[r] = rem / aug[r][r] if abs(aug[r][r]) > 1e-12 else 0.0
    return sol


def fit_irls(
    features: list[tuple[float, float, float, float]],
    targets: list[float],
    prior: tuple[float, float, float, float] = PRIOR_WEIGHTS,
    penalties: tuple[float, float, float, float] = RIDGE_PENALTIES,
    max_iter: int = 50,
    tol: float = 1e-9,
) -> tuple[float, float, float, float]:
    """Fit logistic regression via IRLS with ridge regularization toward `prior`."""
    if not features:
        return tuple(prior)
    k = len(prior)
    w = list(prior)

    def loss(wv: list[float]) -> float:
        total = 0.5 * sum(penalties[j] * (wv[j] - prior[j]) ** 2 for j in range(k))
        for xi, yi in zip(features, targets):
            z = sum(a * b for a, b in zip(xi, wv))
            total += _softplus(z) - yi * z
        return total

    cur_loss = loss(w)
    for _ in range(max_iter):
        grad = [penalties[j] * (w[j] - prior[j]) for j in range(k)]
        hess = [[penalties[j] if i == j else 0.0 for j in range(k)] for i in range(k)]
        for xi, yi in zip(features, targets):
            p = _sigmoid(sum(a * b for a, b in zip(xi, w)))
            wt = max(p * (1.0 - p), 1e-9)
            diff = p - yi
            for j in range(k):
                grad[j] += diff * xi[j]
                for m in range(k):
                    hess[j][m] += wt * xi[j] * xi[m]
        step = _solve_linear(hess, grad)
        slope = sum(g * s for g, s in zip(grad, step))
        alpha = 1.0
        accepted = False
        while alpha > 1e-6:
            cand = [wj - alpha * sj for wj, sj in zip(w, step)]
            if loss(cand) <= cur_loss - 1e-4 * alpha * slope + 1e-12:
                w = cand
                cur_loss = loss(cand)
                accepted = True
                break
            alpha *= 0.5
        if not accepted or max(abs(alpha * s) for s in step) < tol:
            break
    return (w[0], w[1], w[2], w[3])


def _mae(preds: list[float], actuals: list[float]) -> float:
    return sum(abs(p - a) for p, a in zip(preds, actuals)) / len(actuals)


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 1e-12 or vy <= 1e-12:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / math.sqrt(vx * vy)


def _beats_default(
    personal_mae: float,
    default_mae: float,
    personal_corr: float | None,
    default_corr: float | None,
) -> bool:
    if personal_mae >= default_mae:
        return False
    if personal_corr is not None and default_corr is not None:
        return personal_corr >= default_corr - 0.02
    return True


def causal_baselines(
    history: list[tuple[float, float, float]],
    hrv_whoop: float,
    sleep_perf: float,
    rhr_whoop: float,
    window: int = BASELINE_WINDOW,
) -> tuple[float, float, float]:
    """Baselines from up to `window` prior valid days (no look-ahead)."""
    recent = [h for h in history[-window:] if h[0] > 0 and h[2] > 0]
    if not recent:
        return hrv_whoop, sleep_perf, rhr_whoop
    n = len(recent)
    hrv_base = math.exp(sum(math.log(h[0]) for h in recent) / n)
    sleep_base = sum(h[1] for h in recent) / n
    rhr_base = sum(h[2] for h in recent) / n
    return hrv_base, sleep_base, rhr_base


def build_features(
    history: list[tuple[float, float, float]],
    hrv_whoop: float,
    sleep_perf: float,
    rhr_whoop: float,
    window: int = BASELINE_WINDOW,
) -> tuple[float, float, float, float]:
    hrv_base, sleep_base, rhr_base = causal_baselines(history, hrv_whoop, sleep_perf, rhr_whoop, window)
    return (
        1.0,
        math.log(hrv_whoop / hrv_base),
        (sleep_perf - sleep_base) / 10.0,
        rhr_whoop - rhr_base,
    )


@dataclass(frozen=True)
class PersonalRecoveryModel:
    weights: tuple[float, float, float, float]
    active: bool
    reason: str
    days_used: int
    train_days: int
    test_days: int
    personal_mae: float | None
    personal_corr: float | None
    default_mae: float | None
    default_corr: float | None
    rhr_offset: float
    rhr_offset_source: str
    hrv_scale: float
    hrv_scale_source: str
    overlap_days: int
    fitted_at: float
    date_range: tuple[str, str] | None = None
    baseline_window: int = BASELINE_WINDOW
    prior_weights: tuple[float, float, float, float] = PRIOR_WEIGHTS
    version: int = 1

    def predict(
        self,
        history: list[tuple[float, float, float]],
        hrv_whoop: float,
        sleep_perf: float,
        rhr_whoop: float,
    ) -> float:
        x = build_features(history, hrv_whoop, sleep_perf, rhr_whoop, self.baseline_window)
        z = sum(wi * xi for wi, xi in zip(self.weights, x))
        return 100.0 * _sigmoid(z)

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "active": self.active,
            "reason": self.reason,
            "weights": list(self.weights),
            "prior_weights": list(self.prior_weights),
            "baseline_window": self.baseline_window,
            "days_used": self.days_used,
            "train_days": self.train_days,
            "test_days": self.test_days,
            "personal_mae": self.personal_mae,
            "personal_corr": self.personal_corr,
            "default_mae": self.default_mae,
            "default_corr": self.default_corr,
            "rhr_offset": self.rhr_offset,
            "rhr_offset_source": self.rhr_offset_source,
            "hrv_scale": self.hrv_scale,
            "hrv_scale_source": self.hrv_scale_source,
            "overlap_days": self.overlap_days,
            "fitted_at": self.fitted_at,
            "date_range": list(self.date_range) if self.date_range else None,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> PersonalRecoveryModel:
        dr = raw.get("date_range")
        return cls(
            version=int(raw.get("version", 1)),
            active=bool(raw["active"]),
            reason=str(raw["reason"]),
            weights=tuple(float(v) for v in raw["weights"]),  # type: ignore[arg-type]
            prior_weights=tuple(float(v) for v in raw.get("prior_weights", PRIOR_WEIGHTS)),  # type: ignore[arg-type]
            baseline_window=int(raw.get("baseline_window", BASELINE_WINDOW)),
            days_used=int(raw["days_used"]),
            train_days=int(raw["train_days"]),
            test_days=int(raw["test_days"]),
            personal_mae=raw.get("personal_mae"),
            personal_corr=raw.get("personal_corr"),
            default_mae=raw.get("default_mae"),
            default_corr=raw.get("default_corr"),
            rhr_offset=float(raw.get("rhr_offset", STRAP_RHR_OFFSET)),
            rhr_offset_source=str(raw.get("rhr_offset_source", "default")),
            hrv_scale=float(raw.get("hrv_scale", 1.0)),
            hrv_scale_source=str(raw.get("hrv_scale_source", "default")),
            overlap_days=int(raw.get("overlap_days", 0)),
            fitted_at=float(raw["fitted_at"]),
            date_range=(str(dr[0]), str(dr[1])) if dr else None,
        )


def estimate_source_shifts(
    store: Store,
    imported: dict[str, Day],
    tz=None,
) -> tuple[float, str, float, str, int]:
    """Estimate strap-vs-WHOOP RHR offset (bpm) and HRV multiplier from overlapping nights."""
    rng = store.time_range()
    if rng is None or not imported:
        return STRAP_RHR_OFFSET, "default", 1.0, "default", 0

    tz = tz or dt.datetime.now().astimezone().tzinfo
    lo_s, hi_s = rng

    def day_bounds(d: dt.date) -> tuple[int, int]:
        start = int(dt.datetime.combine(d - dt.timedelta(days=1), dt.time(12), tz).timestamp())
        end = int(dt.datetime.combine(d, dt.time(18), tz).timestamp())
        return start, end

    candidates: list[tuple[dt.date, Day, int, int]] = []
    for key, wday in sorted(imported.items()):
        if not (wday.hrv_ms and wday.hrv_ms > 0 and wday.resting_hr and wday.resting_hr > 0):
            continue
        try:
            d = dt.date.fromisoformat(key)
        except ValueError:
            continue
        start, end = day_bounds(d)
        if end >= lo_s and start <= hi_s:
            candidates.append((d, wday, start, end))

    if not candidates:
        return STRAP_RHR_OFFSET, "default", 1.0, "default", 0

    samples: list[Sample] = store.samples(
        min(c[2] for c in candidates),
        max(c[3] for c in candidates) + 1,
    )
    times = [s.t for s in samples]
    rhr_diffs: list[float] = []
    hrv_log_diffs: list[float] = []

    for d, wday, start, end in candidates:
        window = samples[bisect.bisect_left(times, start):bisect.bisect_left(times, end)]
        found = main_sleep_samples(window, d, tz)
        if found is None:
            continue
        _, _, sleep = found
        s_hrv = nightly_hrv(sleep)
        s_rhr = resting_hr(sleep)
        if s_hrv and s_hrv > 0 and s_rhr and s_rhr > 0:
            rhr_diffs.append(wday.resting_hr - s_rhr)
            hrv_log_diffs.append(math.log(wday.hrv_ms / s_hrv))

    overlap = len(rhr_diffs)
    if overlap >= MIN_OVERLAP_DAYS:
        return (
            round(statistics.median(rhr_diffs), 3),
            "calibrated",
            round(math.exp(statistics.median(hrv_log_diffs)), 4),
            "calibrated",
            overlap,
        )
    return STRAP_RHR_OFFSET, "default", 1.0, "default", overlap


def _valid_chronological_days(imported: dict[str, Day]) -> list[Day]:
    out: list[Day] = []
    for key in sorted(imported):
        try:
            dt.date.fromisoformat(key)
        except ValueError:
            continue
        d = imported[key]
        if d.hrv_ms and d.hrv_ms > 0 and d.resting_hr and d.resting_hr > 0 and d.sleep_perf is not None:
            out.append(d)
    return out


def fit_from_days(
    days: list[Day],
    *,
    rhr_offset: float = STRAP_RHR_OFFSET,
    rhr_offset_source: str = "default",
    hrv_scale: float = 1.0,
    hrv_scale_source: str = "default",
    overlap_days: int = 0,
    baseline_window: int = BASELINE_WINDOW,
    test_fraction: float = TEST_FRACTION,
    now: float | None = None,
) -> PersonalRecoveryModel:
    """Fit and time-validate a personal recovery model on chronological Days."""
    fitted_at = time.time() if now is None else now

    # Build causal features & targets across all input-valid days, scoring days with recovery.
    features_all: list[tuple[float, float, float, float]] = []
    targets_all: list[float] = []
    actuals_all: list[float] = []
    default_preds_all: list[float] = []
    scored_dates: list[str] = []

    personal_hist: list[tuple[float, float, float]] = []
    default_hist: list[tuple[float, float]] = []

    for d in days:
        if not (d.hrv_ms and d.hrv_ms > 0 and d.resting_hr and d.resting_hr > 0 and d.sleep_perf is not None):
            continue
        if d.recovery is not None:
            x = build_features(personal_hist, d.hrv_ms, d.sleep_perf, d.resting_hr, baseline_window)
            features_all.append(x)
            targets_all.append(max(0.0, min(1.0, d.recovery / 100.0)))
            actuals_all.append(d.recovery)
            default_preds_all.append(recovery_estimate(default_hist, d.hrv_ms, d.sleep_perf, d.resting_hr))
            scored_dates.append(d.date)
        personal_hist.append((d.hrv_ms, d.sleep_perf, d.resting_hr))
        default_hist.append((d.hrv_ms, d.sleep_perf))

    n = len(features_all)
    date_range = (scored_dates[0], scored_dates[-1]) if scored_dates else None

    if n < MIN_CALIBRATION_DAYS:
        reason = (
            "no imported WHOOP export found; run 'offbeat import' first "
            f"(need at least {MIN_CALIBRATION_DAYS} complete days)"
            if n == 0
            else f"only {n} complete days available (need at least {MIN_CALIBRATION_DAYS}); keeping default model"
        )
        return PersonalRecoveryModel(
            weights=PRIOR_WEIGHTS,
            active=False,
            reason=reason,
            days_used=n,
            train_days=n,
            test_days=0,
            personal_mae=None,
            personal_corr=None,
            default_mae=None,
            default_corr=None,
            rhr_offset=rhr_offset,
            rhr_offset_source=rhr_offset_source,
            hrv_scale=hrv_scale,
            hrv_scale_source=hrv_scale_source,
            overlap_days=overlap_days,
            fitted_at=fitted_at,
            date_range=date_range,
            baseline_window=baseline_window,
        )

    test_n = max(4, round(n * test_fraction))
    split = n - test_n
    skip = min(WARMUP_SKIP_DAYS, max(1, split // 5)) if split > 5 else 0

    w_val = fit_irls(features_all[skip:split], targets_all[skip:split])
    personal_test_preds = [
        100.0 * _sigmoid(sum(wi * xi for wi, xi in zip(w_val, x)))
        for x in features_all[split:]
    ]
    default_test_preds = default_preds_all[split:]
    test_actuals = actuals_all[split:]

    p_mae = round(_mae(personal_test_preds, test_actuals), 3)
    d_mae = round(_mae(default_test_preds, test_actuals), 3)
    p_corr_raw = _pearson(personal_test_preds, test_actuals)
    d_corr_raw = _pearson(default_test_preds, test_actuals)
    p_corr = None if p_corr_raw is None else round(p_corr_raw, 4)
    d_corr = None if d_corr_raw is None else round(d_corr_raw, 4)

    wins = _beats_default(p_mae, d_mae, p_corr_raw, d_corr_raw)
    if wins:
        skip_full = min(WARMUP_SKIP_DAYS, max(1, n // 5))
        w_final = fit_irls(features_all[skip_full:], targets_all[skip_full:])
        reason = "personal model beats default on held-back days"
    else:
        w_final = PRIOR_WEIGHTS
        reason = "default formula outperformed personal model on held-back days"

    return PersonalRecoveryModel(
        weights=w_final,
        active=wins,
        reason=reason,
        days_used=n,
        train_days=split,
        test_days=test_n,
        personal_mae=p_mae,
        personal_corr=p_corr,
        default_mae=d_mae,
        default_corr=d_corr,
        rhr_offset=rhr_offset,
        rhr_offset_source=rhr_offset_source,
        hrv_scale=hrv_scale,
        hrv_scale_source=hrv_scale_source,
        overlap_days=overlap_days,
        fitted_at=fitted_at,
        date_range=date_range,
        baseline_window=baseline_window,
    )


def save_recovery_model(store: Store, model: PersonalRecoveryModel) -> None:
    with store.db:
        store.db.execute(MODEL_TABLE_SQL)
        store.db.execute(
            "INSERT OR REPLACE INTO recovery_model (id, active, data, updated_at) VALUES (1, ?, ?, ?)",
            (int(model.active), json.dumps(model.to_dict()), model.fitted_at),
        )


def load_recovery_model(store: Store) -> PersonalRecoveryModel | None:
    exists = store.db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'recovery_model'"
    ).fetchone()
    if exists is None:
        return None
    row = store.db.execute("SELECT data FROM recovery_model WHERE id = 1").fetchone()
    if row is None:
        return None
    return PersonalRecoveryModel.from_dict(json.loads(row[0]))


def recovery_model_stamp(store: Store) -> tuple[int, float] | None:
    exists = store.db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'recovery_model'"
    ).fetchone()
    if exists is None:
        return None
    return store.db.execute("SELECT active, updated_at FROM recovery_model WHERE id = 1").fetchone()


def calibrate(store: Store, tz=None, save: bool = True) -> PersonalRecoveryModel:
    """Fit, validate, and optionally store a personal recovery model for `store`."""
    imported = whoop_days(store)
    days = _valid_chronological_days(imported)
    rhr_offset, rhr_src, hrv_scale, hrv_src, overlap = estimate_source_shifts(store, imported, tz=tz)
    model = fit_from_days(
        days,
        rhr_offset=rhr_offset,
        rhr_offset_source=rhr_src,
        hrv_scale=hrv_scale,
        hrv_scale_source=hrv_src,
        overlap_days=overlap,
    )
    if save:
        save_recovery_model(store, model)
    return model


def format_report(model: PersonalRecoveryModel, db_path: str | None = None) -> str:
    lines = ["Personal recovery calibration"]
    if model.date_range:
        lines.append(f"  days used:     {model.days_used} ({model.date_range[0]} .. {model.date_range[1]})")
    else:
        lines.append(f"  days used:     {model.days_used}")
    if model.test_days > 0 and model.personal_mae is not None and model.default_mae is not None:
        pct = round(100 * model.test_days / max(1, model.days_used))
        p_r = "-" if model.personal_corr is None else f"{model.personal_corr:.3f}"
        d_r = "-" if model.default_corr is None else f"{model.default_corr:.3f}"
        lines.append(f"  split:         {model.train_days} train / {model.test_days} held-back test (last {pct}%)")
        lines.append(f"  personal MAE:  {model.personal_mae:.2f}  (r = {p_r})")
        lines.append(f"  default MAE:   {model.default_mae:.2f}  (r = {d_r})")
    active_name = "personal" if model.active else "default"
    lines.append(f"  active model:  {active_name} ({model.reason})")
    lines.append(
        f"  source shift:  RHR +{model.rhr_offset:.1f} bpm ({model.rhr_offset_source}), "
        f"HRV x{model.hrv_scale:.3f} ({model.hrv_scale_source}), {model.overlap_days} overlapping nights"
    )
    if db_path:
        lines.append(f"  saved to:      {db_path}")
    if model.overlap_days < MIN_OVERLAP_DAYS:
        lines.append(
            f"\nNote: Strap-vs-WHOOP RHR offset (+{model.rhr_offset:.1f} bpm) uses the published single-wearer "
            f"estimate and HRV scale (x{model.hrv_scale:.3f}) is unverified until at least "
            f"{MIN_OVERLAP_DAYS} overlapping strap + WHOOP nights exist."
        )
    return "\n".join(lines)
