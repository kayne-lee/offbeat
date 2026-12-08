"""Bluetooth link to a WHOOP 5.0 / MG strap (bleak, CoreBluetooth on macOS)."""
from __future__ import annotations

import asyncio
import sys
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

    def __init__(self, scan_timeout: float = 20, pair_timeout: float = PAIRING_WAIT,
                 on_pairing: Callable[[], None] | None = None, *, quiet: bool = False) -> None:
        self.scan_timeout = scan_timeout
        self.pair_timeout = max(0.0, pair_timeout)
        self.on_pairing = on_pairing
        self.quiet = quiet
        self.client: BleakClient | None = None
        self.listeners: list[Callable[[bytes], None]] = []
        self.hr_listeners: list[Callable[[int, list[int]], None]] = []
        self._streams = {u: Reassembler() for u in FROM_STRAP}
        self._waiting: dict[int, tuple[int, asyncio.Future]] = {}
        self._seq = 0
        self.name: str | None = None

    async def __aenter__(self) -> "StrapLink":
        try:
            dev = await BleakScanner.find_device_by_filter(
                lambda d, adv: SERVICE in (adv.service_uuids or []) or "whoop" in (d.name or "").lower(),
                timeout=self.scan_timeout)
        except BleakError as e:
            raise StrapError(
                f"Bluetooth scan failed ({e}). Enable Bluetooth and grant permission in "
                "System Settings > Privacy & Security > Bluetooth."
            ) from e
        if dev is None:
            raise StrapNotFound(
                "No strap found. It only talks to one device at a time: turn off Bluetooth on your phone "
                "(or quit the WHOOP app and NOOP), keep the strap close, and try again.")
        self.name = dev.name
        self.client = BleakClient(dev, timeout=min(30.0, max(10.0, self.scan_timeout)))
        try:
            await self.client.connect()
        except (BleakError, asyncio.TimeoutError) as e:
            raise StrapError(f"Could not connect to {self.name or 'strap'} ({e}). Keep it close and retry.") from e
        for uuid in FROM_STRAP:
            await self._start_notify(uuid)
        return self

    async def _start_notify(self, uuid: str) -> None:
        """Subscribe to a characteristic. The strap requires an encrypted (paired) link; the first attempt
        from an unpaired Mac fails and makes macOS start pairing, so keep retrying while that happens."""
        assert self.client
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.pair_timeout
        prompted = False
        while True:
            try:
                await self.client.start_notify(uuid, lambda _c, data, u=uuid: self._on_notify(u, bytes(data)))
                return
            except BleakError as e:
                if not _is_pairing_error(e):
                    raise StrapError(f"Bluetooth notification failed ({e}). Try forgetting the strap in System Settings > Bluetooth and retrying.") from e
                if loop.time() >= deadline or not self.client.is_connected:
                    await self.__aexit__()
                    raise StrapNotPaired(
                        "Strap is not paired with this Mac. Free it from your phone (turn off phone Bluetooth or "
                        "forget it there), put it on the charger until it flashes blue, accept any macOS pairing "
                        "prompt, and retry (or Forget This Device in System Settings > Bluetooth)."
                    ) from e
                self._forget_failed_notify(uuid)
                if not prompted:
                    if self.on_pairing is not None:
                        self.on_pairing()
                    elif not self.quiet:
                        print("Pairing with the strap. Accept the macOS pairing request if one appears...", file=sys.stderr)
                    prompted = True
                await asyncio.sleep(min(2.0, max(0.0, deadline - loop.time())))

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
