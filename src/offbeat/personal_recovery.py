"""Personal recovery model: wearable5.0's formula, refit to one user's WHOOP history.

The default recovery formula (`metrics.recovery_estimate`) was fitted on one wearer. Here the same shape,
`recovery = 100 / (1 + exp(-z))` with z linear in three features, is refit to *your* imported WHOOP export, using
WHOOP's own recovery score as the target:

    z = b0 + b1 * log(HRV / HRV baseline) + b2 * (sleep performance - your mean) / 10 + b3 * (RHR - RHR baseline)

Baselines come only from the days *before* the day being scored (the last BASELINE_DAYS scored days), so a day never
sees its own or later values. The fit is a penalised logistic regression (IRLS / Newton) whose penalty pulls the
coefficients towards wearable5.0's. How much the prior is worth (in days of evidence) is chosen per user by a second
time-ordered split inside the training days: with little history the fit stays near the default formula, with a
year of history it is mostly your own.

`calibrate()` fits on the earlier ~80 % of days, scores both models on the latest ~20 %, and marks the personal
model active only when its error is lower there. The active model is then refit on all days and stored in the
database (table `recovery_model`). `metrics.compute_days` uses it for strap nights when it is active.

Source shift: the export holds WHOOP's measurements, but day to day the inputs come from the strap. The strap's
resting HR reads lower than WHOOP's (`metrics.STRAP_RHR_OFFSET`) and its HRV may differ by a ratio. Both are
estimated from nights present in both sources when there are enough of them, and otherwise assumed (RHR offset from
wearable5.0, HRV ratio 1). Because every feature is relative to a recent baseline, a constant shift mostly cancels
once the baseline is made of strap nights; it matters most in the first weeks after switching sources.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sqlite3
import statistics
import time
from dataclasses import asdict, dataclass, field

BASELINE_DAYS = 30      # scored days that make up the rolling baseline
PRIOR_DAYS = 30.0       # how many days of evidence the wearable5.0 prior is worth, when there's too little to choose
PRIOR_CHOICES = (3.0, 10.0, 30.0, 100.0)  # candidates, picked per user on the latest training days
MIN_TRAIN_DAYS = 30     # fewer than this and the personal model is never used
MIN_TEST_DAYS = 10
TEST_FRACTION = 0.2
MIN_OVERLAP_NIGHTS = 5  # nights in both the export and the strap needed to estimate the source shift

# wearable5.0 re/score_formulas.py (MIT), as used by metrics.recovery_estimate
HRV_PRIOR_MEAN, HRV_PRIOR_WEIGHT = 103.2555, 5.0265
DEFAULT_INTERCEPT, DEFAULT_HRV, DEFAULT_SLEEP, DEFAULT_RHR = 1.57883, 2.45494, 0.20044, -0.11481
FEATURES = ("intercept", "log_hrv_ratio", "sleep_perf_delta_10", "rhr_delta")
FEATURE_SPREAD = (1.0, 0.25, 1.0, 3.0)  # typical day-to-day spread of each feature (HRV ±25 %, sleep ±10, RHR ±3)

TABLE = """CREATE TABLE IF NOT EXISTS recovery_model (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    fitted_at  REAL NOT NULL,
    data       TEXT NOT NULL   -- JSON of PersonalRecoveryModel
)"""

# One scored day as the model sees it: (HRV ms, sleep performance %, resting HR bpm), all on WHOOP's scale.
Night = tuple[float, float, float]


# --- features and baselines ----------------------------------------------------------------------------------

def baselines(history: list[Night], rhr_fallback: float) -> tuple[float, float | None, float]:
    """(HRV baseline, sleep-performance mean, RHR baseline) from earlier nights only (oldest first).

    HRV uses the same shrinkage as the default formula: a geometric mean pulled towards a population prior, so a
    short history doesn't swing it. Sleep mean is None with no history (the day is then compared with itself)."""
    recent = history[-BASELINE_DAYS:]
    n = len(recent)
    hrv_base = math.exp((HRV_PRIOR_WEIGHT * math.log(HRV_PRIOR_MEAN) + sum(math.log(h) for h, _, _ in recent))
                        / (HRV_PRIOR_WEIGHT + n))
    sleep_mean = sum(s for _, s, _ in recent) / n if n else None
    rhr_base = sum(r for _, _, r in recent) / n if n else rhr_fallback
    return hrv_base, sleep_mean, rhr_base


def features(history: list[Night], night: Night, rhr_fallback: float) -> list[float]:
    """Model inputs for `night`, given only the nights before it."""
    hrv, sleep, rhr = night
    hrv_base, sleep_mean, rhr_base = baselines(history, rhr_fallback)
    return [1.0, math.log(hrv / hrv_base), (sleep - (sleep if sleep_mean is None else sleep_mean)) / 10, rhr - rhr_base]


def feature_rows(nights: list[Night], rhr_fallback: float) -> list[list[float]]:
    """Features for every night in a time-ordered list, each from its own past only."""
    return [features(nights[:i], night, rhr_fallback) for i, night in enumerate(nights)]


def prior_coefficients(rhr_ref: float) -> list[float]:
    """wearable5.0's coefficients in this model's terms. The default uses absolute RHR (rhr - 60); here RHR is
    relative to a baseline, so the absolute part moves into the intercept at the user's typical RHR."""
    return [DEFAULT_INTERCEPT + DEFAULT_RHR * (rhr_ref - 60), DEFAULT_HRV, DEFAULT_SLEEP, DEFAULT_RHR]


def default_score(history: list[Night], night: Night) -> float:
    """The default formula (metrics.recovery_estimate) on the same rolling window, for comparison."""
    from .metrics import recovery_estimate

    hrv, sleep, rhr = night
    return recovery_estimate([(h, s) for h, s, _ in history[-BASELINE_DAYS:]], hrv, sleep, rhr)


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1 / (1 + math.exp(-z))
    e = math.exp(z)
    return e / (1 + e)


# --- fitting -------------------------------------------------------------------------------------------------

def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting, for the small symmetric systems here."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        if abs(m[c][c]) < 1e-15:
            raise ValueError("singular system")
        for r in range(c + 1, n):
            f = m[r][c] / m[c][c]
            for k in range(c, n + 1):
                m[r][k] -= f * m[c][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))) / m[r][r]
    return x


def fit(x: list[list[float]], y: list[float], prior: list[float], prior_days: float = PRIOR_DAYS,
        iterations: int = 100) -> list[float]:
    """Penalised logistic regression of y (recovery %, 0-100) on x, shrunk towards `prior`.

    Minimises  sum_i CE(y_i / 100, sigmoid(w . x_i)) + 1/2 sum_j lam_j (w_j - prior_j)^2  by Newton's method (IRLS).
    lam_j = prior_days * 0.2 * FEATURE_SPREAD_j^2: the prior counts as `prior_days` typical days in every direction
    (0.2 is a typical logistic weight mu(1 - mu)), so the penalty doesn't depend on the features' units. Fixed typical
    spreads rather than the sample's own keep a handful of days from deciding how strong the prior is.
    The loss is convex, so Newton's method converges from the prior."""
    k = len(prior)
    lam = [prior_days * 0.2 * FEATURE_SPREAD[j] ** 2 for j in range(k)]
    t = [min(max(v / 100, 0.0), 1.0) for v in y]

    def loss(w: list[float]) -> float:
        total = 0.5 * sum(lam[j] * (w[j] - prior[j]) ** 2 for j in range(k))
        for row, ti in zip(x, t):
            z = sum(a * b for a, b in zip(w, row))
            # cross-entropy written stably: log(1 + e^z) - t z
            total += (z if z > 0 else 0) + math.log1p(math.exp(-abs(z))) - ti * z
        return total

    w = list(prior)
    cur = loss(w)
    for _ in range(iterations):
        grad = [lam[j] * (w[j] - prior[j]) for j in range(k)]
        hess = [[lam[i] if i == j else 0.0 for j in range(k)] for i in range(k)]
        for row, ti in zip(x, t):
            mu = _sigmoid(sum(a * b for a, b in zip(w, row)))
            r, wt = mu - ti, mu * (1 - mu)
            for i in range(k):
                grad[i] += r * row[i]
                for j in range(i, k):
                    hess[i][j] += wt * row[i] * row[j]
        for i in range(k):
            for j in range(i):
                hess[i][j] = hess[j][i]
        step = _solve(hess, grad)
        scale = 1.0
        while True:
            cand = [wi - scale * si for wi, si in zip(w, step)]
            new = loss(cand)
            if new <= cur + 1e-12 or scale < 1e-6:
                break
            scale /= 2
        w, delta, cur = cand, max(abs(s) * scale for s in step), new
        if delta < 1e-10:
            break
    return w


# --- the stored model ------------------------------------------------------------------------------------------

@dataclass
class Evaluation:
    days: int
    mae: float
    correlation: float | None


@dataclass
class PersonalRecoveryModel:
    active: bool
    reason: str
    coefficients: list[float] | None = None     # in FEATURES order
    prior: list[float] | None = None
    prior_days: float | None = None             # strength of the pull towards the prior, in days of evidence
    rhr_ref: float | None = None                # typical WHOOP-scale RHR, used before any baseline exists
    days_used: int = 0
    train_days: int = 0
    first_date: str | None = None
    last_date: str | None = None
    personal: Evaluation | None = None          # on the held-back days
    default: Evaluation | None = None
    rhr_offset: float = 0.0                     # add to strap RHR to get WHOOP's scale
    rhr_offset_source: str = "assumed"          # "measured" from overlapping nights, or "assumed"
    hrv_ratio: float = 1.0                      # multiply strap HRV by this to get WHOOP's scale
    hrv_ratio_source: str = "assumed"
    overlap_nights: int = 0
    fitted_at: float = field(default_factory=time.time)

    def predict(self, history: list[Night], night: Night) -> float:
        """Recovery % for `night` given earlier nights, all on WHOOP's scale (see strap_night)."""
        x = features(history, night, self.rhr_ref if self.rhr_ref is not None else night[2])
        return 100 * _sigmoid(sum(a * b for a, b in zip(self.coefficients, x)))

    def strap_night(self, hrv: float, sleep_perf: float, rhr: float) -> Night:
        """A strap night moved onto the scale the model was trained on (WHOOP's)."""
        return hrv * self.hrv_ratio, sleep_perf, rhr + self.rhr_offset

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "PersonalRecoveryModel":
        d = dict(d)
        for k in ("personal", "default"):
            if d.get(k):
                d[k] = Evaluation(**d[k])
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in d.items() if k in known})


def save(store, model: PersonalRecoveryModel) -> None:
    with store.db:
        store.db.execute(TABLE)
        store.db.execute("INSERT OR REPLACE INTO recovery_model VALUES (1, ?, ?)",
                         (model.fitted_at, json.dumps(model.to_json())))


def load(store) -> PersonalRecoveryModel | None:
    """The stored model, or None if `offbeat calibrate` hasn't been run on this database."""
    try:
        row = store.db.execute("SELECT data FROM recovery_model WHERE id = 1").fetchone()
    except sqlite3.OperationalError:  # table not created yet
        return None
    if not row:
        return None
    try:
        return PersonalRecoveryModel.from_json(json.loads(row[0]))
    except (TypeError, ValueError):
        return None


def stamp(store) -> float | None:
    """When the stored model was last fitted (for caches), or None."""
    try:
        row = store.db.execute("SELECT fitted_at FROM recovery_model WHERE id = 1").fetchone()
    except sqlite3.OperationalError:
        return None
    return row[0] if row else None


def active_model(store) -> PersonalRecoveryModel | None:
    m = load(store)
    return m if m and m.active and m.coefficients else None


# --- calibration ---------------------------------------------------------------------------------------------

def export_nights(store) -> list[tuple[str, Night, float]]:
    """(date, night, WHOOP recovery) for every imported day with all inputs, oldest first."""
    from .whoop_export import whoop_days

    out = []
    for date, d in sorted(whoop_days(store).items()):
        if d.hrv_ms and d.hrv_ms > 0 and d.resting_hr and d.sleep_perf is not None and d.recovery is not None:
            out.append((date, (d.hrv_ms, d.sleep_perf, d.resting_hr), d.recovery))
    return out


def _evaluate(pred: list[float], truth: list[float]) -> Evaluation:
    mae = sum(abs(p - t) for p, t in zip(pred, truth)) / len(truth)
    try:
        corr = statistics.correlation(pred, truth)
    except statistics.StatisticsError:  # a constant series has no correlation
        corr = None
    return Evaluation(len(truth), round(mae, 2), None if corr is None else round(corr, 3))


def source_shift(store, imported: dict, tz=None) -> dict:
    """Strap-vs-WHOOP offsets from nights present in both sources (median, robust to the odd bad night)."""
    from .metrics import STRAP_RHR_OFFSET, compute_days

    out = {"rhr_offset": STRAP_RHR_OFFSET, "rhr_offset_source": "assumed", "hrv_ratio": 1.0,
           "hrv_ratio_source": "assumed", "overlap_nights": 0}
    rng = store.time_range()
    if not rng or not imported:
        return out
    tz = tz or dt.datetime.now().astimezone().tzinfo
    first = dt.datetime.fromtimestamp(rng[0], tz).date()
    last = dt.datetime.fromtimestamp(rng[1], tz).date() + dt.timedelta(days=1)
    strap = compute_days(store, (last - first).days + 1, tz=tz, today=last, imported={}, model=None)
    pairs = [(s, imported[s.date]) for s in strap
             if s.date in imported and s.hrv_ms and s.resting_hr and imported[s.date].hrv_ms
             and imported[s.date].resting_hr]
    out["overlap_nights"] = len(pairs)
    if len(pairs) >= MIN_OVERLAP_NIGHTS:
        out["rhr_offset"] = round(statistics.median(w.resting_hr - s.resting_hr for s, w in pairs), 2)
        out["rhr_offset_source"] = "measured"
        out["hrv_ratio"] = round(math.exp(statistics.median(math.log(w.hrv_ms / s.hrv_ms) for s, w in pairs)), 3)
        out["hrv_ratio_source"] = "measured"
    return out


def _predict(w: list[float], x: list[list[float]]) -> list[float]:
    return [100 * _sigmoid(sum(a * b for a, b in zip(w, row))) for row in x]


def choose_prior_days(x: list[list[float]], y: list[float], prior: list[float]) -> float:
    """Prior strength with the lowest error on the latest training days, fitting on the ones before them.
    Only training days are used, so the held-back test days stay unseen."""
    n_val = max(MIN_TEST_DAYS, round(len(x) * TEST_FRACTION))
    n_fit = len(x) - n_val
    if n_fit < MIN_TRAIN_DAYS:
        return PRIOR_DAYS

    def err(pd: float) -> float:
        pred = _predict(fit(x[:n_fit], y[:n_fit], prior, pd), x[n_fit:])
        return sum(abs(p - t) for p, t in zip(pred, y[n_fit:]))

    return min(PRIOR_CHOICES, key=err)


def calibrate(store, prior_days: float | None = None) -> PersonalRecoveryModel:
    """Fit, validate on the latest days, and return the model (not saved; see `save`).

    `prior_days` fixes the prior strength; by default it is chosen per user (choose_prior_days)."""
    from .whoop_export import whoop_days

    shift = source_shift(store, whoop_days(store))
    rows = export_nights(store)
    nights = [n for _, n, _ in rows]
    truth = [r for _, _, r in rows]
    base = dict(days_used=len(rows), first_date=rows[0][0] if rows else None,
                last_date=rows[-1][0] if rows else None, **shift)

    n_test = max(MIN_TEST_DAYS, round(len(rows) * TEST_FRACTION))
    n_train = len(rows) - n_test
    if n_train < MIN_TRAIN_DAYS:
        return PersonalRecoveryModel(active=False, reason=(
            f"not enough imported days with a WHOOP recovery score ({len(rows)}; need "
            f"{MIN_TRAIN_DAYS + MIN_TEST_DAYS}). Using the default formula."), **base)

    # The RHR reference only stands in for a baseline before any history exists; it's from training days only.
    rhr_ref = statistics.fmean(r for _, _, r in nights[:n_train])
    x = feature_rows(nights, rhr_ref)
    prior = prior_coefficients(rhr_ref)
    if prior_days is None:
        prior_days = choose_prior_days(x[:n_train], truth[:n_train], prior)
    w = fit(x[:n_train], truth[:n_train], prior, prior_days)
    personal = _predict(w, x[n_train:])
    default = [default_score(nights[:i], nights[i]) for i in range(n_train, len(rows))]
    ev_p, ev_d = _evaluate(personal, truth[n_train:]), _evaluate(default, truth[n_train:])
    wins = ev_p.mae < ev_d.mae

    # Refit on every day for use from now on; the held-back scores above are what decided whether to use it.
    rhr_all = statistics.fmean(r for _, _, r in nights)
    x_all = feature_rows(nights, rhr_all)
    prior_all = prior_coefficients(rhr_all)
    w_all = fit(x_all, truth, prior_all, prior_days)
    reason = (f"personal model is closer to WHOOP's scores on the latest {n_test} days "
              f"(mean error {ev_p.mae:.1f} vs {ev_d.mae:.1f} points)" if wins else
              f"personal model did not beat the default formula on the latest {n_test} days "
              f"(mean error {ev_p.mae:.1f} vs {ev_d.mae:.1f} points). Using the default formula.")
    return PersonalRecoveryModel(active=wins, reason=reason, coefficients=[round(v, 5) for v in w_all],
                                 prior=[round(v, 5) for v in prior_all], prior_days=prior_days,
                                 rhr_ref=round(rhr_all, 2),
                                 train_days=n_train, personal=ev_p, default=ev_d, **base)


def report(m: PersonalRecoveryModel) -> str:
    lines = [f"days used: {m.days_used}" + (f" ({m.first_date} .. {m.last_date})" if m.first_date else "")]
    if m.personal and m.default:
        lines.append(f"fitted on the first {m.train_days}, tested on the latest {m.personal.days}")
        for name, ev in (("personal", m.personal), ("default", m.default)):
            corr = "-" if ev.correlation is None else f"{ev.correlation:.2f}"
            lines.append(f"  {name:8}  mean error {ev.mae:5.1f} points   correlation {corr}")
    lines.append(f"active: {'personal' if m.active else 'default'} ({m.reason})")
    if m.prior_days is not None:
        lines.append(f"prior strength: worth {m.prior_days:g} days (chosen on the latest training days)")
    if m.coefficients:
        lines.append("coefficients (personal / default): " + ", ".join(
            f"{f} {c:+.3f} / {p:+.3f}" for f, c, p in zip(FEATURES, m.coefficients, m.prior or m.coefficients)))
    lines.append(f"strap -> WHOOP scale: RHR {m.rhr_offset:+.1f} bpm ({m.rhr_offset_source}), "
                 f"HRV x{m.hrv_ratio:.2f} ({m.hrv_ratio_source}); {m.overlap_nights} nights in both sources"
                 + ("" if m.overlap_nights >= MIN_OVERLAP_NIGHTS
                    else f", need {MIN_OVERLAP_NIGHTS} to measure the shift"))
    return "\n".join(lines)
