"""Opt-in, local-first Strava integration (OAuth2 loopback, TCX upload, and label sync).

Pure Python stdlib only. User's own Strava API credentials and OAuth tokens are stored
exclusively in local SQLite (`strava_auth`) and never logged or exported.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import secrets
import sqlite3
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable

from .activities import PersonalSportModel, load_activity_feedback, save_activity_feedback
from .fitness import detect_workouts, load_workout_labels, normalized_rhr, save_workout_label
from .metrics import compute_days
from .profile import load_profile
from .store import Store
from .tcx import build_tcx, map_offbeat_to_strava_sport, map_strava_to_offbeat_sport

STRAVA_AUTHORIZE_URL = "https://www.strava.com/oauth/authorize"
STRAVA_TOKEN_URL = "https://www.strava.com/oauth/token"
STRAVA_API_BASE = "https://www.strava.com/api/v3"
STRAVA_DEAUTH_URL = "https://www.strava.com/oauth/deauthorize"
DEFAULT_SCOPES = "activity:write,activity:read_all"
TOKEN_REFRESH_MARGIN_S = 300

Transport = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, bytes]]


class StravaError(RuntimeError):
    def __init__(self, message: str, *, code: str = "strava_error", status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class StravaAuthError(StravaError):
    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message, code="strava_auth_error", status=status)


class StravaNotConnectedError(StravaError):
    def __init__(self, message: str = "Strava is not connected. Run `offbeat strava auth` first.") -> None:
        super().__init__(message, code="strava_not_connected")


class StravaDuplicateError(StravaError):
    def __init__(self, workout_id: str, upload: dict[str, Any]) -> None:
        super().__init__(f"Workout {workout_id} was already uploaded to Strava.", code="strava_duplicate")
        self.workout_id = workout_id
        self.upload = upload


# --- SQLite persistence -----------------------------------------------------------------------------------------

def _no_table(err: sqlite3.OperationalError) -> bool:
    return "no such table" in str(err).lower()


def load_strava_auth(store: Store) -> dict[str, Any] | None:
    try:
        row = store.db.execute(
            "SELECT client_id, client_secret, access_token, refresh_token, expires_at, scope, athlete_id, athlete_name, updated_at "
            "FROM strava_auth WHERE id = 1"
        ).fetchone()
    except sqlite3.OperationalError as e:
        if _no_table(e):
            return None
        raise
    if not row:
        return None
    return {
        "client_id": row[0],
        "client_secret": row[1],
        "access_token": row[2],
        "refresh_token": row[3],
        "expires_at": row[4],
        "scope": row[5],
        "athlete_id": row[6],
        "athlete_name": row[7],
        "updated_at": row[8],
    }


def save_strava_auth(
    store: Store,
    *,
    client_id: str,
    client_secret: str,
    access_token: str | None = None,
    refresh_token: str | None = None,
    expires_at: int | None = None,
    scope: str | None = None,
    athlete_id: int | None = None,
    athlete_name: str | None = None,
) -> None:
    cid = client_id.strip()
    csec = client_secret.strip()
    if not cid or not csec:
        raise ValueError("client_id and client_secret are required")
    with store.db:
        store.db.execute(
            "INSERT OR REPLACE INTO strava_auth "
            "(id, client_id, client_secret, access_token, refresh_token, expires_at, scope, athlete_id, athlete_name, updated_at) "
            "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (cid, csec, access_token, refresh_token, expires_at, scope, athlete_id, athlete_name, time.time()),
        )


def clear_strava_auth(store: Store) -> bool:
    try:
        with store.db:
            cur = store.db.execute("DELETE FROM strava_auth WHERE id = 1")
            return cur.rowcount > 0
    except sqlite3.OperationalError as e:
        if _no_table(e):
            return False
        raise


def load_strava_uploads(store: Store) -> dict[str, dict[str, Any]]:
    try:
        rows = store.db.execute(
            "SELECT workout_id, strava_upload_id, strava_activity_id, sport, uploaded_at, status FROM strava_uploads"
        ).fetchall()
    except sqlite3.OperationalError as e:
        if _no_table(e):
            return {}
        raise
    return {
        wid: {
            "workout_id": wid,
            "strava_upload_id": uid,
            "strava_activity_id": aid,
            "sport": sport,
            "uploaded_at": ts,
            "status": st,
        }
        for wid, uid, aid, sport, ts, st in rows
    }


def strava_uploads_stamp(store: Store) -> tuple[int, float | None]:
    try:
        return store.db.execute("SELECT COUNT(*), MAX(uploaded_at) FROM strava_uploads").fetchone()
    except sqlite3.OperationalError as e:
        if _no_table(e):
            return (0, None)
        raise


def record_strava_upload(
    store: Store,
    workout_id: str,
    *,
    strava_upload_id: str | None,
    strava_activity_id: int | None,
    sport: str | None,
    status: str,
) -> dict[str, Any]:
    now = time.time()
    with store.db:
        store.db.execute(
            "INSERT OR REPLACE INTO strava_uploads "
            "(workout_id, strava_upload_id, strava_activity_id, sport, uploaded_at, status) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (workout_id, strava_upload_id, strava_activity_id, sport, now, status),
        )
    return {
        "workout_id": workout_id,
        "strava_upload_id": strava_upload_id,
        "strava_activity_id": strava_activity_id,
        "sport": sport,
        "uploaded_at": now,
        "status": status,
    }


def strava_status(store: Store) -> dict[str, Any]:
    """Secret-free Strava connection summary safe for CLI/web JSON responses."""
    auth = load_strava_auth(store)
    uploads = load_strava_uploads(store)
    connected = bool(auth and auth.get("refresh_token"))
    return {
        "connected": connected,
        "configured": bool(auth and auth.get("client_id")),
        "client_id": auth["client_id"] if auth else None,
        "athlete_id": auth["athlete_id"] if connected else None,
        "athlete_name": auth["athlete_name"] if connected else None,
        "scope": auth["scope"] if connected else None,
        "expires_at": auth["expires_at"] if connected else None,
        "uploaded_count": len(uploads),
    }


# --- HTTP helpers -----------------------------------------------------------------------------------------------

def default_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float = 30.0,
) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as e:
        return int(e.code), e.read()
    except urllib.error.URLError as e:
        raise StravaError(f"Could not reach Strava: {e.reason}") from e


def _encode_multipart(fields: dict[str, str], file_field: str, filename: str, content_type: str, file_bytes: bytes) -> tuple[bytes, str]:
    boundary = f"----offbeat-{uuid.uuid4().hex}"
    clean_filename = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    parts: list[bytes] = []
    for key, val in fields.items():
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
            f"{val}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; filename="{clean_filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _parse_json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise StravaError(f"Unexpected non-JSON response from Strava: {e}") from e


def _parse_strava_time(value: str | None) -> int | None:
    if not value:
        return None
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return int(dt.datetime.fromisoformat(s).timestamp())
    except ValueError:
        return None


def build_authorize_url(client_id: str, redirect_uri: str, state: str, scope: str = DEFAULT_SCOPES) -> str:
    qs = urllib.parse.urlencode({
        "client_id": client_id.strip(),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "approval_prompt": "auto",
        "scope": scope,
        "state": state,
    })
    return f"{STRAVA_AUTHORIZE_URL}?{qs}"


def strap_workouts(
    store: Store,
    *,
    days: int = 30,
    workout_id: str | None = None,
    today: dt.date | None = None,
    tz=None,
) -> list[dict[str, Any]]:
    """Detect strap workouts over the requested span (or around a specific strap:<ts> ID) without a 30-workout cap."""
    tz = tz or dt.datetime.now().astimezone().tzinfo
    ref_today = today or dt.date.today()

    target_ts: int | None = None
    if workout_id and workout_id.startswith("strap:"):
        try:
            target_ts = int(workout_id.split(":", 1)[1])
        except ValueError:
            target_ts = None

    if target_ts is not None:
        w_date = dt.datetime.fromtimestamp(target_ts, tz).date()
        start_ts = int(dt.datetime.combine(w_date - dt.timedelta(days=1), dt.time(0), tz).timestamp())
        end_ts = int(dt.datetime.combine(w_date + dt.timedelta(days=2), dt.time(0), tz).timestamp())
        hr_ref_date = w_date
    else:
        span_days = max(1, int(days))
        start_ts = int(dt.datetime.combine(ref_today - dt.timedelta(days=span_days - 1), dt.time(0), tz).timestamp())
        end_ts = int(dt.datetime.combine(ref_today + dt.timedelta(days=1), dt.time(0), tz).timestamp())
        hr_ref_date = ref_today

    store.backfill_imu(start_ts, end_ts)
    samples = store.samples(start_ts, end_ts)
    if not samples:
        return []

    profile = load_profile(store)
    recent_days = compute_days(store, 14, tz=tz, today=hr_ref_date, include_stages=False)
    obs_max = [d.max_hr for d in recent_days if d.max_hr is not None]
    hr_max = profile.max_hr_info(obs_max, today=hr_ref_date)["max_hr"]
    rhrs = [r for d in recent_days if (r := normalized_rhr(d)) is not None]
    rhr_med = statistics.median(rhrs) if rhrs else None

    return detect_workouts(
        samples,
        profile,
        hr_max,
        rhr_med,
        tz=tz,
        labels=load_workout_labels(store),
        today=hr_ref_date,
        personal=PersonalSportModel.from_store(store),
        feedback=load_activity_feedback(store),
    )


# --- StravaClient -----------------------------------------------------------------------------------------------

class StravaClient:
    def __init__(
        self,
        store: Store,
        *,
        transport: Transport = default_transport,
        now_fn: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.transport = transport
        self.now_fn = now_fn

    def exchange_code(self, client_id: str, client_secret: str, code: str, *, scope: str | None = None) -> dict[str, Any]:
        body = urllib.parse.urlencode({
            "client_id": client_id.strip(),
            "client_secret": client_secret.strip(),
            "code": code.strip(),
            "grant_type": "authorization_code",
        }).encode("utf-8")
        status, raw = self.transport(
            "POST",
            STRAVA_TOKEN_URL,
            {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            body,
            30.0,
        )
        data = _parse_json(raw)
        if status >= 400 or not data.get("access_token") or not data.get("refresh_token"):
            msg = data.get("message") if isinstance(data, dict) else "token exchange failed"
            raise StravaAuthError(f"Strava OAuth exchange failed ({status}): {msg}", status=status)
        athlete = data.get("athlete") or {}
        name_parts = [athlete.get("firstname"), athlete.get("lastname")]
        athlete_name = " ".join(p for p in name_parts if p).strip() or athlete.get("username")
        save_strava_auth(
            self.store,
            client_id=client_id,
            client_secret=client_secret,
            access_token=str(data["access_token"]),
            refresh_token=str(data["refresh_token"]),
            expires_at=int(data.get("expires_at") or (self.now_fn() + 3600)),
            scope=scope or DEFAULT_SCOPES,
            athlete_id=int(athlete["id"]) if athlete.get("id") is not None else None,
            athlete_name=athlete_name,
        )
        return strava_status(self.store)

    def ensure_access_token(self) -> str:
        auth = load_strava_auth(self.store)
        if not auth or not auth.get("refresh_token"):
            raise StravaNotConnectedError()
        now = self.now_fn()
        if auth.get("access_token") and auth.get("expires_at") and int(auth["expires_at"]) > now + TOKEN_REFRESH_MARGIN_S:
            return str(auth["access_token"])
        body = urllib.parse.urlencode({
            "client_id": auth["client_id"],
            "client_secret": auth["client_secret"],
            "grant_type": "refresh_token",
            "refresh_token": auth["refresh_token"],
        }).encode("utf-8")
        status, raw = self.transport(
            "POST",
            STRAVA_TOKEN_URL,
            {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            body,
            30.0,
        )
        data = _parse_json(raw)
        if status >= 400 or not data.get("access_token"):
            msg = data.get("message") if isinstance(data, dict) else "token refresh failed"
            raise StravaAuthError(
                f"Strava token refresh failed ({status}): {msg}. Reconnect with `offbeat strava auth`.",
                status=status,
            )
        save_strava_auth(
            self.store,
            client_id=auth["client_id"],
            client_secret=auth["client_secret"],
            access_token=str(data["access_token"]),
            refresh_token=str(data.get("refresh_token") or auth["refresh_token"]),
            expires_at=int(data.get("expires_at") or (now + 3600)),
            scope=auth.get("scope"),
            athlete_id=auth.get("athlete_id"),
            athlete_name=auth.get("athlete_name"),
        )
        return str(data["access_token"])

    def disconnect(self, *, revoke: bool = True) -> dict[str, Any]:
        auth = load_strava_auth(self.store)
        if revoke and auth and auth.get("access_token"):
            try:
                body = urllib.parse.urlencode({"access_token": auth["access_token"]}).encode("utf-8")
                self.transport(
                    "POST",
                    STRAVA_DEAUTH_URL,
                    {"Content-Type": "application/x-www-form-urlencoded"},
                    body,
                    10.0,
                )
            except StravaError:
                pass  # always allow local disconnect even if offline
        removed = clear_strava_auth(self.store)
        return {"disconnected": removed, **strava_status(self.store)}

    def upload_workout(self, workout: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
        wid = str(workout.get("id") or "").strip()
        if not wid:
            raise ValueError("workout must have an id")
        existing = load_strava_uploads(self.store).get(wid)
        if existing and not force:
            raise StravaDuplicateError(wid, existing)
        start_ts = workout.get("start_ts")
        end_ts = workout.get("end_ts")
        if start_ts is None or end_ts is None:
            raise StravaError(f"Workout {wid} has no 1 Hz strap samples (only strap workouts can be uploaded as TCX).")
        samples = self.store.samples(int(start_ts), int(end_ts) + 1)
        if not samples:
            raise StravaError(f"No biometric samples found for workout {wid}.")

        label = str(workout.get("label") or "Workout")
        tcx_xml = build_tcx(
            samples,
            start_ts=int(start_ts),
            end_ts=int(end_ts),
            sport=label,
            name=label,
            calories_kcal=workout.get("calories_kcal"),
            notes=workout.get("notes"),
        )
        token = self.ensure_access_token()
        strava_sport = map_offbeat_to_strava_sport(label)
        desc = " · ".join(p for p in (workout.get("notes"), "Recorded with Offbeat") if p)
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", wid)
        body, content_type = _encode_multipart(
            {
                "data_type": "tcx",
                "name": label,
                "description": desc,
                "sport_type": strava_sport,
                "external_id": wid,
            },
            file_field="file",
            filename=f"offbeat_{safe_name}.tcx",
            content_type="application/vnd.garmin.tcx+xml",
            file_bytes=tcx_xml.encode("utf-8"),
        )
        status, raw = self.transport(
            "POST",
            f"{STRAVA_API_BASE}/uploads",
            {"Authorization": f"Bearer {token}", "Content-Type": content_type, "Accept": "application/json"},
            body,
            60.0,
        )
        data = _parse_json(raw)
        if status >= 400 or (isinstance(data, dict) and data.get("error")):
            err = (data.get("error") or data.get("message")) if isinstance(data, dict) else "upload failed"
            raise StravaError(f"Strava upload failed ({status}): {err}", status=status)

        upload_id = str(data.get("id_str") or data.get("id") or "")
        activity_id = int(data["activity_id"]) if data.get("activity_id") is not None else None
        up_status = str(data.get("status") or "uploaded")
        return record_strava_upload(
            self.store,
            wid,
            strava_upload_id=upload_id or None,
            strava_activity_id=activity_id,
            sport=strava_sport,
            status=up_status,
        )

    def list_activities(
        self,
        *,
        after: int,
        before: int | None = None,
        per_page: int = 100,
        max_pages: int = 10,
    ) -> list[dict[str, Any]]:
        token = self.ensure_access_token()
        limit = max(1, min(200, int(per_page)))
        activities: list[dict[str, Any]] = []
        for page in range(1, max(1, int(max_pages)) + 1):
            params: dict[str, Any] = {"after": int(after), "per_page": limit, "page": page}
            if before is not None:
                params["before"] = int(before)
            url = f"{STRAVA_API_BASE}/athlete/activities?{urllib.parse.urlencode(params)}"
            status, raw = self.transport(
                "GET",
                url,
                {"Authorization": f"Bearer {token}", "Accept": "application/json"},
                None,
                30.0,
            )
            data = _parse_json(raw)
            if status >= 400 or not isinstance(data, list):
                msg = data.get("message") if isinstance(data, dict) else "failed to list activities"
                raise StravaError(f"Strava activity fetch failed ({status}): {msg}", status=status)
            activities.extend(data)
            if len(data) < limit:
                break
        return activities

    def pull_labels(
        self,
        *,
        days: int = 30,
        min_overlap: float = 0.5,
        dry_run: bool = False,
        today: dt.date | None = None,
        tz=None,
    ) -> dict[str, Any]:
        """Match Strava activities to Offbeat strap workouts by time overlap and confirm/relabel them."""
        tz = tz or dt.datetime.now().astimezone().tzinfo
        ref_today = today or dt.date.today()
        detected = [
            w for w in strap_workouts(self.store, days=days, today=ref_today, tz=tz)
            if w.get("start_ts") is not None and w.get("end_ts") is not None
        ]
        after_ts = int(dt.datetime.combine(ref_today - dt.timedelta(days=days + 1), dt.time(0), tz).timestamp())
        strava_acts = self.list_activities(after=after_ts)

        # Parse Strava spans and compute all valid (overlap, workout, activity) pairs.
        parsed_acts: list[tuple[int, int, dict[str, Any]]] = []
        for act in strava_acts:
            s_start = _parse_strava_time(act.get("start_date"))
            elapsed = act.get("elapsed_time") or act.get("moving_time")
            if s_start is None or not elapsed or int(elapsed) <= 0:
                continue
            parsed_acts.append((s_start, s_start + int(elapsed), act))

        candidates: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
        for w in detected:
            ws, we = int(w["start_ts"]), int(w["end_ts"])
            for ss, se, act in parsed_acts:
                inter = max(0, min(we, se) - max(ws, ss))
                if inter <= 0:
                    continue
                union = max(1, max(we, se) - min(ws, ss))
                iou = inter / union
                if iou >= min_overlap:
                    candidates.append((iou, w, act))

        candidates.sort(key=lambda x: x[0], reverse=True)
        used_w: set[str] = set()
        used_a: set[Any] = set()
        matches: list[dict[str, Any]] = []
        updated = 0

        for iou, w, act in candidates:
            wid = str(w["id"])
            aid = act.get("id")
            if wid in used_w or (aid is not None and aid in used_a):
                continue
            used_w.add(wid)
            if aid is not None:
                used_a.add(aid)

            strava_sport = str(act.get("sport_type") or act.get("type") or "Workout")
            mapped = map_strava_to_offbeat_sport(strava_sport)
            strava_name = (act.get("name") or "").strip() or None
            if not dry_run:
                save_workout_label(self.store, wid, mapped, notes=strava_name)
                save_activity_feedback(
                    self.store,
                    wid,
                    "confirmed",
                    label=mapped,
                    notes=strava_name,
                    start_ts=int(w["start_ts"]),
                    end_ts=int(w["end_ts"]),
                    features=w.get("features") if isinstance(w.get("features"), dict) else None,
                )
                updated += 1
            matches.append({
                "workout_id": wid,
                "date": w["date"],
                "previous_label": w["label"],
                "strava_activity_id": aid,
                "strava_name": strava_name,
                "strava_sport": strava_sport,
                "offbeat_label": mapped,
                "overlap": round(iou, 3),
            })

        return {
            "days": days,
            "strava_activities": len(strava_acts),
            "offbeat_workouts": len(detected),
            "matched": len(matches),
            "updated": updated,
            "dry_run": dry_run,
            "matches": matches,
        }


# --- Local loopback OAuth2 flow for CLI -------------------------------------------------------------------------

def run_local_oauth(
    client: StravaClient,
    *,
    client_id: str,
    client_secret: str,
    port: int = 0,
    timeout: float = 180.0,
    open_browser: bool = True,
    on_url: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run a local 127.0.0.1 OAuth2 callback server, wait for Strava redirect, and exchange code."""
    expected_state = secrets.token_urlsafe(24)
    result: dict[str, str | None] = {"code": None, "error": None, "scope": None}
    done = threading.Event()

    class CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            return

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/callback":
                self.send_error(404)
                return
            q = urllib.parse.parse_qs(parsed.query)
            err = q.get("error", [None])[0]
            state = q.get("state", [None])[0]
            code = q.get("code", [None])[0]
            if err:
                result["error"] = f"Strava authorization denied: {err}"
                body = f"<h1>Strava authorization failed</h1><p>{html.escape(err)}</p>"
            elif not secrets.compare_digest(state or "", expected_state):
                result["error"] = "OAuth state mismatch (possible CSRF)."
                body = "<h1>Authorization failed</h1><p>State mismatch.</p>"
            elif not code:
                result["error"] = "Missing authorization code from Strava."
                body = "<h1>Authorization failed</h1><p>Missing code.</p>"
            else:
                result["code"] = code
                result["scope"] = q.get("scope", [None])[0]
                body = "<h1>Connected to Strava</h1><p>You can close this tab and return to Offbeat.</p>"
            raw = f"<!doctype html><html><body>{body}</body></html>".encode("utf-8")
            self.send_response(200 if result["code"] else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            done.set()

    httpd = HTTPServer(("127.0.0.1", port), CallbackHandler)
    httpd.timeout = 0.5
    redirect_uri = f"http://127.0.0.1:{httpd.server_port}/callback"
    auth_url = build_authorize_url(client_id, redirect_uri, expected_state)
    if on_url:
        on_url(auth_url)
    if open_browser:
        webbrowser.open(auth_url)

    deadline = time.monotonic() + timeout
    try:
        while not done.is_set() and time.monotonic() < deadline:
            httpd.handle_request()
    finally:
        httpd.server_close()

    if not done.is_set():
        raise StravaAuthError(f"Timed out after {int(timeout)}s waiting for Strava OAuth callback.")
    if result["error"] or not result["code"]:
        raise StravaAuthError(result["error"] or "Strava OAuth callback failed.")
    return client.exchange_code(client_id, client_secret, result["code"], scope=result["scope"])
