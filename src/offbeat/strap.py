"""Strap operations shared by the CLI and its --json output: connect, read status, sync, and explain failures.

Bluetooth (bleak) is imported inside the functions, so commands that never touch the strap don't load it.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging

log = logging.getLogger(__name__)

PAGES_PER_HOUR = 245  # wearable5.0 FINDINGS: the strap writes ~245 history pages an hour
SCAN_TIMEOUT = 20.0
PAIRING_TIMEOUT = 45.0
CONNECT_TIMEOUT = 45.0  # connecting and subscribing, on top of scanning and waiting for pairing

# Single-line messages that say what to do next. The code is part of the --json schema (docs/json.md).
MESSAGES = {
    "strap_not_found": "No strap found: turn off Bluetooth on your phone (or quit the WHOOP app and NOOP), keep the "
                       "strap close, and retry.",
    "strap_not_paired": "This Mac isn't paired with the strap: turn off Bluetooth on your phone, put the strap on its "
                        "charger until it flashes blue, then run `offbeat status` (if System Settings > "
                        "Bluetooth lists it, choose Forget This Device first).",
    "strap_timeout": "The strap stopped responding while connecting: keep it close, make sure no phone is connected "
                     "to it, and retry.",
    "bluetooth_off": "Bluetooth is off: turn it on in System Settings > Bluetooth, then retry.",
    "bluetooth_denied": "This app isn't allowed to use Bluetooth: enable it under System Settings > Privacy & Security "
                        "> Bluetooth, restart the app, and retry.",
    "bluetooth_unavailable": "Bluetooth isn't available on this computer: run Offbeat on a Mac with Bluetooth.",
}
# macOS kills a process (rather than refusing it) when the app that started it can't ask for Bluetooth access.
CRASH_MESSAGE = ("The Bluetooth process was killed, which macOS does when the app running it has no Bluetooth "
                 "permission: run `offbeat doctor` from Terminal.app and allow Bluetooth when asked.")


def error_types() -> tuple[type[BaseException], ...]:
    """Exceptions that mean "couldn't talk to the strap", as opposed to a bug."""
    from bleak.exc import BleakError

    from .ble import StrapError

    return (StrapError, BleakError, asyncio.TimeoutError, TimeoutError, EOFError)


def describe_error(e: BaseException) -> tuple[str, str]:
    """(code, single-line message) for a Bluetooth or strap failure."""
    from bleak import exc

    from .ble import StrapNotFound, StrapNotPaired

    unavailable = getattr(exc, "BleakBluetoothNotAvailableError", None)  # bleak 2.0+
    if isinstance(e, StrapNotFound):
        code = "strap_not_found"
    elif isinstance(e, StrapNotPaired):
        code = "strap_not_paired"
    elif unavailable and isinstance(e, unavailable):
        reason = e.reason.name
        code = ("bluetooth_off" if reason == "POWERED_OFF" else
                "bluetooth_denied" if reason.startswith("DENIED") else "bluetooth_unavailable")
    elif isinstance(e, (asyncio.TimeoutError, TimeoutError)):
        code = "strap_timeout"
    else:
        detail = " ".join(str(e).split()) or type(e).__name__
        return "bluetooth_error", f"Bluetooth error: {detail.rstrip('.')}. Run `offbeat doctor`, then retry."
    return code, MESSAGES[code]


@contextlib.asynccontextmanager
async def connect(scan_timeout: float = SCAN_TIMEOUT, pairing_timeout: float = PAIRING_TIMEOUT):
    """A connected StrapLink. Connecting always gives up eventually, even if macOS leaves a request hanging."""
    from .ble import StrapLink

    total_timeout = scan_timeout + pairing_timeout + CONNECT_TIMEOUT
    link = StrapLink(scan_timeout=scan_timeout, pairing_wait=pairing_timeout)
    try:
        try:
            await asyncio.wait_for(link.__aenter__(), total_timeout)
        except asyncio.TimeoutError:
            log.warning("Strap connect timed out after %.1fs", total_timeout)
            raise
        yield link
    finally:
        await link.__aexit__()


async def read_status(scan_timeout: float = SCAN_TIMEOUT, pairing_timeout: float = PAIRING_TIMEOUT) -> dict:
    """Battery, firmware and unsynced hours. Values the strap didn't report are None."""
    async with connect(scan_timeout, pairing_timeout) as link:
        hello = ((await link.request(145, b"\x01")) or {}).get("fields") or {}  # GET_HELLO
        rng = ((await link.request(34, b"\x00", min_len=78)) or {}).get("fields") or {}  # GET_DATA_RANGE
        if hello.get("battery_tenths") is None:  # fall back to GET_BATTERY_LEVEL (whole percent)
            pct = (((await link.request(26, b"\x00")) or {}).get("fields") or {}).get("percent")
            if pct is not None:
                hello["battery_tenths"] = pct * 10
        name = link.name
    battery, behind, total = hello.get("battery_tenths"), rng.get("pages_behind"), rng.get("total_pages")
    fw = None
    if hello.get("fw_major") is not None:
        fw = f"{hello['fw_major']}.{hello['fw_minor']}.{hello['fw_patch']}.{hello['fw_build']}"
    return {
        "name": name,
        "battery_pct": None if battery is None else round(battery / 10, 1),
        "firmware": fw,
        "unsynced_hours": None if behind is None else round(behind / PAGES_PER_HOUR, 1),
        "memory_days": round(total / PAGES_PER_HOUR / 24) if total else None,
    }


async def sync_history(store, max_seconds: float, scan_timeout: float = SCAN_TIMEOUT,
                       pairing_timeout: float = PAIRING_TIMEOUT, on_connect=None, progress=None) -> dict:
    """Download the strap's stored history into the store."""
    from .sync import HistorySync

    async with connect(scan_timeout, pairing_timeout) as link:
        if on_connect:
            on_connect(link.name)
        await link.request(145, b"\x01")  # GET_HELLO, as the official app does first
        sync = HistorySync(store, link.send, progress)
        link.listeners.append(sync.feed)
        result = await sync.run(max_seconds=max_seconds)
        name = link.name
    return {"strap_name": name, "complete": result.complete, "chunks": result.chunks, "new_records": result.records,
            "seconds": round(result.seconds, 1), "newest_record": sync.newest}
