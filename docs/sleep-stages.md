# Sleep stages

Offbeat estimates wake, light, deep and REM sleep for every 30-second epoch of a strap night. It uses heart rate
and wrist motion only, with a published method trained on an openly licensed dataset. This page covers the
method, the data and its licence, how well it does, and where it falls short.

Code: [`src/offbeat/sleep_stages.py`](../src/offbeat/sleep_stages.py) (inference, pure Python),
[`tools/train_sleep_stages.py`](../tools/train_sleep_stages.py) (training and evaluation),
[`src/offbeat/sleep_stages_model.json`](../src/offbeat/sleep_stages_model.json) (the trained parameters, 7 KB).

## Method

The method follows Walch et al. (2019):

> Walch O, Huang Y, Forger D, Goldstein C. *Sleep stage prediction with raw acceleration and photoplethysmography
> heart rate data derived from a consumer wearable device.* SLEEP 2019;42(12):zsz180.
> <https://doi.org/10.1093/sleep/zsz180>

That paper classifies each 30-second epoch from three kinds of feature: motion, heart rate (its local
variability, after a band-pass filter), and time since the start of the night. Offbeat keeps those feature
groups and reimplements them from the paper. The authors' code is not copied. Two changes make the model usable
on a different device:

- **Every feature is relative to the same night.** Heart rate and motion are ranked within the night (0 = the
  night's lowest, 1 = its highest), or expressed against the night's median. The model therefore never sees an
  absolute motion value. The training data is Apple Watch acceleration and the strap reports its own
  "dynamic acceleration" value, and only the order of values within a night has to agree between the two.
- **Stages are decoded as a sequence.** A multinomial logistic regression gives each epoch's stage
  probabilities. A 4-state hidden Markov model with transition probabilities learned from the labelled nights
  then picks the most likely sequence (Viterbi). The emission term is posterior / prior^0.5. With the textbook
  exponent of 1, the decoder over-calls the rarer stages. 0.5 was the best of six settings in cross-validation
  (table below).

The features, per 30-second epoch:

| Group | Features |
|---|---|
| Heart rate | epoch HR rank; HR against the night's median, in units of its 10–90 % spread; 10-minute-smoothed HR rank; local (±2.5 min) variability of band-passed HR, as a rank and against the night's median |
| Motion | epoch motion rank; motion smoothed over about a minute; most motion in the surrounding 10 minutes; time since and until the nearest epoch in the night's top 10 % of motion |
| Time | hours since the night started; fraction of the night elapsed, and its square |

A night gets no stages when it is shorter than 30 minutes, or when fewer than half its epochs have heart rate
or fewer than half have motion. Heart rate is the strap's own value, or 60000 / mean R-R when only R-R intervals
were recorded.

## Data and licence

The model is trained on [*Motion and heart rate from a wrist-worn wearable and labeled sleep from
polysomnography*](https://physionet.org/content/sleep-accel/1.0.0/) (Walch O, PhysioNet, 2019,
<https://doi.org/10.13026/hmhs-py35>). The dataset holds 31 adults, each with one night in a sleep lab:
Apple Watch acceleration and PPG heart rate, with polysomnography (PSG) stages scored every 30 seconds.

- **Dataset licence:** Open Data Commons Attribution License v1.0
  ([ODC-By](https://opendatacommons.org/licenses/by/1-0/)), with open access on PhysioNet. ODC-By allows any
  use, including commercial use and works produced from the data, provided the data is attributed. The model
  file holds fitted coefficients and summary evaluation numbers, not records from the dataset. Attribution, as
  ODC-By asks: *Contains information from the PhysioNet sleep-accel database ("Motion and heart rate from a
  wrist-worn wearable and labeled sleep from polysomnography"), which is made available under the ODC
  Attribution License.* The same notice is stored in the model file. Please also cite the paper above and PhysioNet, as the dataset page asks.
- **Code:** the authors' code ([ojwalch/sleep_classifiers](https://github.com/ojwalch/sleep_classifiers)) is
  described as MIT-licensed in its README. The repository has no LICENSE file, so Offbeat does not copy any
  of it: the features are written from the paper's description.
- The dataset is not committed to this repository. `tools/train_sleep_stages.py` downloads it from PhysioNet
  (about 550 MB) into `~/.cache/offbeat/sleep-accel` and checks every file against PhysioNet's SHA-256 list.

To retrain:

```bash
uv sync --extra train
uv run python tools/train_sleep_stages.py
```

PSG labels map to four stages: wake = W, light = N1 + N2, deep = N3 (+ N4 in older scoring), REM = R. Unscored
epochs are left out. One subject (7749105) has too little heart rate during the night and is skipped, leaving
30 nights.

## How well it does

All numbers come from **leave-one-subject-out cross-validation**: each night is scored by a model trained on
the other 29 people.

The strap's night starts when the strap decides you fell asleep, not when the lights went off in a lab. Each
night is therefore scored on two views:

- **sleep view**: from the first to the last PSG sleep epoch. This is closer to what the app sees, and its
  numbers are the headline ones.
- **full night**: the whole PSG recording, including the wake time before you fall asleep and after you wake.

| | sleep view | full night |
|---|---|---|
| Accuracy (4 stages) | **0.626** | 0.637 |
| Always guessing the majority class ("light") | 0.579 | 0.557 |
| Cohen's kappa (4 stages, pooled) | **0.376** | 0.406 |
| Cohen's kappa per night, mean ± sd | 0.365 ± 0.141 | 0.392 ± 0.147 |
| Wake vs sleep: accuracy / kappa | 0.928 / 0.21 | 0.925 / 0.416 |
| Wake / NREM / REM kappa | 0.412 | 0.447 |
| Average error per night, minutes (wake, light, deep, REM) | 18, 38, 30, 33 | 22, 36, 30, 34 |
| True stage shares (wake, light, deep, REM) | 5 %, 58 %, 14 %, 23 % | 9 %, 56 %, 14 %, 22 % |
| Predicted stage shares | 5 %, 56 %, 16 %, 24 % | 5 %, 56 %, 15 %, 25 % |

Confusion matrix, sleep view (epochs; rows are PSG, columns are the model):

| PSG \ predicted | wake | light | deep | rem | recall |
|---|---|---|---|---|---|
| **wake** | 296 | 522 | 12 | 428 | 0.23 |
| **light** | 548 | 9965 | 1696 | 2177 | 0.69 |
| **deep** | 46 | 1331 | 2040 | 135 | 0.57 |
| **rem** | 238 | 1991 | 166 | 3271 | 0.58 |
| precision | 0.26 | 0.72 | 0.52 | 0.54 | |

Full night:

| PSG \ predicted | wake | light | deep | rem | recall |
|---|---|---|---|---|---|
| **wake** | 798 | 819 | 51 | 556 | 0.36 |
| **light** | 351 | 10233 | 1531 | 2271 | 0.71 |
| **deep** | 25 | 1370 | 2008 | 149 | 0.56 |
| **rem** | 126 | 1958 | 171 | 3411 | 0.60 |
| precision | 0.61 | 0.71 | 0.53 | 0.53 | |

Decoders compared (same features, same cross-validation):

| Decoder | kappa, sleep view | kappa, full night | accuracy, sleep view |
|---|---|---|---|
| logistic regression, per epoch | 0.341 | 0.365 | 0.642 |
| + HMM, prior weight 0 | 0.314 | 0.331 | 0.650 |
| + HMM, prior weight 0.25 | 0.363 | 0.392 | 0.648 |
| **+ HMM, prior weight 0.5 (shipped)** | **0.376** | **0.406** | 0.626 |
| + HMM, prior weight 0.75 | 0.367 | 0.403 | 0.589 |
| + HMM, prior weight 1 | 0.347 | 0.385 | 0.545 |

What each feature group adds (sleep view, shipped decoder):

| Features | kappa | accuracy |
|---|---|---|
| motion only | 0.149 | 0.575 |
| heart rate only | 0.298 | 0.608 |
| time only | 0.103 | 0.536 |
| motion + heart rate | 0.335 | 0.618 |
| all | 0.376 | 0.626 |

In plain terms, a kappa of about 0.38 is "fair" agreement. The model is clearly better than guessing, and far
from a sleep lab. Its accuracy is only 5 points above always saying "light", because light sleep is most of
the night. Kappa, which discounts agreement by chance, is the better measure here. The model is best at deep
sleep (when it says deep, it is deep about half the time, and it finds 57 % of deep epochs) and at REM. It is
weakest at short awakenings inside the night: only 23 % of them are found.

## Personalisation

If you've imported a WHOOP export, Offbeat reads the nightly minutes of light, deep, REM and awake from
`sleeps.csv` (naps excluded, last 90 nights). It then adds a constant to each stage's log-probability, so that
your strap nights' stage shares match your own history. This is a class-prior adjustment.

The adjustment has to earn its place:

1. It needs at least 7 WHOOP nights with stages and 4 strap nights with heart rate and motion.
2. The offsets are fitted on the older two-thirds of your strap nights (at most the last 30).
3. On the newest third, each night's stage shares are compared with that night's WHOOP stages, or with your
   WHOOP average when WHOOP has no record of that date. The adjustment is kept only if it gets closer than the
   published model.
4. If kept, the offsets are refitted on all your strap nights.

This checks **nightly totals only**. You have no per-epoch labels, so whether a given 30 seconds was really
deep sleep can't be checked. WHOOP's own stages are estimates as well, not PSG. `/api/stages` and
`offbeat stages` report whether the adjustment is in use, and why.

## Where it shows up

- `Day` gains `wake_h`, `light_h`, `deep_h`, `rem_h` (hours within the main sleep) and `stages_by`:
  `model`, `personal`, or `whoop` for imported days, which carry WHOOP's own stage totals. They appear in
  `offbeat export`'s `daily.csv`.
- `GET /api/stages?date=YYYY-MM-DD` (the date you woke up) returns the hypnogram:
  `{date, start, end, epoch_s: 30, stages: [...], epochs: [{t, stage, p: [wake, light, deep, rem]}], totals_h,
  model, personalisation, reason}`. When the night lacks heart rate or motion, or there is no strap sleep that
  day, `epochs` is empty and `reason` says why. In `--demo` mode it returns a made-up night.
- `offbeat stages --date YYYY-MM-DD` prints a text hypnogram.

## Limits

- **Not validated on the strap.** The model was trained and tested on Apple Watch data, and no strap night has
  PSG labels. Ranking features within each night removes differences in scale between the two sensors, but not
  every difference. The strap's motion value or heart-rate smoothing could relate to the stages differently.
- **Small and narrow training set.** 30 adults, one lab night each. People with sleep apnea or REM sleep
  behaviour disorder were excluded, and a first night in a lab is not a typical night.
- **No HRV from R-R.** The dataset has heart rate but no beat-to-beat intervals, so the strap's R-R data can't
  be used as a feature yet. R-R is used only to fill in heart rate when the strap's value is missing.
- **Night-relative features assume a typical night.** A very short night, or one that is unusual throughout
  (illness, alcohol), is estimated less well, because the ranks compare the night only with itself.
- **The night is the strap's SLEEP period.** Stage hours add up to that period, which can differ from
  `asleep_h`. Time awake in bed before the strap decides you're asleep is not covered.
- **Mild selection optimism.** The decoder's prior weight was picked from six values by the same
  cross-validation that reports the numbers.
- Not a medical device, and not a diagnosis of anything.
