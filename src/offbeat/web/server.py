"""A small local HTTP server for the dashboard. Standard library only; binds to 127.0.0.1 by default."""
from __future__ import annotations

import asyncio
import datetime as dt
import importlib.metadata
import importlib.util
import inspect
import io
import json
import mimetypes
import os
import queue
import re
import statistics
import tempfile
import threading
import time
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

from ..metrics import compute_days, sleep_consistency, write_daily_csv, write_seconds_csv
from ..store import Store
from . import demo

STATIC = Path(__file__).parent / "static"
MAX_DAYS = 400
MAX_IMPORT_BYTES = 50 * 1024 * 1024  # 50 MiB zip limit
MAX_IMPORT_UNCOMPRESSED_BYTES = 250 * 1024 * 1024  # zip-bomb guard
RANGES = [7, 30, 90, 365]


def _version() -> str:
    try:
        return importlib.metadata.version("offbeat")
    except importlib.metadata.PackageNotFoundError:
        return "0.1.0"


def _check_ml_available() -> bool:
    return (
        importlib.util.find_spec("torch") is not None
        and importlib.util.find_spec("transformers") is not None
    )


def _default_strap_factory(on_pairing: Callable[[], None] | None = None):
    from ..ble import StrapLink

    return StrapLink(on_pairing=on_pairing)


def _open_strap(factory: Callable, on_pairing: Callable[[], None] | None = None):
    """Instantiate a StrapLink (or test double), passing on_pairing only if supported."""
    try:
        sig = inspect.signature(factory)
        if "on_pairing" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        ):
            return factory(on_pairing=on_pairing)
    except (TypeError, ValueError):
        pass
    return factory()


def classify_strap_error(exc: Exception) -> tuple[str, str, bool]:
    """Map strap/BLE exceptions into (error_kind, message, pairing_help)."""
    from ..ble import StrapError, StrapNotFound, StrapNotPaired

    msg = str(exc) or type(exc).__name__
    if isinstance(exc, StrapNotPaired):
        return "not_paired", msg, True
    if isinstance(exc, StrapNotFound):
        return "not_found", msg, True
    if isinstance(exc, StrapError):
        return "strap_error", msg, False
    return "error", msg, False


class StrapCoordinator:
    """Ensures only one strap operation (status, sync, or live) runs at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._operation: str | None = None

    def acquire(self, operation: str) -> bool:
        with self._lock:
            if self._operation is not None:
                return False
            self._operation = operation
            return True

    def release(self, operation: str) -> None:
        with self._lock:
            if self._operation == operation:
                self._operation = None

    def status(self) -> dict:
        with self._lock:
            return {"busy": self._operation is not None, "operation": self._operation}


def _busy_payload(operation: str | None) -> dict:
    label = operation or "another operation"
    return {
        "error": f"Strap is busy ({label} in progress). Wait for it to finish or stop it first.",
        "busy": True,
        "operation": operation,
    }


class SyncJob:
    """One strap sync at a time, run in a background thread, with progress the page can poll."""

    def __init__(
        self,
        db: str,
        strap_factory: Callable | None = None,
        coordinator: StrapCoordinator | None = None,
    ) -> None:
        self.db = db
        self._strap_factory = strap_factory or _default_strap_factory
        self._coordinator = coordinator or StrapCoordinator()
        self.lock = threading.Lock()
        self.state: dict = {
            "running": False,
            "phase": "idle",
            "message": None,
            "error": None,
            "error_kind": None,
            "pairing_help": False,
            "strap_name": None,
            "chunks": 0,
            "records": 0,
            "newest": None,
            "pages_behind": None,
            "unsynced_hours": None,
            "complete": None,
            "started_at": None,
            "finished_at": None,
        }

    def snapshot(self) -> dict:
        with self.lock:
            snap = dict(self.state)
        busy = self._coordinator.status()
        snap["busy"] = busy["busy"]
        snap["operation"] = busy["operation"]
        return snap

    def _set(self, **kw) -> None:
        with self.lock:
            self.state.update(kw)

    def start(self) -> bool:
        if not self._coordinator.acquire("sync"):
            return False
        with self.lock:
            if self.state["running"]:
                self._coordinator.release("sync")
                return False
            self.state.update(
                running=True,
                phase="scanning",
                message="Looking for the strap",
                error=None,
                error_kind=None,
                pairing_help=False,
                strap_name=None,
                chunks=0,
                records=0,
                newest=None,
                pages_behind=None,
                unsynced_hours=None,
                complete=None,
                started_at=time.time(),
                finished_at=None,
            )
        threading.Thread(target=self._run, daemon=True).start()
        return True

    def _on_pairing(self) -> None:
        self._set(
            phase="pairing",
            message="Pairing with the strap — accept the macOS prompt if one appears",
        )

    def _run(self) -> None:
        try:
            asyncio.run(self._sync())
        except Exception as e:  # shown on the page; the server keeps running
            kind, msg, pairing_help = classify_strap_error(e)
            self._set(
                phase="error",
                error=msg,
                error_kind=kind,
                pairing_help=pairing_help,
                message=None,
            )
        finally:
            self._set(running=False, finished_at=time.time())
            self._coordinator.release("sync")

    async def _sync(self) -> None:
        from ..ble import PAGES_PER_HOUR
        from ..sync import HistorySync

        store = Store(self.db)
        try:
            async with _open_strap(self._strap_factory, on_pairing=self._on_pairing) as link:
                self._set(
                    phase="connecting",
                    strap_name=getattr(link, "name", None),
                    message=f"Connected to {link.name}",
                )
                await link.request(145, b"\x01")
                rng = await link.request(34, b"\x00", min_len=78, timeout=1.5)
                pages_behind = ((rng or {}).get("fields") or {}).get("pages_behind")
                if pages_behind is not None:
                    self._set(
                        pages_behind=pages_behind,
                        unsynced_hours=round(pages_behind / PAGES_PER_HOUR, 1),
                    )

                def progress(chunks: int, records: int, newest: int | None) -> None:
                    self._set(
                        phase="syncing",
                        message="Downloading history",
                        chunks=chunks,
                        records=records,
                        newest=newest,
                    )

                sync = HistorySync(store, link.send, progress)
                link.listeners.append(sync.feed)
                result = await sync.run()
                self._set(
                    phase="complete",
                    complete=result.complete,
                    message="Sync complete" if result.complete else "Stopped early; sync again to continue",
                    records=result.records,
                )
        finally:
            store.close()


class StrapStatusTracker:
    """Caches the most recent strap status check and runs on-demand BLE status probes."""

    def __init__(
        self,
        db: str,
        strap_factory: Callable | None = None,
        coordinator: StrapCoordinator | None = None,
    ) -> None:
        self.db = db
        self._strap_factory = strap_factory or _default_strap_factory
        self._coordinator = coordinator or StrapCoordinator()
        self._lock = threading.Lock()
        self._cached: dict = {
            "strap": None,
            "error": None,
            "error_kind": None,
            "pairing_help": False,
            "checked_at": None,
        }

    def passive(self, demo_mode: bool) -> dict:
        busy = self._coordinator.status()
        with self._lock:
            cached = dict(self._cached)
        if demo_mode:
            return {
                "demo": True,
                **busy,
                **cached,
                "db_path": None,
                "db_size_bytes": None,
                "last_sync": time.time() - 2 * 3600,
                "last_sync_chunks": None,
                "last_sync_records": None,
                "range": None,
            }
        db_path = Path(self.db)
        db_size = db_path.stat().st_size if db_path.is_file() else 0
        store = Store(self.db)
        try:
            last = store.last_sync()
            rng = store.time_range()
            actual_path = str(store.path)
        finally:
            store.close()
        return {
            "demo": False,
            **busy,
            **cached,
            "db_path": actual_path,
            "db_size_bytes": db_size,
            "last_sync": last[0] if last else None,
            "last_sync_chunks": last[1] if last else None,
            "last_sync_records": last[2] if last else None,
            "range": rng,
        }

    def check(self) -> tuple[int, dict]:
        if not self._coordinator.acquire("status"):
            busy = self._coordinator.status()
            return 409, _busy_payload(busy["operation"])
        try:
            info = asyncio.run(self._probe())
            with self._lock:
                self._cached = {
                    "strap": info,
                    "error": None,
                    "error_kind": None,
                    "pairing_help": False,
                    "checked_at": time.time(),
                }
        except Exception as e:
            kind, msg, pairing_help = classify_strap_error(e)
            with self._lock:
                self._cached = {
                    "strap": None,
                    "error": msg,
                    "error_kind": kind,
                    "pairing_help": pairing_help,
                    "checked_at": time.time(),
                }
        finally:
            self._coordinator.release("status")
        return 200, self.passive(demo_mode=False)

    async def _probe(self) -> dict:
        from ..ble import read_strap_status

        async with _open_strap(self._strap_factory) as link:
            return await read_strap_status(link)


class LiveJob:
    """Streams live heart rate from the strap to SSE subscribers, one session at a time."""

    def __init__(
        self,
        strap_factory: Callable | None = None,
        coordinator: StrapCoordinator | None = None,
        no_data_timeout: float = 12.0,
        max_seconds: float = 1800.0,
    ) -> None:
        self._strap_factory = strap_factory or _default_strap_factory
        self._coordinator = coordinator or StrapCoordinator()
        self._no_data_timeout = no_data_timeout
        self._max_seconds = max_seconds
        self._lock = threading.Lock()
        self._subscribers: set[queue.Queue] = set()
        self._stop_event = threading.Event()
        self._had_subscriber = False
        self._auto_stop_timer: threading.Timer | None = None
        self.state: dict = {
            "running": False,
            "phase": "idle",
            "message": None,
            "error": None,
            "error_kind": None,
            "pairing_help": False,
            "unsupported_firmware": False,
            "strap_name": None,
            "hr": None,
            "rr": [],
            "last_sample_at": None,
            "samples_count": 0,
            "started_at": None,
            "finished_at": None,
        }

    def snapshot(self) -> dict:
        with self._lock:
            snap = dict(self.state)
        busy = self._coordinator.status()
        snap["busy"] = busy["busy"]
        snap["operation"] = busy["operation"]
        return snap

    def _set(self, **kw) -> dict:
        with self._lock:
            self.state.update(kw)
            snap = dict(self.state)
        busy = self._coordinator.status()
        snap["busy"] = busy["busy"]
        snap["operation"] = busy["operation"]
        return snap

    def _emit(self, event: str, payload: dict) -> None:
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            if q.full():
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
            try:
                q.put_nowait((event, payload))
            except queue.Full:
                pass

    def subscribe(self) -> tuple[queue.Queue, dict]:
        q: queue.Queue = queue.Queue(maxsize=128)
        with self._lock:
            if self._auto_stop_timer is not None:
                self._auto_stop_timer.cancel()
                self._auto_stop_timer = None
            self._subscribers.add(q)
            self._had_subscriber = True
            snap = dict(self.state)
        busy = self._coordinator.status()
        snap["busy"] = busy["busy"]
        snap["operation"] = busy["operation"]
        return q, snap

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            self._subscribers.discard(q)
            remaining = len(self._subscribers)
            running = self.state["running"]
            had_sub = self._had_subscriber
            if remaining == 0 and running and had_sub:
                if self._auto_stop_timer is not None:
                    self._auto_stop_timer.cancel()
                self._auto_stop_timer = threading.Timer(2.5, self._stop_if_unwatched)
                self._auto_stop_timer.daemon = True
                self._auto_stop_timer.start()

    def _stop_if_unwatched(self) -> None:
        with self._lock:
            if len(self._subscribers) == 0 and self.state["running"]:
                self._stop_event.set()

    def start(self) -> tuple[bool, dict]:
        if not self._coordinator.acquire("live"):
            busy = self._coordinator.status()
            return False, _busy_payload(busy["operation"])
        with self._lock:
            if self._auto_stop_timer is not None:
                self._auto_stop_timer.cancel()
                self._auto_stop_timer = None
            self._stop_event.clear()
            self._had_subscriber = False
            self.state.update(
                running=True,
                phase="scanning",
                message="Looking for the strap",
                error=None,
                error_kind=None,
                pairing_help=False,
                unsupported_firmware=False,
                strap_name=None,
                hr=None,
                rr=[],
                last_sample_at=None,
                samples_count=0,
                started_at=time.time(),
                finished_at=None,
            )
            snap = dict(self.state)
        self._emit("status", self.snapshot())
        threading.Thread(target=self._run, daemon=True).start()
        return True, {**snap, **self._coordinator.status()}

    def stop(self) -> dict:
        self._stop_event.set()
        return self.snapshot()

    def _on_pairing(self) -> None:
        snap = self._set(
            phase="pairing",
            message="Pairing with the strap — accept the macOS prompt if one appears",
        )
        self._emit("status", snap)

    def _run(self) -> None:
        try:
            asyncio.run(self._live())
        except Exception as e:
            kind, msg, pairing_help = classify_strap_error(e)
            snap = self._set(
                phase="error",
                error=msg,
                error_kind=kind,
                pairing_help=pairing_help,
                message=None,
            )
            self._emit("error", snap)
        finally:
            with self._lock:
                if self._auto_stop_timer is not None:
                    self._auto_stop_timer.cancel()
                    self._auto_stop_timer = None
                phase = self.state["phase"]
                if phase not in ("error",):
                    self.state["phase"] = "stopped"
                    if self.state["message"] and "Streaming" in self.state["message"]:
                        self.state["message"] = "Live stream stopped"
                self.state["running"] = False
                self.state["finished_at"] = time.time()
            self._coordinator.release("live")
            self._emit("done", self.snapshot())

    async def _live(self) -> None:
        from ..whoop5 import FrameError, decode_frame

        def record_sample(hr: int | None, rr: list[int]) -> None:
            if hr is None:
                return
            now = time.time()
            with self._lock:
                self.state["hr"] = hr
                self.state["rr"] = list(rr)
                self.state["last_sample_at"] = now
                self.state["samples_count"] += 1
            self._emit("hr", {"t": now, "hr": hr, "rr": list(rr)})

        def on_frame(raw: bytes) -> None:
            if len(raw) <= 8 or raw[8] != 40:
                return
            try:
                d = decode_frame(raw)
            except FrameError:
                return
            record_sample(d.get("heart_rate"), list(d.get("rr_ms") or []))

        async with _open_strap(self._strap_factory, on_pairing=self._on_pairing) as link:
            link.listeners.append(on_frame)
            link.hr_listeners.append(record_sample)
            used_std = await link.subscribe_standard_hr()
            if not used_std:
                try:
                    await link.send(3, b"\x01")  # TOGGLE_REALTIME_HR on
                except Exception as e:
                    snap = self._set(
                        phase="error",
                        unsupported_firmware=True,
                        error_kind="unsupported_firmware",
                        error=f"Strap does not support live heart rate streaming ({e}).",
                        message=None,
                    )
                    self._emit("error", snap)
                    return

            snap = self._set(
                phase="streaming",
                strap_name=getattr(link, "name", None),
                message=f"Streaming from {link.name}",
            )
            self._emit("status", snap)

            start_mono = time.monotonic()
            try:
                while not self._stop_event.is_set():
                    elapsed = time.monotonic() - start_mono
                    if elapsed >= self._max_seconds:
                        break
                    with self._lock:
                        count = self.state["samples_count"]
                    if count == 0 and elapsed >= self._no_data_timeout:
                        snap = self._set(
                            phase="error",
                            unsupported_firmware=True,
                            error_kind="unsupported_firmware",
                            error=(
                                f"Connected to {link.name}, but no live heart rate arrived. "
                                "Your strap firmware may not support live streaming, or the strap isn't on your wrist."
                            ),
                            message=None,
                        )
                        self._emit("error", snap)
                        break
                    await asyncio.sleep(0.1)
            finally:
                if not used_std:
                    try:
                        await link.send(3, b"\x00")
                    except Exception:
                        pass


class SummarizeJob:
    """Runs the local Hugging Face written summary in a background thread."""

    def __init__(
        self,
        db: str,
        demo_mode: bool,
        ml_available: bool | None = None,
        summarizer: Callable[..., str] | None = None,
    ) -> None:
        self.db = db
        self.demo = demo_mode
        self._ml_available = ml_available
        self._summarizer = summarizer
        self._lock = threading.Lock()
        from ..summarize import DEFAULT_MODEL

        self.state: dict = {
            "running": False,
            "phase": "idle",
            "message": None,
            "error": None,
            "model": DEFAULT_MODEL,
            "days": 14,
            "text": None,
            "started_at": None,
            "finished_at": None,
        }

    def is_ml_available(self) -> bool:
        if self._ml_available is not None:
            return self._ml_available
        return _check_ml_available()

    def snapshot(self) -> dict:
        with self._lock:
            snap = dict(self.state)
        snap["ml_available"] = self.is_ml_available()
        return snap

    def _set(self, **kw) -> None:
        with self._lock:
            self.state.update(kw)

    def start(self, days: int = 14, model: str | None = None) -> tuple[bool, dict]:
        from ..summarize import DEFAULT_MODEL

        if not self.is_ml_available():
            return False, {
                **self.snapshot(),
                "error": "Written summary requires the ml extra: uv sync --extra ml",
            }
        chosen_model = (model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
        chosen_days = max(1, min(MAX_DAYS, days))
        with self._lock:
            if self.state["running"]:
                return False, dict(self.state, ml_available=True)
            self.state.update(
                running=True,
                phase="loading",
                message=f"Loading local model ({chosen_model})…",
                error=None,
                model=chosen_model,
                days=chosen_days,
                text=None,
                started_at=time.time(),
                finished_at=None,
            )
            snap = dict(self.state, ml_available=True)
        threading.Thread(target=self._run, args=(chosen_days, chosen_model), daemon=True).start()
        return True, snap

    def _run(self, days_n: int, model: str) -> None:
        try:
            if self.demo:
                day_rows = demo.days(days_n)
            else:
                store = Store(self.db)
                try:
                    day_rows = compute_days(store, days_n)
                finally:
                    store.close()
            if not any(d.source for d in day_rows):
                raise RuntimeError("No synced or imported days to summarize yet.")
            self._set(phase="generating", message="Writing summary on this Mac…")
            if self._summarizer is not None:
                text = self._summarizer(day_rows, model=model)
            else:
                from ..summarize import summarize

                text = summarize(day_rows, model=model)
            self._set(phase="done", message="Summary ready", text=text)
        except BaseException as e:
            self._set(phase="error", error=str(e) or type(e).__name__, message=None)
        finally:
            self._set(running=False, finished_at=time.time())


def _extract_upload_bytes(content_type: str, body: bytes) -> bytes:
    """Support either a raw zip body or a multipart/form-data upload using stdlib only."""
    if "multipart/form-data" not in content_type.lower():
        return body
    m = re.search(r'boundary=(?:"([^"]+)"|([^;\s]+))', content_type, re.IGNORECASE)
    if not m:
        raise ValueError("Missing multipart boundary.")
    boundary = (m.group(1) or m.group(2)).encode("latin1")
    delimiter = b"--" + boundary
    for part in body.split(delimiter):
        if not part or part in (b"--", b"--\r\n", b"\r\n"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        header_end = part.find(b"\r\n\r\n")
        if header_end == -1:
            continue
        headers_raw = part[:header_end].decode("latin1", errors="replace")
        payload = part[header_end + 4:]
        if payload.endswith(b"\r\n"):
            payload = payload[:-2]
        if "filename=" in headers_raw or 'name="file"' in headers_raw:
            return payload
    raise ValueError("No uploaded file found in request.")


class App:
    def __init__(
        self,
        db: str,
        demo_mode: bool = False,
        *,
        strap_factory: Callable | None = None,
        ml_available: bool | None = None,
        summarizer: Callable[..., str] | None = None,
        max_import_bytes: int = MAX_IMPORT_BYTES,
        live_no_data_timeout: float = 12.0,
    ) -> None:
        self.db = db
        self.demo = demo_mode
        self.max_import_bytes = max_import_bytes
        self.coordinator = StrapCoordinator()
        self.strap_factory = strap_factory or _default_strap_factory
        self.sync = SyncJob(db, strap_factory=self.strap_factory, coordinator=self.coordinator)
        self.strap_status = StrapStatusTracker(db, strap_factory=self.strap_factory, coordinator=self.coordinator)
        self.live = LiveJob(
            strap_factory=self.strap_factory,
            coordinator=self.coordinator,
            no_data_timeout=live_no_data_timeout,
        )
        self.summarize = SummarizeJob(db, demo_mode, ml_available=ml_available, summarizer=summarizer)
        self._cache: dict = {}
        self._cache_lock = threading.Lock()

    def invalidate_cache(self) -> None:
        with self._cache_lock:
            self._cache.clear()

    def summary(self, n: int) -> dict:
        n = max(1, min(MAX_DAYS, n))
        ver = _version()
        ml = self.summarize.is_ml_available()
        if self.demo:
            rows = [d.row() for d in demo.days(n)]
            return {
                "demo": True,
                "db": None,
                "db_size_bytes": None,
                "version": ver,
                "ml_available": ml,
                "last_sync": time.time() - 2 * 3600,
                "range": None,
                "days": rows,
                "baseline": _baseline(rows),
                "sleep_consistency": sleep_consistency(rows),
            }
        db_path = Path(self.db)
        db_size = db_path.stat().st_size if db_path.is_file() else 0
        store = Store(self.db)
        try:
            rng = store.time_range()
            last = store.last_sync()
            key = (n, rng, last, store.whoop_import_stamp(), dt.date.today())
            with self._cache_lock:
                rows = self._cache.get(key)
            if rows is None:
                rows = [d.row() for d in compute_days(store, n)]
                if not any(r["source"] for r in rows):
                    rows = []  # nothing synced or imported yet
                with self._cache_lock:
                    self._cache = {key: rows}
            return {
                "demo": False,
                "db": str(store.path),
                "db_size_bytes": db_size,
                "version": ver,
                "ml_available": ml,
                "last_sync": last[0] if last else None,
                "range": rng,
                "days": rows,
                "baseline": _baseline(rows),
                "sleep_consistency": sleep_consistency(rows),
            }
        finally:
            store.close()

    def day(self, date: str) -> dict:
        d = dt.date.fromisoformat(date)
        if self.demo:
            return {"date": date, "minutes": demo.minutes(date)}
        tz = dt.datetime.now().astimezone().tzinfo
        start = int(dt.datetime.combine(d - dt.timedelta(days=1), dt.time(20), tz).timestamp())
        end = int(dt.datetime.combine(d + dt.timedelta(days=1), dt.time(0), tz).timestamp())
        store = Store(self.db)
        try:
            samples = store.samples(start, end)
        finally:
            store.close()
        buckets: dict[int, list] = {}
        for s in samples:
            buckets.setdefault(s.t // 60 * 60, []).append(s)
        minutes = []
        for t in sorted(buckets):
            group = buckets[t]
            hrs = [s.hr for s in group if s.hr]
            sleep = sum(1 for s in group if s.state == "SLEEP") > len(group) / 2
            minutes.append({
                "t": t,
                "hr": round(statistics.mean(hrs)) if hrs else None,
                "state": "SLEEP" if sleep else "WAKE",
            })
        return {"date": date, "minutes": minutes}

    def export_daily_csv(self, n: int) -> str:
        n = max(1, min(MAX_DAYS, n))
        buf = io.StringIO()
        if self.demo:
            write_daily_csv(demo.days(n), buf)
            return buf.getvalue()
        store = Store(self.db)
        try:
            days = compute_days(store, n)
        finally:
            store.close()
        write_daily_csv(days, buf)
        return buf.getvalue()

    def export_seconds_csv(self, n: int) -> str:
        n = max(1, min(MAX_DAYS, n))
        buf = io.StringIO()
        if self.demo:
            write_seconds_csv([], buf)
            return buf.getvalue()
        start = int(time.time()) - n * 86400
        store = Store(self.db)
        try:
            samples = store.samples(start, int(time.time()) + 86400)
        finally:
            store.close()
        write_seconds_csv(samples, buf)
        return buf.getvalue()

    def import_zip_bytes(self, raw: bytes) -> tuple[int, dict]:
        from ..whoop_export import ExportError, FILES, import_export

        if not raw:
            return 400, {"error": "No file uploaded."}
        if len(raw) > self.max_import_bytes:
            mb = max(1, self.max_import_bytes // (1024 * 1024))
            return 413, {"error": f"File is too large (limit is {mb} MB)."}

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
                tmp.write(raw)
                tmp_path = Path(tmp.name)

            if not zipfile.is_zipfile(tmp_path):
                return 400, {"error": "This file is not a valid .zip archive."}

            with zipfile.ZipFile(tmp_path) as z:
                infos = z.infolist()
                total_uncompressed = sum(max(0, info.file_size) for info in infos)
                if total_uncompressed > MAX_IMPORT_UNCOMPRESSED_BYTES:
                    return 400, {"error": "Archive contents are too large to import safely."}
                names = {Path(info.filename).name for info in infos if not info.is_dir()}
                if "physiological_cycles.csv" not in names:
                    return 400, {
                        "error": "This zip has no physiological_cycles.csv, so it doesn't look like a WHOOP data export."
                    }
                for info in infos:
                    if Path(info.filename).name in FILES and info.file_size > MAX_IMPORT_UNCOMPRESSED_BYTES:
                        return 400, {"error": "CSV file inside archive is too large to import safely."}

            store = Store(self.db)
            try:
                result = import_export(store, tmp_path)
            except (ExportError, OSError, UnicodeDecodeError, zipfile.BadZipFile) as e:
                return 400, {"error": str(e)}
            finally:
                store.close()

            self.invalidate_cache()
            return 200, {
                "ok": True,
                "counts": result.counts,
                "first": result.first,
                "last": result.last,
            }
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def settings(self) -> dict:
        from ..summarize import DEFAULT_MODEL

        status = self.strap_status.passive(self.demo)
        return {
            "version": _version(),
            "demo": self.demo,
            "db_path": status["db_path"],
            "db_size_bytes": status["db_size_bytes"],
            "ml_available": self.summarize.is_ml_available(),
            "default_model": DEFAULT_MODEL,
            "ranges": RANGES,
        }


def _baseline(rows: list[dict]) -> dict:
    out = {}
    for k in ("hrv_ms", "resting_hr", "asleep_h", "strain", "recovery"):
        vals = [r[k] for r in rows if r.get(k) is not None]
        out[k] = round(statistics.mean(vals), 1) if vals else None
    return out


def _handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "offbeat"

        def log_message(self, *args) -> None:  # keep the terminal quiet
            pass

        def _json(self, obj, status: int = 200) -> None:
            body = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _text(self, text: str, status: int, content_type: str = "text/plain; charset=utf-8",
                  filename: str | None = None) -> None:
            body = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path) -> None:
            if not path.is_file():
                self.send_error(404)
                return
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_body(self, max_bytes: int) -> tuple[bytes | None, int | None, str | None]:
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                return b"", None, None
            try:
                length = int(raw_len)
            except ValueError:
                return None, 400, "Invalid Content-Length header."
            if length < 0:
                return None, 400, "Invalid Content-Length header."
            if length > max_bytes:
                mb = max(1, max_bytes // (1024 * 1024))
                return None, 413, f"Request body is too large (limit is {mb} MB)."
            data = self.rfile.read(length)
            if len(data) > max_bytes:
                mb = max(1, max_bytes // (1024 * 1024))
                return None, 413, f"Request body is too large (limit is {mb} MB)."
            return data, None, None

        def _stream_live(self) -> None:
            q, initial = app.live.subscribe()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()

                def write_event(event: str, data: dict) -> None:
                    msg = f"event: {event}\ndata: {json.dumps(data)}\n\n".encode("utf-8")
                    self.wfile.write(msg)
                    self.wfile.flush()

                write_event("status", initial)
                if initial.get("hr") is not None:
                    write_event("hr", {
                        "t": initial.get("last_sample_at") or time.time(),
                        "hr": initial["hr"],
                        "rr": initial.get("rr") or [],
                    })
                if not initial["running"]:
                    write_event("done", initial)
                    return

                idle_ticks = 0
                while True:
                    try:
                        event, payload = q.get(timeout=1.0)
                    except queue.Empty:
                        if not app.live.snapshot()["running"]:
                            write_event("done", app.live.snapshot())
                            break
                        idle_ticks += 1
                        if idle_ticks >= 10:
                            idle_ticks = 0
                            self.wfile.write(b": ping\n\n")
                            self.wfile.flush()
                        continue
                    idle_ticks = 0
                    write_event(event, payload)
                    if event == "done":
                        break
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                app.live.unsubscribe(q)

        def do_GET(self) -> None:
            url = urlparse(self.path)
            q = parse_qs(url.query)
            try:
                if url.path == "/":
                    if not (STATIC / "index.html").is_file():
                        return self._text(
                            "The dashboard hasn't been built. Run: cd frontend && npm install && npm run build", 503
                        )
                    return self._file(STATIC / "index.html")
                if url.path.startswith("/static/"):
                    target = (STATIC / url.path[len("/static/"):]).resolve()
                    if STATIC.resolve() not in target.parents:
                        return self.send_error(404)
                    return self._file(target)
                if url.path == "/api/summary":
                    return self._json(app.summary(int(q.get("days", ["14"])[0])))
                if url.path == "/api/day":
                    return self._json(app.day(q["date"][0]))
                if url.path == "/api/sync":
                    return self._json(app.sync.snapshot())
                if url.path == "/api/strap/status":
                    return self._json(app.strap_status.passive(app.demo))
                if url.path == "/api/live":
                    return self._json(app.live.snapshot())
                if url.path == "/api/live/stream":
                    return self._stream_live()
                if url.path == "/api/summarize":
                    return self._json(app.summarize.snapshot())
                if url.path == "/api/settings":
                    return self._json(app.settings())
                if url.path == "/api/export/daily.csv":
                    days_n = int(q.get("days", ["30"])[0])
                    return self._text(
                        app.export_daily_csv(days_n),
                        200,
                        content_type="text/csv; charset=utf-8",
                        filename="daily.csv",
                    )
                if url.path == "/api/export/seconds.csv":
                    days_n = int(q.get("days", ["30"])[0])
                    return self._text(
                        app.export_seconds_csv(days_n),
                        200,
                        content_type="text/csv; charset=utf-8",
                        filename="seconds.csv",
                    )
            except (KeyError, ValueError) as e:
                return self._json({"error": str(e)}, 400)
            self.send_error(404)

        def do_POST(self) -> None:
            # Only the page itself may trigger state-changing requests, not some other site open in the browser.
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                return self._json({"error": "cross-origin request refused"}, 403)

            path = urlparse(self.path).path

            if path == "/api/sync":
                if app.demo:
                    return self._json({"error": "Sync is off in demo mode."}, 409)
                busy = app.coordinator.status()
                if busy["busy"] and busy["operation"] != "sync":
                    return self._json(_busy_payload(busy["operation"]), 409)
                started = app.sync.start()
                return self._json(app.sync.snapshot(), 202 if started else 409)

            if path == "/api/strap/status":
                if app.demo:
                    return self._json({"error": "Strap status check is off in demo mode."}, 409)
                status_code, payload = app.strap_status.check()
                return self._json(payload, status_code)

            if path == "/api/import":
                if app.demo:
                    return self._json({"error": "Import is off in demo mode."}, 409)
                raw, err_status, err_msg = self._read_body(app.max_import_bytes)
                if err_status is not None or raw is None:
                    return self._json({"error": err_msg or "Invalid upload."}, err_status or 400)
                ctype = self.headers.get("Content-Type") or ""
                try:
                    zip_bytes = _extract_upload_bytes(ctype, raw)
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
                status_code, payload = app.import_zip_bytes(zip_bytes)
                return self._json(payload, status_code)

            if path == "/api/live/start":
                if app.demo:
                    return self._json({"error": "Live heart rate is off in demo mode."}, 409)
                started, payload = app.live.start()
                return self._json(payload, 202 if started else 409)

            if path == "/api/live/stop":
                if app.demo:
                    return self._json({"error": "Live heart rate is off in demo mode."}, 409)
                return self._json(app.live.stop(), 200)

            if path == "/api/summarize":
                raw, err_status, err_msg = self._read_body(16 * 1024)
                if err_status is not None:
                    return self._json({"error": err_msg}, err_status)
                params: dict = {}
                if raw:
                    try:
                        params = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        return self._json({"error": "Invalid JSON body."}, 400)
                    if not isinstance(params, dict):
                        return self._json({"error": "Expected a JSON object."}, 400)
                try:
                    days_n = int(params.get("days", 14))
                except (TypeError, ValueError):
                    return self._json({"error": "Invalid days value."}, 400)
                model = params.get("model")
                if model is not None and (not isinstance(model, str) or len(model) > 200):
                    return self._json({"error": "Invalid model name."}, 400)
                started, payload = app.summarize.start(days=days_n, model=model)
                return self._json(payload, 202 if started else 409)

            return self.send_error(404)

    return Handler


def serve(db: str, host: str = "127.0.0.1", port: int = 8765, demo_mode: bool = False, open_browser: bool = True) -> None:
    app = App(db, demo_mode)
    httpd = ThreadingHTTPServer((host, port), _handler(app))
    url = f"http://{host}:{httpd.server_port}/"
    print(f"offbeat dashboard at {url}{'  (demo data)' if demo_mode else ''}  — Ctrl-C to stop")
    if open_browser:
        threading.Timer(0.4, webbrowser.open, (url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
