"""History sync state machine, independent of Bluetooth so it can be tested with plain frames.

The strap sends history in chunks. Each chunk ends with a METADATA HISTORY_END frame carrying an 8-byte token.
We write the chunk to SQLite first and only then echo the token back (HISTORICAL_DATA_RESULT), because the strap
deletes ("trims") what we acknowledge. HISTORY_COMPLETE means there is nothing left.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Awaitable, Callable

from .store import Store
from .whoop5 import FrameError, decode_frame

SEND_HISTORICAL_DATA = 22
HISTORICAL_DATA_RESULT = 23
ABORT_HISTORICAL_TRANSMITS = 20
METADATA = 49
HISTORY_END, HISTORY_COMPLETE = 2, 3
DATA_PACKETS = {47, 52}  # HISTORICAL_DATA, HISTORICAL_IMU_DATA_STREAM

Send = Callable[[int, bytes], Awaitable[None]]


@dataclass
class SyncResult:
    chunks: int
    records: int
    complete: bool
    seconds: float


class HistorySync:
    def __init__(self, store: Store, send: Send, progress: Callable[[int, int, int | None], None] | None = None) -> None:
        self.store, self.send, self.progress = store, send, progress
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()
        self.pending: list[tuple[bytes, dict]] = []
        self.chunks = self.records = 0
        self.newest: int | None = None

    def feed(self, raw: bytes) -> None:
        """Called for every reassembled frame, from any characteristic, in arrival order."""
        self.queue.put_nowait(raw)

    async def _handle(self, raw: bytes) -> tuple[bool, bool]:
        """Process one frame. Returns (is_complete, is_history_traffic)."""
        try:
            d = decode_frame(raw)
        except FrameError:
            return False, False
        pt = d["packet_type"]
        if pt in DATA_PACKETS:
            self.pending.append((raw, d))
            if d.get("unix_s"):
                self.newest = max(self.newest or 0, d["unix_s"])
            return False, True
        if pt == METADATA and d.get("meta_type") == HISTORY_END and len(raw) >= 29:
            self.records += self.store.commit_chunk(self.pending)
            self.pending = []
            self.chunks += 1
            await self.send(HISTORICAL_DATA_RESULT, b"\x01" + raw[21:29])
            if self.progress:
                self.progress(self.chunks, self.records, self.newest)
            return False, True
        if pt == METADATA and d.get("meta_type") == HISTORY_COMPLETE:
            return True, True
        return False, False

    async def run(self, idle_seconds: float = 15, max_seconds: float = 3600) -> SyncResult:
        started = time.time()
        await self.send(SEND_HISTORICAL_DATA, b"\x00")
        complete = False
        now = time.monotonic()
        deadline = now + max_seconds
        last_history = now
        try:
            while True:
                now = time.monotonic()
                remaining = min(deadline, last_history + idle_seconds) - now
                if remaining <= 0:
                    break
                try:
                    raw = await asyncio.wait_for(self.queue.get(), timeout=remaining)
                except asyncio.TimeoutError:
                    break
                done, is_history = await self._handle(raw)
                if is_history:
                    last_history = time.monotonic()
                if done:
                    complete = True
                    break
            if not complete:
                try:
                    await self.send(ABORT_HISTORICAL_TRANSMITS, b"\x00")
                except Exception:
                    pass  # link may have dropped mid-sync
        finally:
            # Frames after the last HISTORY_END were never acknowledged, so the strap keeps them and re-sends them next
            # time. Saving them now is harmless (duplicates are ignored) and protects against losing them.
            if self.pending:
                self.records += self.store.commit_chunk(self.pending)
                self.pending = []
            self.store.log_sync(started, self.chunks, self.records, complete)
        return SyncResult(self.chunks, self.records, complete, time.time() - started)
