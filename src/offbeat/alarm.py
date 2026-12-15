"""Haptic smart alarm control over BLE (WHOOP 5.0 / MG commands 66, 67, 69).

Wire formats come from static analysis in `whoop5_protocol.json` (`request_bodies` for commands 66, 67, 69).
Hardware verification on a physical strap is recommended before relying on this as your only wake-up alarm.
"""
from __future__ import annotations

import datetime as dt
import struct
from dataclasses import dataclass

from . import strap

SET_ALARM_TIME = 66
GET_ALARM_TIME = 67
DISABLE_ALARM = 69

ALARM_ID_ALL = 0xFF
MIN_PLAUSIBLE_UNIX_S = 1_577_836_800  # 2020-01-01T00:00:00Z


@dataclass(frozen=True)
class AlarmHapticsPattern:
    """12-byte AlarmHapticsPattern for SET_ALARM_TIME rev 4."""
    # Canonical WHOOP 5/MG wake pattern captured from the official app (47/152 notification pulse,
    # overall loop 7 counts repeats after the first pulse -> 8 pulses, 30 s total).
    effects: tuple[int, int, int, int, int, int, int, int] = (47, 152, 0, 0, 0, 0, 0, 0)
    loop_control_for_effects: int = 0
    overall_loop_control: int = 7
    duration_seconds: int = 30

    def to_bytes(self) -> bytes:
        if len(self.effects) != 8:
            raise ValueError("AlarmHapticsPattern.effects must have exactly 8 waveform bytes")
        for b in self.effects:
            if not 0 <= b <= 0xFF:
                raise ValueError(f"waveform effect out of u8 range: {b}")
        if not 0 <= self.loop_control_for_effects <= 0xFFFF:
            raise ValueError("loop_control_for_effects out of u16 range")
        if not 0 <= self.overall_loop_control <= 0xFF:
            raise ValueError("overall_loop_control out of u8 range")
        if not 0 <= self.duration_seconds <= 0xFF:
            raise ValueError("duration_seconds out of u8 range")
        return struct.pack(
            "<8BHBB",
            *self.effects,
            self.loop_control_for_effects,
            self.overall_loop_control,
            self.duration_seconds,
        )


def build_set_alarm_args(
    alarm_unix_s: int,
    *,
    revision: int = 1,
    alarm_id: int = 0,
    field: int = 0,
    haptics: AlarmHapticsPattern | None = None,
) -> bytes:
    """Build SET_ALARM_TIME (66) inner args.

    rev1: [0x01][alarmTime u32][field u16] (7 bytes)
    rev4: [0x04][strapAlarmId u8][alarmTime u32][field u16][AlarmHapticsPattern 12B] (20 bytes)
    """
    if not 0 <= alarm_unix_s <= 0xFFFFFFFF:
        raise ValueError(f"alarm_unix_s out of u32 range: {alarm_unix_s}")
    if not 0 <= field <= 0xFFFF:
        raise ValueError(f"field out of u16 range: {field}")
    if revision == 1:
        return struct.pack("<BIH", 1, alarm_unix_s, field)
    if revision == 4:
        if not 0 <= alarm_id <= 0xFF:
            raise ValueError(f"alarm_id out of u8 range: {alarm_id}")
        pat = (haptics or AlarmHapticsPattern()).to_bytes()
        return struct.pack("<BBIH", 4, alarm_id, alarm_unix_s, field) + pat
    raise ValueError(f"unsupported SET_ALARM_TIME revision {revision} (expected 1 or 4)")


def build_get_alarm_args(*, revision: int = 1, alarm_id: int | None = None) -> bytes:
    """Build GET_ALARM_TIME (67) inner args: [revision u8][, alarmId u8]."""
    if not 1 <= revision <= 4:
        raise ValueError(f"revision must be 1..4, got {revision}")
    if alarm_id is None:
        return struct.pack("<B", revision)
    if not 0 <= alarm_id <= 0xFF:
        raise ValueError(f"alarm_id out of u8 range: {alarm_id}")
    return struct.pack("<BB", revision, alarm_id)


def build_disable_alarm_args(*, revision: int = 1, alarm_id: int | None = ALARM_ID_ALL) -> bytes:
    """Build DISABLE_ALARM (69) inner args: [revision u8][, alarmId u8 (0xFF = all)]."""
    if not 1 <= revision <= 4:
        raise ValueError(f"revision must be 1..4, got {revision}")
    if alarm_id is None:
        return struct.pack("<B", revision)
    if not 0 <= alarm_id <= 0xFF:
        raise ValueError(f"alarm_id out of u8 range: {alarm_id}")
    return struct.pack("<BB", revision, alarm_id)


def parse_alarm_time_input(spec: str, now: dt.datetime | None = None) -> int:
    """Parse HH:MM (next future local occurrence), ISO datetime, or Unix timestamp into Unix seconds."""
    text = (spec or "").strip()
    if not text:
        raise ValueError("Alarm time is required (e.g. 07:00 or 2026-12-14T07:00).")
    if text.isdigit():
        ts = int(text)
        if ts < MIN_PLAUSIBLE_UNIX_S or ts > 0xFFFFFFFF:
            raise ValueError(f"Unix timestamp out of valid range: {text}")
        return ts
    ref = now or dt.datetime.now().astimezone()
    tz = ref.tzinfo or dt.datetime.now().astimezone().tzinfo
    if len(text) in (4, 5) and ":" in text:
        parts = text.split(":")
        if len(parts) != 2 or not all(p.isdigit() for p in parts):
            raise ValueError(f"Invalid time {spec!r}; expected HH:MM (24-hour).")
        hh, mm = int(parts[0]), int(parts[1])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError(f"Invalid time {spec!r}; hour must be 00-23 and minute 00-59.")
        target = ref.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if target <= ref:
            target += dt.timedelta(days=1)
        return int(target.timestamp())
    iso_text = f"{text[:-1]}+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = dt.datetime.fromisoformat(iso_text)
    except ValueError as e:
        raise ValueError(f"Invalid alarm time {spec!r}; use HH:MM (24-hour) or YYYY-MM-DDTHH:MM.") from e
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    ts = int(parsed.timestamp())
    if not (MIN_PLAUSIBLE_UNIX_S <= ts <= 0xFFFFFFFF):
        raise ValueError(f"Alarm timestamp out of valid range: {spec!r}")
    return ts


def format_alarm_timestamp(unix_s: int | None, tz=None) -> tuple[str | None, str | None]:
    """Return (HH:MM local, ISO-8601 local) for a Unix timestamp, or (None, None)."""
    if not unix_s:
        return None, None
    local_tz = tz or dt.datetime.now().astimezone().tzinfo
    d = dt.datetime.fromtimestamp(unix_s, local_tz)
    return d.strftime("%H:%M"), d.isoformat(timespec="seconds")


def parse_get_alarm_body(body: bytes, tz=None) -> dict:
    """Decode GET_ALARM_TIME response body bytes into a structured dict.

    Handles raw u32 timestamp (`<I`), rev1 (`[rev u8][ts u32]`), and rev2..4 (`[rev u8][alarmId u8][ts u32]`).
    Zero or 0xFFFFFFFF means no alarm is set.
    """
    hex_body = body.hex()
    ts: int | None = None
    revision: int | None = None
    alarm_id: int | None = None

    if len(body) >= 6 and body[0] in (2, 3, 4):
        cand_id = body[1]
        cand_ts = struct.unpack_from("<I", body, 2)[0]
        if cand_ts in (0, 0xFFFFFFFF) or cand_ts >= MIN_PLAUSIBLE_UNIX_S:
            revision, alarm_id, ts = body[0], cand_id, cand_ts
    if ts is None and len(body) >= 5 and body[0] in (1, 2, 3, 4):
        cand_ts = struct.unpack_from("<I", body, 1)[0]
        if cand_ts in (0, 0xFFFFFFFF) or cand_ts >= MIN_PLAUSIBLE_UNIX_S:
            revision, ts = body[0], cand_ts
    if ts is None and len(body) >= 4:
        cand_ts = struct.unpack_from("<I", body, 0)[0]
        if cand_ts in (0, 0xFFFFFFFF) or cand_ts >= MIN_PLAUSIBLE_UNIX_S:
            ts = cand_ts

    enabled = bool(ts and ts != 0xFFFFFFFF)
    eff_ts = ts if enabled else None
    hhmm, iso = format_alarm_timestamp(eff_ts, tz=tz)
    return {
        "enabled": enabled,
        "alarm_unix_s": eff_ts,
        "alarm_time": hhmm,
        "alarm_iso": iso,
        "revision": revision,
        "alarm_id": alarm_id,
        "body_hex": hex_body,
    }


def parse_alarm_response(resp: dict | None, command: int, tz=None) -> dict:
    """Interpret a decoded COMMAND_RESPONSE frame for commands 66, 67, or 69."""
    if resp is None:
        return {"ok": False, "result": "TIMEOUT", "error": "Strap did not respond to alarm command."}
    result_code = resp.get("result")
    result_name = resp.get("result_name") or str(result_code)
    body_hex = resp.get("body_hex") or ""
    if result_code != 1:
        return {
            "ok": False,
            "result": result_name,
            "body_hex": body_hex,
            "error": f"Strap returned {result_name} for {resp.get('command_name', command)}.",
        }
    out: dict = {"ok": True, "result": result_name, "body_hex": body_hex}
    if command == GET_ALARM_TIME:
        out.update(parse_get_alarm_body(bytes.fromhex(body_hex), tz=tz))
    return out


async def set_alarm_on_link(
    link,
    alarm_unix_s: int,
    *,
    revision: int = 4,
    alarm_id: int = 1,
    field: int = 0,
    haptics: AlarmHapticsPattern | None = None,
    tz=None,
) -> dict:
    args = build_set_alarm_args(alarm_unix_s, revision=revision, alarm_id=alarm_id, field=field, haptics=haptics)
    resp = await link.request(SET_ALARM_TIME, args)
    parsed = parse_alarm_response(resp, SET_ALARM_TIME, tz=tz)
    hhmm, iso = format_alarm_timestamp(alarm_unix_s, tz=tz)
    return {
        **parsed,
        "strap_name": getattr(link, "name", None),
        "enabled": parsed["ok"],
        "alarm_unix_s": alarm_unix_s,
        "alarm_time": hhmm,
        "alarm_iso": iso,
        "revision": revision,
        "alarm_id": alarm_id,
    }


async def get_alarm_on_link(
    link,
    *,
    revision: int = 4,
    alarm_id: int | None = 1,
    tz=None,
) -> dict:
    args = build_get_alarm_args(revision=revision, alarm_id=alarm_id)
    resp = await link.request(GET_ALARM_TIME, args)
    parsed = parse_alarm_response(resp, GET_ALARM_TIME, tz=tz)
    return {"strap_name": getattr(link, "name", None), **parsed}


async def disable_alarm_on_link(
    link,
    *,
    revision: int = 2,
    alarm_id: int | None = 1,
) -> dict:
    args = build_disable_alarm_args(revision=revision, alarm_id=alarm_id)
    resp = await link.request(DISABLE_ALARM, args)
    parsed = parse_alarm_response(resp, DISABLE_ALARM)
    return {
        **parsed,
        "strap_name": getattr(link, "name", None),
        "enabled": False if parsed["ok"] else None,
        "alarm_unix_s": None,
        "alarm_time": None,
        "alarm_iso": None,
    }


async def set_alarm(
    alarm_unix_s: int,
    *,
    scan_timeout: float = strap.SCAN_TIMEOUT,
    pairing_timeout: float = strap.PAIRING_TIMEOUT,
    revision: int = 4,
    alarm_id: int = 1,
) -> dict:
    async with strap.connect(scan_timeout, pairing_timeout) as link:
        return await set_alarm_on_link(link, alarm_unix_s, revision=revision, alarm_id=alarm_id)


async def get_alarm(
    *,
    scan_timeout: float = strap.SCAN_TIMEOUT,
    pairing_timeout: float = strap.PAIRING_TIMEOUT,
    revision: int = 4,
    alarm_id: int | None = 1,
) -> dict:
    async with strap.connect(scan_timeout, pairing_timeout) as link:
        return await get_alarm_on_link(link, revision=revision, alarm_id=alarm_id)


async def disable_alarm(
    *,
    scan_timeout: float = strap.SCAN_TIMEOUT,
    pairing_timeout: float = strap.PAIRING_TIMEOUT,
    revision: int = 2,
    alarm_id: int | None = 1,
) -> dict:
    async with strap.connect(scan_timeout, pairing_timeout) as link:
        return await disable_alarm_on_link(link, revision=revision, alarm_id=alarm_id)
