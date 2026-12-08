"""A small local HTTP server for the dashboard. Standard library only; binds to 127.0.0.1 by default."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import mimetypes
import statistics
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..baselines import WINDOW_DAYS, assess, payload, respiratory_rates
from ..fitness import save_workout_label
from ..journal import compute_journal_impacts, load_entries, log_entry
from ..life import build_life_overview, log_period_start
from ..metrics import compute_days, main_sleep_samples
from ..personal_recovery import load_recovery_model, recovery_model_stamp
from ..profile import load_profile, profile_stamp, update_profile
from ..sleep_stages import EPOCH_SECONDS, personal_priors_from_store, stage_night
from ..store import Store
from . import demo

STATIC = Path(__file__).parent / "static"
MAX_DAYS = 400
MAX_JSON_BODY = 64 * 1024


class SyncJob:
    """One strap sync at a time, run in a background thread, with progress the page can poll."""

    def __init__(self, db: str) -> None:
        self.db = db
        self.lock = threading.Lock()
        self.state = {"running": False, "message": None, "error": None, "chunks": 0, "records": 0,
                      "newest": None, "finished_at": None}

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.state)

    def _set(self, **kw) -> None:
        with self.lock:
            self.state.update(kw)

    def start(self) -> bool:
        with self.lock:
            if self.state["running"]:
                return False
            self.state.update(running=True, message="Looking for the strap", error=None, chunks=0, records=0,
                              newest=None, finished_at=None)
        threading.Thread(target=self._run, daemon=True).start()
        return True

    def _run(self) -> None:
        try:
            asyncio.run(self._sync())
        except Exception as e:  # shown on the page; the server keeps running
            self._set(error=str(e) or type(e).__name__, message=None)
        finally:
            self._set(running=False, finished_at=time.time())

    async def _sync(self) -> None:
        from ..ble import StrapLink
        from ..sync import HistorySync

        store = Store(self.db)
        try:
            async with StrapLink() as link:
                self._set(message=f"Connected to {link.name}")
                await link.request(145, b"\x01")

                def progress(chunks: int, records: int, newest: int | None) -> None:
                    self._set(message="Downloading history", chunks=chunks, records=records, newest=newest)

                sync = HistorySync(store, link.send, progress)
                link.listeners.append(sync.feed)
                result = await sync.run()
                self._set(message="Sync complete" if result.complete else "Stopped early; sync again to continue",
                          records=result.records)
        finally:
            store.close()


class App:
    def __init__(self, db: str, demo_mode: bool) -> None:
        self.db = db
        self.demo = demo_mode
        self.sync = SyncJob(db)
        self._cache: dict = {}
        self._cache_lock = threading.Lock()
        self._normals: tuple | None = None  # (key, days) of the last /api/normals

    def normals(self, n: int) -> dict:
        n = max(1, min(MAX_DAYS, n))
        if self.demo:
            return payload(assess(demo.days(n + WINDOW_DAYS))[-n:], demo=True)
        store = Store(self.db)
        try:
            key = (n, store.time_range(), store.last_sync(), store.whoop_import_stamp(), dt.date.today())
            with self._cache_lock:
                cached = self._normals
            if cached and cached[0] == key:
                return payload(cached[1])
            history = compute_days(store, n, lead=WINDOW_DAYS)
            days = assess(history, respiratory_rates(store))[-n:]
            if not any(d["source"] for d in days):
                days = []  # nothing synced or imported yet
            with self._cache_lock:
                self._normals = (key, days)
            return payload(days)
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
            key = (n, rng, last, store.whoop_import_stamp(), recovery_model_stamp(store), dt.date.today())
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

    def recovery_model(self) -> dict:
        if self.demo:
            return {"demo": True, "active": False, "model": "default", "reason": "demo mode"}
        store = Store(self.db)
        try:
            model = load_recovery_model(store)
        finally:
            store.close()
        if model is None:
            return {"demo": False, "active": False, "model": "default", "reason": "not calibrated yet"}
        return {"demo": False, "model": "personal" if model.active else "default", **model.to_dict()}

    def stages(self, date: str) -> dict:
        d = dt.date.fromisoformat(date)
        if self.demo:
            return demo.stages(date)
        tz = dt.datetime.now().astimezone().tzinfo
        start = int(dt.datetime.combine(d - dt.timedelta(days=1), dt.time(12), tz).timestamp())
        end = int(dt.datetime.combine(d, dt.time(18), tz).timestamp())
        store = Store(self.db)
        try:
            window = store.samples(start, end)
            priors = personal_priors_from_store(store)
        finally:
            store.close()
        found = main_sleep_samples(window, d, tz)
        if found is None:
            return _no_stages(date)
        _, _, sleep = found
        result = stage_night(sleep, personal_priors=priors)
        return _no_stages(date) if result is None else result.to_dict(date)

    def profile_get(self) -> dict:
        if self.demo:
            return {"demo": True, **demo.demo_profile().to_dict()}
        store = Store(self.db)
        try:
            return {"demo": False, **load_profile(store).to_dict()}
        finally:
            store.close()

    def profile_update(self, patch: dict) -> dict:
        store = Store(self.db)
        try:
            p = update_profile(store, patch)
            with self._cache_lock:
                self._cache.clear()
                self._normals = None
            return {"demo": False, **p.to_dict()}
        finally:
            store.close()

    def life(self, n: int = 30, date: str | None = None, wake_time: str | None = None) -> dict:
        n = max(7, min(MAX_DAYS, n))
        if date:
            dt.date.fromisoformat(date)  # validate ISO format -> 400 on bad date
        if self.demo:
            return demo.life_overview(n, date=date, wake_time=wake_time)
        store = Store(self.db)
        try:
            return build_life_overview(store, days_count=n, date=date, wake_time=wake_time)
        finally:
            store.close()

    def journal_get(self, n: int = 60) -> dict:
        n = max(1, min(MAX_DAYS, n))
        if self.demo:
            ov = demo.life_overview(n)
            return {"demo": True, **ov["journal"]}
        store = Store(self.db)
        try:
            days = compute_days(store, max(n, 60))
            entries = load_entries(store)
            return {"demo": False, "entries": entries[-180:], "impact": compute_journal_impacts(entries, days)}
        finally:
            store.close()

    def journal_post(self, body: dict) -> dict:
        date = body.get("date") or dt.date.today().isoformat()
        behavior = body.get("behavior") or ""
        if "value" not in body:
            raise ValueError("value (true/false) is required")
        store = Store(self.db)
        try:
            return log_entry(store, str(date), str(behavior), bool(body["value"]), body.get("notes"))
        finally:
            store.close()

    def workout_label_post(self, body: dict) -> dict:
        store = Store(self.db)
        try:
            return save_workout_label(store, str(body.get("workout_id") or ""), str(body.get("label") or ""), body.get("notes"))
        finally:
            store.close()

    def cycle_post(self, body: dict) -> dict:
        start_date = str(body.get("start_date") or "")
        if not start_date:
            raise ValueError("start_date (YYYY-MM-DD) is required")
        store = Store(self.db)
        try:
            return log_period_start(store, start_date, body.get("notes"))
        finally:
            store.close()


def _no_stages(date: str) -> dict:
    return {
        "date": date,
        "available": False,
        "personalized": False,
        "model": None,
        "epoch_seconds": EPOCH_SECONDS,
        "totals_min": None,
        "epochs": [],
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
                if url.path == "/api/normals":
                    return self._json(app.normals(int(q.get("days", ["14"])[0])))
                if url.path == "/api/day":
                    return self._json(app.day(q["date"][0]))
                if url.path == "/api/stages":
                    return self._json(app.stages(q["date"][0]))
                if url.path == "/api/sync":
                    return self._json(app.sync.snapshot())
                if url.path == "/api/recovery-model":
                    return self._json(app.recovery_model())
                if url.path == "/api/profile":
                    return self._json(app.profile_get())
                if url.path == "/api/life":
                    return self._json(app.life(
                        int(q.get("days", ["30"])[0]),
                        date=q.get("date", [None])[0],
                        wake_time=q.get("wake", [None])[0],
                    ))
                if url.path == "/api/journal":
                    return self._json(app.journal_get(int(q.get("days", ["60"])[0])))
                if url.path == "/api/journal/impact":
                    return self._json(app.journal_get(int(q.get("days", ["90"])[0]))["impact"])
                if url.path == "/api/workouts":
                    ov = app.life(int(q.get("days", ["30"])[0]))
                    return self._json({"demo": ov["demo"], "workouts": ov["workouts"]})
                if url.path == "/api/reports":
                    period = q.get("period", ["weekly"])[0]
                    if period not in ("weekly", "monthly"):
                        raise ValueError("period must be 'weekly' or 'monthly'")
                    ov = app.life(60)
                    return self._json({"demo": ov["demo"], **ov["reports"][period]})
                if url.path == "/api/health-monitor":
                    ov = app.life(30)
                    return self._json({"demo": ov["demo"], **ov["health_monitor"]})
                if url.path == "/api/cycle":
                    ov = app.life(60)
                    return self._json({"demo": ov["demo"], **ov["cycle"]})
            except (KeyError, ValueError) as e:
                return self._json({"error": str(e)}, 400)
            self.send_error(404)

        def _read_json_body(self) -> dict:
            length = int(self.headers.get("Content-Length") or "0")
            if length > MAX_JSON_BODY:
                raise ValueError("request body too large")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            return data

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            # Only the page itself may trigger state changes, not some other site the browser has open.
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                return self._json({"error": "cross-origin request refused"}, 403)
            if path == "/api/sync":
                if app.demo:
                    return self._json({"error": "Sync is off in demo mode."}, 409)
                started = app.sync.start()
                return self._json(app.sync.snapshot(), 202 if started else 409)
            if path in ("/api/profile", "/api/journal", "/api/workouts/label", "/api/cycle"):
                if app.demo:
                    return self._json({"error": "Edits are off in demo mode."}, 409)
                try:
                    body = self._read_json_body()
                    if path == "/api/profile":
                        return self._json(app.profile_update(body))
                    if path == "/api/journal":
                        return self._json(app.journal_post(body))
                    if path == "/api/workouts/label":
                        return self._json(app.workout_label_post(body))
                    if path == "/api/cycle":
                        return self._json(app.cycle_post(body))
                except (KeyError, ValueError, json.JSONDecodeError) as e:
                    return self._json({"error": str(e)}, 400)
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
