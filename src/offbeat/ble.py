"""Bluetooth link to a WHOOP 5.0 / MG strap (bleak, CoreBluetooth on macOS)."""
from __future__ import annotations

import asyncio
from typing import Callable

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from .whoop5 import FrameError, Reassembler, build_command, decode_frame

SERVICE = "fd4b0001-cce1-4033-93ce-002d5875f58a"
TO_STRAP = "fd4b0002-cce1-4033-93ce-002d5875f58a"
FROM_STRAP = ("fd4b0003-cce1-4033-93ce-002d5875f58a",  # command responses
              "fd4b0004-cce1-4033-93ce-002d5875f58a",  # events
              "fd4b0005-cce1-4033-93ce-002d5875f58a")  # data
STANDARD_HR = "00002a37-0000-1000-8000-00805f9b34fb"

# Only commands that read data or acknowledge history. Everything in the schema's "destructive" list
# (trim, reboot, firmware, read pointer, lock, ...) is refused here, on purpose.
ALLOWED_COMMANDS = {
    3,    # TOGGLE_REALTIME_HR
    20,   # ABORT_HISTORICAL_TRANSMITS
    22,   # SEND_HISTORICAL_DATA
    23,   # HISTORICAL_DATA_RESULT (acknowledge a saved chunk)
    26,   # GET_BATTERY_LEVEL
    34,   # GET_DATA_RANGE
    145,  # GET_HELLO
    147,  # GET_CLOCK
}


class StrapError(RuntimeError):
    """A problem reaching the strap, with a message meant for the user."""


class StrapNotFound(StrapError):
    pass


class StrapNotPaired(StrapError):
    pass


PAIRING_WAIT = 45  # seconds to wait for the user to accept macOS's pairing prompt


class CommandNotAllowed(ValueError):
    pass


class StrapLink:
    """Connects, reassembles notifications into frames, and sends allow-listed commands."""

    def __init__(self, scan_timeout: float = 20, on_pairing: Callable[[], None] | None = None) -> None:
        self.scan_timeout = scan_timeout
        self.on_pairing = on_pairing
        self.client: BleakClient | None = None
        self.listeners: list[Callable[[bytes], None]] = []
        self.hr_listeners: list[Callable[[int, list[int]], None]] = []
        self._streams = {u: Reassembler() for u in FROM_STRAP}
        self._waiting: dict[int, tuple[int, asyncio.Future]] = {}
        self._seq = 0
        self.name: str | None = None

    async def __aenter__(self) -> "StrapLink":
        dev = await BleakScanner.find_device_by_filter(
            lambda d, adv: SERVICE in (adv.service_uuids or []) or "whoop" in (d.name or "").lower(),
            timeout=self.scan_timeout)
        if dev is None:
            raise StrapNotFound(
                "No strap found. It only talks to one device at a time: turn off Bluetooth on your phone "
                "(or quit the WHOOP app and NOOP), keep the strap close, and try again.")
        self.name = dev.name
        self.client = BleakClient(dev, timeout=30)
        await self.client.connect()
        for uuid in FROM_STRAP:
            await self._start_notify(uuid)
        return self

    async def _start_notify(self, uuid: str) -> None:
        """Subscribe to a characteristic. The strap requires an encrypted (paired) link; the first attempt
        from an unpaired Mac fails and makes macOS start pairing, so keep retrying while that happens."""
        assert self.client
        loop = asyncio.get_running_loop()
        deadline = loop.time() + PAIRING_WAIT
        prompted = False
        while True:
            try:
                await self.client.start_notify(uuid, lambda _c, data, u=uuid: self._on_notify(u, bytes(data)))
                return
            except BleakError as e:
                if not _is_pairing_error(e):
                    raise
                if loop.time() > deadline or not self.client.is_connected:
                    await self.__aexit__()
                    raise StrapNotPaired(
                        "The strap only shares data with a paired device, and this Mac isn't paired with it.\n"
                        "  - If macOS showed a pairing request, accept it and run the command again.\n"
                        "  - If nothing appeared, the strap is probably still bonded to your phone. Turn off "
                        "Bluetooth on the phone (forget the strap there if you no longer use the WHOOP app), "
                        "then try again.\n"
                        "  - Check System Settings > Bluetooth: if the strap is listed but failing, choose "
                        "Forget This Device and retry.") from e
                self._forget_failed_notify(uuid)
                if not prompted:
                    if self.on_pairing:
                        self.on_pairing()
                    print("Pairing with the strap. Accept the macOS pairing request if one appears...")
                    prompted = True
                await asyncio.sleep(2)

    async def __aexit__(self, *exc) -> None:
        if self.client and self.client.is_connected:
            await self.client.disconnect()

    def _on_notify(self, uuid: str, data: bytes) -> None:
        for raw in self._streams[uuid].feed(data):
            if raw[8] == 36 and len(raw) > 10:  # COMMAND_RESPONSE: byte 10 is the command it answers
                waiting = self._waiting.get(raw[10])
                if waiting and len(raw) >= waiting[0] and not waiting[1].done():
                    waiting[1].set_result(raw)
            for listener in self.listeners:
                listener(raw)

    async def subscribe_standard_hr(self) -> bool:
        """Also listen to the standard Bluetooth heart-rate characteristic, if the strap exposes it."""
        assert self.client
        if not any(c.uuid == STANDARD_HR for s in self.client.services for c in s.characteristics):
            return False
        await self.client.start_notify(STANDARD_HR, lambda _c, data: self._on_standard_hr(bytes(data)))
        return True

    def _on_standard_hr(self, data: bytes) -> None:
        hr, rr = parse_standard_hr(data)
        for listener in self.hr_listeners:
            listener(hr, rr)

    async def send(self, command: int, args: bytes = b"") -> None:
        if command not in ALLOWED_COMMANDS:
            raise CommandNotAllowed(f"command {command} is not on the read-only allow list")
        assert self.client
        self._seq = (self._seq + 1) & 0xFF
        await self.client.write_gatt_char(TO_STRAP, build_command(command, args, sequence=self._seq), response=True)

    async def request(self, command: int, args: bytes = b"", timeout: float = 3, min_len: int = 0) -> dict | None:
        """Send a command and return its decoded COMMAND_RESPONSE, or None on timeout."""
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiting[command] = (min_len, fut)
        try:
            await self.send(command, args)
            raw = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            self._waiting.pop(command, None)
        try:
            return decode_frame(raw)
        except FrameError:
            return None


    def _forget_failed_notify(self, uuid: str) -> None:
        """bleak's CoreBluetooth backend registers the callback before the subscribe succeeds and leaves it
        behind on failure, so a retry raises "Characteristic notifications already started". Clear it."""
        assert self.client
        char = self.client.services.get_characteristic(uuid)
        delegate = getattr(getattr(self.client, "_backend", None), "_delegate", None)
        if char is None or delegate is None:
            return
        handle = char.obj.handle()
        for name in ("_characteristic_notify_callbacks", "_characteristic_notification_discriminators"):
            getattr(delegate, name, {}).pop(handle, None)


def _is_pairing_error(e: BleakError) -> bool:
    msg = str(e).lower()
    return "encryption is insufficient" in msg or "authentication is insufficient" in msg


def parse_standard_hr(data: bytes) -> tuple[int, list[int]]:
    """Bluetooth SIG Heart Rate Measurement (0x2A37). R-R from this characteristic is in 1/1024 s."""
    flags = data[0]
    i = 1
    if flags & 0x01:
        hr = int.from_bytes(data[i:i + 2], "little")
        i += 2
    else:
        hr = data[i]
        i += 1
    if flags & 0x08:  # energy expended present
        i += 2
    rr = []
    if flags & 0x10:
        while i + 1 < len(data):
            rr.append(round(int.from_bytes(data[i:i + 2], "little") * 1000 / 1024))
            i += 2
    return hr, rr


PAGES_PER_HOUR = 245  # wearable5.0 FINDINGS: the strap writes ~245 history pages an hour


async def read_strap_status(link) -> dict:
    """Query hello + data-range over an open StrapLink and return structured status fields."""
    hello = await link.request(145, b"\x01")
    f = (hello or {}).get("fields") or {}
    rng = await link.request(34, b"\x00", min_len=78)
    g = (rng or {}).get("fields") or {}
    battery_tenths = f.get("battery_tenths")
    pages_behind = g.get("pages_behind")
    total_pages = g.get("total_pages")
    firmware = (
        f"{f['fw_major']}.{f['fw_minor']}.{f['fw_patch']}.{f['fw_build']}"
        if f.get("fw_major") is not None
        else None
    )
    return {
        "connected": True,
        "name": getattr(link, "name", None),
        "battery_tenths": battery_tenths,
        "battery_pct": round(battery_tenths / 10) if battery_tenths is not None else None,
        "firmware": firmware,
        "pages_behind": pages_behind,
        "total_pages": total_pages,
        "unsynced_hours": round(pages_behind / PAGES_PER_HOUR, 1) if pages_behind is not None else None,
        "memory_days": round(total_pages / PAGES_PER_HOUR / 24) if total_pages else None,
    }
