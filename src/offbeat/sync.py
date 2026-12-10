"""History sync state machine, independent of Bluetooth so it can be tested with plain frames.

The strap sends history in chunks. Each chunk ends with a METADATA HISTORY_END frame carrying an 8-byte token.
We write the chunk to SQLite first and only then echo the token back (HISTORICAL_DATA_RESULT), because the strap
deletes ("trims") what we acknowledge. HISTORY_COMPLETE means there is nothing left.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Awaitable, Callable

from .store import Store
from .whoop5 import FrameError, decode_frame

log = logging.getLogger(__name__)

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
            added = self.store.commit_chunk(self.pending)
            self.records += added
            self.pending = []
            self.chunks += 1
            log.debug("Sync chunk %d committed (%d new records, %d total); acknowledging",
                      self.chunks, added, self.records)
            await self.send(HISTORICAL_DATA_RESULT, b"\x01" + raw[21:29])
            if self.progress:
                self.progress(self.chunks, self.records, self.newest)
            return False, True
        if pt == METADATA and d.get("meta_type") == HISTORY_COMPLETE:
            log.debug("Sync received HISTORY_COMPLETE after %d chunks", self.chunks)
            return True, True
        return False, False

    async def run(self, idle_seconds: float = 15, max_seconds: float = 3600) -> SyncResult:
        started = time.time()
        log.info("History sync starting (idle=%.1fs, max=%.0fs)", idle_seconds, max_seconds)
        await self.send(SEND_HISTORICAL_DATA, b"\x00")
        complete = False
        now = time.monotonic()
        deadline = now + max_seconds
        last_history = now
        stop_reason = "complete"
        try:
            while True:
                now = time.monotonic()
                remaining = min(deadline, last_history + idle_seconds) - now
                if remaining <= 0:
                    stop_reason = "max_seconds" if now >= deadline else "idle_timeout"
                    break
                try:
                    raw = await asyncio.wait_for(self.queue.get(), timeout=remaining)
                except asyncio.TimeoutError:
                    stop_reason = "max_seconds" if time.monotonic() >= deadline else "idle_timeout"
                    break
                done, is_history = await self._handle(raw)
                if is_history:
                    last_history = time.monotonic()
                if done:
                    complete = True
                    break
            if not complete:
                log.warning("History sync stopping early (%s) after %d chunks, %d records; sending abort",
                            stop_reason, self.chunks, self.records)
                try:
                    await self.send(ABORT_HISTORICAL_TRANSMITS, b"\x00")
                except Exception as exc:
                    log.warning("Failed to send ABORT_HISTORICAL_TRANSMITS (link may be closed): %s", exc)
        finally:
            # Frames after the last HISTORY_END were never acknowledged, so the strap keeps them and re-sends them next
            # time. Saving them now is harmless (duplicates are ignored) and protects against losing them.
            if self.pending:
                flushed = self.store.commit_chunk(self.pending)
                self.records += flushed
                self.pending = []
                log.info("Flushed %d unacknowledged records on sync exit", flushed)
            self.store.log_sync(started, self.chunks, self.records, complete)
            log.info("History sync finished: complete=%s chunks=%d records=%d elapsed=%.1fs",
                     complete, self.chunks, self.records, time.time() - started)
        return SyncResult(self.chunks, self.records, complete, time.time() - started)
