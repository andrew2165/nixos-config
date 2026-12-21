"""Run inside the client VM. Only IDs and public keys persist between phases."""

import gzip
import hashlib
import io
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

HOST = "100.122.79.75"
LAN = "192.168.50.1"
PORTS = {
    "anki-server": 8080,
    "planka": 1337,
    "pocket-id": 1411,
    "paperless": 8092,
    "mealie": 9925,
}


def app_url(name):
    host = "pocket-id.test" if name == "pocket-id" else HOST
    return f"http://{host}:{PORTS[name]}"


def check_network():
    # Prove both paths are live before trusting any negative results.
    for host in (HOST, LAN):
        subprocess.run(["ping", "-c", "1", "-W", "3", host], check=True)

    with socket.create_connection((HOST, 22), timeout=5) as ssh:
        assert ssh.recv(128).startswith(b"SSH-"), "Missing SSH greeting"

    # Some images report running before their HTTP server is ready.
    # Retry only harmless reads, never a record creation.
    for name in PORTS:
        url = app_url(name) + ("/health" if name == "anki-server" else "/")
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            try:
                response = requests.get(url, timeout=5, allow_redirects=False)
                if 200 <= response.status_code < 400:
                    break
            except requests.ConnectionError:
                pass
            time.sleep(2)
        else:
            raise AssertionError(f"{name} did not serve its home page")

    for host in (HOST, LAN):
        blocked = [80, 443, 5432, 6379]
        if host == LAN:
            blocked.extend([22, *PORTS.values()])
        for port in blocked:
            try:
                with socket.create_connection((host, port), timeout=2):
                    raise AssertionError(f"Unexpected TCP listener on {host}:{port}")
            except (ConnectionRefusedError, TimeoutError):
                pass


def request(session, method, url, **kwargs):
    response = session.request(method, url, timeout=20, allow_redirects=False, **kwargs)
    if not 200 <= response.status_code < 300:
        raise AssertionError(f"{method} {url} returned HTTP {response.status_code}")
    return response


def anki(session, base, saved):
    # Use the sync client's multipart login protocol. Never log or save the key.
    for password, expected in (("wrong", 403), ("Anki-VM-Only-Password-1234", 200)):
        data = json.dumps({"u": "admin", "p": password}).encode()
        result = session.post(
            base + "/sync/hostKey",
            data={"c": "1"},
            files={"data": ("data", gzip.compress(data))},
            timeout=15,
            allow_redirects=False,
        )
        assert result.status_code == expected, result.status_code
    assert result.json()["key"]
    return True


def mealie(session, base, saved):
    login = request(
        session,
        "POST",
        base + "/api/auth/token",
        data={
            "username": "changeme@example.com",
            "password": "MyPassword",
        },
    ).json()
    session.headers["Authorization"] = "Bearer " + login["access_token"]
    recipes = base + "/api/recipes"
    if saved is None:
        saved = request(
            session, "POST", recipes, json={"name": "Integration Soup"}
        ).json()
    recipe = request(session, "GET", f"{recipes}/{saved}").json()
    assert recipe["name"] == "Integration Soup", recipe["name"]
    return saved


def planka_login(session, base, first_boot):
    url = base + "/api/access-tokens"
    response = session.post(
        url,
        json={
            "emailOrUsername": "fixture@example.com",
            "password": "Planka-Test-Only-123",
        },
        timeout=20,
        allow_redirects=False,
    )
    if 200 <= response.status_code < 300:
        return response.json()["item"]
    if response.status_code != 403:
        raise AssertionError(f"Planka login returned HTTP {response.status_code}")

    # Only exercise onboarding for the disposable account on its first boot.
    # Never submit custom terms, another challenge, or a changed template.
    challenge = response.json()
    if not first_boot or challenge.get("message") != "Terms acceptance required":
        raise AssertionError(f"Planka login refused: {challenge.get('message')}")
    terms = request(session, "GET", base + "/api/terms?language=en-US").json()["item"]
    # PLANKA v2.3.1 server/terms/_template/en-US.md
    template = "03f07fa4887405919f0a569871c5bed69e5fc2e7045b186145dbd8ca09c2351a"
    if hashlib.sha256(terms["content"].encode()).hexdigest() != template:
        raise AssertionError("Unexpected Planka terms, stopping fixture login")
    return request(
        session,
        "POST",
        url + "/accept-terms",
        json={"pendingToken": challenge["pendingToken"], "signature": template},
    ).json()["item"]


def planka(session, base, saved):
    def create(path, **fields):
        return request(session, "POST", base + "/api/" + path, json=fields).json()[
            "item"
        ]

    token = planka_login(session, base, first_boot=saved is None)
    session.headers["Authorization"] = "Bearer " + token
    if saved is None:
        project = create("projects", name="Integration", type="private")
        board = create(
            f"projects/{project['id']}/boards", name="Kitchen", position=65536
        )
        column = create(
            f"boards/{board['id']}/lists", name="Today", type="active", position=65536
        )
        card = create(
            f"lists/{column['id']}/cards",
            name="Make soup",
            type="project",
            position=65536,
        )
        saved = card["id"]
    item = request(session, "GET", f"{base}/api/cards/{saved}").json()["item"]
    assert item["name"] == "Make soup", item["name"]
    return saved


def pocket_id(session, base, saved):
    metadata = request(
        session, "GET", base + "/.well-known/openid-configuration"
    ).json()
    assert metadata["issuer"] == base, metadata["issuer"]
    # Never follow discovery URLs outside the simulated network.
    for field in ("jwks_uri", "authorization_endpoint", "token_endpoint"):
        assert metadata[field].startswith(base + "/"), metadata[field]
    keys = request(session, "GET", metadata["jwks_uri"]).json()["keys"]
    public_keys = sorted(key["kid"] for key in keys)
    assert public_keys and all(public_keys), "Missing signing keys"
    if saved is not None:
        assert saved == public_keys, "Signing keys changed during reboot"

    users = base + "/api/admin/users"
    anonymous = session.get(users, allow_redirects=False, timeout=10)
    assert anonymous.status_code in (401, 403), anonymous.status_code
    session.headers["X-API-Key"] = "pocket-integration-test-only"
    request(session, "GET", users).json()
    return public_keys


def scanned_page():
    # A PNG contains no text layer. A match in the API requires actual OCR.
    page = Image.new("RGB", (1800, 1200), "white")
    font = ImageFont.truetype("/etc/test-font.ttf", 72)
    draw = ImageDraw.Draw(page)
    for line, text in enumerate(("Kitchen inventory", "Tomato soup", "Fresh carrots")):
        draw.text((120, 160 + line * 150), text, font=font, fill="black")
    output = io.BytesIO()
    page.save(output, format="PNG", dpi=(300, 300))
    return output.getvalue()


def paperless(session, base, saved):
    token = request(
        session,
        "POST",
        base + "/api/token/",
        data={
            "username": "fixture",
            "password": "Paperless-Test-Only-123",
        },
    ).json()["token"]
    session.headers["Authorization"] = "Token " + token
    documents = base + "/api/documents/"
    if saved is None:
        request(
            session,
            "POST",
            documents + "post_document/",
            files={"document": ("inventory.png", scanned_page(), "image/png")},
        )
        # The upload queues a Celery job. Wait for it to commit a document.
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            results = request(session, "GET", documents).json()["results"]
            if results:
                saved = results[0]["id"]
                break
            time.sleep(3)
        else:
            raise AssertionError(
                "Paperless did not finish ingestion within four minutes"
            )

    document = request(session, "GET", f"{documents}{saved}/").json()
    assert "tomato" in document["content"].lower(), (
        "OCR did not recognize the test page"
    )
    original = request(session, "GET", f"{documents}{saved}/download/?original=true")
    assert original.content == scanned_page(), "Stored original differs from upload"
    return saved


def main():
    phase = sys.argv[1]
    if phase == "network":
        check_network()
        return

    checks = {
        "anki-server": anki,
        "mealie": mealie,
        "planka": planka,
        "pocket-id": pocket_id,
        "paperless": paperless,
    }
    name = sys.argv[2]
    state = Path(f"/tmp/{name}.json")
    saved = json.loads(state.read_text()) if phase == "verify" else None
    base = app_url(name)
    with requests.Session() as session:
        result = checks[name](session, base, saved)
    if phase == "create":
        state.write_text(json.dumps(result))


if __name__ == "__main__":
    main()
