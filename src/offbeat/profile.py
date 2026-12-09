"""Local user profile stored in SQLite for personalised estimates (VO2 max, HR zones, calories, Offbeat Age, etc.).

All fields are optional; every Offbeat feature degrades gracefully when the profile is empty.
Nothing leaves this Mac.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from dataclasses import asdict, dataclass

from .store import Store

PROFILE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS user_profile (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    data        TEXT NOT NULL,
    updated_at  REAL NOT NULL
)
"""

VALID_SEXES = ("male", "female", "other")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


@dataclass
class UserProfile:
    birth_year: int | None = None
    age: int | None = None
    sex: str | None = None  # "male", "female", "other"
    height_cm: float | None = None
    weight_kg: float | None = None
    max_hr: int | None = None
    sleep_baseline_h: float | None = None
    wake_time: str | None = None  # "HH:MM"
    cycle_tracking: bool = False

    def effective_age(self, today: dt.date | None = None) -> int | None:
        if self.birth_year is not None:
            ref = today or dt.date.today()
            return max(10, min(120, ref.year - self.birth_year))
        return self.age

    def bmi(self) -> float | None:
        if self.height_cm and self.weight_kg and self.height_cm > 0:
            h_m = self.height_cm / 100.0
            return round(self.weight_kg / (h_m * h_m), 1)
        return None

    def bmr_kcal(self, today: dt.date | None = None) -> float | None:
        """Mifflin-St Jeor (1990) resting metabolic rate in kcal/day.

        Citation: Mifflin MD et al., Am J Clin Nutr 1990;51(2):241-247, doi:10.1093/ajcn/51.2.241.
        """
        age = self.effective_age(today)
        if age is None or self.weight_kg is None or self.height_cm is None:
            return None
        base = 10.0 * self.weight_kg + 6.25 * self.height_cm - 5.0 * age
        if self.sex == "male":
            return round(base + 5.0, 0)
        if self.sex == "female":
            return round(base - 161.0, 0)
        return round(base - 78.0, 0)

    def max_hr_info(self, observed_max_hrs: list[int] | None = None, today: dt.date | None = None) -> dict:
        """Resolve HRmax with provenance: manual override > credible observed peak > Tanaka (2001).

        Citations:
        - Tanaka H, Monahan KD, Seals DR. Age-predicted maximal heart rate revisited.
          J Am Coll Cardiol 2001;37(1):153-156, doi:10.1016/S0735-1097(00)01054-8.
        """
        if self.max_hr is not None:
            return {
                "max_hr": int(self.max_hr),
                "source": "profile",
                "method": "User-provided maximum heart rate from profile.",
            }
        age = self.effective_age(today)
        tanaka = round(208.0 - 0.7 * age) if age is not None else None
        # Observed max HR is credible when at least 2 distinct days reach >= max(155, 0.85 * Tanaka)
        # and stay within a physiologically plausible cap (min(220, Tanaka + 20)). Use the 2nd highest
        # peak to resist single-day optical motion spikes.
        obs = sorted([h for h in (observed_max_hrs or []) if h is not None and 120 <= h <= 220], reverse=True)
        lo = max(155, round(0.85 * tanaka)) if tanaka else 160
        hi = min(220, tanaka + 20) if tanaka else 215
        credible = [h for h in obs if lo <= h <= hi]
        if len(credible) >= 2:
            val = credible[1] if (credible[0] - credible[1] > 8) else credible[0]
            if tanaka is None or val >= tanaka - 5:
                return {
                    "max_hr": int(val),
                    "source": "observed",
                    "method": "Observed peak heart rate across multiple high-effort days (outlier-filtered).",
                }
        if tanaka is not None:
            return {
                "max_hr": int(tanaka),
                "source": "tanaka_2001",
                "method": "Age-predicted via Tanaka et al. (2001): 208 - 0.7 * age.",
            }
        return {
            "max_hr": None,
            "source": None,
            "method": "Set birth year, age, or max HR in Profile (or record 2+ vigorous workouts).",
        }

    def is_empty(self) -> bool:
        return all(v is None for v in (self.birth_year, self.age, self.sex, self.height_cm, self.weight_kg, self.max_hr))

    def to_dict(self, today: dt.date | None = None) -> dict:
        d = asdict(self)
        d["effective_age"] = self.effective_age(today)
        d["bmi"] = self.bmi()
        d["bmr_kcal"] = self.bmr_kcal(today)
        d["empty"] = self.is_empty()
        return d

    @classmethod
    def from_dict(cls, raw: dict | None) -> "UserProfile":
        if not raw:
            return cls()
        return cls(
            birth_year=_opt_int(raw.get("birth_year"), 1900, dt.date.today().year - 10, "birth_year"),
            age=_opt_int(raw.get("age"), 10, 120, "age"),
            sex=_opt_sex(raw.get("sex")),
            height_cm=_opt_float(raw.get("height_cm"), 100.0, 250.0, "height_cm"),
            weight_kg=_opt_float(raw.get("weight_kg"), 30.0, 250.0, "weight_kg"),
            max_hr=_opt_int(raw.get("max_hr"), 120, 230, "max_hr"),
            sleep_baseline_h=_opt_float(raw.get("sleep_baseline_h"), 5.0, 11.0, "sleep_baseline_h"),
            wake_time=_opt_hhmm(raw.get("wake_time")),
            cycle_tracking=bool(raw.get("cycle_tracking", False)),
        )


def _opt_int(v, lo: int, hi: int, name: str) -> int | None:
    if v in (None, ""):
        return None
    try:
        iv = int(v)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{name} must be an integer") from e
    if not (lo <= iv <= hi):
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return iv


def _opt_float(v, lo: float, hi: float, name: str) -> float | None:
    if v in (None, ""):
        return None
    try:
        fv = float(v)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{name} must be a number") from e
    if not (lo <= fv <= hi):
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return round(fv, 1)


def _opt_sex(v) -> str | None:
    if v in (None, ""):
        return None
    s = str(v).strip().lower()
    if s not in VALID_SEXES:
        raise ValueError(f"sex must be one of {', '.join(VALID_SEXES)}")
    return s


def _opt_hhmm(v) -> str | None:
    if v in (None, ""):
        return None
    s = str(v).strip()
    if not _HHMM_RE.match(s):
        raise ValueError("wake_time must be in HH:MM (24-hour) format")
    return s


def ensure_profile_table(store: Store) -> None:
    store.db.executescript(PROFILE_TABLE_SQL)


def load_profile(store: Store) -> UserProfile:
    ensure_profile_table(store)
    row = store.db.execute("SELECT data FROM user_profile WHERE id = 1").fetchone()
    if not row:
        return UserProfile()
    try:
        return UserProfile.from_dict(json.loads(row[0]))
    except (ValueError, json.JSONDecodeError):
        return UserProfile()


def save_profile(store: Store, profile: UserProfile) -> UserProfile:
    ensure_profile_table(store)
    # Re-validate via from_dict round-trip.
    clean = UserProfile.from_dict(asdict(profile))
    with store.db:
        store.db.execute(
            "INSERT OR REPLACE INTO user_profile (id, data, updated_at) VALUES (1, ?, ?)",
            (json.dumps(asdict(clean)), time.time()),
        )
    return clean


def update_profile(store: Store, patch: dict) -> UserProfile:
    """Merge `patch` keys into the stored profile and save."""
    cur = asdict(load_profile(store))
    allowed = set(cur.keys())
    unknown = set(patch.keys()) - allowed
    if unknown:
        raise ValueError(f"Unknown profile field(s): {', '.join(sorted(unknown))}")
    cur.update(patch)
    return save_profile(store, UserProfile.from_dict(cur))


def profile_stamp(store: Store) -> float | None:
    ensure_profile_table(store)
    row = store.db.execute("SELECT updated_at FROM user_profile WHERE id = 1").fetchone()
    return row[0] if row else None
