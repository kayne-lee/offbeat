"""A small local HTTP server for the dashboard. Standard library only; binds to 127.0.0.1 by default."""
from __future__ import annotations

import datetime as dt
import html
import json
import logging
import mimetypes
import queue
import secrets
import statistics
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import __version__
from ..activities import (
    PersonalSportModel,
    SPORT_CATALOG,
    activity_feedback_stamp,
    load_activity_feedback,
    merge_activities,
    restore_activity,
    save_activity_feedback,
)
from ..baselines import WINDOW_DAYS, assess, payload, respiratory_rates
from ..fitness import (
    detect_workouts,
    load_workout_labels,
    normalized_rhr,
    save_workout_label,
    workout_labels_stamp,
)
from ..journal import compute_journal_impacts, journal_stamp, load_entries, log_entry
from ..life import build_life_overview, cycle_logs_stamp, log_period_start
from ..metrics import compute_days, day_minute_series, main_sleep_samples
from ..personal_recovery import load_recovery_model, recovery_model_stamp
from ..profile import load_profile, profile_stamp, update_profile
from ..sleep_stages import EPOCH_SECONDS, personal_priors_from_store, stage_night
from ..store import Store
from ..strava import (
    StravaClient,
    StravaDuplicateError,
    StravaError,
    build_authorize_url,
    default_transport,
    load_strava_uploads,
    strap_workouts,
    strava_status as get_strava_status,
    strava_uploads_stamp,
)
from . import demo
from .jobs import AlarmJob, LiveJob, StatusJob, StrapGate, SummaryJob, SyncJob, default_link  # noqa: F401  (SyncJob: re-export)

log = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "static"
MAX_DAYS = 400
MAX_JSON_BODY = 64 * 1024
API_VERSION = 2
NOT_FOUND_API_MSG = "Endpoint not found. If you updated Offbeat, stop `offbeat web` (Ctrl-C) and start it again."
POST_ROUTES = {
    "/api/sync", "/api/strap/status", "/api/live", "/api/live/stop", "/api/summarize", "/api/import",
    "/api/profile", "/api/journal", "/api/workouts/label", "/api/workouts/feedback", "/api/cycle",
    "/api/alarm",
    "/api/strava/config", "/api/strava/disconnect", "/api/strava/upload", "/api/strava/pull-labels",
}
ML_MISSING = (
    "The written summary needs the ml extra. Stop the dashboard, install with "
    "`pip install 'offbeat[ml]'` (or `uv tool install 'offbeat[ml]'`), and start it again."
)


class App:
    def __init__(self, db: str, demo_mode: bool, link_factory=default_link, summarizer=None,
                 ml_available=None, strava_transport=default_transport) -> None:
        self.db = db
        self.demo = demo_mode
        self.gate = StrapGate()  # one strap operation (sync, status, live) at a time
        self.status = StatusJob(self.gate, link_factory, demo_mode)
        self.sync = SyncJob(db, self.gate, link_factory, on_strap_info=self.status.record)
        self.live = LiveJob(self.gate, link_factory, demo_mode)
        self.alarm = AlarmJob(self.gate, link_factory, demo_mode)
        self.summarizer = SummaryJob(self.days_for_summary, ml_available, summarizer)
        self._strava_transport = strava_transport
        self._strava_states: dict[str, tuple[str, str, float]] = {}
        self._cache: dict = {}
        self._life_cache: dict = {}
        self._cache_lock = threading.Lock()
        self._normals: tuple | None = None  # (key, days) of the last /api/normals

    def _invalidate_life_cache(self) -> None:
        with self._cache_lock:
            self._life_cache.clear()

    def _invalidate_all_caches(self) -> None:
        with self._cache_lock:
            self._cache.clear()
            self._life_cache.clear()
            self._normals = None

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

        out = {"version": __version__, "api_version": API_VERSION, "demo": self.demo,
               "ml_available": self.summarizer.available(), "max_upload": MAX_UPLOAD, "busy": self.gate.holder}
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
            return {"date": date, "minutes": demo.minutes(date), "activities": [], "sport_catalog": list(SPORT_CATALOG)}
        tz = dt.datetime.now().astimezone().tzinfo
        start = int(dt.datetime.combine(d - dt.timedelta(days=1), dt.time(20), tz).timestamp())
        end = int(dt.datetime.combine(d + dt.timedelta(days=1), dt.time(0), tz).timestamp())
        day_start = int(dt.datetime.combine(d, dt.time(0), tz).timestamp())
        store = Store(self.db)
        try:
            store.backfill_imu(day_start, end)
            samples = store.samples(start, end)
            priors = personal_priors_from_store(store)
            day_samples = [s for s in samples if s.t >= day_start]
            activities: list[dict] = []
            if day_samples:
                profile = load_profile(store)
                recent_days = compute_days(store, 14, tz=tz, today=d)
                obs_max = [x.max_hr for x in recent_days if x.max_hr is not None]
                hr_max = profile.max_hr_info(obs_max, today=d)["max_hr"]
                rhrs = [r for x in recent_days if (r := normalized_rhr(x)) is not None]
                rhr_med = statistics.median(rhrs) if rhrs else None
                activities = detect_workouts(
                    day_samples, profile, hr_max, rhr_med, tz=tz,
                    labels=load_workout_labels(store), today=d,
                    personal=PersonalSportModel.from_store(store),
                    feedback=load_activity_feedback(store),
                )
                uploads_map = load_strava_uploads(store)
                for act in activities:
                    up = uploads_map.get(act["id"])
                    act["strava_uploaded"] = up is not None
                    act["strava_activity_id"] = up["strava_activity_id"] if up else None
        finally:
            store.close()
        minutes = day_minute_series(samples, d, tz, personal_priors=priors)
        return {"date": date, "minutes": minutes, "activities": activities, "sport_catalog": list(SPORT_CATALOG)}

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
            self._invalidate_all_caches()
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
            key = (
                n,
                date,
                wake_time,
                dt.date.today(),
                store.time_range(),
                store.last_sync(),
                store.whoop_import_stamp(),
                profile_stamp(store),
                recovery_model_stamp(store),
                journal_stamp(store),
                workout_labels_stamp(store),
                activity_feedback_stamp(store),
                cycle_logs_stamp(store),
                strava_uploads_stamp(store),
            )
            with self._cache_lock:
                hit = self._life_cache.get(key)
            if hit is not None:
                return hit
            ov = build_life_overview(store, days_count=n, date=date, wake_time=wake_time)
            with self._cache_lock:
                if len(self._life_cache) >= 16:
                    self._life_cache.clear()
                self._life_cache[key] = ov
            return ov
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
            res = log_entry(store, str(date), str(behavior), bool(body["value"]), body.get("notes"))
            self._invalidate_life_cache()
            return res
        finally:
            store.close()

    def workout_label_post(self, body: dict) -> dict:
        store = Store(self.db)
        try:
            wid = str(body.get("workout_id") or "")
            label = str(body.get("label") or "")
            saved = save_workout_label(store, wid, label, body.get("notes"))
            save_activity_feedback(
                store, wid, "confirmed", label=saved["label"], notes=saved.get("notes"),
                start_ts=body.get("start_ts"), end_ts=body.get("end_ts"),
                features=body.get("features") if isinstance(body.get("features"), dict) else None,
            )
            self._invalidate_life_cache()
            return saved
        finally:
            store.close()

    def workout_feedback_post(self, body: dict) -> dict:
        action = str(body.get("action") or "").strip().lower()
        store = Store(self.db)
        try:
            if action == "merge":
                ids = body.get("workout_ids") or []
                if not isinstance(ids, list) or len(ids) < 2:
                    raise ValueError("workout_ids must be a list of at least 2 IDs")
                start_ts = int(body["start_ts"])
                end_ts = int(body["end_ts"])
                res = merge_activities(
                    store, [str(x) for x in ids], start_ts=start_ts, end_ts=end_ts,
                    label=body.get("label"), features=body.get("features") if isinstance(body.get("features"), dict) else None,
                )
                self._invalidate_life_cache()
                return res
            wid = str(body.get("workout_id") or "").strip()
            if not wid:
                raise ValueError("workout_id is required")
            if action == "dismiss":
                res = save_activity_feedback(store, wid, "dismissed")
                self._invalidate_life_cache()
                return res
            if action == "restore":
                res = restore_activity(store, wid)
                self._invalidate_life_cache()
                return res
            if action in ("confirm", "relabel"):
                label = str(body.get("label") or "").strip()
                if not label:
                    raise ValueError("label is required")
                save_workout_label(store, wid, label, body.get("notes"))
                res = save_activity_feedback(
                    store, wid, "confirmed", label=label, notes=body.get("notes"),
                    start_ts=body.get("start_ts"), end_ts=body.get("end_ts"),
                    features=body.get("features") if isinstance(body.get("features"), dict) else None,
                )
                self._invalidate_life_cache()
                return res
            raise ValueError("action must be confirm, relabel, dismiss, restore, or merge")
        finally:
            store.close()

    def cycle_post(self, body: dict) -> dict:
        start_date = str(body.get("start_date") or "")
        if not start_date:
            raise ValueError("start_date (YYYY-MM-DD) is required")
        store = Store(self.db)
        try:
            res = log_period_start(store, start_date, body.get("notes"))
            self._invalidate_life_cache()
            return res
        finally:
            store.close()

    def strava_status(self) -> dict:
        if self.demo:
            return {
                "demo": True, "connected": False, "configured": False,
                "client_id": None, "athlete_id": None, "athlete_name": None,
                "scope": None, "expires_at": None, "uploaded_count": 0,
            }
        store = Store(self.db)
        try:
            return {"demo": False, **get_strava_status(store)}
        finally:
            store.close()

    def strava_start_auth(self, body: dict, redirect_uri: str) -> dict:
        cid = str(body.get("client_id") or "").strip()
        csec = str(body.get("client_secret") or "").strip()
        if not cid or not csec:
            raise ValueError("client_id and client_secret are required")
        store = Store(self.db)
        try:
            st = get_strava_status(store)
        finally:
            store.close()
        now = time.time()
        state = secrets.token_urlsafe(24)
        with self._cache_lock:
            self._strava_states = {k: v for k, v in self._strava_states.items() if now - v[2] < 900}
            self._strava_states[state] = (cid, csec, now)
        return {
            "authorize_url": build_authorize_url(cid, redirect_uri, state),
            "redirect_uri": redirect_uri,
            "status": st,
        }

    def strava_complete_auth(self, state: str, code: str, scope: str | None = None) -> dict:
        with self._cache_lock:
            entry = self._strava_states.pop(state, None)
        if not entry or time.time() - entry[2] >= 900:
            raise ValueError("Invalid or expired OAuth state. Try connecting again from Offbeat.")
        cid, csec, _ = entry
        store = Store(self.db)
        try:
            client = StravaClient(store, transport=self._strava_transport)
            return client.exchange_code(cid, csec, code, scope=scope)
        finally:
            store.close()

    def strava_disconnect(self) -> dict:
        store = Store(self.db)
        try:
            client = StravaClient(store, transport=self._strava_transport)
            return client.disconnect()
        finally:
            store.close()

    def strava_upload(self, body: dict) -> dict:
        wid = str(body.get("workout_id") or "").strip()
        if not wid:
            raise ValueError("workout_id is required")
        days = max(7, min(MAX_DAYS, int(body.get("days", 30))))
        force = bool(body.get("force", False))
        store = Store(self.db)
        try:
            workouts = strap_workouts(store, days=days, workout_id=wid)
            target = next((w for w in workouts if w["id"] == wid), None)
            if target is None:
                raise ValueError(f"Strap workout {wid!r} not found.")
            client = StravaClient(store, transport=self._strava_transport)
            res = client.upload_workout(target, force=force)
            self._invalidate_life_cache()
            return res
        finally:
            store.close()

    def strava_pull_labels(self, body: dict) -> dict:
        days = max(1, min(MAX_DAYS, int(body.get("days", 30))))
        min_overlap = float(body.get("min_overlap", 0.5))
        dry_run = bool(body.get("dry_run", False))
        store = Store(self.db)
        try:
            client = StravaClient(store, transport=self._strava_transport)
            res = client.pull_labels(days=days, min_overlap=min_overlap, dry_run=dry_run)
            if not dry_run:
                self._invalidate_life_cache()
            return res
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


def _allowed_hosts(server_address: tuple) -> set[str]:
    """Host header values accepted for this local server (guards against DNS rebinding)."""
    host, port = str(server_address[0]).lower(), int(server_address[1])
    hosts = {"127.0.0.1", "localhost", "[::1]"} if host in ("127.0.0.1", "localhost", "::1", "") else {host}
    allowed = {f"{h}:{port}" for h in hosts}
    if port == 80:
        allowed |= hosts
    return allowed


def _handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "offbeat"

        def log_message(self, format: str, *args) -> None:
            if log.isEnabledFor(logging.DEBUG):
                msg = format % args if args else format
                log.debug("HTTP %s %s", self.address_string(), msg)

        def _security_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")

        def _valid_host(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            return host in _allowed_hosts(self.server.server_address)

        def _write_body(self, body: bytes) -> None:
            try:
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # browser closed the connection or aborted an in-flight request

        def _json(self, obj, status: int = 200) -> None:
            body = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._security_headers()
            self._write_body(body)

        def _text(self, text: str, status: int) -> None:
            body = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._security_headers()
            self._write_body(body)

        def _file(self, path: Path) -> None:
            if not path.is_file():
                self.send_error(404)
                return
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self._security_headers()
            self._write_body(body)

        def do_GET(self) -> None:
            if not self._valid_host():
                return self._json({"error": "forbidden host"}, 403)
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
                if url.path == "/api/info":
                    return self._json(app.info())
                if url.path == "/api/strap":
                    return self._json({"busy": app.gate.holder, "demo": app.demo, "status": app.status.snapshot(),
                                       "live": app.live.snapshot()})
                if url.path == "/api/alarm":
                    return self._json(app.alarm.snapshot())
                if url.path == "/api/summarize":
                    return self._json(app.summarizer.snapshot())
                if url.path == "/api/strava/status":
                    return self._json(app.strava_status())
                if url.path == "/api/strava/callback":
                    return self._strava_callback(q)
                if url.path == "/api/live/events":
                    return self._live_events()
                if url.path == "/api/export":
                    return self._export(q)
            except (KeyError, ValueError) as e:
                return self._json({"error": str(e)}, 400)
            if url.path.startswith("/api/"):
                return self._json({"error": NOT_FOUND_API_MSG, "code": "not_found"}, 404)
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

        def _same_origin(self) -> bool:
            """Only the page itself may change anything, not some other site the browser has open."""
            if not self._valid_host():
                return False
            allowed = _allowed_hosts(self.server.server_address)
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc.lower() not in allowed:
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
            self._security_headers()
            self.end_headers()
            try:
                req.write(self.wfile, app.db)
            except (BrokenPipeError, ConnectionResetError):
                pass  # browser cancelled the download

        def _live_events(self) -> None:
            """Server-Sent Events: the live session's state, then each reading, until it stops."""
            q, state, recent = app.live.subscribe()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self._security_headers()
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
            if not self._valid_host():
                if path == "/api/import":
                    self.close_connection = True
                return self._json({"error": "forbidden host"}, 403)
            if path not in POST_ROUTES:
                if path.startswith("/api/"):
                    return self._json({"error": NOT_FOUND_API_MSG, "code": "not_found"}, 404)
                return self.send_error(404)
            if not self._same_origin():
                if path == "/api/import":
                    self.close_connection = True
                return self._json({"error": "cross-origin request refused"}, 403)
            if path == "/api/import":
                return self._import()
            try:
                body = self._read_json_body()
            except (ValueError, json.JSONDecodeError) as e:
                return self._json({"error": str(e) or "bad JSON body"}, 400)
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
            if path == "/api/alarm":
                from ..alarm import parse_alarm_time_input

                action = str(body.get("action") or "").strip().lower()
                if action not in ("set", "show", "off"):
                    return self._json({"error": "action must be set, show, or off"}, 400)
                alarm_unix_s = None
                if action == "set":
                    try:
                        alarm_unix_s = parse_alarm_time_input(str(body.get("time") or ""))
                    except ValueError as e:
                        return self._json({"error": str(e)}, 400)
                if app.alarm.start(action, alarm_unix_s):
                    return self._json(app.alarm.snapshot(), 202)
                return self._busy(app.alarm.snapshot())
            if path == "/api/summarize":
                if not app.summarizer.available():
                    return self._json({**app.summarizer.snapshot(), "error": ML_MISSING}, 409)
                try:
                    n = max(1, min(MAX_DAYS, int(body.get("days", 14))))
                except (TypeError, ValueError):
                    return self._json({"error": "days must be a number"}, 400)
                started = app.summarizer.start(n)
                return self._json(app.summarizer.snapshot(), 202 if started else 409)
            if path in ("/api/profile", "/api/journal", "/api/workouts/label", "/api/workouts/feedback", "/api/cycle",
                        "/api/strava/config", "/api/strava/disconnect", "/api/strava/upload", "/api/strava/pull-labels"):
                if app.demo:
                    return self._json({"error": "Edits are off in demo mode."}, 409)
                try:
                    if path == "/api/profile":
                        return self._json(app.profile_update(body))
                    if path == "/api/journal":
                        return self._json(app.journal_post(body))
                    if path == "/api/workouts/label":
                        return self._json(app.workout_label_post(body))
                    if path == "/api/workouts/feedback":
                        return self._json(app.workout_feedback_post(body))
                    if path == "/api/cycle":
                        return self._json(app.cycle_post(body))
                    if path == "/api/strava/config":
                        host_hdr = self.headers.get("Host") or f"127.0.0.1:{self.server.server_address[1]}"
                        return self._json(app.strava_start_auth(body, f"http://{host_hdr}/api/strava/callback"))
                    if path == "/api/strava/disconnect":
                        return self._json(app.strava_disconnect())
                    if path == "/api/strava/upload":
                        return self._json(app.strava_upload(body))
                    if path == "/api/strava/pull-labels":
                        return self._json(app.strava_pull_labels(body))
                except StravaDuplicateError as e:
                    return self._json({"error": str(e), "code": e.code, "upload": e.upload}, 409)
                except StravaError as e:
                    return self._json({"error": str(e), "code": e.code}, 502 if (e.status or 0) >= 500 else 400)
                except (KeyError, ValueError) as e:
                    return self._json({"error": str(e)}, 400)

        def _strava_callback(self, q: dict) -> None:
            if app.demo:
                return self._text("Strava is off in demo mode.", 409)
            err = q.get("error", [None])[0]
            state = q.get("state", [None])[0] or ""
            code = q.get("code", [None])[0] or ""
            scope = q.get("scope", [None])[0]
            if err:
                body = f"<!doctype html><html><body><h1>Strava authorization cancelled</h1><p>{html.escape(err)}</p><p><a href='/#data'>Return to Offbeat</a></p></body></html>".encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self._security_headers()
                return self._write_body(body)
            try:
                app.strava_complete_auth(state, code, scope=scope)
            except (StravaError, ValueError) as e:
                body = f"<!doctype html><html><body><h1>Strava connection failed</h1><p>{html.escape(str(e))}</p><p><a href='/#data'>Return to Offbeat</a></p></body></html>".encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self._security_headers()
                return self._write_body(body)
            self.send_response(302)
            self.send_header("Location", "/#data")
            self.send_header("Content-Length", "0")
            self._security_headers()
            self._write_body(b"")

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
                    if store is not None:
                        app._invalidate_all_caches()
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


def serve(db: str, host: str = "127.0.0.1", port: int | None = None, demo_mode: bool = False, open_browser: bool = True) -> None:
    app = App(db, demo_mode)
    if port is not None:
        httpd = ThreadingHTTPServer((host, port), _handler(app))
    else:
        httpd = None
        for candidate in range(8765, 8785):
            try:
                httpd = ThreadingHTTPServer((host, candidate), _handler(app))
                break
            except OSError:
                continue
        if httpd is None:
            httpd = ThreadingHTTPServer((host, 0), _handler(app))
    url = f"http://{host}:{httpd.server_port}/"
    log.info("Dashboard server listening at %s (demo=%s)", url, demo_mode)
    print(f"offbeat dashboard at {url}{'  (demo data)' if demo_mode else ''}  (Ctrl-C to stop)", flush=True)  # seen at once even when piped
    if open_browser:
        threading.Timer(0.4, webbrowser.open, (url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        log.info("Dashboard server shutting down")
        httpd.server_close()
