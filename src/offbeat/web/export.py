"""CSV downloads for the dashboard: the same daily.csv and seconds.csv `offbeat export` writes, for a date range."""
from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass
from typing import BinaryIO

from ..metrics import compute_days
from ..ops import SECONDS_FIELDS, local_midnight, write_daily_csv, write_seconds_csv
from ..store import Store
from . import demo

MAX_RANGE_DAYS = 400


class _Stream:
    """A text sink for csv.writer that sends UTF-8 to the socket in 64 KB pieces."""

    def __init__(self, out: BinaryIO) -> None:
        self.out, self.parts, self.size = out, [], 0

    def write(self, s: str) -> None:
        self.parts.append(s)
        self.size += len(s)
        if self.size >= 65536:
            self.flush()

    def flush(self) -> None:
        if self.parts:
            self.out.write("".join(self.parts).encode())
            self.parts, self.size = [], 0


@dataclass
class ExportRequest:
    kind: str
    start: dt.date
    end: dt.date
    demo: bool = False

    @classmethod
    def parse(cls, q: dict, demo_mode: bool = False, today: dt.date | None = None) -> "ExportRequest":
        today = today or dt.date.today()
        kind = q.get("kind", ["daily"])[0]
        if kind not in ("daily", "seconds"):
            raise ValueError("kind must be daily or seconds")
        end = dt.date.fromisoformat(q["end"][0]) if "end" in q else today
        start = dt.date.fromisoformat(q["start"][0]) if "start" in q else end - dt.timedelta(days=29)
        end = min(end, today)
        if start > end:
            raise ValueError("start is after end")
        if (end - start).days + 1 > MAX_RANGE_DAYS:
            raise ValueError(f"pick at most {MAX_RANGE_DAYS} days")
        return cls(kind, start, end, demo_mode)

    @property
    def filename(self) -> str:
        return f"offbeat{'-demo' if self.demo else ''}-{self.kind}-{self.start}-to-{self.end}.csv"

    def dates(self) -> list[dt.date]:
        return [self.start + dt.timedelta(days=i) for i in range((self.end - self.start).days + 1)]

    def write(self, out: BinaryIO, db: str) -> None:
        f = _Stream(out)
        n = (dt.date.today() - self.start).days + 1
        if self.demo:
            if self.kind == "daily":
                write_daily_csv(f, [d for d in demo.days(n) if self.start.isoformat() <= d.date <= self.end.isoformat()])
            else:  # made-up data only has a value a minute
                w = csv.writer(f)
                w.writerow(SECONDS_FIELDS)
                lo, hi = local_midnight(self.start), local_midnight(self.end + dt.timedelta(days=1))
                for d in self.dates():
                    for m in demo.minutes(d.isoformat()):
                        if lo <= m["t"] < hi and m["t"] >= local_midnight(d):
                            w.writerow([m["t"], m["hr"], "", "", "", m["state"], ""])
            f.flush()
            return
        store = Store(db)
        try:
            if self.kind == "daily":
                days = compute_days(store, n)
                write_daily_csv(f, [d for d in days if self.start.isoformat() <= d.date <= self.end.isoformat()])
            else:
                write_seconds_csv(f, store, local_midnight(self.start), local_midnight(self.end + dt.timedelta(days=1)))
        finally:
            store.close()
        f.flush()
