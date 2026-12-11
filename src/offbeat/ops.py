"""Small pieces of the CLI's logic, shared with the web dashboard so both do exactly the same thing."""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path
from typing import IO, Callable, Iterable

from .metrics import Day
from .store import Store

PAGES_PER_HOUR = 245  # wearable5.0 FINDINGS: the strap writes ~245 history pages an hour

GET_HELLO = 145
GET_DATA_RANGE = 34
GET_BATTERY_LEVEL = 26
TOGGLE_REALTIME_HR = 3
REALTIME_HR = 40  # packet type of a realtime heart-rate frame

SECONDS_FIELDS = ["unix_s", "heart_rate", "rr_ms", "skin_temp_c", "spo2_percent", "band_state", "steps"]


async def read_strap_status(link) -> dict:
    """Battery, firmware and unsynced data from a connected strap. Missing answers are left as None."""
    out: dict = {"name": link.name, "battery_pct": None, "firmware": None, "unsynced_h": None, "memory_days": None}
    hello = await link.request(GET_HELLO, b"\x01")
    f = (hello or {}).get("fields") or {}
    if f.get("battery_tenths") is not None:
        out["battery_pct"] = round(f["battery_tenths"] / 10)
    else:  # fall back to GET_BATTERY_LEVEL
        b = await link.request(GET_BATTERY_LEVEL, b"\x00")
        pct = ((b or {}).get("fields") or {}).get("percent")
        if pct is not None:
            out["battery_pct"] = round(pct)
    if f.get("fw_major") is not None:
        out["firmware"] = f"{f['fw_major']}.{f['fw_minor']}.{f['fw_patch']}.{f['fw_build']}"
    rng = await link.request(GET_DATA_RANGE, b"\x00", min_len=78)
    g = (rng or {}).get("fields") or {}
    if g.get("pages_behind") is not None:
        out["unsynced_h"] = round(g["pages_behind"] / PAGES_PER_HOUR, 1)
    if g.get("total_pages"):
        out["memory_days"] = round(g["total_pages"] / PAGES_PER_HOUR / 24)
    return out


def database_info(store: Store) -> dict:
    """Where the database is, how big it is, and what is in it."""
    last = store.last_sync()
    rng = store.time_range()
    path = Path(store.path)
    size = sum(p.stat().st_size for p in (path, Path(f"{path}-wal")) if p.exists())
    imported = store.db.execute("SELECT COUNT(*) FROM whoop_export WHERE kind = 'cycles'").fetchone()[0]
    return {"db": str(path), "db_bytes": size, "last_sync": last[0] if last else None,
            "last_sync_records": last[2] if last else None, "range": list(rng) if rng else None,
            "imported_days": imported}


def live_frame_hr(raw: bytes) -> tuple[int, list[int]] | None:
    """(heart rate, R-R ms) from a realtime heart-rate frame, or None for any other frame."""
    from .whoop5 import FrameError, decode_frame

    if len(raw) < 9 or raw[8] != REALTIME_HR:
        return None
    try:
        d = decode_frame(raw)
    except FrameError:
        return None
    hr = d.get("heart_rate")
    return (hr, list(d.get("rr_ms") or [])) if hr else None


async def start_live_hr(link, on_hr: Callable[[int, list[int]], None]) -> None:
    """Route live heart rate to on_hr: the standard heart-rate characteristic if the strap has one, and the
    WHOOP realtime toggle otherwise (unverified on some firmware). Stop with stop_live_hr."""
    def on_frame(raw: bytes) -> None:
        got = live_frame_hr(raw)
        if got:
            on_hr(*got)

    link.listeners.append(on_frame)
    link.hr_listeners.append(on_hr)
    if not await link.subscribe_standard_hr():
        await link.send(TOGGLE_REALTIME_HR, b"\x01")


async def stop_live_hr(link) -> None:
    await link.send(TOGGLE_REALTIME_HR, b"\x00")


def write_daily_csv(f: IO[str], days: Iterable[Day]) -> int:
    w = csv.DictWriter(f, fieldnames=list(Day("").row()))
    w.writeheader()
    n = 0
    for d in days:
        w.writerow(d.row())
        n += 1
    return n


def write_seconds_csv(f: IO[str], store: Store, start: int, end: int) -> int:
    w = csv.writer(f)
    w.writerow(SECONDS_FIELDS)
    n = 0
    for s in store.samples(start, end):
        w.writerow([s.t, s.hr, " ".join(map(str, s.rr)), s.skin_c, s.spo2, s.state, s.steps])
        n += 1
    return n


def local_midnight(d: dt.date) -> int:
    tz = dt.datetime.now().astimezone().tzinfo
    return int(dt.datetime.combine(d, dt.time(0), tz).timestamp())
