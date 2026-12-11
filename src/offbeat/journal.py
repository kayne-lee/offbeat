"""Daily behavior journal and observational impact analysis (OLS regression with uncertainty).

Users can log daily habits via CLI or dashboard; imported WHOOP journal rows (`whoop_export` kind='journal')
are automatically included as historical entries.

Statistical method:
- Aligns each evening behavior on date `d` with the following morning's metrics on `d + 1` (or same-cycle
  outcome for WHOOP export rows, where WHOOP attaches journal answers to the waking cycle).
- Requires at least MIN_GROUP_N (5) "yes" days, MIN_GROUP_N (5) "no" days, and MIN_TOTAL_N (14) paired days
  before estimating an effect; otherwise explicitly reports insufficient data.
- Fits ordinary least squares (OLS) with intercept + behavior indicator (plus prior-day strain as a control
  covariate when n >= 25), returning effect size, standard error, and 95% confidence interval.
- Pure Python; observational association on your own data, not proof of causation or medical advice.
"""
from __future__ import annotations

import datetime as dt
import math
import re
import sqlite3
import time

from .fitness import normalized_rhr
from .metrics import Day
from .store import Store

DISCLAIMER = (
    "Observational regression on your own logged entries, showing correlation with 95% confidence intervals "
    "(not proof of causation and not medical advice)."
)

BUILTIN_BEHAVIORS: tuple[dict[str, str], ...] = (
    {"key": "alcohol", "label": "Alcohol"},
    {"key": "late_caffeine", "label": "Caffeine after 2 PM"},
    {"key": "late_meal", "label": "Late meal (<2 h before bed)"},
    {"key": "late_screens", "label": "Screens in bed"},
    {"key": "high_stress", "label": "High stress day"},
    {"key": "magnesium", "label": "Magnesium"},
    {"key": "meditation", "label": "Meditation / breathwork"},
    {"key": "hydration", "label": "Well hydrated"},
    {"key": "cold_plunge", "label": "Cold exposure"},
    {"key": "sauna", "label": "Sauna"},
    {"key": "travel", "label": "Travel / time zone"},
    {"key": "soreness", "label": "Muscle soreness"},
)
BUILTIN_LABELS = {b["key"]: b["label"] for b in BUILTIN_BEHAVIORS}

MIN_GROUP_N = 5
MIN_TOTAL_N = 14
OUTCOMES = (
    ("recovery", "Recovery", "%"),
    ("hrv_ms", "HRV", "ms"),
    ("asleep_h", "Sleep", "h"),
    ("resting_hr", "Resting HR", "bpm"),
)


def normalize_behavior_key(raw: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", raw.strip().lower()).strip("_")
    if not s:
        raise ValueError("behavior name cannot be empty")
    return s[:48]


def journal_stamp(store: Store) -> tuple[int, float | None]:
    try:
        return store.db.execute("SELECT COUNT(*), MAX(updated_at) FROM journal_log").fetchone()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e).lower():
            return (0, None)
        raise


def log_entry(store: Store, date: str, behavior: str, value: bool, notes: str | None = None) -> dict:
    """Save or update one journal entry for ISO `date`."""
    dt.date.fromisoformat(date)  # validate ISO date
    key = normalize_behavior_key(behavior)
    clean_notes = (notes or "").strip() or None
    with store.db:
        store.db.execute(
            "INSERT OR REPLACE INTO journal_log (date, behavior, value, notes, updated_at) VALUES (?, ?, ?, ?, ?)",
            (date, key, 1 if value else 0, clean_notes, time.time()),
        )
    return {
        "date": date,
        "behavior": key,
        "label": BUILTIN_LABELS.get(key, key.replace("_", " ").title()),
        "value": bool(value),
        "notes": clean_notes,
        "source": "local",
    }


def load_entries(store: Store, start_date: str | None = None, end_date: str | None = None) -> list[dict]:
    """Load local journal entries merged with imported WHOOP journal rows (local overrides imported)."""
    by_pair: dict[tuple[str, str], dict] = {}

    # 1. Imported WHOOP journal rows first (so local edits take precedence).
    for row in store.whoop_rows("journal"):
        cstart = (row.get("Cycle start time") or "")[:10]
        qtext = (row.get("Question text") or "").strip()
        ans = (row.get("Answered yes") or "").strip().lower()
        if len(cstart) != 10 or not qtext or ans not in ("true", "false", "yes", "no", "1", "0"):
            continue
        if start_date and cstart < start_date:
            continue
        if end_date and cstart > end_date:
            continue
        key = normalize_behavior_key(qtext)
        by_pair[(cstart, key)] = {
            "date": cstart,
            "behavior": key,
            "label": qtext,
            "value": ans in ("true", "yes", "1"),
            "notes": (row.get("Notes") or "").strip() or None,
            "source": "whoop",
        }

    # 2. Local journal entries.
    q = "SELECT date, behavior, value, notes FROM journal_log"
    params: list[str] = []
    clauses: list[str] = []
    if start_date:
        clauses.append("date >= ?")
        params.append(start_date)
    if end_date:
        clauses.append("date <= ?")
        params.append(end_date)
    if clauses:
        q += " WHERE " + " AND ".join(clauses)
    q += " ORDER BY date, behavior"
    try:
        local_rows = store.db.execute(q, params).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e).lower():
            local_rows = []
        else:
            raise
    for date, behavior, val, notes in local_rows:
        by_pair[(date, behavior)] = {
            "date": date,
            "behavior": behavior,
            "label": BUILTIN_LABELS.get(behavior, behavior.replace("_", " ").title()),
            "value": bool(val),
            "notes": notes,
            "source": "local",
        }

    return sorted(by_pair.values(), key=lambda e: (e["date"], e["behavior"]))


def _ols_effect(xs: list[list[float]], ys: list[float]) -> tuple[float, float] | None:
    """Pure-Python OLS returning (beta_1, se_beta_1) where column 1 is the binary behavior indicator."""
    n = len(ys)
    k = len(xs[0])
    if n <= k + 1:
        return None

    # Normal equations X^T X and X^T y.
    xtx = [[0.0] * k for _ in range(k)]
    xty = [0.0] * k
    for row, y in zip(xs, ys):
        for i in range(k):
            xty[i] += row[i] * y
            for j in range(k):
                xtx[i][j] += row[i] * row[j]

    # Invert X^T X via Gauss-Jordan elimination (k <= 3).
    aug = [xtx[i][:] + [1.0 if i == j else 0.0 for j in range(k)] for i in range(k)]
    for col in range(k):
        piv = max(range(col, k), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        diag = aug[col][col]
        if abs(diag) < 1e-10:
            return None
        for c in range(2 * k):
            aug[col][c] /= diag
        for r in range(k):
            if r != col:
                f = aug[r][col]
                for c in range(2 * k):
                    aug[r][c] -= f * aug[col][c]
    inv = [row[k:] for row in aug]
    beta = [sum(inv[i][j] * xty[j] for j in range(k)) for i in range(k)]
    rss = 0.0
    for row, y in zip(xs, ys):
        pred = sum(b * v for b, v in zip(beta, row))
        rss += (y - pred) ** 2
    sigma2 = rss / max(1, n - k)
    var_b1 = sigma2 * inv[1][1]
    if var_b1 < 0:
        return None
    return beta[1], math.sqrt(var_b1)


def compute_journal_impacts(entries: list[dict], days: list[Day]) -> dict:
    """Estimate each logged behavior's effect on recovery, HRV, sleep, and resting HR with 95% CI."""
    by_date = {d.date: d for d in days}
    grouped: dict[str, list[dict]] = {}
    labels: dict[str, str] = {}
    for e in entries:
        grouped.setdefault(e["behavior"], []).append(e)
        labels[e["behavior"]] = e.get("label") or BUILTIN_LABELS.get(e["behavior"], e["behavior"])

    results: list[dict] = []
    for behavior, rows in sorted(grouped.items()):
        n_yes = sum(1 for r in rows if r["value"])
        n_no = sum(1 for r in rows if not r["value"])
        outcomes_out: dict[str, dict] = {}
        enough_any = False

        for key, olabel, unit in OUTCOMES:
            pairs: list[tuple[float, float, float | None]] = []
            for r in rows:
                d_iso = r["date"]
                # Local evening logs map to next morning (d + 1); WHOOP cycle journal maps to same cycle day
                # (with next-day fallback if cycle start was evening before wake).
                if r.get("source") == "local":
                    target_date = (dt.date.fromisoformat(d_iso) + dt.timedelta(days=1)).isoformat()
                    prev_day = by_date.get(d_iso)
                else:
                    target_date = d_iso
                    prev_iso = (dt.date.fromisoformat(d_iso) - dt.timedelta(days=1)).isoformat()
                    prev_day = by_date.get(prev_iso)
                    if target_date not in by_date or getattr(by_date[target_date], key, None) is None:
                        target_date = (dt.date.fromisoformat(d_iso) + dt.timedelta(days=1)).isoformat()
                        prev_day = by_date.get(d_iso)
                day_obj = by_date.get(target_date)
                if day_obj is None:
                    val = None
                elif key == "resting_hr":
                    val = normalized_rhr(day_obj)
                else:
                    val = getattr(day_obj, key, None)
                if val is None:
                    continue
                pairs.append((1.0 if r["value"] else 0.0, float(val), prev_day.strain if prev_day else None))

            py = sum(1 for x, _, _ in pairs if x == 1.0)
            pn = sum(1 for x, _, _ in pairs if x == 0.0)
            if len(pairs) < MIN_TOTAL_N or py < MIN_GROUP_N or pn < MIN_GROUP_N:
                outcomes_out[key] = {
                    "label": olabel,
                    "unit": unit,
                    "status": "insufficient_data",
                    "n_yes": py,
                    "n_no": pn,
                    "min_each": MIN_GROUP_N,
                    "min_total": MIN_TOTAL_N,
                    "effect": None,
                    "se": None,
                    "ci_low": None,
                    "ci_high": None,
                    "significant": False,
                }
                continue

            # Include prior-day strain as covariate when enough complete pairs with non-constant strain exist.
            with_strain = [(x, y, s) for x, y, s in pairs if s is not None]
            ws_yes = sum(1 for x, _, _ in with_strain if x == 1.0)
            ws_no = sum(1 for x, _, _ in with_strain if x == 0.0)
            strain_vals = [s for _, _, s in with_strain]
            fit = None
            adjusted = False
            if (
                len(with_strain) >= 25
                and ws_yes >= MIN_GROUP_N
                and ws_no >= MIN_GROUP_N
                and (max(strain_vals) - min(strain_vals)) > 0.2
            ):
                xs = [[1.0, x, s] for x, _, s in with_strain]
                ys = [y for _, y, _ in with_strain]
                fit = _ols_effect(xs, ys)
                adjusted = fit is not None
            if fit is None:
                xs = [[1.0, x] for x, _, _ in pairs]
                ys = [y for _, y, _ in pairs]
                fit = _ols_effect(xs, ys)
                adjusted = False
            if fit is None:
                outcomes_out[key] = {
                    "label": olabel,
                    "unit": unit,
                    "status": "insufficient_data",
                    "n_yes": py,
                    "n_no": pn,
                    "effect": None,
                    "se": None,
                    "ci_low": None,
                    "ci_high": None,
                    "significant": False,
                }
                continue

            eff, se = fit
            ci_lo = eff - 1.96 * se
            ci_hi = eff + 1.96 * se
            sig = (ci_lo > 0) or (ci_hi < 0)
            enough_any = True
            digits = 2 if key == "asleep_h" else 1
            fit_yes, fit_no = (ws_yes, ws_no) if adjusted else (py, pn)
            outcomes_out[key] = {
                "label": olabel,
                "unit": unit,
                "status": "ok",
                "n_yes": fit_yes,
                "n_no": fit_no,
                "adjusted_for_strain": adjusted,
                "effect": round(eff, digits),
                "se": round(se, digits),
                "ci_low": round(ci_lo, digits),
                "ci_high": round(ci_hi, digits),
                "significant": sig,
            }

        results.append({
            "behavior": behavior,
            "label": labels[behavior],
            "n_yes": n_yes,
            "n_no": n_no,
            "status": "ok" if enough_any else "insufficient_data",
            "outcomes": outcomes_out,
        })

    # Rank behaviors with valid recovery estimates first by absolute effect magnitude.
    results.sort(key=lambda r: (
        0 if r["status"] == "ok" else 1,
        -abs((r["outcomes"].get("recovery") or {}).get("effect") or 0.0),
        r["label"],
    ))
    return {
        "behaviors": results,
        "catalog": list(BUILTIN_BEHAVIORS),
        "min_group_n": MIN_GROUP_N,
        "min_total_n": MIN_TOTAL_N,
        "method": (
            f"OLS regression of next-day outcomes on logged behavior (minimum {MIN_GROUP_N} yes, "
            f"{MIN_GROUP_N} no, and {MIN_TOTAL_N} total days; controls for prior-day strain when n >= 25)."
        ),
        "disclaimer": DISCLAIMER,
    }
