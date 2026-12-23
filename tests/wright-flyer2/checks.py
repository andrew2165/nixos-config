"""Browser-side checks. The VM uses a throwaway Caddy internal CA."""

import hashlib
import json
import sys
import time
import uuid
from http.cookiejar import MozillaCookieJar
from queue import Empty, Queue
from pathlib import Path
from threading import Event
from urllib.parse import urlsplit

import requests
import socketio

CA = "/tmp/caddy-root.crt"


def check_site(host, expected):
    url = f"https://{host}.lab.test/probe?from=lab"
    response = requests.get(url, verify=CA, timeout=8)
    assert response.status_code == 200, (host, response.status_code)
    assert response.url == url, (host, urlsplit(response.url).path)
    if host in ("mealie", "test", "test-two"):
        assert response.history[0].status_code == 302
        realm = "generic_test" if host == "test" else host
        paths = [urlsplit(r.url) for r in response.history]
        assert any(p.hostname == "issuer.test" and p.path == "/authorize" for p in paths)
        assert any(p.hostname == f"{host}.lab.test" and p.path ==
                   f"/caddy-security/oauth2/{realm}/authorization-code-callback" for p in paths)
    if isinstance(expected, int):
        assert response.json() == {"backend": expected, "path": "/probe?from=lab"}
    else:
        assert expected in response.text


def check_log_request():
    params = {key: "wf2-secret-" + key for key in (
        "api_key", "code", "state", "access_token", "refresh_token", "id_token"
    )}
    params["trace"] = uuid.uuid4().hex
    for host in ("jellyfin", "id", "mealie", "test", "test-two"):
        response = requests.get(
            f"https://{host}.lab.test/probe", params=params, verify=CA, timeout=8,
            headers={"Referer": "https://test.lab.test/?code=wf2-secret-referer"},
            allow_redirects=False,
        )
        if host in ("mealie", "test", "test-two"):
            assert response.status_code == 302
        else:
            # Redaction must preserve the upstream request.
            assert response.status_code == 200
            assert response.json()["path"] == response.request.path_url
    print(params["trace"])


def check_monitor(create):
    api = socketio.Client(reconnection=False)
    saved = Path("/tmp/kuma-monitors.json")
    credentials = {"username": "fixture", "password": "VM-only-Kuma-27!green"}
    name = "Tailnet HTTP fixture"
    url = "http://monitor.lab.test:9925/probe"
    state = {} if create else json.loads(saved.read_text())

    def call(event, data):
        result = api.call(event, data, timeout=20)
        assert result["ok"], (event, result.get("msg"))
        return result

    # Kuma awaits sendInfo before registering its Socket.IO RPC handlers.
    ready = Event()
    api.on("info", lambda _info: ready.set())
    api.connect("http://100.86.9.58:8001", transports=["polling"])
    try:
        assert ready.wait(15), "Kuma did not finish initializing the socket"
        assert api.call("needSetup", timeout=10) == create
        if create:
            call("setup", (credentials["username"], credentials["password"]))
        call("login", credentials)
        if create:
            result = call("add", {
                "type": "http", "name": name, "url": url, "method": "GET",
                "interval": 30, "retryInterval": 30, "timeout": 10, "maxretries": 0,
                "accepted_statuscodes": ["200-299"], "notificationIDList": {},
                "conditions": [], "active": True, "maxredirects": 5,
            })
            state["id"] = int(result["monitorID"])
        monitor = call("getMonitor", state["id"])["monitor"]
        assert monitor["name"] == name and monitor["active"]
        assert monitor["type"] == "http" and monitor["url"] == url

        # Subscribe only to live events after login. Never accept heartbeatList history.
        events = Queue()
        api.on("heartbeat", events.put)
        state["time"] = wait_for_http(events, state)
        saved.write_text(json.dumps(state))
    finally:
        api.disconnect()


def wait_for_http(events, state, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            beat = events.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            break
        if (int(beat["monitorID"]) == state["id"] and beat["status"] == 1
                and beat["time"] > state.get("time", "")):
            return beat["time"]
    raise AssertionError(f"No fresh UP heartbeat for HTTP monitor {state['id']}")


def check_resilience(phase):
    # Preserve only the disposable VM client's cookies between driver steps.
    jar = Path("/run/wf2-session.cookies")
    with requests.Session() as session:
        session.verify = CA
        session.cookies = MozillaCookieJar(str(jar))
        mealie = "https://mealie.lab.test"
        if phase == "login":
            response = session.get(mealie + "/probe", timeout=10)
            assert response.history and response.status_code == 200
            assert response.json()["backend"] == 9925
            jar.touch(mode=0o600, exist_ok=True)
            session.cookies.save(ignore_discard=True)
        else:
            session.cookies.load(ignore_discard=True)

        for host, port in (("mealie", 9925), ("id", 1411)):
            path = f"/probe?wf2={phase}"
            response = session.get(f"https://{host}.lab.test{path}", timeout=8, allow_redirects=False)
            if phase == "outage":
                assert response.status_code == 500, (host, response.status_code)
                direct = requests.get(f"http://127.0.0.1:{port}/outage-count", timeout=3)
                assert direct.json()["count"] == 0, f"{host} received a request during the outage"
            else:
                assert response.status_code == 200, (host, response.status_code)
                assert response.json() == {"backend": port, "path": path}

        if phase == "recovered":
            jar.unlink()
            # Cross the 1 MiB inspection boundary and check the full upstream body.
            for size in (2**20 - 1, 2**20, 4 * 2**20 + 37):
                body = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
                upload = session.post(
                    mealie + "/upload", data=body, headers={"Content-Type": "application/octet-stream"},
                    timeout=30, allow_redirects=False,
                )
                assert upload.status_code == 200, (size, upload.status_code)
                assert upload.json() == {"size": size, "sha256": hashlib.sha256(body).hexdigest()}
                print(f"WF2 verified {size} upload bytes")


def benchmark():
    # Reuse the same TLS session and exclude the first few warmup requests.
    samples = []
    with requests.Session() as session:
        for i in range(55):
            start = time.perf_counter()
            result = session.get("https://jellyfin.lab.test/probe", verify=CA, timeout=8)
            elapsed = (time.perf_counter() - start) * 1000
            assert result.status_code == 200 and result.json()["backend"] == 8096
            if i >= 5:
                samples.append(elapsed)
    samples.sort()
    print(f"n={len(samples)} p50={samples[24]:.2f}ms p95={samples[47]:.2f}ms")


if sys.argv[1] in ("login", "outage", "recovered"):
    check_resilience(sys.argv[1])
elif sys.argv[1] == "benchmark":
    benchmark()
elif sys.argv[1] in ("create", "verify"):
    check_monitor(sys.argv[1] == "create")
elif sys.argv[1] == "log-request":
    check_log_request()
elif sys.argv[1] == "forbidden":
    denied = requests.get("https://mealie.lab.test/probe", verify=CA, timeout=8)
    assert denied.status_code == 403
    assert any(urlsplit(r.url).path == "/authorize" for r in denied.history)
elif sys.argv[1] == "offline":
    offline = requests.get("https://jellyfin.lab.test/probe", verify=CA, timeout=8)
    assert offline.status_code == 502
elif sys.argv[1] == "proxy":
    check_site("id", 1411)
    check_site("jellyfin", 8096)
    check_site("mealie", 9925)
    check_site("test", "Hello, world! (101)")
    check_site("test-two", "Hello Test Number Two!")
elif sys.argv[1] == "kuma":
    base = "http://100.86.9.58:8001"
    ui = requests.get(base, timeout=5)
    assert ui.status_code == 200 and "Uptime Kuma" in ui.text
    handshake = requests.get(base + "/socket.io/?EIO=4&transport=polling", timeout=5)
    assert handshake.status_code == 200 and handshake.text.startswith("0")
    assert json.loads(handshake.text[1:])["sid"]
else:
    raise ValueError(sys.argv[1])
