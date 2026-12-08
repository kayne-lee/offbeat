#!/usr/bin/env python3
"""Offline training and subject-wise cross-validation for Offbeat's sleep-stage classifier.

Downloads the open-access PhysioNet Apple Watch + polysomnography dataset (Walch, 2019, v1.0.0,
ODC-By v1.0, DOI 10.13026/hmhs-py35) to a local cache directory outside the repository, extracts
the exact 27 features used by `offbeat.sleep_stages`, evaluates with 31-subject Leave-One-Subject-Out
(LOSO) cross-validation, and writes the final pure-Python JSON model parameters.

Usage:
    uv sync --extra train
    uv run python tools/train_sleep_stages.py
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import statistics
import time
import urllib.request
from pathlib import Path

try:
    import numpy as np
    from sklearn.metrics import accuracy_score, cohen_kappa_score, confusion_matrix, f1_score, precision_recall_fscore_support
    from sklearn.neural_network import MLPClassifier
    from sklearn.preprocessing import StandardScaler
except ImportError as e:
    raise SystemExit("Training requires the `train` extra: uv sync --extra train") from e

from offbeat.sleep_stages import (
    EPOCH_SECONDS,
    FEATURE_NAMES,
    STAGES,
    _predict_epoch_probs,
    apply_prior_adjustment,
    extract_features_from_grids,
    forward_backward_hmm,
)

PHYSIONET_BASE = "https://physionet.org/files/sleep-accel/1.0.0/"
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "offbeat" / "sleep-accel"
DEFAULT_OUT_PATH = Path(__file__).resolve().parent.parent / "src" / "offbeat" / "models" / "sleep_stages.json"

# PSG label mapping: 0=Wake, 1/2=Light (N1/N2), 3/4=Deep (N3/N4), 5=REM; -1=Unscored (dropped)
PSG_TO_CLASS = {0: 0, 1: 1, 2: 1, 3: 2, 4: 2, 5: 3}

MODEL_SEEDS = (0, 1, 2)
MLP_HIDDEN = (32, 16)
MLP_ALPHA = 1.5
HMM_EMIT_POWER = 0.30
HMM_PRIOR_BETA = 0.40

ATTRIBUTION = {
    "dataset": "Motion and heart rate from a wrist-worn wearable and labeled sleep from polysomnography (version 1.0.0)",
    "dataset_url": "https://physionet.org/content/sleep-accel/1.0.0/",
    "dataset_doi": "10.13026/hmhs-py35",
    "dataset_license": "ODC-By v1.0 (https://opendatacommons.org/licenses/by/1-0/)",
    "notice": (
        "Contains information from Motion and heart rate from a wrist-worn wearable and labeled sleep "
        "from polysomnography (https://physionet.org/content/sleep-accel/1.0.0/) which is made available "
        "under the ODC Attribution License (https://opendatacommons.org/licenses/by/1-0/)."
    ),
    "paper": (
        "Walch, O., Huang, Y., Forger, D., & Goldstein, C. (2019). Sleep stage prediction with raw "
        "acceleration and photoplethysmography heart rate data derived from a consumer wearable device. "
        "SLEEP, 42(12), zsz180. https://doi.org/10.1093/sleep/zsz180"
    ),
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_dataset(data_dir: Path) -> list[str]:
    """Download required PhysioNet sleep-accel files and verify SHA-256 checksums."""
    data_dir.mkdir(parents=True, exist_ok=True)
    sums_path = data_dir / "SHA256SUMS.txt"
    if not sums_path.is_file():
        print(f"Downloading {PHYSIONET_BASE}SHA256SUMS.txt -> {sums_path}")
        urllib.request.urlretrieve(PHYSIONET_BASE + "SHA256SUMS.txt", sums_path)

    entries: list[tuple[str, str]] = []
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split()
        if len(parts) != 2:
            continue
        expected_hash, rel = parts
        if rel == "LICENSE.txt" or rel.startswith(("heart_rate/", "labels/", "motion/")):
            entries.append((expected_hash, rel))

    def fetch_one(item: tuple[str, str]) -> str:
        expected_hash, rel = item
        dst = data_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.is_file() or _sha256(dst) != expected_hash:
            urllib.request.urlretrieve(PHYSIONET_BASE + rel, dst)
            actual = _sha256(dst)
            if actual != expected_hash:
                raise RuntimeError(f"Checksum mismatch for {rel}: expected {expected_hash}, got {actual}")
        return rel

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(fetch_one, entries))

    return sorted(
        p.name.split("_")[0] for p in (data_dir / "labels").glob("*_labeled_sleep.txt")
    )


def load_subject(data_dir: Path, sid: str) -> tuple[np.ndarray, np.ndarray] | None:
    """Load one PhysioNet subject and extract the exact 27 inference features."""
    labels = np.loadtxt(data_dir / "labels" / f"{sid}_labeled_sleep.txt")
    if labels.ndim == 1:
        labels = labels.reshape(1, -1)
    hr_raw = np.loadtxt(data_dir / "heart_rate" / f"{sid}_heartrate.txt", delimiter=",")
    mot_raw = np.loadtxt(data_dir / "motion" / f"{sid}_acceleration.txt")

    t0 = max(labels[0, 0], hr_raw[:, 0].min(), mot_raw[:, 0].min())
    t1 = min(labels[-1, 0] + EPOCH_SECONDS, hr_raw[:, 0].max(), mot_raw[:, 0].max())
    valid_lbl = labels[(labels[:, 0] >= t0) & (labels[:, 0] + EPOCH_SECONDS <= t1)]
    valid_lbl = valid_lbl[np.isin(valid_lbl[:, 1].astype(int), list(PSG_TO_CLASS.keys()))]
    if len(valid_lbl) < 20:
        return None

    g0 = int(math.floor(valid_lbl[0, 0]))
    g1 = int(math.ceil(valid_lbl[-1, 0] + EPOCH_SECONDS))
    n_sec = g1 - g0
    n_5s = max(1, (n_sec + 4) // 5)
    grid_5s = g0 + np.arange(n_5s) * 5.0 + 2.5

    # Resample ~5s Apple Watch HR onto the 5-second grid
    hr_w = hr_raw[(hr_raw[:, 0] >= g0 - 60) & (hr_raw[:, 0] <= g1 + 60)]
    hr_w = hr_w[np.argsort(hr_w[:, 0])]
    hr_5s = np.interp(grid_5s, hr_w[:, 0], hr_w[:, 1]).tolist()

    # Convert 50 Hz 3-axis acceleration (in g) into 1 Hz gravity-removed dynamic accel magnitude
    mot_w = mot_raw[(mot_raw[:, 0] >= g0) & (mot_raw[:, 0] < g1)]
    secs = np.floor(mot_w[:, 0]).astype(int) - g0
    counts = np.bincount(secs, minlength=n_sec)
    valid_s = counts >= 5
    mean_x = np.zeros(n_sec)
    mean_y = np.zeros(n_sec)
    mean_z = np.zeros(n_sec)
    mean_x[valid_s] = np.bincount(secs, weights=mot_w[:, 1], minlength=n_sec)[valid_s] / counts[valid_s]
    mean_y[valid_s] = np.bincount(secs, weights=mot_w[:, 2], minlength=n_sec)[valid_s] / counts[valid_s]
    mean_z[valid_s] = np.bincount(secs, weights=mot_w[:, 3], minlength=n_sec)[valid_s] / counts[valid_s]
    mag = np.sqrt(
        (mot_w[:, 1] - mean_x[secs]) ** 2
        + (mot_w[:, 2] - mean_y[secs]) ** 2
        + (mot_w[:, 3] - mean_z[secs]) ** 2
    )
    dyn_1hz = np.full(n_sec, np.nan)
    dyn_1hz[valid_s] = np.bincount(secs, weights=mag, minlength=n_sec)[valid_s] / counts[valid_s]
    ok = ~np.isnan(dyn_1hz)
    if ok.sum() < 60:
        return None
    dyn_1hz = np.interp(np.arange(n_sec), np.where(ok)[0], dyn_1hz[ok])
    mot_floor = float(np.percentile(dyn_1hz, 10))
    excess_1hz = np.maximum(0.0, dyn_1hz - mot_floor)

    dyn_5s_mean: list[float] = []
    dyn_5s_max: list[float] = []
    quiet_5s_frac: list[float] = []
    moved_5s: list[bool] = []
    for b in range(n_5s):
        s0 = b * 5
        s1 = min(n_sec, s0 + 5)
        seg = dyn_1hz[s0:s1]
        ex = excess_1hz[s0:s1]
        dyn_5s_mean.append(float(seg.mean()))
        dyn_5s_max.append(float(seg.max()))
        quiet_5s_frac.append(float(np.mean(ex < 0.01)))
        moved_5s.append(bool(np.any(ex > 0.015)))

    offsets = [int(t_ep) - g0 for t_ep in valid_lbl[:, 0]]
    ys = np.array([PSG_TO_CLASS[int(st)] for st in valid_lbl[:, 1]], dtype=int)
    feats = extract_features_from_grids(
        offsets, n_sec, hr_5s, dyn_5s_mean, dyn_5s_max, quiet_5s_frac, moved_5s, mot_floor,
    )
    return np.array(feats, dtype=float), ys


def estimate_hmm_params(y_seqs: list[np.ndarray], smoothing: float = 1.0) -> tuple[list[list[float]], list[float]]:
    """Estimate 4x4 Markov transition matrix and class priors from training sequences."""
    counts = np.full(len(STAGES), smoothing, dtype=float)
    trans = np.full((len(STAGES), len(STAGES)), smoothing, dtype=float)
    for y in y_seqs:
        for c in y:
            counts[c] += 1.0
        for a, b in zip(y[:-1], y[1:]):
            trans[a, b] += 1.0
    prior = (counts / counts.sum()).tolist()
    trans_mat = (trans / trans.sum(axis=1, keepdims=True)).tolist()
    return trans_mat, prior


def fit_ensemble(X_tr: np.ndarray, y_tr: np.ndarray) -> tuple[StandardScaler, list[MLPClassifier]]:
    scaler = StandardScaler()
    X_sc = scaler.fit_transform(X_tr)
    members: list[MLPClassifier] = []
    for seed in MODEL_SEEDS:
        clf = MLPClassifier(
            hidden_layer_sizes=MLP_HIDDEN,
            activation="relu",
            alpha=MLP_ALPHA,
            batch_size=256,
            early_stopping=True,
            validation_fraction=0.1,
            n_iter_no_change=10,
            max_iter=200,
            random_state=seed,
        )
        clf.fit(X_sc, y_tr)
        members.append(clf)
    return scaler, members


def predict_ensemble(scaler: StandardScaler, members: list[MLPClassifier], X: np.ndarray) -> np.ndarray:
    X_sc = scaler.transform(X)
    return np.mean([m.predict_proba(X_sc) for m in members], axis=0)


def round_nested(obj, decimals: int = 6):
    if isinstance(obj, list):
        return [round_nested(x, decimals) for x in obj]
    return round(float(obj), decimals)


def serialize_model(
    scaler: StandardScaler,
    members: list[MLPClassifier],
    transition: list[list[float]],
    prior: list[float],
    cv_metrics: dict | None,
) -> dict:
    return {
        "version": 1,
        "model_type": "mlp_ensemble_hmm",
        "stages": list(STAGES),
        "epoch_seconds": EPOCH_SECONDS,
        "feature_names": list(FEATURE_NAMES),
        "scaler": {
            "mean": round_nested(scaler.mean_.tolist(), 6),
            "scale": round_nested(scaler.scale_.tolist(), 6),
        },
        "members": [
            {
                "activation": "relu",
                "weights": [round_nested(w.tolist(), 6) for w in m.coefs_],
                "biases": [round_nested(b.tolist(), 6) for b in m.intercepts_],
            }
            for m in members
        ],
        "hmm": {
            "transition": round_nested(transition, 6),
            "prior": round_nested(prior, 6),
            "emit_power": HMM_EMIT_POWER,
            "prior_beta": HMM_PRIOR_BETA,
        },
        "attribution": ATTRIBUTION,
        "cv_metrics": cv_metrics,
    }


def evaluate_loso(subjects: dict[str, tuple[np.ndarray, np.ndarray]]) -> dict:
    """Run strict Leave-One-Subject-Out CV across all subjects."""
    sids = sorted(subjects)
    all_y: list[np.ndarray] = []
    all_raw: list[np.ndarray] = []
    all_hmm: list[np.ndarray] = []
    all_pers: list[np.ndarray] = []
    subject_kappas: list[float] = []
    subject_accs: list[float] = []

    for i, test_sid in enumerate(sids, 1):
        train_sids = [s for s in sids if s != test_sid]
        X_tr = np.vstack([subjects[s][0] for s in train_sids])
        y_tr = np.concatenate([subjects[s][1] for s in train_sids])
        X_te, y_te = subjects[test_sid]

        scaler, members = fit_ensemble(X_tr, y_tr)
        p_raw = predict_ensemble(scaler, members, X_te)
        trans, prior = estimate_hmm_params([subjects[s][1] for s in train_sids])

        p_hmm = np.array(
            forward_backward_hmm(
                p_raw.tolist(), trans, prior, emit_power=HMM_EMIT_POWER, prior_beta=HMM_PRIOR_BETA
            )
        )

        # Simulated personalisation using shrunk subject proportions (equivalent to 30 imported nights)
        true_prop = np.bincount(y_te, minlength=len(STAGES)) / len(y_te)
        clamped = np.clip(true_prop, 0.01, 0.90)
        clamped /= clamped.sum()
        shrunk = (10.0 * np.array(prior) + 30.0 * clamped) / 40.0
        shrunk /= shrunk.sum()
        p_pers = np.array(apply_prior_adjustment(p_hmm.tolist(), prior, shrunk.tolist()))

        pred_hmm = p_hmm.argmax(axis=1)
        all_y.append(y_te)
        all_raw.append(p_raw.argmax(axis=1))
        all_hmm.append(pred_hmm)
        all_pers.append(p_pers.argmax(axis=1))
        subject_accs.append(float(accuracy_score(y_te, pred_hmm)))
        subject_kappas.append(float(cohen_kappa_score(y_te, pred_hmm)))
        if i % 10 == 0 or i == len(sids):
            print(f"  LOSO fold {i}/{len(sids)} complete", flush=True)

    y = np.concatenate(all_y)
    pred_raw = np.concatenate(all_raw)
    pred_hmm = np.concatenate(all_hmm)
    pred_pers = np.concatenate(all_pers)

    maj_cls = int(np.bincount(y).argmax())
    pred_maj = np.full_like(y, maj_cls)

    cm = confusion_matrix(y, pred_hmm, labels=list(range(len(STAGES))))
    prec, rec, f1, sup = precision_recall_fscore_support(
        y, pred_hmm, labels=list(range(len(STAGES))), zero_division=0
    )

    per_stage = {}
    for c, name in enumerate(STAGES):
        # One-vs-rest binary accuracy for each stage
        ovr_acc = float(np.mean((y == c) == (pred_hmm == c)))
        per_stage[name] = {
            "ovr_accuracy": round(ovr_acc, 4),
            "precision": round(float(prec[c]), 4),
            "recall": round(float(rec[c]), 4),
            "f1": round(float(f1[c]), 4),
            "support": int(sup[c]),
            "true_proportion": round(float(np.mean(y == c)), 4),
            "predicted_proportion": round(float(np.mean(pred_hmm == c)), 4),
        }

    return {
        "protocol": f"{len(sids)}-subject Leave-One-Subject-Out (LOSO) cross-validation",
        "subjects": len(sids),
        "epochs": int(len(y)),
        "majority_baseline": {
            "majority_stage": STAGES[maj_cls],
            "accuracy": round(float(accuracy_score(y, pred_maj)), 4),
            "cohen_kappa": round(float(cohen_kappa_score(y, pred_maj)), 4),
            "macro_f1": round(float(f1_score(y, pred_maj, average="macro")), 4),
        },
        "raw_mlp": {
            "accuracy": round(float(accuracy_score(y, pred_raw)), 4),
            "cohen_kappa": round(float(cohen_kappa_score(y, pred_raw)), 4),
            "macro_f1": round(float(f1_score(y, pred_raw, average="macro")), 4),
        },
        "mlp_hmm": {
            "accuracy": round(float(accuracy_score(y, pred_hmm)), 4),
            "cohen_kappa": round(float(cohen_kappa_score(y, pred_hmm)), 4),
            "macro_f1": round(float(f1_score(y, pred_hmm, average="macro")), 4),
            "subject_accuracy_mean": round(statistics.fmean(subject_accs), 4),
            "subject_accuracy_median": round(statistics.median(subject_accs), 4),
            "subject_kappa_mean": round(statistics.fmean(subject_kappas), 4),
            "subject_kappa_median": round(statistics.median(subject_kappas), 4),
            "per_stage": per_stage,
            "confusion_matrix": cm.tolist(),
        },
        "simulated_prior_personalization": {
            "note": "Upper-bound simulation using shrunk subject nightly stage totals (not per-epoch labels).",
            "accuracy": round(float(accuracy_score(y, pred_pers)), 4),
            "cohen_kappa": round(float(cohen_kappa_score(y, pred_pers)), 4),
            "macro_f1": round(float(f1_score(y, pred_pers, average="macro")), 4),
        },
    }


def print_report(metrics: dict) -> None:
    maj = metrics["majority_baseline"]
    raw = metrics["raw_mlp"]
    hmm = metrics["mlp_hmm"]
    pers = metrics["simulated_prior_personalization"]

    print("\n=== Subject-Wise Cross-Validation Report ===")
    print(f"Protocol: {metrics['protocol']} ({metrics['epochs']} epochs)")
    print(f"Majority baseline ({maj['majority_stage']}): acc={maj['accuracy']:.4f}  kappa={maj['cohen_kappa']:.4f}  macro_f1={maj['macro_f1']:.4f}")
    print(f"Raw 3xMLP(32,16):        acc={raw['accuracy']:.4f}  kappa={raw['cohen_kappa']:.4f}  macro_f1={raw['macro_f1']:.4f}")
    print(f"3xMLP(32,16) + HMM:      acc={hmm['accuracy']:.4f}  kappa={hmm['cohen_kappa']:.4f}  macro_f1={hmm['macro_f1']:.4f}")
    print(f"  Per-subject median:    acc={hmm['subject_accuracy_median']:.4f}  kappa={hmm['subject_kappa_median']:.4f}")
    print(f"  Per-subject mean:      acc={hmm['subject_accuracy_mean']:.4f}  kappa={hmm['subject_kappa_mean']:.4f}")
    print(f"Simulated prior-adj:     acc={pers['accuracy']:.4f}  kappa={pers['cohen_kappa']:.4f}  macro_f1={pers['macro_f1']:.4f}")

    print("\nPer-stage metrics (3xMLP + HMM):")
    print(f"  {'stage':6s}  {'ovr_acc':7s}  {'prec':6s}  {'recall':6s}  {'f1':6s}  {'true%':6s}  {'pred%':6s}  {'support':7s}")
    for name in STAGES:
        s = hmm["per_stage"][name]
        print(
            f"  {name:6s}  {s['ovr_accuracy']:7.4f}  {s['precision']:6.4f}  {s['recall']:6.4f}  "
            f"{s['f1']:6.4f}  {100*s['true_proportion']:5.1f}%  {100*s['predicted_proportion']:5.1f}%  {s['support']:7d}"
        )

    print("\nConfusion matrix (rows = true PSG stage, cols = predicted):")
    print("         " + "  ".join(f"{name:>6s}" for name in STAGES))
    for name, row in zip(STAGES, hmm["confusion_matrix"]):
        print(f"  {name:6s} " + "  ".join(f"{v:6d}" for v in row))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Train Offbeat's sleep-stage classifier on PhysioNet sleep-accel.")
    ap.add_argument("--data-dir", type=Path, default=DEFAULT_CACHE_DIR, help="Local cache for PhysioNet dataset")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH, help="Output JSON model path")
    ap.add_argument("--skip-download", action="store_true", help="Use already-downloaded dataset in --data-dir")
    ap.add_argument("--skip-cv", action="store_true", help="Skip LOSO CV and only train the final model")
    args = ap.parse_args(argv)

    t0 = time.time()
    if args.skip_download:
        sids = sorted(p.name.split("_")[0] for p in (args.data_dir / "labels").glob("*_labeled_sleep.txt"))
    else:
        sids = download_dataset(args.data_dir)
    if not sids:
        raise SystemExit(f"No subjects found in {args.data_dir}")

    print(f"Extracting features for {len(sids)} subjects...", flush=True)
    subjects: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for sid in sids:
        res = load_subject(args.data_dir, sid)
        if res is not None:
            subjects[sid] = res
    print(f"Loaded {len(subjects)} subjects ({sum(len(v[1]) for v in subjects.values())} epochs) in {time.time() - t0:.1f}s", flush=True)

    cv_metrics = None
    if not args.skip_cv:
        print("Running 31-subject Leave-One-Subject-Out CV...", flush=True)
        cv_metrics = evaluate_loso(subjects)
        print_report(cv_metrics)

    print("\nFitting final model on all subjects...", flush=True)
    all_sids = sorted(subjects)
    X_all = np.vstack([subjects[s][0] for s in all_sids])
    y_all = np.concatenate([subjects[s][1] for s in all_sids])
    scaler, members = fit_ensemble(X_all, y_all)
    trans, prior = estimate_hmm_params([subjects[s][1] for s in all_sids])
    payload = serialize_model(scaler, members, trans, prior, cv_metrics)

    # Verify pure-Python forward pass matches scikit-learn
    sample_X = X_all[:100]
    sk_probs = predict_ensemble(scaler, members, sample_X)
    py_probs = np.array(_predict_epoch_probs(sample_X.tolist(), payload))
    max_diff = float(np.max(np.abs(sk_probs - py_probs)))
    if max_diff > 1e-4:
        raise RuntimeError(f"Pure-Python inference mismatch: max_diff={max_diff}")
    print(f"Verified pure-Python inference parity (max |diff| = {max_diff:.2e})")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, separators=(",", ":")) + "\n", encoding="utf-8")
    size_kb = args.out.stat().st_size / 1024.0
    print(f"Wrote {args.out} ({size_kb:.1f} KB) in {time.time() - t0:.1f}s total")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
