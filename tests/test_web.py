import asyncio
import csv
import datetime as dt
import io
import json
import re
import struct
import threading
import time
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer

import pytest
import synth
from test_whoop_export import CYCLES, make_zip

from offbeat import metrics
from offbeat.ble import StrapNotFound, StrapNotPaired
from offbeat.store import Store
from offbeat.web.server import App, _handler


class FakeStrapLink:
    """In-memory StrapLink double for testing status, sync, live HR, and errors without hardware."""

    def __init__(
        self,
        *,
        name: str = "WHOOP Fake",
        battery_tenths: int = 780,
        firmware: tuple[int, int, int, int] = (5, 1, 2, 3),
        pages_behind: int = 490,
        total_pages: int = 131072,
        enter_error: Exception | None = None,
        history_frames: list[bytes] | None = None,
        live_frames: list[bytes] | None = None,
        live_std_hr: tuple[int, list[int]] | None = None,
        use_std_hr: bool = False,
        enter_delay: float = 0.0,
        send_error: Exception | None = None,
    ) -> None:
        self.name = name
        self.battery_tenths = battery_tenths
        self.firmware = firmware
        self.pages_behind = pages_behind
        self.total_pages = total_pages
        self.enter_error = enter_error
        self.history_frames = history_frames or []
        self.live_frames = live_frames or []
        self.live_std_hr = live_std_hr
        self.use_std_hr = use_std_hr
        self.enter_delay = enter_delay
        self.send_error = send_error
        self.listeners = []
        self.hr_listeners = []
        self.sent: list[tuple[int, bytes]] = []

    async def __aenter__(self):
        if self.enter_delay:
            await asyncio.sleep(self.enter_delay)
        if self.enter_error is not None:
            raise self.enter_error
        return self

    async def __aexit__(self, *exc):
        return None

    async def request(self, command: int, args: bytes = b"", timeout: float = 3, min_len: int = 0):
        if command == 145:
            maj, min_, pat, bld = self.firmware
            return {
                "fields": {
                    "battery_tenths": self.battery_tenths,
                    "fw_major": maj,
                    "fw_minor": min_,
                    "fw_patch": pat,
                    "fw_build": bld,
                }
            }
        if command == 34:
            return {"fields": {"pages_behind": self.pages_behind, "total_pages": self.total_pages}}
        return None

    async def subscribe_standard_hr(self) -> bool:
        if self.use_std_hr:
            if self.live_std_hr is not None:
                hr, rr = self.live_std_hr
                for fn in self.hr_listeners:
                    fn(hr, rr)
            return True
        return False

    async def send(self, command: int, args: bytes = b"") -> None:
        self.sent.append((command, args))
        if self.send_error is not None and command == 3 and args == b"\x01":
            raise self.send_error
        if command == 22:  # SEND_HISTORICAL_DATA
            for frame in self.history_frames:
                for fn in self.listeners:
                    fn(frame)
        if command == 3 and args == b"\x01":
            for frame in self.live_frames:
                for fn in self.listeners:
                    fn(frame)


def _history_end(token: bytes, unix: int = 1_790_000_100) -> bytes:
    return synth.wrap(bytes([49, 0x0C, 2]) + struct.pack("<IH", unix, 0) + bytes(4) + token)


def _r18_at(unix: int, index: int, hr: int = 60) -> bytes:
    raw = bytearray(synth.r18(hr=hr))
    body = bytearray(raw[8:-4])
    struct.pack_into("<II", body, 3, index, unix)
    return synth.wrap(bytes(body))


@pytest.fixture
def server(tmp_path):
    def start(demo: bool = False, **app_kwargs):
        db = tmp_path / "t.db"
        if not db.exists():
            Store(db).close()
        app = App(str(db), demo, **app_kwargs)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append(httpd)
        return f"http://127.0.0.1:{httpd.server_port}"

    started: list = []
    yield start
    for h in started:
        h.shutdown()
        h.server_close()


def get(url):
    with urllib.request.urlopen(url) as r:
        return r.status, r.headers.get("Content-Type"), r.read()


def post(url, data: bytes | None = None, headers: dict | None = None):
    req = urllib.request.Request(url, data=data, method="POST", headers=headers or {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.headers.get("Content-Type"), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type"), e.read()


def wait_until(pred, timeout: float = 3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        val = pred()
        if val:
            return val
        time.sleep(0.02)
    raise AssertionError("timed out waiting for condition")


def test_page_and_assets(server):
    base = server(demo=False)
    status, ctype, body = get(base + "/")
    assert status == 200 and "text/html" in ctype
    assets = re.findall(rb'(?:src|href)="(/static/assets/[^"]+)"', body)
    assert any(a.endswith(b".js") for a in assets) and any(a.endswith(b".css") for a in assets)
    for a in assets:
        assert get(base + a.decode())[0] == 200
    css = next(get(base + a.decode())[2] for a in assets if a.endswith(b".css"))
    for font in re.findall(rb"url\((/static/assets/[^)]+\.woff2)\)", css):  # fonts are bundled, not fetched online
        assert get(base + font.decode())[0] == 200
    assert b"fonts.googleapis" not in css and b"fonts.gstatic" not in css


def test_static_cannot_escape_its_folder(server):
    base = server(demo=False)
    for path in ("/static/../server.py", "/static/%2e%2e/server.py", "/static/nope.js"):
        with pytest.raises(urllib.error.HTTPError) as e:
            get(base + path)
        assert e.value.code == 404


def test_empty_database(server):
    base = server(demo=False)
    data = json.loads(get(base + "/api/summary?days=7")[2])
    assert data["demo"] is False and data["days"] == [] and data["last_sync"] is None
    day = json.loads(get(base + f"/api/day?date={dt.date.today()}")[2])
    assert day["minutes"] == []


def test_demo_data(server):
    base = server(demo=True)
    data = json.loads(get(base + "/api/summary?days=14")[2])
    assert data["demo"] is True and len(data["days"]) == 14
    assert all(0 <= d["recovery"] <= 100 for d in data["days"])
    assert data["baseline"]["hrv_ms"] is not None
    assert data["sleep_consistency"]["nights"] == 14
    assert data["sleep_consistency"]["consistency_pct"] is not None
    day = json.loads(get(base + f"/api/day?date={data['days'][-1]['date']}")[2])
    assert any(m["state"] == "SLEEP" for m in day["minutes"])


def test_sync_refuses_other_sites_and_demo(server):
    base = server(demo=False)
    status, _, _ = post(base + "/api/sync", headers={"Origin": "https://evil.example"})
    assert status == 403

    demo = server(demo=True)
    status, _, _ = post(demo + "/api/sync")
    assert status == 409


@pytest.mark.parametrize("path", [
    "/api/sync",
    "/api/strap/status",
    "/api/import",
    "/api/live/start",
    "/api/live/stop",
    "/api/summarize",
])
def test_cross_origin_refused_on_all_posts(server, path):
    base = server(demo=False)
    status, _, raw = post(base + path, data=b"{}", headers={"Origin": "https://evil.example"})
    assert status == 403
    assert "cross-origin" in json.loads(raw)["error"]


def test_bad_date_is_a_400(server):
    base = server(demo=False)
    with pytest.raises(urllib.error.HTTPError) as e:
        get(base + "/api/day?date=yesterday")
    assert e.value.code == 400


def test_strap_status_with_fake_link_and_errors(server):
    base = server(demo=False, strap_factory=lambda: FakeStrapLink())
    passive = json.loads(get(base + "/api/strap/status")[2])
    assert passive["busy"] is False and passive["strap"] is None and passive["db_path"]

    code, _, raw = post(base + "/api/strap/status")
    assert code == 200
    data = json.loads(raw)
    assert data["strap"]["connected"] is True
    assert data["strap"]["name"] == "WHOOP Fake"
    assert data["strap"]["battery_pct"] == 78
    assert data["strap"]["firmware"] == "5.1.2.3"
    assert data["strap"]["unsynced_hours"] == 2.0

    # StrapNotPaired triggers pairing_help
    unpaired = server(demo=False, strap_factory=lambda: FakeStrapLink(enter_error=StrapNotPaired("not paired")))
    code, _, raw = post(unpaired + "/api/strap/status")
    assert code == 200
    err = json.loads(raw)
    assert err["strap"] is None and err["error_kind"] == "not_paired" and err["pairing_help"] is True

    # StrapNotFound triggers pairing_help
    missing = server(demo=False, strap_factory=lambda: FakeStrapLink(enter_error=StrapNotFound("missing")))
    code, _, raw = post(missing + "/api/strap/status")
    assert code == 200
    err2 = json.loads(raw)
    assert err2["error_kind"] == "not_found" and err2["pairing_help"] is True

    # Demo mode refuses POST status check
    demo = server(demo=True)
    code, _, _ = post(demo + "/api/strap/status")
    assert code == 409


def test_sync_progress_and_pairing_guidance(server):
    frames = [_r18_at(1_790_000_000, 1, hr=62), _history_end(b"TOKEN123"), synth.short_metadata(3)]
    base = server(demo=False, strap_factory=lambda: FakeStrapLink(history_frames=frames))
    code, _, _ = post(base + "/api/sync")
    assert code == 202
    done = wait_until(lambda: (s := json.loads(get(base + "/api/sync")[2])) and not s["running"] and s)
    assert done["phase"] == "complete"
    assert done["complete"] is True
    assert done["chunks"] == 1
    assert done["records"] == 1
    assert done["unsynced_hours"] == 2.0

    unpaired = server(demo=False, strap_factory=lambda: FakeStrapLink(enter_error=StrapNotPaired("pair first")))
    code, _, _ = post(unpaired + "/api/sync")
    assert code == 202
    done_err = wait_until(lambda: (s := json.loads(get(unpaired + "/api/sync")[2])) and not s["running"] and s)
    assert done_err["phase"] == "error"
    assert done_err["error_kind"] == "not_paired"
    assert done_err["pairing_help"] is True


def test_strap_busy_prevents_concurrent_ops(server):
    base = server(
        demo=False,
        strap_factory=lambda: FakeStrapLink(live_frames=[synth.realtime_hr(hr=66, rr_ticks=(910,))]),
    )
    code, _, _ = post(base + "/api/live/start")
    assert code == 202
    wait_until(lambda: json.loads(get(base + "/api/live")[2])["phase"] == "streaming")

    code_status, _, raw_status = post(base + "/api/strap/status")
    assert code_status == 409
    assert json.loads(raw_status)["busy"] is True
    assert json.loads(raw_status)["operation"] == "live"

    code_sync, _, raw_sync = post(base + "/api/sync")
    assert code_sync == 409
    assert json.loads(raw_sync)["busy"] is True
    assert json.loads(raw_sync)["operation"] == "live"

    code_stop, _, _ = post(base + "/api/live/stop")
    assert code_stop == 200
    wait_until(lambda: not json.loads(get(base + "/api/live")[2])["running"])

    code_after, _, _ = post(base + "/api/strap/status")
    assert code_after == 200


def test_import_validation_and_success(server, tmp_path):
    base = server(demo=False, max_import_bytes=64 * 1024)

    # Empty upload
    code, _, _ = post(base + "/api/import", data=b"")
    assert code == 400

    # Not a zip
    code, _, raw = post(base + "/api/import", data=b"not a zip file")
    assert code == 400 and "zip" in json.loads(raw)["error"].lower()

    # Zip missing physiological_cycles.csv
    bad_zip = tmp_path / "notes.zip"
    with zipfile.ZipFile(bad_zip, "w") as z:
        z.writestr("notes.txt", "hello")
    code, _, raw = post(base + "/api/import", data=bad_zip.read_bytes())
    assert code == 400 and "physiological_cycles.csv" in json.loads(raw)["error"]

    # Too large
    code, _, _ = post(base + "/api/import", data=b"x" * (65 * 1024))
    assert code == 413

    # Valid export zip (raw upload)
    good_zip = make_zip(tmp_path, CYCLES)
    code, _, raw = post(base + "/api/import", data=good_zip.read_bytes(), headers={"Content-Type": "application/zip"})
    assert code == 200
    res = json.loads(raw)
    assert res["ok"] is True
    assert res["counts"]["cycles"] == 2
    assert res["first"] == "2026-12-01"

    # Multipart upload also works
    boundary = "----offbeattest"
    mp = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="export.zip"\r\n'
        "Content-Type: application/zip\r\n\r\n"
    ).encode("latin1") + good_zip.read_bytes() + f"\r\n--{boundary}--\r\n".encode("latin1")
    code, _, raw = post(
        base + "/api/import",
        data=mp,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    assert code == 200 and json.loads(raw)["counts"]["cycles"] == 2

    # Demo refuses import
    demo = server(demo=True)
    code, _, _ = post(demo + "/api/import", data=good_zip.read_bytes())
    assert code == 409


def test_export_csv_endpoints(server, tmp_path):
    base = server(demo=False)
    # Import synthetic cycles so daily.csv has real rows
    good_zip = make_zip(tmp_path, CYCLES)
    assert post(base + "/api/import", data=good_zip.read_bytes())[0] == 200

    status, ctype, raw = get(base + "/api/export/daily.csv?days=30")
    assert status == 200 and "text/csv" in ctype
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
    assert len(rows) == 30 and "date" in rows[0] and "recovery" in rows[0]

    status, ctype, raw = get(base + "/api/export/seconds.csv?days=7")
    assert status == 200 and "text/csv" in ctype
    sec_rows = list(csv.reader(io.StringIO(raw.decode("utf-8"))))
    assert sec_rows[0] == ["unix_s", "heart_rate", "rr_ms", "skin_temp_c", "spo2_percent", "band_state", "steps"]

    with pytest.raises(urllib.error.HTTPError) as e:
        get(base + "/api/export/daily.csv?days=nope")
    assert e.value.code == 400

    demo = server(demo=True)
    _, _, demo_raw = get(demo + "/api/export/daily.csv?days=5")
    demo_rows = list(csv.DictReader(io.StringIO(demo_raw.decode("utf-8"))))
    assert len(demo_rows) == 5


def test_live_sse_stream_and_unsupported_firmware(server):
    base = server(
        demo=False,
        strap_factory=lambda: FakeStrapLink(live_frames=[synth.realtime_hr(hr=68, rr_ticks=(900, 910))]),
    )
    assert post(base + "/api/live/start")[0] == 202

    events: list[tuple[str, dict]] = []

    def read_sse():
        with urllib.request.urlopen(base + "/api/live/stream", timeout=5) as resp:
            assert "text/event-stream" in resp.headers.get("Content-Type", "")
            ev_name = None
            for raw_line in resp:
                line = raw_line.decode("utf-8").rstrip("\r\n")
                if line.startswith("event: "):
                    ev_name = line[7:]
                elif line.startswith("data: "):
                    events.append((ev_name or "message", json.loads(line[6:])))
                    if ev_name == "done":
                        break

    t = threading.Thread(target=read_sse, daemon=True)
    t.start()
    wait_until(lambda: any(ev == "hr" for ev, _ in events))
    post(base + "/api/live/stop")
    t.join(timeout=3.0)
    hr_payloads = [p for ev, p in events if ev == "hr"]
    assert hr_payloads[0]["hr"] == 68 and hr_payloads[0]["rr"] == [900, 910]
    assert any(ev == "done" for ev, _ in events)

    # No data arrived -> unsupported_firmware flag
    silent = server(demo=False, strap_factory=lambda: FakeStrapLink(live_frames=[]), live_no_data_timeout=0.15)
    assert post(silent + "/api/live/start")[0] == 202
    done = wait_until(lambda: (s := json.loads(get(silent + "/api/live")[2])) and not s["running"] and s)
    assert done["unsupported_firmware"] is True
    assert done["error_kind"] == "unsupported_firmware"

    # Demo refuses live start
    demo = server(demo=True)
    assert post(demo + "/api/live/start")[0] == 409


def test_summarize_endpoint(server):
    no_ml = server(demo=True, ml_available=False)
    info = json.loads(get(no_ml + "/api/summarize")[2])
    assert info["ml_available"] is False
    code, _, raw = post(no_ml + "/api/summarize", data=b'{"days": 7}')
    assert code == 409 and "uv sync --extra ml" in json.loads(raw)["error"]

    with_ml = server(
        demo=True,
        ml_available=True,
        summarizer=lambda days, model: f"Summary of {len(days)} days using {model}.",
    )
    code, _, _ = post(with_ml + "/api/summarize", data=b'{"days": 7}')
    assert code == 202
    done = wait_until(lambda: (s := json.loads(get(with_ml + "/api/summarize")[2])) and not s["running"] and s)
    assert done["phase"] == "done"
    assert done["text"].startswith("Summary of 7 days")

    empty_ml = server(demo=False, ml_available=True, summarizer=lambda days, model: "unused")
    code, _, _ = post(empty_ml + "/api/summarize", data=b'{"days": 7}')
    assert code == 202
    done_empty = wait_until(lambda: (s := json.loads(get(empty_ml + "/api/summarize")[2])) and not s["running"] and s)
    assert done_empty["phase"] == "error" and "No synced" in done_empty["error"]


def test_settings_and_sleep_consistency(server):
    base = server(demo=False, ml_available=False)
    s = json.loads(get(base + "/api/settings")[2])
    assert s["version"] and s["db_path"] and s["ranges"] == [7, 30, 90, 365]
    assert s["ml_available"] is False

    # Circular wraparound check across midnight: 23:50 and 00:10 -> avg 00:00, SD 10m
    sc = metrics.sleep_consistency([
        metrics.Day(date="2026-12-01", sleep_start="23:50", sleep_end="07:50"),
        metrics.Day(date="2026-12-02", sleep_start="00:10", sleep_end="08:10"),
    ])
    assert sc["onset_avg"] == "00:00"
    assert sc["onset_sd_min"] == 10
    assert sc["offset_avg"] == "08:00"
    assert sc["offset_sd_min"] == 10
    assert sc["consistency_pct"] == 89
    assert sc["nights"] == 2
