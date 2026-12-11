"""Dashboard endpoints that mirror the CLI: strap status, sync, live heart rate, import, export, summary.

The strap is replaced by FakeLink, so these run without Bluetooth. All data is synthetic."""
import asyncio
import csv
import datetime as dt
import io
import json
import struct
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer

import pytest
import synth

from offbeat.ble import StrapNotFound, StrapNotPaired
from offbeat.store import Store
from offbeat.web import upload
from offbeat.web.server import App, _handler

from test_whoop_export import CYCLES, make_zip

# --- a strap that isn't there -------------------------------------------------------------------------------


def history_end(token: bytes, unix: int = 1_790_000_100) -> bytes:
    return synth.wrap(bytes([49, 0x0C, 2]) + struct.pack("<IH", unix, 0) + bytes(4) + token)


def r18_at(unix: int, index: int, hr: int = 60) -> bytes:
    body = bytearray(synth.r18(hr=hr)[8:-4])
    struct.pack_into("<II", body, 3, index, unix)
    return synth.wrap(bytes(body))


class FakeLink:
    """Stands in for ble.StrapLink: same attributes and coroutines, scripted answers."""

    instances: list = []

    def __init__(self, fail: Exception | None = None, hold: threading.Event | None = None, hr: bool = True,
                 standard_hr: bool = True) -> None:
        self.fail, self.hold, self.hr, self.standard_hr = fail, hold, hr, standard_hr
        self.name = "WHOOP 4C0FFEE"
        self.listeners, self.hr_listeners, self.sent = [], [], []
        self.closed = False
        self._tasks = []
        FakeLink.instances.append(self)

    async def __aenter__(self):
        if self.fail:
            raise self.fail
        return self

    async def __aexit__(self, *exc):
        for t in self._tasks:
            t.cancel()
        self.closed = True

    async def request(self, command, args=b"", timeout=3, min_len=0):
        if self.hold:  # keep the strap "busy" until the test lets go
            while not self.hold.is_set():
                await asyncio.sleep(0.02)
        if command == 145:
            return {"fields": {"battery_tenths": 812, "fw_major": 41, "fw_minor": 16, "fw_patch": 6, "fw_build": 0}}
        if command == 34:
            return {"fields": {"pages_behind": 2450, "total_pages": 123480}}
        return None

    async def send(self, command, args=b""):
        self.sent.append((command, args))
        if command == 22:  # SEND_HISTORICAL_DATA: one chunk of three records, then HISTORY_COMPLETE
            for i in range(3):
                self._feed(r18_at(1_790_000_000 + i, i))
            self._feed(history_end(b"TOKEN123"))
            self._feed(synth.short_metadata(3))
        if command == 3 and args == b"\x01" and self.hr:
            self._tasks.append(asyncio.create_task(self._beat(lambda: self._feed(synth.realtime_hr(61, (1000,))))))

    def _feed(self, raw):
        for f in self.listeners:
            f(raw)

    async def subscribe_standard_hr(self):
        if not self.standard_hr:
            return False
        if self.hr:
            self._tasks.append(asyncio.create_task(self._beat(lambda: [f(58, [1034]) for f in self.hr_listeners])))
        return True

    async def _beat(self, fn):
        while True:
            fn()
            await asyncio.sleep(0.05)


@pytest.fixture
def server(tmp_path):
    started = []

    def start(demo=False, **kw):
        db = tmp_path / "t.db"
        Store(db).close()
        app = App(str(db), demo, **kw)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append((httpd, app))
        return f"http://127.0.0.1:{httpd.server_port}", app

    yield start
    for h, app in started:
        app.live.stop()
        h.shutdown()
        h.server_close()


def call(url, method="GET", body=None, headers=None):
    data = json.dumps(body).encode() if isinstance(body, dict) else body
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def wait_for(fn, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.03)
    raise AssertionError("timed out")


EVIL = {"Origin": "https://evil.example"}


# --- every POST refuses other sites -------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/api/sync", "/api/strap/status", "/api/live", "/api/live/stop", "/api/summarize",
                                  "/api/import"])
def test_posts_refuse_other_sites(server, path):
    base, _ = server()
    assert call(base + path, "POST", b"x", EVIL)[0] == 403
    assert call(base + path, "POST", b"x", {"Sec-Fetch-Site": "cross-site"})[0] == 403


def test_same_origin_post_is_allowed(server):
    base, _ = server(link_factory=lambda: FakeLink())
    host = base.removeprefix("http://")
    status, _ = call(base + "/api/strap/status", "POST", headers={"Origin": base, "Host": host,
                                                                   "Sec-Fetch-Site": "same-origin"})
    assert status == 202


# --- status -------------------------------------------------------------------------------------------------

def test_status_reports_battery_firmware_and_unsynced(server):
    base, _ = server(link_factory=lambda: FakeLink())
    assert call(base + "/api/strap/status", "POST")[0] == 202
    st = wait_for(lambda: (s := call(base + "/api/strap")[1])["status"]["checked_at"] and s)
    assert st["busy"] is None
    s = st["status"]
    assert s["ok"] is True and s["simulated"] is False
    assert s["strap"] == {"name": "WHOOP 4C0FFEE", "battery_pct": 81, "firmware": "41.16.6.0", "unsynced_h": 10.0,
                          "memory_days": 21}


@pytest.mark.parametrize("exc,kind", [(StrapNotPaired("not paired"), "not_paired"),
                                      (StrapNotFound("no strap"), "not_found"),
                                      (RuntimeError("Bluetooth device is turned off"), "bluetooth"),
                                      (RuntimeError("boom"), "error")])
def test_status_errors_say_what_kind(server, exc, kind):
    base, _ = server(link_factory=lambda: FakeLink(fail=exc))
    call(base + "/api/strap/status", "POST")
    s = wait_for(lambda: (r := call(base + "/api/strap")[1]["status"])["checked_at"] and r)
    assert s["ok"] is False and s["error_kind"] == kind and s["error"]


def test_status_is_simulated_in_demo(server):
    base, _ = server(demo=True, link_factory=lambda: pytest.fail("demo must not touch the strap"))
    call(base + "/api/strap/status", "POST")
    s = wait_for(lambda: (r := call(base + "/api/strap")[1]["status"])["checked_at"] and r)
    assert s["ok"] and s["simulated"] is True


# --- one strap operation at a time ---------------------------------------------------------------------------

def test_strap_operations_are_exclusive(server):
    hold = threading.Event()
    base, app = server(link_factory=lambda: FakeLink(hold=hold))
    assert call(base + "/api/strap/status", "POST")[0] == 202
    for path in ("/api/sync", "/api/live", "/api/strap/status"):
        status, body = call(base + path, "POST")
        assert status == 409, path
        assert body["busy"] == "status" and "busy" in body["error"]
    assert call(base + "/api/strap")[1]["busy"] == "status"
    hold.set()
    wait_for(lambda: call(base + "/api/strap")[1]["busy"] is None)
    assert call(base + "/api/sync", "POST")[0] == 202
    wait_for(lambda: not call(base + "/api/sync")[1]["running"])


# --- sync ---------------------------------------------------------------------------------------------------

def test_sync_downloads_and_reports_progress(server, tmp_path):
    base, _ = server(link_factory=lambda: FakeLink())
    assert call(base + "/api/sync", "POST")[0] == 202
    s = wait_for(lambda: (r := call(base + "/api/sync")[1])["finished_at"] and r)
    assert s["error"] is None and s["complete"] is True and s["phase"] == "done"
    assert s["records"] == 3 and s["chunks"] == 1
    assert call(base + "/api/info")[1]["last_sync_records"] == 3


def test_sync_also_reads_battery_and_firmware(server):
    """One button: a sync fills the strap panel (battery, firmware, unsynced) without a separate check."""
    base, _ = server(link_factory=lambda: FakeLink())
    call(base + "/api/sync", "POST")
    wait_for(lambda: call(base + "/api/sync")[1]["finished_at"])
    st = call(base + "/api/strap")[1]["status"]
    assert st["ok"] is True and st["checked_at"]
    assert st["strap"]["battery_pct"] == 81 and st["strap"]["firmware"] == "41.16.6.0"


def test_sync_not_paired_gives_guidance_kind(server):
    base, _ = server(link_factory=lambda: FakeLink(fail=StrapNotPaired("pair first")))
    call(base + "/api/sync", "POST")
    s = wait_for(lambda: (r := call(base + "/api/sync")[1])["finished_at"] and r)
    assert s["error_kind"] == "not_paired" and s["error"] == "pair first"


def test_sync_off_in_demo(server):
    base, _ = server(demo=True)
    status, body = call(base + "/api/sync", "POST")
    assert status == 409 and body["demo"] is True


# --- live heart rate over Server-Sent Events -----------------------------------------------------------------

def read_events(url, until, timeout=5):
    events = []
    with urllib.request.urlopen(url, timeout=timeout) as r:
        assert r.headers["Content-Type"] == "text/event-stream"
        for line in r:
            if line.startswith(b"data: "):
                events.append(json.loads(line[6:]))
                if until(events[-1]):
                    break
    return events


@pytest.mark.parametrize("standard", [True, False])
def test_live_streams_heart_rate_then_stops(server, standard):
    FakeLink.instances.clear()
    base, app = server(link_factory=lambda: FakeLink(standard_hr=standard))
    assert call(base + "/api/live", "POST")[0] == 202
    events = read_events(base + "/api/live/events", lambda e: e["type"] == "hr")
    assert events[0]["type"] == "state" and events[0]["running"]
    assert events[-1]["hr"] == (58 if standard else 61)
    assert call(base + "/api/strap")[1]["busy"] == "live"
    call(base + "/api/live/stop", "POST")
    wait_for(lambda: not call(base + "/api/strap")[1]["live"]["running"])
    link = FakeLink.instances[-1]
    assert link.closed and link.sent[-1] == (3, b"\x00")  # realtime HR switched off again
    assert call(base + "/api/strap")[1]["busy"] is None


def test_live_events_end_when_nothing_is_running(server):
    base, _ = server()
    events = read_events(base + "/api/live/events", lambda e: False)
    assert len(events) == 1 and events[0]["running"] is False


def test_live_warns_when_firmware_sends_nothing(server, monkeypatch):
    from offbeat.web.jobs import LiveJob

    monkeypatch.setattr(LiveJob, "NO_DATA_SECONDS", 0.3)
    base, _ = server(link_factory=lambda: FakeLink(hr=False, standard_hr=False))
    call(base + "/api/live", "POST")
    s = wait_for(lambda: (r := call(base + "/api/strap")[1]["live"])["warning"] and r)
    assert s["running"] and "firmware" in s["warning"]


def test_live_stops_when_nobody_listens(server, monkeypatch):
    from offbeat.web.jobs import LiveJob

    monkeypatch.setattr(LiveJob, "IDLE_SECONDS", 0.3)
    base, _ = server(link_factory=lambda: FakeLink())
    call(base + "/api/live", "POST")
    wait_for(lambda: call(base + "/api/strap")[1]["live"]["phase"] == "stopped")


def test_live_strap_busy_elsewhere_is_reported(server):
    base, _ = server(link_factory=lambda: FakeLink(fail=StrapNotFound("No strap found.")))
    call(base + "/api/live", "POST")
    s = wait_for(lambda: (r := call(base + "/api/strap")[1]["live"])["phase"] == "failed" and r)
    assert s["error_kind"] == "not_found"


def test_live_is_simulated_in_demo(server):
    base, _ = server(demo=True, link_factory=lambda: pytest.fail("demo must not touch the strap"))
    call(base + "/api/live", "POST")
    events = read_events(base + "/api/live/events", lambda e: e["type"] == "hr")
    assert events[0]["simulated"] is True and 40 < events[-1]["hr"] < 100


# --- import -------------------------------------------------------------------------------------------------

def upload_file(base, data: bytes, filename="my_whoop_data_2026_12_08.zip", ctype="application/zip"):
    return call(base + "/api/import", "POST", data, {"Content-Type": ctype, "X-Filename": filename})


def test_import_a_whoop_export(server, tmp_path):
    base, app = server()
    status, body = upload_file(base, make_zip(tmp_path, CYCLES).read_bytes())
    assert status == 200, body
    assert body["saved"] and body["counts"] == {"cycles": 2, "workouts": 1}
    assert (body["first"], body["last"]) == ("2026-12-01", "2026-12-03")
    assert call(base + "/api/info")[1]["imported_days"] == 2


def test_import_in_demo_checks_but_saves_nothing(server, tmp_path):
    base, app = server(demo=True)
    status, body = upload_file(base, make_zip(tmp_path, CYCLES).read_bytes())
    assert status == 200 and body["saved"] is False and body["demo"] is True
    assert Store(app.db).whoop_rows("cycles") == []


def zip_bytes(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


@pytest.mark.parametrize("data,kw,code", [
    (b"not a zip at all", {}, 415),
    (b"PK\x03\x04 truncated", {}, 415),
    (zip_bytes({"notes.txt": "hello"}), {}, 400),
    (zip_bytes({"physiological_cycles.csv": "a,b\n1,2\n"}), {}, 400),  # missing columns
    (b"PK\x03\x04", {"filename": "export.csv"}, 415),
    (b"PK\x03\x04", {"ctype": "text/html"}, 415),
])
def test_import_rejects_what_isnt_an_export(server, data, kw, code):
    base, app = server()
    status, body = upload_file(base, data, **kw)
    assert status == code and body["error"]
    assert Store(app.db).whoop_rows("cycles") == []


def test_import_size_limit(server, monkeypatch):
    monkeypatch.setattr(upload, "MAX_UPLOAD", 1000)
    base, _ = server()
    status, body = upload_file(base, b"PK\x03\x04" + bytes(2000))
    assert status == 413 and "limit" in body["error"]


def test_import_refuses_zip_bombs(server, monkeypatch):
    monkeypatch.setattr(upload, "MAX_UNZIPPED", 10_000)
    base, _ = server()
    status, body = upload_file(base, zip_bytes({"physiological_cycles.csv": "x" * 50_000}))
    assert status == 413


def test_import_leaves_no_temp_files(server, tmp_path, monkeypatch):
    monkeypatch.setattr(upload.tempfile, "tempdir", str(tmp_path))
    base, _ = server()
    upload_file(base, make_zip(tmp_path, CYCLES).read_bytes())
    upload_file(base, b"PK\x03\x04 junk")
    assert not list(tmp_path.glob("offbeat-upload-*"))


# --- export -------------------------------------------------------------------------------------------------

def get_csv(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.headers, list(csv.reader(io.StringIO(r.read().decode())))


def test_export_daily_and_seconds(server):
    base, app = server()
    store = Store(app.db)
    t0 = int(dt.datetime.combine(dt.date.today(), dt.time(10)).astimezone().timestamp())
    from offbeat.whoop5 import decode_frame
    frames = [r18_at(t0 + i, i, hr=70) for i in range(5)]
    store.commit_chunk([(f, decode_frame(f)) for f in frames])
    store.close()
    today = dt.date.today()
    start = today - dt.timedelta(days=6)
    headers, rows = get_csv(f"{base}/api/export?kind=daily&start={start}&end={today}")
    assert "attachment" in headers["Content-Disposition"] and f"offbeat-daily-{start}-to-{today}.csv" in headers["Content-Disposition"]
    assert rows[0][0] == "date" and "source" in rows[0] and len(rows) == 8
    assert rows[1][0] == start.isoformat() and rows[-1][0] == today.isoformat()
    headers, rows = get_csv(f"{base}/api/export?kind=seconds&start={today}&end={today}")
    assert rows[0] == ["unix_s", "heart_rate", "rr_ms", "skin_temp_c", "spo2_percent", "band_state", "steps"]
    assert [r[0] for r in rows[1:]] == [str(t0 + i) for i in range(5)] and rows[1][1] == "70"


@pytest.mark.parametrize("query", ["kind=nope", "start=2026-13-01", "start=2026-12-05&end=2026-12-01",
                                   "start=2020-01-01&end=2026-01-01"])
def test_export_bad_requests(server, query):
    base, _ = server()
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f"{base}/api/export?{query}")
    assert e.value.code == 400


def test_export_demo_is_labelled(server):
    base, _ = server(demo=True)
    today = dt.date.today()
    headers, rows = get_csv(f"{base}/api/export?kind=daily&start={today - dt.timedelta(days=2)}&end={today}")
    assert "offbeat-demo-daily" in headers["Content-Disposition"] and len(rows) == 4
    headers, rows = get_csv(f"{base}/api/export?kind=seconds&start={today}&end={today}")
    assert "offbeat-demo-seconds" in headers["Content-Disposition"] and len(rows) > 600


# --- written summary ----------------------------------------------------------------------------------------

def test_summary_without_ml_extra_explains(server):
    base, _ = server(ml_available=lambda: False)
    s = call(base + "/api/summarize")[1]
    assert s["available"] is False
    status, body = call(base + "/api/summarize", "POST", {"days": 7})
    assert status == 409 and "offbeat[ml]" in body["error"]


def test_summary_runs_in_background(server):
    release = threading.Event()
    seen = {}

    def fake(days, progress):
        progress("Loading the model")
        seen["n"] = len(days)
        release.wait(5)
        return "- Slept well.\n- Take it easy."

    base, _ = server(demo=True, ml_available=lambda: True, summarizer=fake)
    assert call(base + "/api/summarize", "POST", {"days": 7})[0] == 202
    s = wait_for(lambda: (r := call(base + "/api/summarize")[1])["message"] == "Loading the model" and r)
    assert s["running"]
    assert call(base + "/api/summary?days=7")[0] == 200  # the server keeps answering meanwhile
    assert call(base + "/api/summarize", "POST", {"days": 7})[0] == 409
    release.set()
    s = wait_for(lambda: (r := call(base + "/api/summarize")[1])["finished_at"] and r)
    assert s["text"].startswith("- Slept well") and s["error"] is None and seen["n"] == 7


def test_summary_with_no_data(server):
    base, _ = server(ml_available=lambda: True, summarizer=lambda d, p: "unused")
    call(base + "/api/summarize", "POST", {"days": 7})
    s = wait_for(lambda: (r := call(base + "/api/summarize")[1])["finished_at"] and r)
    assert "no data" in s["error"]


# --- info -----------------------------------------------------------------------------------------------------

def test_info(server):
    base, app = server()
    info = call(base + "/api/info")[1]
    assert info["version"] and info["api_version"] >= 2 and info["db"] == app.db and info["db_bytes"] > 0 and info["last_sync"] is None
    demo, _ = server(demo=True)
    assert call(demo + "/api/info")[1]["db"] is None


def test_api_404_returns_json(server):
    base, _ = server(demo=True)
    status, body = call(base + "/api/does-not-exist")
    assert status == 404 and body["code"] == "not_found" and "offbeat web" in body["error"]
    status, body = call(base + "/api/does-not-exist", "POST", {})
    assert status == 404 and body["code"] == "not_found" and "offbeat web" in body["error"]


def test_all_frontend_api_routes_exist_in_server():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    server_src = (root / "src" / "offbeat" / "web" / "server.py").read_text()
    frontend_files = list((root / "frontend" / "src").rglob("*.ts")) + list((root / "frontend" / "src").rglob("*.tsx"))
    routes = set()
    for p in frontend_files:
        for m in re.findall(r"""["'`](/api/[a-zA-Z0-9_/-]+)""", p.read_text()):
            routes.add(m)
    assert routes, "expected frontend to reference /api/ routes"
    missing = sorted(r for r in routes if f'"{r}"' not in server_src)
    assert not missing, f"Frontend references API routes missing from server.py: {missing}"


def test_connect_timeout_releases_strap_gate_and_cleans_up_link(tmp_path):
    """A hung CoreBluetooth connect in SyncJob, StatusJob, or LiveJob must time out, clean up, and release StrapGate."""
    import asyncio
    from offbeat.web.jobs import LiveJob, StatusJob, StrapGate, SyncJob

    exits: list[str] = []

    class HangingLink:
        def __init__(self, label: str):
            self.label = label

        async def __aenter__(self):
            await asyncio.sleep(10)
            return self

        async def __aexit__(self, *exc):
            exits.append(self.label)

    gate = StrapGate()
    db = str(tmp_path / "t.db")

    sync_job = SyncJob(db, gate=gate, link_factory=lambda: HangingLink("sync"), connect_timeout=0.05)
    assert sync_job.start()
    wait_for(lambda: not sync_job.snapshot()["running"])
    snap = sync_job.snapshot()
    assert snap["phase"] == "failed" and "stopped responding" in (snap["error"] or "")
    assert gate.holder is None

    status_job = StatusJob(gate=gate, link_factory=lambda: HangingLink("status"), connect_timeout=0.05)
    assert status_job.start()
    wait_for(lambda: not status_job.snapshot()["running"])
    snap = status_job.snapshot()
    assert snap["ok"] is False and "stopped responding" in (snap["error"] or "")
    assert gate.holder is None

    live_job = LiveJob(gate=gate, link_factory=lambda: HangingLink("live"), connect_timeout=0.05)
    assert live_job.start()
    wait_for(lambda: not live_job.snapshot()["running"])
    snap = live_job.snapshot()
    assert snap["phase"] == "failed" and "stopped responding" in (snap["error"] or "")
    assert gate.holder is None

    assert exits == ["sync", "status", "live"]
