"""Bluetooth link to a WHOOP 5.0 / MG strap (bleak, CoreBluetooth on macOS)."""
from __future__ import annotations

import asyncio
import logging
import sys
from typing import Callable

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from .whoop5 import FrameError, Reassembler, build_command, decode_frame

log = logging.getLogger(__name__)

SERVICE = "fd4b0001-cce1-4033-93ce-002d5875f58a"
TO_STRAP = "fd4b0002-cce1-4033-93ce-002d5875f58a"
FROM_STRAP = ("fd4b0003-cce1-4033-93ce-002d5875f58a",  # command responses
              "fd4b0004-cce1-4033-93ce-002d5875f58a",  # events
              "fd4b0005-cce1-4033-93ce-002d5875f58a")  # data
RESULT_PENDING = 2  # COMMAND_RESPONSE result byte: "working on it", no data yet
STANDARD_HR = "00002a37-0000-1000-8000-00805f9b34fb"

# Only commands that read data, acknowledge history, or configure the haptic alarm. Everything in the schema's
# "destructive" list (trim, reboot, firmware, read pointer, lock, ...) is refused here, on purpose.
ALLOWED_COMMANDS = {
    3,    # TOGGLE_REALTIME_HR
    20,   # ABORT_HISTORICAL_TRANSMITS
    22,   # SEND_HISTORICAL_DATA
    23,   # HISTORICAL_DATA_RESULT (acknowledge a saved chunk)
    26,   # GET_BATTERY_LEVEL
    34,   # GET_DATA_RANGE
    66,   # SET_ALARM_TIME
    67,   # GET_ALARM_TIME
    69,   # DISABLE_ALARM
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


def is_strap(device, advertisement) -> bool:
    # Match the 5/MG service only: WHOOP 4.0 straps advertise the same "WHOOP" name.
    return SERVICE in (advertisement.service_uuids or [])


class StrapLink:
    """Connects, reassembles notifications into frames, and sends allow-listed commands."""

    def __init__(self, scan_timeout: float = 20, pairing_wait: float = PAIRING_WAIT) -> None:
        self.scan_timeout = scan_timeout
        self.pairing_wait = pairing_wait
        self.client: BleakClient | None = None
        self.listeners: list[Callable[[bytes], None]] = []
        self.hr_listeners: list[Callable[[int, list[int]], None]] = []
        self._streams = {u: Reassembler() for u in FROM_STRAP}
        self._waiting: dict[int, tuple[int, asyncio.Future]] = {}
        self._seq = 0
        self.name: str | None = None

    async def __aenter__(self) -> "StrapLink":
        log.info("BLE scan starting (timeout=%.1fs)", self.scan_timeout)
        dev = await BleakScanner.find_device_by_filter(is_strap, timeout=self.scan_timeout)
        if dev is None:
            log.warning("BLE scan found no WHOOP strap within %.1fs", self.scan_timeout)
            raise StrapNotFound(
                "No strap found. It only talks to one device at a time: turn off Bluetooth on your phone "
                "(or quit the WHOOP app and NOOP), keep the strap close, and try again.")
        self.name = dev.name
        log.info("BLE strap found: %s; connecting", self.name)
        self.client = BleakClient(dev, timeout=30)
        try:
            await self.client.connect()
            log.debug("BLE connected to %s; subscribing to %d characteristics", self.name, len(FROM_STRAP))
            for uuid in FROM_STRAP:
                await self._start_notify(uuid)
        except BaseException as exc:
            log.warning("BLE setup failed for %s (%s); cleaning up link", self.name, type(exc).__name__)
            await self.__aexit__()
            raise
        log.info("BLE link ready: %s", self.name)
        return self

    async def _start_notify(self, uuid: str) -> None:
        """Subscribe to a characteristic. The strap requires an encrypted (paired) link; the first attempt
        from an unpaired Mac fails and makes macOS start pairing, so keep retrying while that happens."""
        assert self.client
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.pairing_wait
        prompted = False
        while True:
            try:
                await self.client.start_notify(uuid, lambda _c, data, u=uuid: self._on_notify(u, bytes(data)))
                return
            except BleakError as e:
                if not _is_pairing_error(e):
                    log.warning("BLE notify failed on %s: %s", uuid, e)
                    raise
                if loop.time() > deadline or not self.client.is_connected:
                    log.warning("BLE pairing timed out or disconnected on %s", uuid)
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
                    log.info("Waiting for macOS Bluetooth pairing on %s (up to %.0fs)", self.name, self.pairing_wait)
                    print("Pairing with the strap. Accept the macOS pairing request if one appears...",
                          file=sys.stderr, flush=True)  # stdout may be carrying --json
                    prompted = True
                await asyncio.sleep(2)

    async def __aexit__(self, *exc) -> None:
        client = self.client
        if client and client.is_connected:
            log.debug("BLE disconnecting from %s", self.name)
            try:
                await asyncio.wait_for(client.disconnect(), timeout=5.0)
            except (Exception, asyncio.TimeoutError) as e:
                log.warning("BLE disconnect error for %s: %s", self.name, e)

    def _on_notify(self, uuid: str, data: bytes) -> None:
        for raw in self._streams[uuid].feed(data):
            if raw[8] == 36 and len(raw) > 12:  # COMMAND_RESPONSE: byte 10 is the command, byte 12 the result
                waiting = self._waiting.get(raw[10])
                # A PENDING reply (result 2) has an empty body; the strap answers properly when asked again.
                if waiting and raw[12] != RESULT_PENDING and len(raw) >= waiting[0] and not waiting[1].done():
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

    async def send(self, command: int, args: bytes = b"", timeout: float = 10.0) -> None:
        if command not in ALLOWED_COMMANDS:
            raise CommandNotAllowed(f"command {command} is not on the allow list")
        assert self.client
        self._seq = (self._seq + 1) & 0xFF
        await asyncio.wait_for(
            self.client.write_gatt_char(TO_STRAP, build_command(command, args, sequence=self._seq), response=True),
            timeout=timeout,
        )

    async def request(self, command: int, args: bytes = b"", timeout: float = 3, min_len: int = 0,
                      attempts: int = 3) -> dict | None:
        """Send a command and return its decoded COMMAND_RESPONSE, or None on timeout.

        PENDING replies are skipped (see `_on_notify`). If no final reply arrives, the command is sent again:
        the strap often answers GET_HELLO with PENDING first and with the real data on the next request."""
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiting[command] = (min_len, fut)
        raw = None
        try:
            for attempt in range(1, attempts + 1):
                await self.send(command, args, timeout=timeout)
                try:
                    raw = await asyncio.wait_for(asyncio.shield(fut), timeout if attempt == attempts else 1.0)
                    break
                except asyncio.TimeoutError:
                    log.debug("BLE request command=%d: no final reply (attempt %d/%d)", command, attempt, attempts)
        finally:
            self._waiting.pop(command, None)
        if raw is None:
            log.warning("BLE request command=%d got no final reply after %d attempts", command, attempts)
            return None
        try:
            return decode_frame(raw)
        except FrameError:
            log.debug("BLE response decode failed for command=%d", command)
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


_PAIRING_ERROR_SUBSTRINGS = (
    # macOS CoreBluetooth
    "encryption is insufficient",
    "authentication is insufficient",
    "authorization is insufficient",
    # Linux BlueZ (D-Bus / ATT)
    "insufficient authentication",
    "insufficient encryption",
    "org.bluez.error.authentication",
    "org.bluez.error.notauthorized",
    "org.bluez.error.notpermitted",
    "not paired",
    "not bonded",
    "pairing required",
    # Windows WinRT (GATT / E_ACCESSDENIED / ATT 0x05 & 0x0f)
    "access is denied",
    "0x80070005",
    "protocol error 0x05",
    "protocol error 0x0f",
    "att error: 0x05",
    "att error: 0x0f",
)


def _is_pairing_error(e: BleakError) -> bool:
    msg = str(e).lower()
    return any(s in msg for s in _PAIRING_ERROR_SUBSTRINGS)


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
