"""Train and evaluate the sleep-stage model shipped in src/offbeat/sleep_stages_model.json.

    uv sync --extra train
    uv run python tools/train_sleep_stages.py            # downloads the dataset (550 MB) on first run

Data: "Motion and heart rate from a wrist-worn wearable and labeled sleep from polysomnography" (Walch 2019,
PhysioNet, https://doi.org/10.13026/hmhs-py35), Open Data Commons Attribution License v1.0. 31 adults, one lab
night each: Apple Watch acceleration and PPG heart rate, with polysomnography stages per 30-second epoch.
The dataset is downloaded to a cache folder and never committed.

Method: Walch et al. (2019), SLEEP 42(12), zsz180, https://doi.org/10.1093/sleep/zsz180. The features are computed
by offbeat.sleep_stages.epoch_features, the same pure-Python code the app runs on strap nights.

Evaluation: leave-one-subject-out cross-validation (every number comes from subjects the model never saw).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import cohen_kappa_score, confusion_matrix

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from offbeat import sleep_stages as ss

DATASET = "motion-and-heart-rate-from-a-wrist-worn-wearable-and-labeled-sleep-from-polysomnography-1.0.0"
ZIP_URL = "https://physionet.org/content/sleep-accel/get-zip/1.0.0/"
DEFAULT_CACHE = Path.home() / ".cache" / "offbeat" / "sleep-accel"
# PSG labels: 0 wake, 1 N1, 2 N2, 3 N3, 4 N4 (older R&K scoring), 5 REM, -1 unscored
LABEL_TO_STAGE = {0: 0, 1: 1, 2: 1, 3: 2, 4: 2, 5: 3}
CITATION = ("Walch O, Huang Y, Forger D, Goldstein C. Sleep stage prediction with raw acceleration and "
            "photoplethysmography heart rate data derived from a consumer wearable device. SLEEP 2019;42(12):zsz180. "
            "https://doi.org/10.1093/sleep/zsz180")
DATA_CITATION = ("Walch O. Motion and heart rate from a wrist-worn wearable and labeled sleep from polysomnography "
                 "(version 1.0.0). PhysioNet, 2019. https://doi.org/10.13026/hmhs-py35")
LICENCE = "Open Data Commons Attribution License v1.0 (https://opendatacommons.org/licenses/by/1-0/)"


# --- data ---------------------------------------------------------------------------------------------------------

def fetch(cache: Path) -> Path:
    root = cache / DATASET
    if not (root / "SHA256SUMS.txt").is_file():
        cache.mkdir(parents=True, exist_ok=True)
        print(f"downloading {ZIP_URL} (about 550 MB) to {cache}", file=sys.stderr)
        with urllib.request.urlopen(ZIP_URL) as r:
            data = r.read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                target = (cache / info.filename).resolve()
                if cache.resolve() not in target.parents:
                    raise SystemExit(f"refusing to extract {info.filename} outside {cache}")
            z.extractall(cache)
    bad = []
    for line in (root / "SHA256SUMS.txt").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            bad.append(name)
    if bad:
        raise SystemExit(f"checksum mismatch in {bad[:5]}; delete {root} and run again")
    return root


def per_second_motion(path: Path, n_seconds: int) -> list[float | None]:
    """Dynamic acceleration per second: mean distance of each sample from that second's mean vector (g).

    That removes gravity the way the strap's dynamic-acceleration value does (only its order matters later)."""
    a = np.loadtxt(path, delimiter=" ")
    a = a[(a[:, 0] >= 0) & (a[:, 0] < n_seconds)]
    sec = a[:, 0].astype(int)
    counts = np.bincount(sec, minlength=n_seconds)
    mean = np.stack([np.bincount(sec, a[:, k], minlength=n_seconds) for k in (1, 2, 3)], 1) / np.maximum(counts, 1)[:, None]
    dev = np.linalg.norm(a[:, 1:4] - mean[sec], axis=1)
    out = np.bincount(sec, dev, minlength=n_seconds) / np.maximum(counts, 1)
    return [float(v) if c else None for v, c in zip(out, counts)]


def per_second_hr(path: Path, n_seconds: int) -> list[float | None]:
    h = np.loadtxt(path, delimiter=",")
    h = h[(h[:, 0] >= 0) & (h[:, 0] < n_seconds)]
    out: list[float | None] = [None] * n_seconds
    for t, v in h:
        out[int(t)] = float(v)
    return out


def load_subject(root: Path, sid: str) -> list[dict]:
    """Two views of one night: the whole PSG recording, and the part from first to last sleep epoch.

    The strap reports nights from its own sleep onset, so the second view is closer to what the app sees."""
    lab = np.loadtxt(root / "labels" / f"{sid}_labeled_sleep.txt")
    n_epochs = int(lab[-1, 0]) // ss.EPOCH_S + 1
    labels = [-1] * n_epochs
    for t, s in lab:
        labels[int(t) // ss.EPOCH_S] = LABEL_TO_STAGE.get(int(s), -1)
    n_s = n_epochs * ss.EPOCH_S
    hr = per_second_hr(root / "heart_rate" / f"{sid}_heartrate.txt", n_s)
    motion = per_second_motion(root / "motion" / f"{sid}_acceleration.txt", n_s)
    asleep = [i for i, s in enumerate(labels) if s > 0]
    views = []
    for name, (a, b) in (("full", (0, n_epochs)), ("sleep", (asleep[0], asleep[-1] + 1))):
        rows = ss.epoch_features(hr[a * ss.EPOCH_S:b * ss.EPOCH_S], motion[a * ss.EPOCH_S:b * ss.EPOCH_S])
        if rows is None:
            print(f"  {sid} {name}: not enough heart-rate or motion data, skipped", file=sys.stderr)
            continue
        views.append({"subject": sid, "view": name, "X": np.array(rows), "y": np.array(labels[a:a + len(rows)])})
    return views


# --- model --------------------------------------------------------------------------------------------------------

def fit(nights: list[dict], C: float, features: list[int] | None = None):
    X = np.vstack([n["X"] for n in nights])
    y = np.concatenate([n["y"] for n in nights])
    keep = y >= 0
    X, y = X[keep], y[keep]
    if features is not None:  # ablation: other features are zeroed out (their coefficients are then 0)
        X = X[:, features]
    mean, scale = X.mean(0), X.std(0)
    scale[scale == 0] = 1
    clf = LogisticRegression(C=C, max_iter=5000)
    clf.fit((X - mean) / scale, y)
    coef = clf.coef_
    if features is not None:
        full = np.zeros((4, len(ss.FEATURES)))
        full[:, features] = coef
        coef = full
        m, sc = np.zeros(len(ss.FEATURES)), np.ones(len(ss.FEATURES))
        m[features], sc[features] = mean, scale
        mean, scale = m, sc
    prior = np.bincount(y, minlength=4) / len(y)
    trans = np.ones((4, 4))  # add-one smoothing
    for n in nights:
        for a, b in zip(n["y"], n["y"][1:]):
            if a >= 0 and b >= 0:
                trans[a, b] += 1
    trans /= trans.sum(1, keepdims=True)
    return {
        "mean": mean.tolist(), "scale": scale.tolist(),
        "coef": coef.tolist(), "intercept": clf.intercept_.tolist(),
        "class_prior": prior.tolist(),
        "hmm": {"start": prior.tolist(), "transitions": trans.tolist()},
    }


def as_model(params: dict, prior_weight: float | None) -> dict:
    """prior_weight None = plain per-epoch argmax, otherwise Viterbi with that prior weight."""
    m = {"stages": list(ss.STAGES), "features": list(ss.FEATURES), **params}
    m["hmm"] = None if prior_weight is None else {**params["hmm"], "prior_weight": prior_weight}
    return m


def predict(model: dict, X: np.ndarray) -> list[int]:
    return ss.decode(ss.log_posteriors(X.tolist(), model), model)


# --- evaluation ---------------------------------------------------------------------------------------------------

def scores(y_true: list[int], y_pred: list[int], per_night: list[tuple[list[int], list[int]]]) -> dict:
    yt, yp = np.array(y_true), np.array(y_pred)
    cm = confusion_matrix(yt, yp, labels=[0, 1, 2, 3])
    recall = cm.diagonal() / np.maximum(cm.sum(1), 1)
    precision = cm.diagonal() / np.maximum(cm.sum(0), 1)
    kappas = [cohen_kappa_score(t, p, labels=[0, 1, 2, 3]) for t, p in per_night]
    three = {0: 0, 1: 1, 2: 1, 3: 2}  # wake / NREM / REM, as reported by Walch et al.
    minutes_err = np.array([[abs(sum(1 for v in p if v == k) - sum(1 for v in t if v == k)) / 2 for k in range(4)]
                            for t, p in per_night])
    return {
        "epochs": len(yt), "nights": len(per_night),
        "accuracy": round(float((yt == yp).mean()), 3),
        "kappa": round(float(cohen_kappa_score(yt, yp)), 3),
        "kappa_per_night_mean": round(float(np.mean(kappas)), 3),
        "kappa_per_night_sd": round(float(np.std(kappas)), 3),
        "recall": {s: round(float(r), 3) for s, r in zip(ss.STAGES, recall)},
        "precision": {s: round(float(p), 3) for s, p in zip(ss.STAGES, precision)},
        "confusion": cm.tolist(),
        "wake_sleep_accuracy": round(float(((yt == 0) == (yp == 0)).mean()), 3),
        "wake_sleep_kappa": round(float(cohen_kappa_score(yt == 0, yp == 0)), 3),
        "wake_nrem_rem_kappa": round(float(cohen_kappa_score([three[v] for v in yt], [three[v] for v in yp])), 3),
        "minutes_abs_error_per_night": {s: round(float(e), 1) for s, e in zip(ss.STAGES, minutes_err.mean(0))},
        "true_share": {s: round(float((yt == k).mean()), 3) for k, s in enumerate(ss.STAGES)},
        "predicted_share": {s: round(float((yp == k).mean()), 3) for k, s in enumerate(ss.STAGES)},
    }


def cross_validate(nights: list[dict], C: float, prior_weight: float | None, view: str,
                   features: list[int] | None = None) -> dict:
    subjects = sorted({n["subject"] for n in nights})
    y_true, y_pred, per_night = [], [], []
    for sid in subjects:
        train = [n for n in nights if n["subject"] != sid]
        model = as_model(fit(train, C, features), prior_weight)
        for n in nights:
            if n["subject"] != sid or n["view"] != view:
                continue
            pred = predict(model, n["X"])
            keep = [i for i, v in enumerate(n["y"]) if v >= 0]
            t = [int(n["y"][i]) for i in keep]
            p = [pred[i] for i in keep]
            y_true += t
            y_pred += p
            per_night.append((t, p))
    out = scores(y_true, y_pred, per_night)
    majority = int(np.bincount(y_true).argmax())
    out["majority_class"] = ss.STAGES[majority]
    out["majority_accuracy"] = round(float(np.mean(np.array(y_true) == majority)), 3)
    return out


def markdown(ev: dict) -> str:
    head = "| PSG \\ predicted | " + " | ".join(ss.STAGES) + " | recall |\n|---|" + "---|" * 5 + "\n"
    rows = "".join(f"| **{s}** | " + " | ".join(str(v) for v in row) + f" | {ev['recall'][s]:.2f} |\n"
                   for s, row in zip(ss.STAGES, ev["confusion"]))
    prec = "| precision | " + " | ".join(f"{ev['precision'][s]:.2f}" for s in ss.STAGES) + " | |\n"
    return head + rows + prec


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=DEFAULT_CACHE, help=f"dataset cache folder (default {DEFAULT_CACHE})")
    ap.add_argument("--out", type=Path, default=ss.MODEL_PATH)
    ap.add_argument("--C", type=float, default=1.0, help="inverse L2 regularisation strength")
    ap.add_argument("--no-ablation", dest="ablation", action="store_false", help="skip the feature-group ablation")
    args = ap.parse_args()

    root = fetch(args.data)
    subjects = sorted(p.name.split("_")[0] for p in (root / "labels").glob("*_labeled_sleep.txt"))
    nights = []
    for sid in subjects:
        print(f"features for subject {sid}", file=sys.stderr)
        nights += load_subject(root, sid)

    # a handful of transparent decoders, all scored the same way; the best by kappa on the "sleep" view ships.
    # Choosing among them on the same cross-validation flatters the winner slightly (5 candidates, 1 parameter).
    variants = {}
    for w in (None, 0.0, 0.25, 0.5, 0.75, 1.0):
        name = "logistic" if w is None else f"logistic+hmm(prior_weight={w})"
        variants[name] = {"prior_weight": w,
                          "sleep": cross_validate(nights, args.C, w, "sleep"),
                          "full": cross_validate(nights, args.C, w, "full")}
        v = variants[name]
        print(f"{name:34s} kappa sleep-view {v['sleep']['kappa']:.3f}  full-night {v['full']['kappa']:.3f}  "
              f"accuracy {v['sleep']['accuracy']:.3f}", file=sys.stderr)
    best = max(variants, key=lambda k: variants[k]["sleep"]["kappa"])
    chosen = variants[best]
    ablation = {}
    if args.ablation:
        groups = {"motion": [5, 6, 7, 8, 9], "heart rate": [0, 1, 2, 3, 4], "time": [10, 11, 12]}
        for name, idx in (("motion", groups["motion"]), ("heart rate", groups["heart rate"]),
                          ("time", groups["time"]), ("motion + heart rate", groups["motion"] + groups["heart rate"])):
            ev = cross_validate(nights, args.C, chosen["prior_weight"], "sleep", idx)
            ablation[name] = {"kappa": ev["kappa"], "accuracy": ev["accuracy"]}
            print(f"features {name:22s} kappa {ev['kappa']:.3f} accuracy {ev['accuracy']:.3f}", file=sys.stderr)
        ablation["all"] = {"kappa": chosen["sleep"]["kappa"], "accuracy": chosen["sleep"]["accuracy"]}
    params = fit(nights, args.C)
    model = {
        "name": "walch2019-ranked-logistic", "version": 1, "variant": best,
        "stages": list(ss.STAGES), "features": list(ss.FEATURES), "epoch_s": ss.EPOCH_S,
        **as_model(params, chosen["prior_weight"]),
        "training": {"method": CITATION, "dataset": DATA_CITATION, "licence": LICENCE,
                     "attribution": "Contains information from the PhysioNet sleep-accel database, which is made "
                                    "available under the ODC Attribution License.",
                     "subjects": len({n["subject"] for n in nights}), "C": args.C,
                     "cross_validation": "leave-one-subject-out"},
        "evaluation": {"sleep_view": chosen["sleep"], "full_night": chosen["full"], "feature_ablation": ablation,
                       "variants": {k: {"kappa_sleep_view": v["sleep"]["kappa"], "kappa_full_night": v["full"]["kappa"],
                                        "accuracy_sleep_view": v["sleep"]["accuracy"]} for k, v in variants.items()}},
    }
    args.out.write_text(json.dumps(model, indent=1) + "\n")
    print(f"\nwrote {args.out} ({best})\n")
    for view in ("sleep_view", "full_night"):
        ev = model["evaluation"][view]
        print(f"## {view}: {ev['nights']} nights, {ev['epochs']} epochs")
        print(f"accuracy {ev['accuracy']}, kappa {ev['kappa']} (per night {ev['kappa_per_night_mean']} ± "
              f"{ev['kappa_per_night_sd']}); always '{ev['majority_class']}' scores accuracy "
              f"{ev['majority_accuracy']}, kappa 0")
        print(f"wake/sleep accuracy {ev['wake_sleep_accuracy']}, kappa {ev['wake_sleep_kappa']}; "
              f"wake/NREM/REM kappa {ev['wake_nrem_rem_kappa']}")
        print(f"stage minutes off per night: {ev['minutes_abs_error_per_night']}")
        print(f"true shares {ev['true_share']}, predicted {ev['predicted_share']}\n")
        print(markdown(ev))
    print(json.dumps({k: model["evaluation"][k] for k in ("variants", "feature_ablation")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
