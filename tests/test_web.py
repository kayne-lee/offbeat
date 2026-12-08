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
    with pytest.raises(urllib.error.HTTPError) as e:
        get(base + "/api/day?date=yesterday")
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
