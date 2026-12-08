"""A small local HTTP server for the dashboard. Standard library only; binds to 127.0.0.1 by default."""
from __future__ import annotations

import datetime as dt
import json
import mimetypes
import queue
import statistics
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import __version__
from ..metrics import compute_days
from ..store import Store
from . import demo
from .jobs import LiveJob, StatusJob, StrapGate, SummaryJob, SyncJob, default_link  # noqa: F401  (SyncJob: re-export)

STATIC = Path(__file__).parent / "static"
MAX_DAYS = 400
POST_ROUTES = {"/api/sync", "/api/strap/status", "/api/live", "/api/live/stop", "/api/summarize", "/api/import"}
ML_MISSING = "The written summary needs the ml extra. Stop the dashboard, run: uv sync --extra ml, and start it again."


class App:
    def __init__(self, db: str, demo_mode: bool, link_factory=default_link, summarizer=None,
                 ml_available=None) -> None:
        self.db = db
        self.demo = demo_mode
        self.gate = StrapGate()  # one strap operation (sync, status, live) at a time
        self.sync = SyncJob(db, self.gate, link_factory)
        self.status = StatusJob(self.gate, link_factory, demo_mode)
        self.live = LiveJob(self.gate, link_factory, demo_mode)
        self.summarizer = SummaryJob(self.days_for_summary, ml_available, summarizer)
        self._cache: dict = {}
        self._cache_lock = threading.Lock()

    def days_for_summary(self, n: int) -> list:
        if self.demo:
            return demo.days(n)
        store = Store(self.db)
        try:
            return compute_days(store, n)
        finally:
            store.close()

    def info(self) -> dict:
        from .upload import MAX_UPLOAD

        out = {"version": __version__, "demo": self.demo, "ml_available": self.summarizer.available(),
               "max_upload": MAX_UPLOAD, "busy": self.gate.holder}
        if self.demo:  # nothing about the real database in demo mode
            return {**out, "db": None, "db_bytes": None, "last_sync": time.time() - 2 * 3600,
                    "last_sync_records": 48211, "range": None, "imported_days": 0}
        from ..ops import database_info

        store = Store(self.db)
        try:
            return {**out, **database_info(store)}
        finally:
            store.close()

    def summary(self, n: int) -> dict:
        n = max(1, min(MAX_DAYS, n))
        if self.demo:
            rows = [d.row() for d in demo.days(n)]
            return {"demo": True, "db": None, "last_sync": time.time() - 2 * 3600, "range": None, "days": rows,
                    "baseline": _baseline(rows)}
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
            return {"demo": False, "db": str(store.path), "last_sync": last[0] if last else None, "range": rng,
                    "days": rows, "baseline": _baseline(rows)}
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
            minutes.append({"t": t, "hr": round(statistics.mean(hrs)) if hrs else None,
                            "state": "SLEEP" if sleep else "WAKE"})
        return {"date": date, "minutes": minutes}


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

        def _text(self, text: str, status: int) -> None:
            body = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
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

        def do_GET(self) -> None:
            url = urlparse(self.path)
            q = parse_qs(url.query)
            try:
                if url.path == "/":
                    if not (STATIC / "index.html").is_file():
                        return self._text("The dashboard hasn't been built. Run: cd frontend && npm install && npm run build", 503)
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
                if url.path == "/api/info":
                    return self._json(app.info())
                if url.path == "/api/strap":
                    return self._json({"busy": app.gate.holder, "demo": app.demo, "status": app.status.snapshot(),
                                       "live": app.live.snapshot()})
                if url.path == "/api/summarize":
                    return self._json(app.summarizer.snapshot())
                if url.path == "/api/live/events":
                    return self._live_events()
                if url.path == "/api/export":
                    return self._export(q)
            except (KeyError, ValueError) as e:
                return self._json({"error": str(e)}, 400)
            self.send_error(404)

        def _same_origin(self) -> bool:
            """Only the page itself may change anything, not some other site the browser has open."""
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                return False
            return self.headers.get("Sec-Fetch-Site") not in ("cross-site", "same-site")

        def _busy(self, extra: dict | None = None):
            holder = app.gate.holder
            return self._json({**(extra or {}), "error": app.gate.busy_message(holder) if holder else "Already running.",
                               "busy": holder}, 409)

        def _export(self, q: dict) -> None:
            from .export import ExportRequest

            req = ExportRequest.parse(q, demo_mode=app.demo)
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{req.filename}"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            req.write(self.wfile, app.db)

        def _live_events(self) -> None:
            """Server-Sent Events: the live session's state, then each reading, until it stops."""
            q, state, recent = app.live.subscribe()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

                def send(event: dict) -> None:
                    self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                    self.wfile.flush()

                self.wfile.write(b"retry: 3000\n\n")
                send({"type": "state", **state})
                for r in recent:
                    send({"type": "hr", **r})
                running = state["running"]
                while running:
                    try:
                        event = q.get(timeout=10)
                    except queue.Empty:
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
                        continue
                    send(event)
                    if event["type"] == "state" and not event["running"]:
                        running = False
            except (BrokenPipeError, ConnectionResetError):
                pass  # the page went away
            finally:
                app.live.unsubscribe(q)

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if path not in POST_ROUTES:
                return self.send_error(404)
            if not self._same_origin():
                if path == "/api/import":
                    self.close_connection = True
                return self._json({"error": "cross-origin request refused"}, 403)
            if path == "/api/import":
                return self._import()
            if self.headers.get("Content-Length") not in (None, "0"):  # small JSON bodies only
                try:
                    n = max(0, min(int(self.headers["Content-Length"]), 4096))
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return self._json({"error": "bad JSON body"}, 400)
            else:
                body = {}
            if path == "/api/sync":
                if app.demo:
                    return self._json({"error": "Sync is off in demo mode.", "demo": True}, 409)
                if app.sync.start():
                    return self._json(app.sync.snapshot(), 202)
                return self._busy(app.sync.snapshot()) if app.gate.holder != "sync" else self._json(app.sync.snapshot(), 409)
            if path == "/api/strap/status":
                return self._json(app.status.snapshot(), 202) if app.status.start() else self._busy(app.status.snapshot())
            if path == "/api/live":
                return self._json(app.live.snapshot(), 202) if app.live.start() else self._busy(app.live.snapshot())
            if path == "/api/live/stop":
                app.live.stop()
                return self._json(app.live.snapshot())
            if path == "/api/summarize":
                if not app.summarizer.available():
                    return self._json({**app.summarizer.snapshot(), "error": ML_MISSING}, 409)
                try:
                    n = max(1, min(MAX_DAYS, int(body.get("days", 14))))
                except (TypeError, ValueError):
                    return self._json({"error": "days must be a number"}, 400)
                started = app.summarizer.start(n)
                return self._json(app.summarizer.snapshot(), 202 if started else 409)

        def _import(self) -> None:
            from .upload import UploadError, check_request, import_upload, receive

            try:
                n = check_request(self.headers.get("Content-Length"), self.headers.get("Content-Type"),
                                  self.headers.get("X-Filename"))
            except UploadError as e:
                self.close_connection = True  # don't read a body we refused
                return self._json({"error": str(e)}, e.status)
            path = None
            try:
                path = receive(self.rfile, n)
                store = None if app.demo else Store(app.db)
                try:
                    result = import_upload(path, store)
                finally:
                    if store:
                        store.close()
            except UploadError as e:
                return self._json({"error": str(e)}, e.status)
            finally:
                if path:
                    path.unlink(missing_ok=True)
            self._json({**result, "demo": app.demo})

    return Handler


def serve(db: str, host: str = "127.0.0.1", port: int = 8765, demo_mode: bool = False, open_browser: bool = True) -> None:
    app = App(db, demo_mode)
    httpd = ThreadingHTTPServer((host, port), _handler(app))
    url = f"http://{host}:{httpd.server_port}/"
    print(f"offbeat dashboard at {url}{'  (demo data)' if demo_mode else ''}  — Ctrl-C to stop", flush=True)  # seen at once even when piped
    if open_browser:
        threading.Timer(0.4, webbrowser.open, (url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
