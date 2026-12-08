# Sleep Stages Model — Dataset & Method Licence Notes

The sleep-stage model parameters shipped in `sleep_stages.json` are trained offline
from the PhysioNet Apple Watch + polysomnography dataset using features inspired by
Walch et al. (2019).

## Dataset Licence (ODC-By v1.0)

Contains information from **Motion and heart rate from a wrist-worn wearable and
labeled sleep from polysomnography** (version 1.0.0,
https://physionet.org/content/sleep-accel/1.0.0/, DOI:
https://doi.org/10.13026/hmhs-py35), which is made available under the **Open Data
Commons Attribution License v1.0 (ODC-By v1.0)**
(https://opendatacommons.org/licenses/by/1-0/).

Licence verification summary:

- **Access:** Open access on PhysioNet (no credentialed Data Use Agreement).
- **Redistribution of trained weights:** Permitted. ODC-By v1.0 Section 3.1 grants
  worldwide, royalty-free, non-exclusive rights to use the Database, including
  creating and publicly using a *Produced Work* (which includes trained model
  parameters). Section 4.3 requires an attribution notice identifying the Database,
  its URL, and the ODC-By v1.0 licence URI. Unlike ODbL, ODC-By v1.0 has no
  share-alike requirement.
- **Raw dataset not redistributed:** The dataset itself is not committed to this
  repository; `tools/train_sleep_stages.py` downloads it on demand from PhysioNet.

### Required Citations

Dataset:

> Walch, O. (2019). Motion and heart rate from a wrist-worn wearable and labeled
> sleep from polysomnography (version 1.0.0). *PhysioNet*. RRID:SCR_007345.
> https://doi.org/10.13026/hmhs-py35

Method paper:

> Walch, O., Huang, Y., Forger, D., & Goldstein, C. (2019). Sleep stage prediction
> with raw acceleration and photoplethysmography heart rate data derived from a
> consumer wearable device. *SLEEP*, 42(12), zsz180.
> https://doi.org/10.1093/sleep/zsz180

## Reference Implementation Licence (MIT)

The accompanying reference repository by Olivia Walch
(https://github.com/ojwalch/sleep_classifiers) states in its `README.md`:

> "This software is open source and under an MIT license."

Offbeat's feature extraction, training script (`tools/train_sleep_stages.py`), and
pure-Python inference module (`src/offbeat/sleep_stages.py`) are clean-room Python
implementations based on the published paper, adapted to the 1 Hz biometric signals
recorded by the WHOOP 5.0 / MG strap.
