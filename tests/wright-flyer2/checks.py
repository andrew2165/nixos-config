"""Browser-side checks. The VM uses a throwaway Caddy internal CA."""

import json
import sys
import time
from queue import Empty, Queue
from pathlib import Path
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


def check_monitors(phase):
    api = socketio.Client(reconnection=False)
    saved = Path("/tmp/kuma-monitors.json")
    credentials = {"username": "fixture", "password": "VM-only-Kuma-27!green"}
    monitors = {
        "http": {"name": "Local dashboard", "url": "http://127.0.0.1:3001/", "method": "GET"},
        "ping": {"name": "Tailnet client", "hostname": "100.64.0.2", "ping_count": 1,
                 "ping_numeric": True, "packetSize": 56, "ping_per_request_timeout": 2},
    }
    create = phase == "create"
    state = {} if create else json.loads(saved.read_text())

    def call(event, data):
        result = api.call(event, data, timeout=20)
        assert result["ok"], (event, result.get("msg"))
        return result

    api.connect("http://100.86.9.58:8001", transports=["polling"])
    try:
        assert api.call("needSetup", timeout=10) == create
        if create:
            call("setup", (credentials["username"], credentials["password"]))
        call("login", credentials)
        for kind, settings in monitors.items():
            if create:
                result = call("add", {
                    **settings, "type": kind, "interval": 30, "retryInterval": 30,
                    "timeout": 10, "maxretries": 0, "accepted_statuscodes": ["200-299"],
                    "notificationIDList": {}, "conditions": [], "active": True, "maxredirects": 5,
                })
                state[kind] = {"id": int(result["monitorID"])}
            monitor = call("getMonitor", state[kind]["id"])["monitor"]
            assert monitor["name"] == settings["name"] and monitor["active"]
            assert monitor["type"] == kind
            target = "hostname" if kind == "ping" else "url"
            assert monitor[target] == settings[target]

        # Subscribe only to live events after login. Never accept heartbeatList history.
        events = Queue()
        api.on("heartbeat", events.put)
        wait_for_beats(events, state, phase)
        saved.write_text(json.dumps(state))
    finally:
        api.disconnect()


def wait_for_beats(events, state, phase, timeout=90):
    expected = {"http": 1, "ping": 0 if phase == "blocked" else 1}
    by_id = {entry["id"]: kind for kind, entry in state.items()}
    assert len(by_id) == 2
    deadline = time.monotonic() + timeout
    last = {}
    while expected:
        try:
            beat = events.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            raise AssertionError(f"{phase}: missing statuses {expected}, last seen {last}") from None
        kind = by_id.get(int(beat["monitorID"]))
        if kind not in expected or beat["time"] <= state[kind].get("time", ""):
            continue
        last[kind] = beat["status"]
        if beat["status"] == expected[kind]:
            state[kind]["time"] = beat["time"]
            del expected[kind]


if sys.argv[1] in ("create", "verify", "blocked", "restored"):
    check_monitors(sys.argv[1])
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
