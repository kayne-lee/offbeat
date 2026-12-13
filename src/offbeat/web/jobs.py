"""Background work for the dashboard: strap sync, strap status, live heart rate and the written summary.

The strap talks to one client at a time, so sync, status and live share a StrapGate: while one runs, the others
are refused with a "busy" answer instead of fighting over the Bluetooth link. Everything runs in its own thread
with its own asyncio loop, so the HTTP server never blocks on Bluetooth or a model.
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import logging
import math
import queue
import random
import threading
import time
from typing import Callable

from .. import strap
from ..ops import read_strap_status, start_live_hr, stop_live_hr
from ..store import Store

log = logging.getLogger(__name__)

OP_NAMES = {"sync": "a sync", "status": "a strap check", "live": "live heart rate", "alarm": "the haptic alarm"}
DEFAULT_CONNECT_TIMEOUT = strap.SCAN_TIMEOUT + strap.PAIRING_TIMEOUT + strap.CONNECT_TIMEOUT


def default_link():
    from ..ble import StrapLink

    return StrapLink()


@contextlib.asynccontextmanager
async def _open_link(link_factory: Callable, timeout: float):
    """Enter a StrapLink with a hard timeout so a hung CoreBluetooth connect cannot hold StrapGate forever."""
    link = link_factory()
    try:
        link_obj = await asyncio.wait_for(link.__aenter__(), timeout)
    except BaseException as exc:
        if isinstance(exc, asyncio.TimeoutError):
            log.warning("Web strap connect timed out after %.1fs; cleaning up link", timeout)
        try:
            await link.__aexit__(type(exc), exc, exc.__traceback__)
        except Exception as cleanup_exc:
            log.warning("Error cleaning up strap link after %s: %s", type(exc).__name__, cleanup_exc)
        raise
    try:
        yield link_obj
    except BaseException as exc:
        await link.__aexit__(type(exc), exc, exc.__traceback__)
        raise
    else:
        await link.__aexit__(None, None, None)


def describe_error(e: BaseException) -> tuple[str, str]:
    """(kind, message) for an exception from the strap, so the page can show the right guidance.

    kind is "not_paired", "not_found", "bluetooth" (Bluetooth off or not allowed) or "error"."""
    from ..ble import StrapNotFound, StrapNotPaired

    msg = str(e) or type(e).__name__
    if isinstance(e, StrapNotPaired):
        return "not_paired", msg
    if isinstance(e, StrapNotFound):
        return "not_found", msg
    if isinstance(e, (asyncio.TimeoutError, TimeoutError)):
        return "error", strap.MESSAGES["strap_timeout"]
    low = f"{type(e).__name__} {msg}".lower()
    if "bluetooth" in low and any(w in low for w in ("not available", "notavailable", "powered off", "turned off",
                                                     "unauthorized", "not authorized", "denied")):
        return "bluetooth", msg
    return "error", msg


class StrapGate:
    """At most one strap operation at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.holder: str | None = None

    def acquire(self, op: str) -> str | None:
        """Take the strap for `op`. Returns None on success, or the operation already holding it."""
        with self._lock:
            if self.holder:
                log.debug("StrapGate busy: %s requested while %s holds gate", op, self.holder)
                return self.holder
            self.holder = op
            log.debug("StrapGate acquired by %s", op)
            return None

    def release(self, op: str) -> None:
        with self._lock:
            if self.holder == op:
                self.holder = None
                log.debug("StrapGate released by %s", op)

    def busy_message(self, holder: str) -> str:
        return f"The strap is busy with {OP_NAMES.get(holder, holder)}. Try again when it finishes."


class _Job:
    def __init__(self, state: dict) -> None:
        self.lock = threading.Lock()
        self.state = state

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.state)

    def _set(self, **kw) -> None:
        with self.lock:
            self.state.update(kw)


class SyncJob(_Job):
    """One strap sync at a time, run in a background thread, with progress the page can poll."""

    def __init__(self, db: str, gate: StrapGate | None = None, link_factory: Callable = default_link,
                 connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
                 on_strap_info: Callable[[dict], None] | None = None) -> None:
        super().__init__({"running": False, "phase": None, "message": None, "error": None, "error_kind": None,
                          "chunks": 0, "records": 0, "newest": None, "started_at": None, "finished_at": None,
                          "complete": None})
        self.db = db
        self.gate = gate or StrapGate()
        self.link_factory = link_factory
        self.connect_timeout = connect_timeout
        self.on_strap_info = on_strap_info  # battery, firmware and unsynced hours, read while connected

    def _strap_info(self, info: dict) -> None:
        if self.on_strap_info:
            self.on_strap_info(info)

    def start(self) -> bool:
        with self.lock:
            if self.state["running"]:
                return False
            if self.gate.acquire("sync"):
                return False
            self.state.update(running=True, phase="connecting", message="Looking for the strap", error=None,
                              error_kind=None, chunks=0, records=0, newest=None, started_at=time.time(),
                              finished_at=None, complete=None)
        threading.Thread(target=self._run, daemon=True).start()
        return True

    def _run(self) -> None:
        log.info("SyncJob started")
        try:
            asyncio.run(self._sync())
        except Exception as e:  # shown on the page; the server keeps running
            kind, msg = describe_error(e)
            log.warning("SyncJob failed (%s): %s", kind, msg)
            self._set(error=msg, error_kind=kind, message=None, phase="failed")
        finally:
            self._set(running=False, finished_at=time.time())
            self.gate.release("sync")

    async def _sync(self) -> None:
        from ..schedule import SyncLock
        from ..sync import HistorySync

        with SyncLock(self.db):
            store = Store(self.db)
            try:
                async with _open_link(self.link_factory, self.connect_timeout) as link:
                    self._set(message=f"Connected to {link.name}", phase="connected")
                    self._strap_info(await read_strap_status(link))  # starts with the GET_HELLO a sync needs

                    def progress(chunks: int, records: int, newest: int | None) -> None:
                        self._set(message="Downloading history", phase="downloading", chunks=chunks, records=records,
                                  newest=newest)

                    sync = HistorySync(store, link.send, progress)
                    link.listeners.append(sync.feed)
                    result = await sync.run()
                    log.info("SyncJob finished: complete=%s chunks=%d records=%d",
                             result.complete, result.chunks, result.records)
                    link.listeners.remove(sync.feed)
                    try:  # unsynced hours changed; refresh what the page shows
                        self._strap_info(await read_strap_status(link))
                    except Exception as e:
                        log.warning("Strap status after sync failed: %s", e)
                    self._set(message="Sync complete" if result.complete else "Stopped early; sync again to continue",
                              records=result.records, chunks=result.chunks, complete=result.complete, phase="done")
            finally:
                store.close()


class StatusJob(_Job):
    """`offbeat status` in the background: connects, reads battery, firmware and unsynced hours, disconnects."""

    def __init__(self, gate: StrapGate, link_factory: Callable = default_link, demo: bool = False,
                 connect_timeout: float = DEFAULT_CONNECT_TIMEOUT) -> None:
        super().__init__({"running": False, "ok": None, "strap": None, "error": None, "error_kind": None,
                          "checked_at": None, "simulated": demo})
        self.gate = gate
        self.link_factory = link_factory
        self.demo = demo
        self.connect_timeout = connect_timeout

    def start(self) -> bool:
        with self.lock:
            if self.state["running"] or self.gate.acquire("status"):
                return False
            self.state.update(running=True, error=None, error_kind=None)
        threading.Thread(target=self._run, daemon=True).start()
        return True

    def _run(self) -> None:
        log.info("StatusJob started (demo=%s)", self.demo)
        try:
            strap_info = asyncio.run(self._check())
            log.info("StatusJob succeeded: strap=%s", strap_info.get("name"))
            self._set(ok=True, strap=strap_info)
        except Exception as e:
            kind, msg = describe_error(e)
            log.warning("StatusJob failed (%s): %s", kind, msg)
            self._set(ok=False, strap=None, error=msg, error_kind=kind)
        finally:
            self._set(running=False, checked_at=time.time())
            self.gate.release("status")

    def record(self, info: dict) -> None:
        """Strap info read by another operation (a sync), shown as if from a check."""
        self._set(ok=True, strap=info, error=None, error_kind=None, checked_at=time.time())

    async def _check(self) -> dict:
        if self.demo:
            await asyncio.sleep(0.8)
            return {"name": "WHOOP (demo)", "battery_pct": 76, "firmware": "41.17.2.0", "unsynced_h": 9.5,
                    "memory_days": 21}
        async with _open_link(self.link_factory, self.connect_timeout) as link:
            return await read_strap_status(link)


class LiveJob(_Job):
    """Live heart rate, fanned out to any number of Server-Sent Events subscribers.

    Stops by itself after MAX_SECONDS, or when nobody has been listening for IDLE_SECONDS (the tab was closed)."""

    MAX_SECONDS = 15 * 60
    IDLE_SECONDS = 20
    NO_DATA_SECONDS = 12

    def __init__(self, gate: StrapGate, link_factory: Callable = default_link, demo: bool = False,
                 connect_timeout: float = DEFAULT_CONNECT_TIMEOUT) -> None:
        super().__init__({"running": False, "phase": "idle", "name": None, "started_at": None, "error": None,
                          "error_kind": None, "warning": None, "simulated": demo, "last": None})
        self.gate = gate
        self.link_factory = link_factory
        self.demo = demo
        self.connect_timeout = connect_timeout
        self.subscribers: list[queue.Queue] = []
        self.recent: collections.deque = collections.deque(maxlen=300)
        self._stop = threading.Event()
        self._idle_since: float | None = None

    # --- fan-out ---------------------------------------------------------------------------------------------
    def subscribe(self) -> tuple[queue.Queue, dict, list[dict]]:
        q: queue.Queue = queue.Queue(maxsize=1000)
        with self.lock:
            self.subscribers.append(q)
            self._idle_since = None
            return q, dict(self.state), list(self.recent)

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.subscribers:
                self.subscribers.remove(q)
            if not self.subscribers:
                self._idle_since = time.monotonic()

    def _publish(self, event: dict) -> None:
        with self.lock:
            subs = list(self.subscribers)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:  # a stalled client misses readings rather than holding up the strap
                pass

    def _set(self, **kw) -> None:
        super()._set(**kw)
        self._publish({"type": "state", **self.snapshot()})

    def _reading(self, hr: int, rr: list[int]) -> None:
        r = {"t": round(time.time(), 2), "hr": int(hr), "rr": [int(x) for x in rr]}
        with self.lock:
            self.recent.append(r)
            self.state["last"] = r
            warned = self.state["warning"]
        if warned:
            self._set(warning=None)
        self._publish({"type": "hr", **r})

    # --- control ---------------------------------------------------------------------------------------------
    def start(self) -> bool:
        with self.lock:
            if self.state["running"] or self.gate.acquire("live"):
                return False
            self.state.update(running=True, phase="connecting", name=None, started_at=time.time(), error=None,
                              error_kind=None, warning=None, last=None)
            self.recent.clear()
            self._idle_since = time.monotonic() if not self.subscribers else None
        self._stop.clear()
        threading.Thread(target=self._run, daemon=True).start()
        self._publish({"type": "state", **self.snapshot()})
        return True

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        log.info("LiveJob started (demo=%s)", self.demo)
        try:
            asyncio.run(self._simulate() if self.demo else self._stream())
            log.info("LiveJob stopped")
            self._set(running=False, phase="stopped")
        except Exception as e:
            kind, msg = describe_error(e)
            log.warning("LiveJob failed (%s): %s", kind, msg)
            self._set(running=False, phase="failed", error=msg, error_kind=kind)
        finally:
            self.gate.release("live")

    async def _wait(self) -> None:
        """Until stopped, timed out, or abandoned; flags a strap that sends nothing."""
        started = time.monotonic()
        while not self._stop.is_set():
            await asyncio.sleep(0.2)
            now = time.monotonic()
            if now - started > self.MAX_SECONDS:
                break
            with self.lock:
                idle = self._idle_since
                have = bool(self.recent)
                warned = self.state["warning"]
            if idle is not None and now - idle > self.IDLE_SECONDS:
                break
            if not have and not warned and now - started > self.NO_DATA_SECONDS:
                self._set(warning="No heart rate from the strap yet. Live heart rate uses an unverified command and "
                                  "may not work on this firmware. Make sure the strap is on your wrist.")

    async def _stream(self) -> None:
        async with _open_link(self.link_factory, self.connect_timeout) as link:
            self._set(phase="streaming", name=link.name)
            await start_live_hr(link, self._reading)
            try:
                await self._wait()
            finally:
                try:
                    await stop_live_hr(link)
                except Exception as exc:  # the link may already be gone; disconnecting is what matters
                    log.debug("stop_live_hr failed on exit: %s", exc)

    async def _simulate(self) -> None:
        """Made-up readings for --demo, so the view can be tried without a strap."""
        await asyncio.sleep(0.6)
        self._set(phase="streaming", name="WHOOP (demo)")
        r = random.Random(42)
        hr, n = 64.0, 0

        async def ticker() -> None:
            nonlocal hr, n
            while True:
                n += 1
                hr += (64 + 6 * math.sin(n / 9) - hr) * 0.3 + r.gauss(0, 1.2)
                beat = round(60000 / hr)
                self._reading(round(hr), [beat + r.randint(-25, 25)])
                await asyncio.sleep(1)

        task = asyncio.create_task(ticker())
        try:
            await self._wait()
        finally:
            task.cancel()


class SummaryJob(_Job):
    """`offbeat summarize` in the background, keeping the loaded model for the next run."""

    def __init__(self, get_days: Callable[[int], list], available: Callable[[], bool] | None = None,
                 run: Callable | None = None, model: str | None = None) -> None:
        from .. import summarize as sm

        super().__init__({"running": False, "message": None, "text": None, "error": None, "days": None,
                          "model": model or sm.DEFAULT_MODEL, "finished_at": None, "started_at": None})
        self.get_days = get_days
        self._available = available or sm.available
        self._run_fn = run or self._default_run
        self._generator = None

    def available(self) -> bool:
        try:
            return bool(self._available())
        except Exception:
            return False

    def snapshot(self) -> dict:
        return {**super().snapshot(), "available": self.available()}

    def start(self, days: int) -> bool:
        with self.lock:
            if self.state["running"]:
                return False
            self.state.update(running=True, message="Preparing your numbers", text=None, error=None, days=days,
                              started_at=time.time(), finished_at=None)
        threading.Thread(target=self._run, args=(days,), daemon=True).start()
        return True

    def _run(self, n: int) -> None:
        try:
            days = self.get_days(n)
            if not any(getattr(d, "source", None) for d in days):
                raise ValueError("There's no data in that range to summarize yet. Sync the strap or import an export first.")
            text = self._run_fn(days, lambda m: self._set(message=m))
            self._set(text=text, message=None)
        except SystemExit as e:  # summarize.load raises this when the ml extra is missing
            self._set(error=str(e), message=None)
        except Exception as e:
            self._set(error=str(e) or type(e).__name__, message=None)
        finally:
            self._set(running=False, finished_at=time.time())

    def _default_run(self, days: list, progress: Callable[[str], None]) -> str:
        from .. import summarize as sm

        if self._generator is None:
            progress("Loading the model (the first run downloads it, which can take a few minutes)")
            self._generator = sm.load(self.state["model"])
        progress("Writing your summary")
        return sm.summarize(days, generate=self._generator)


class AlarmJob(_Job):
    """Background BLE job for setting, reading, or disabling the strap's haptic alarm."""

    def __init__(self, gate: StrapGate, link_factory: Callable = default_link, demo: bool = False,
                 connect_timeout: float = DEFAULT_CONNECT_TIMEOUT) -> None:
        super().__init__({
            "running": False,
            "action": None,
            "ok": None,
            "enabled": None,
            "alarm_unix_s": None,
            "alarm_time": None,
            "alarm_iso": None,
            "error": None,
            "error_kind": None,
            "updated_at": None,
            "simulated": demo,
        })
        self.gate = gate
        self.link_factory = link_factory
        self.demo = demo
        self.connect_timeout = connect_timeout

    def start(self, action: str, alarm_unix_s: int | None = None) -> bool:
        with self.lock:
            if self.state["running"] or self.gate.acquire("alarm"):
                return False
            self.state.update(running=True, action=action, error=None, error_kind=None)
        threading.Thread(target=self._run, args=(action, alarm_unix_s), daemon=True).start()
        return True

    def _run(self, action: str, alarm_unix_s: int | None) -> None:
        log.info("AlarmJob started (action=%s, demo=%s)", action, self.demo)
        try:
            res = asyncio.run(self._exec(action, alarm_unix_s))
            if not res.get("ok"):
                self._set(ok=False, error=res.get("error") or "Strap rejected the alarm command.", error_kind="error")
            else:
                self._set(
                    ok=True,
                    enabled=res.get("enabled"),
                    alarm_unix_s=res.get("alarm_unix_s"),
                    alarm_time=res.get("alarm_time"),
                    alarm_iso=res.get("alarm_iso"),
                    error=None,
                    error_kind=None,
                )
        except Exception as e:
            kind, msg = describe_error(e)
            log.warning("AlarmJob failed (%s): %s", kind, msg)
            self._set(ok=False, error=msg, error_kind=kind)
        finally:
            self._set(running=False, updated_at=time.time())
            self.gate.release("alarm")

    async def _exec(self, action: str, alarm_unix_s: int | None) -> dict:
        from .. import alarm

        if self.demo:
            await asyncio.sleep(0.25)
            if action == "set" and alarm_unix_s is not None:
                hhmm, iso = alarm.format_alarm_timestamp(alarm_unix_s)
                return {"ok": True, "enabled": True, "alarm_unix_s": alarm_unix_s, "alarm_time": hhmm, "alarm_iso": iso}
            if action == "off":
                return {"ok": True, "enabled": False, "alarm_unix_s": None, "alarm_time": None, "alarm_iso": None}
            snap = self.snapshot()
            return {
                "ok": True,
                "enabled": bool(snap.get("enabled")),
                "alarm_unix_s": snap.get("alarm_unix_s"),
                "alarm_time": snap.get("alarm_time"),
                "alarm_iso": snap.get("alarm_iso"),
            }
        async with _open_link(self.link_factory, self.connect_timeout) as link:
            if action == "set":
                assert alarm_unix_s is not None
                return await alarm.set_alarm_on_link(link, alarm_unix_s)
            if action == "off":
                return await alarm.disable_alarm_on_link(link)
            return await alarm.get_alarm_on_link(link)
