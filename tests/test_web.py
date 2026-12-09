import datetime as dt
import json
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from offbeat.store import Store
from offbeat.web.server import App, _handler


@pytest.fixture
def server(tmp_path):
    def start(demo: bool):
        db = tmp_path / "t.db"
        Store(db).close()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(App(str(db), demo)))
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
    day = json.loads(get(base + f"/api/day?date={data['days'][-1]['date']}")[2])
    assert any(m["state"] == "SLEEP" for m in day["minutes"])


def test_sync_refuses_other_sites_and_demo(server):
    base = server(demo=False)
    req = urllib.request.Request(base + "/api/sync", method="POST", headers={"Origin": "https://evil.example"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 403

    demo = server(demo=True)
    req = urllib.request.Request(demo + "/api/sync", method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 409


def test_bad_date_is_a_400(server):
    base = server(demo=False)
    for path in ("/api/day?date=yesterday", "/api/stages?date=yesterday", "/api/stages"):
        with pytest.raises(urllib.error.HTTPError) as e:
            get(base + path)
        assert e.value.code == 400


def test_normals(server):
    empty = json.loads(get(server(demo=False) + "/api/normals?days=7")[2])
    assert empty["demo"] is False and empty["days"] == []

    base = server(demo=True)
    data = json.loads(get(base + "/api/normals?days=10")[2])
    assert data["demo"] is True and len(data["days"]) == 10
    assert (data["window_days"], data["min_days"]) == (28, 14)
    assert data["metrics"]["resting_hr"] == {"label": "Resting heart rate", "unit": "bpm"}
    first = data["days"][0]["metrics"]["resting_hr"]  # the first day shown already has a full window behind it
    assert first["n"] == 28 and first["z"] is not None and first["direction"] in ("above", "below", "same")
    assert "diagnosis" in data["disclaimer"]

    with pytest.raises(urllib.error.HTTPError) as e:
        get(base + "/api/normals?days=lots")
    assert e.value.code == 400


def test_stages_endpoint_empty_demo_and_strap(tmp_path, server):
    # Empty DB
    base = server(demo=False)
    empty = json.loads(get(base + f"/api/stages?date={dt.date.today()}")[2])
    assert empty["available"] is False and empty["epochs"] == [] and empty["totals_min"] is None

    # Demo mode
    demo_base = server(demo=True)
    demo_data = json.loads(get(demo_base + f"/api/stages?date={dt.date.today()}")[2])
    assert demo_data["available"] is True and demo_data["epoch_seconds"] == 30
    assert len(demo_data["epochs"]) > 100
    assert set(demo_data["totals_min"]) == {"wake", "light", "deep", "rem"}

    # Real DB with a synthetic strap night
    from test_sleep_stages import _insert_samples, synthetic_night

    tz = dt.datetime.now().astimezone().tzinfo
    day = dt.date(2026, 12, 2)
    night_start = dt.datetime.combine(day - dt.timedelta(days=1), dt.time(23, 0), tz)
    db = tmp_path / "stages.db"
    store = Store(db)
    _insert_samples(store, synthetic_night(night_start, hours=8.0))
    store.close()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(App(str(db), False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{httpd.server_port}/api/stages?date={day.isoformat()}"
        status, ctype, body = get(url)
        assert status == 200 and "application/json" in ctype
        payload = json.loads(body)
        assert payload["date"] == day.isoformat()
        assert payload["available"] is True
        assert payload["personalized"] is False
        assert payload["model"] == "default"
        assert len(payload["epochs"]) == 960
        assert sum(payload["totals_min"].values()) == pytest.approx(480.0)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_dns_rebinding_host_rejected_and_security_headers_sent(server):
    import http.client
    from urllib.parse import urlparse

    base = server(demo=True)
    port = urlparse(base).port

    # Legitimate local request succeeds and includes defense-in-depth headers.
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/api/info", headers={"Host": f"127.0.0.1:{port}"})
        res = conn.getresponse()
        res.read()
        assert res.status == 200
        assert res.getheader("X-Content-Type-Options") == "nosniff"
        assert res.getheader("X-Frame-Options") == "DENY"
        assert res.getheader("Referrer-Policy") == "no-referrer"

        # DNS rebinding attempt: evil.example resolves to 127.0.0.1, so Host == Origin and Sec-Fetch-Site == same-origin.
        evil_host = f"evil.example:{port}"
        conn.request(
            "GET",
            "/api/summary",
            headers={
                "Host": evil_host,
                "Origin": f"http://{evil_host}",
                "Sec-Fetch-Site": "same-origin",
            },
        )
        res = conn.getresponse()
        res.read()
        assert res.status == 403

        conn.request(
            "POST",
            "/api/sync",
            headers={
                "Host": evil_host,
                "Origin": f"http://{evil_host}",
                "Sec-Fetch-Site": "same-origin",
            },
        )
        res = conn.getresponse()
        res.read()
        assert res.status == 403
    finally:
        conn.close()
