"""Isolated OIDC issuer and two distinguishable application backends."""

import base64
import hashlib
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "http://issuer.test:1411"
CLIENTS = {"generic_test": "test", "mealie": "mealie", "test-two": "test-two"}
USER = dict(sub="alice", email="alice@lab.test", email_verified=True, name="Alice")
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
codes = {}


def fields(data):
    return {key: values[0] for key, values in parse_qs(data).items()}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Keep authorization codes out of the test log.

    def reply(self, data, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        url = urlsplit(self.path)
        port = self.server.server_port
        if self.path == "/outage-count" and self.client_address[0] == "127.0.0.1":
            return self.reply({"count": getattr(self.server, "outage_hits", 0)})
        if self.path == "/probe?wf2=outage":
            self.server.outage_hits = getattr(self.server, "outage_hits", 0) + 1
        if port != 1411 or url.path == "/probe":
            return self.reply(dict(backend=port, path=self.path))
        if url.path == "/.well-known/openid-configuration":
            return self.reply(dict(
                issuer=ISSUER, authorization_endpoint=ISSUER + "/authorize",
                token_endpoint=ISSUER + "/token", userinfo_endpoint=ISSUER + "/userinfo",
                jwks_uri=ISSUER + "/jwks", response_types_supported=["code"],
                subject_types_supported=["public"], id_token_signing_alg_values_supported=["RS256"],
            ))
        if url.path == "/jwks":
            return self.reply({"keys": [dict(PUBLIC, kid="fixture", alg="RS256", use="sig")]})
        if url.path == "/userinfo":
            return self.reply(USER)
        if url.path != "/authorize":
            return self.reply({}, 404)
        params = fields(url.query)
        client = params["client_id"]
        callback = params["redirect_uri"]
        if client not in CLIENTS or callback != (
            f"https://{CLIENTS[client]}.lab.test/caddy-security/oauth2/{client}/authorization-code-callback"
        ):
            return self.reply({"error": "invalid_redirect"}, 400)
        code = "wf2-secret-code-" + secrets.token_hex(16)
        codes[code] = params
        self.send_response(302)
        self.send_header("Location", callback + "?" + urlencode(dict(code=code, state=params["state"])))
        self.end_headers()

    def do_POST(self):
        if self.server.server_port == 9925 and self.path == "/upload":
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 5 * 1024 * 1024:
                return self.reply({}, 413)
            body = self.rfile.read(size)
            return self.reply({"size": len(body), "sha256": hashlib.sha256(body).hexdigest()})
        form = fields(self.rfile.read(int(self.headers["Content-Length"])).decode())
        request = codes.pop(form.get("code"), None)
        if self.path != "/token" or not request:
            return self.reply({"error": "invalid_grant"}, 400)
        client, secret = form.get("client_id"), form.get("client_secret")
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Basic "):
            client, secret = base64.b64decode(auth[6:]).decode().split(":", 1)
        if (client != request["client_id"] or secret != "fixture-" + client
                or form.get("redirect_uri") != request["redirect_uri"]):
            return self.reply({"error": "invalid_client"}, 401)
        now = int(time.time())
        claims = dict(USER, iss=ISSUER, aud=client, exp=now + 3600, iat=now,
                      nonce=request.get("nonce"), preferred_username="alice")
        token = jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "fixture"})
        self.reply(dict(id_token=token, access_token="wf2-secret-access",
                        refresh_token="wf2-secret-refresh", token_type="Bearer", expires_in=3600))


if __name__ == "__main__":
    for port in (8096, 9925):
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 1411), Handler).serve_forever()
