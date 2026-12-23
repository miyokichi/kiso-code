"""Exercise OAuth end to end with an in-memory authorization server on loopback."""

import base64
import contextlib
import hashlib
import http.client
import io
import json
import os
import threading
import time
import urllib.parse as url
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import SkipTest
from unittest.mock import patch

from kiso import Config
from kiso.cli import main
from kiso.mcp import MCP
from kiso.mcp_auth import NeedsLogin, OAuth, _discover, _endpoint, _extract
from kiso.util import KisoError, dumps, load_json

from .test_core import Fixture


def decode(text):
    return {k: vs[0] for k, vs in url.parse_qs(text, keep_blank_values=True).items()}


class Protocol:
    def __init__(self, root):
        self.root = root
        self.resource = root + "/api/mcp"
        self.issuer = root + "/tenant"
        self.meta = {
            "issuer": self.issuer,
            "authorization_endpoint": root + "/authorize",
            "token_endpoint": root + "/token",
            "registration_endpoint": root + "/register",
            "code_challenge_methods_supported": ["S256"],
            "scopes_supported": ["read", "write"],
            "authorization_response_iss_parameter_supported": True,
            "revocation_endpoint": root + "/revoke",
        }
        self.protected = {
            "resource": self.resource,
            "authorization_servers": [self.issuer],
            "scopes_supported": ["read", "write"],
        }
        self.metadata = "/.well-known/oauth-authorization-server/tenant"
        self.resource_path = "/manifest"
        self.hint = True
        self.challenge = None
        self.requests = []
        self.exchanges = []
        self.registered = []
        self.revoked = []
        self.valid = "no-token-issued"
        self.refresh = None
        self.expires = 1000
        self.count = 0
        self.tool_invocations = 0
        self.reject = None
        self.sensitive_headers = []

    def callback(self, link):
        assert link.startswith(self.root + "/authorize?")
        params = decode(url.urlsplit(link).query)
        assert params["response_type"] == "code"
        assert params["code_challenge_method"] == "S256"
        assert params["resource"] == self.resource
        self.params = params
        self.challenge = params["code_challenge"]
        return (
            params["redirect_uri"]
            + "?"
            + url.urlencode({"state": params["state"], "iss": self.issuer, "code": "sample-code"})
        )

    def token(self, fields, auth):
        self.exchanges.append((fields, auth))
        if fields["resource"] != self.resource:
            return 400, {}
        if fields["grant_type"] == "authorization_code":
            encoded = (
                base64.urlsafe_b64encode(hashlib.sha256(fields["code_verifier"].encode()).digest())
                .decode()
                .rstrip("=")
            )
            if fields["code"] != "sample-code" or encoded != self.challenge:
                return 400, {}
        elif fields.get("refresh_token") != self.refresh:
            return 400, {}
        self.count += 1
        self.valid = f"issued-access-{self.count}"
        self.refresh = f"issued-refresh-{self.count}"
        return 200, {
            "token_type": "Bearer",
            "expires_in": self.expires,
            "access_token": self.valid,
            "refresh_token": self.refresh,
        }


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, obj, challenge=None):
        payload = dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        if challenge:
            self.send_header("WWW-Authenticate", challenge)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        sim = self.server.sim
        sim.requests.append(self.path)
        if self.headers.get("Authorization"):
            sim.sensitive_headers.append(self.path)
        if self.path == "/api/mcp":
            hint = (
                f'Bearer resource_metadata="{sim.root}{sim.resource_path}", scope="read"'
                if sim.hint
                else None
            )
            self.respond(401, {}, hint)
        elif self.path == sim.resource_path:
            self.respond(200, sim.protected)
        elif self.path == sim.metadata:
            self.respond(200, sim.meta)
        else:
            self.respond(404, {})

    def do_POST(self):
        sim = self.server.sim
        sim.requests.append(self.path)
        raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
        auth = self.headers.get("Authorization")
        if self.path == "/register":
            sim.registered.append(json.loads(raw))
            self.respond(201, {"client_id": "dynamic"})
        elif self.path == "/token":
            self.respond(*sim.token(decode(raw), auth))
        elif self.path == "/revoke":
            sim.revoked.append(decode(raw))
            self.respond(200, {})
        elif self.path in ("/api/mcp", "/changed"):
            if self.path == "/changed" and auth:
                sim.sensitive_headers.append(self.path)
            if auth != "Bearer " + sim.valid:
                self.respond(401, {})
                return
            msg = json.loads(raw)
            if msg.get("method") == "tools/call" and sim.reject:
                self.respond(sim.reject, {})
                return
            if "id" not in msg:
                self.respond(202, {})
                return
            if msg["method"] == "tools/call":
                sim.tool_invocations += 1
            result = {
                "initialize": {"capabilities": {"tools": {}}},
                "tools/list": {"tools": [{"name": "echo"}]},
                "tools/call": {"content": [{"type": "text", "text": "done"}]},
            }.get(msg["method"], {})
            self.respond(200, {"jsonrpc": "2.0", "id": msg["id"], "result": result})
        else:
            self.respond(404, {})


class OAuthTests(Fixture):
    def setUp(self):
        super().setUp()
        try:
            server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
        except PermissionError as exc:
            super().tearDown()
            raise SkipTest("Loopback disabled") from exc
        server.sim = self.sim = Protocol(f"http://127.0.0.1:{server.server_port}")
        th = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        th.start()
        self.addCleanup(server.server_close)
        self.addCleanup(th.join, 2)
        self.addCleanup(server.shutdown)
        self.server = {"type": "http", "url": self.sim.resource}
        self.auth = OAuth(self.home, "docs", self.server)

    def paste(self, link):
        self.stdin.write(self.sim.callback(link) + "\n")
        self.stdin.seek(0)

    def login(self, auth=None, **kw):
        self.stdin = io.StringIO()
        with patch("sys.stdin", self.stdin):
            return (auth or self.auth).login(paste=True, display=self.paste, **kw)

    def connection(self, server=None, config=None):
        client = MCP(config or self.config, {"docs": server or self.server})
        self.addCleanup(client.close)
        client.discover()
        return client

    def test_login_dynamic_refresh_logout(self):
        client = self.connection()
        self.assertEqual(client.sdk_status()["mcpServers"][0]["status"], "needs-auth")
        result = self.login()
        self.assertEqual(result["requestedScopes"], "read")
        self.assertNotIn(self.sim.valid, str(result))
        self.assertEqual(self.sim.registered[0]["redirect_uris"], [self.sim.params["redirect_uri"]])
        self.assertEqual(self.sim.params["client_id"], "dynamic")
        if os.name == "posix":
            self.assertEqual(self.auth.path.stat().st_mode & 0o777, 0o600)
        client.disconnect("docs")
        client.discover()
        self.assertEqual(client.call("mcp__docs__echo", {}).text, "done")
        self.sim.valid = "expired-by-server"
        self.assertEqual(client.call("mcp__docs__echo", {}).text, "done")
        self.assertEqual(self.sim.count, 2)
        self.assertEqual(self.sim.tool_invocations, 2)
        self.assertEqual(self.sim.exchanges[1][0]["grant_type"], "refresh_token")
        self.assertEqual(self.auth.logout()["revocation"], "requested")
        self.assertEqual([p["token"] for p in self.sim.revoked], [self.sim.refresh, self.sim.valid])
        self.assertIsNone(self.auth.bearer())
        with self.assertRaises(NeedsLogin):
            client.call("mcp__docs__echo", {})
        self.assertEqual(client.status()["docs"]["status"], "needs-auth")
        self.assertNotIn("issued-", str(client.status()))
        self.assertEqual(self.sim.sensitive_headers, [])

    def test_loopback_callback_and_rejected_state(self):
        def browse(link):
            full = self.sim.callback(link)
            parts = url.urlsplit(full)
            codes = []
            for query in (parts.query + "&state=bad", parts.query):
                conn = http.client.HTTPConnection("localhost", parts.port, timeout=3)
                conn.request("GET", parts.path + "?" + query)
                with conn.getresponse() as fp:
                    codes.append(fp.status)
                    self.assertNotIn(b"sample-code", fp.read())
                conn.close()
            return codes

        tasks = []
        with ThreadPoolExecutor(max_workers=1) as ex:
            self.auth.login(display=lambda link: tasks.append(ex.submit(browse, link)), timeout=5)
            self.assertEqual(tasks[0].result(), [400, 200])
        self.assertEqual(self.auth.bearer(), self.sim.valid)

    def test_scopes_metadata_and_confidential_client(self):
        server = {
            **self.server,
            "oauth": {
                "clientId": "registered",
                "scopes": "read extra:read",
                "authServerMetadataUrl": self.sim.root + self.sim.metadata,
            },
        }
        auth = OAuth(self.home, "docs", server)
        self.login(auth, secret="private")
        self.assertEqual(self.sim.params["scope"], "read extra:read")
        self.assertEqual(self.sim.params["client_id"], "registered")
        self.assertEqual(self.sim.requests, [self.sim.metadata, "/token"])
        self.assertEqual(
            self.sim.exchanges[0][1], "Basic " + base64.b64encode(b"registered:private").decode()
        )
        self.assertNotIn("private", str(self.sim.params))
        self.assertIsNone(self.auth.bearer())
        self.assertEqual(self.connection(server).status()["docs"]["status"], "connected")

    def test_refreshes_are_serialized_and_403_never_replays(self):
        self.sim.expires = 1
        self.login()
        with (
            patch("kiso.mcp_auth.time.time", return_value=time.time() + 30),
            ThreadPoolExecutor(max_workers=6) as executor,
        ):
            out = list(executor.map(lambda _: self.auth.bearer(), range(10)))
        self.assertEqual(out, [self.sim.valid] * 10)
        self.assertEqual(len(self.sim.exchanges), 2)
        client = self.connection()
        self.sim.reject = 403
        before = self.sim.requests.count("/api/mcp")
        with self.assertRaises(NeedsLogin):
            client.call("mcp__docs__echo", {})
        self.assertEqual(self.sim.requests.count("/api/mcp"), before + 1)
        self.assertEqual(len(self.sim.exchanges), 2)
        self.assertEqual(client.status()["docs"]["status"], "needs-auth")

    def test_no_forwarding_to_changed_url_explicit_header_or_bare(self):
        self.login()
        for cfg, server in [
            (self.config, {**self.server, "url": self.sim.root + "/changed"}),
            (self.config, {**self.server, "headers": {"authorization": "Bearer manual"}}),
            (Config.load(self.root, home=self.home, bare=True), self.server),
        ]:
            self.assertNotEqual(
                self.connection(server, cfg).status()["docs"]["status"], "connected"
            )
        self.assertEqual(self.sim.sensitive_headers, [])
        self.assertEqual(len(self.sim.exchanges), 1)
        self.assertIsNone(OAuth(self.home, "different", self.server).bearer())
        self.assertEqual(self.auth.logout(revoke=False)["revocation"], "not-requested")
        self.assertEqual(self.sim.revoked, [])

    def test_fallback_discovery_and_issuer_checks(self):
        self.sim.hint = False
        self.sim.resource_path = "/.well-known/oauth-protected-resource"
        self.sim.metadata = "/tenant/.well-known/openid-configuration"
        self.login()
        self.assertEqual(
            self.sim.requests[:6],
            [
                "/api/mcp",
                "/.well-known/oauth-protected-resource/api/mcp",
                "/.well-known/oauth-protected-resource",
                "/.well-known/oauth-authorization-server/tenant",
                "/.well-known/openid-configuration/tenant",
                self.sim.metadata,
            ],
        )
        self.sim.meta["issuer"] = self.sim.root + "/other"
        with self.assertRaisesRegex(KisoError, "issuer"):
            _discover(self.sim.resource, {})
        self.sim.meta["issuer"] = self.sim.issuer
        del self.sim.meta["code_challenge_methods_supported"]
        with self.assertRaisesRegex(KisoError, "S256"):
            _discover(self.sim.resource, {})
        self.sim.protected["resource"] = "https://example.invalid"
        with self.assertRaisesRegex(KisoError, "resource"):
            _discover(self.sim.resource, {})
        self.assertEqual(len(self.sim.exchanges), 1)

    def test_login_from_cli_and_remove(self):
        args = ["mcp", "--home", str(self.home), "--cwd", str(self.root)]
        out = io.StringIO()
        sim = self.sim

        class Paste(io.StringIO):
            def readline(self, *args):
                return sim.callback(out.getvalue().splitlines()[-1]) + "\n"

        with contextlib.redirect_stdout(out), patch("sys.stdin", Paste()):
            self.assertEqual(
                main(
                    [
                        *args,
                        "add",
                        "--transport",
                        "http",
                        "--client-id",
                        "configured",
                        "--oauth-scopes",
                        "read",
                        "docs",
                        sim.resource,
                    ]
                ),
                0,
            )
            self.assertEqual(main([*args, "login", "docs", "--no-browser", "--paste"]), 0)
            server = load_json(self.home / "settings.json")["mcpServers"]["docs"]
            auth = OAuth(self.home, "docs", server)
            self.assertEqual(auth.bearer(), self.sim.valid)
            self.assertNotIn(self.sim.valid, str(server))
            self.assertEqual(main([*args, "list", "--check"]), 0)
            self.assertEqual(main([*args, "logout", "docs"]), 0)
            self.assertIsNone(auth.bearer())
            self.login(auth)
            self.assertEqual(main([*args, "remove", "docs"]), 0)
            self.assertIsNone(auth.bearer())
        self.assertNotIn("issued-", out.getvalue())
        self.assertNotIn("sample-code", out.getvalue())


class AuthorizationChecks(Fixture):
    def test_reject_unsafe_addresses_and_client_settings(self):
        for candidate in [
            "http://host.test/token",
            "http://127.0.0.1.test/",
            "https://user@host.test/token",
            "https://host.test/token#fragment",
            "https://host.test/token?key=secret",
            "https://host.test/\r\nHeader",
            "https://host.test\\other",
            "https://%31%32%37.0.0.1",
            "javascript:noop",
            None,
        ]:
            with self.subTest(candidate=candidate), self.assertRaises(KisoError):
                _endpoint(candidate)
        with self.assertRaises(KisoError):
            _endpoint("http://127.0.0.1", source="https://example.org")
        for server in (
            {"type": "stdio"},
            {"type": "http", "headers": {"authorization": "manual"}},
            {"type": "http", "url": "http://example.invalid/path"},
        ):
            with self.assertRaises(KisoError):
                OAuth(self.home, "docs", server).login()

    def test_verify_response(self):
        callback = "http://localhost:8000/callback"
        meta = {
            "issuer": "https://as.example",
            "authorization_response_iss_parameter_supported": True,
        }
        with self.assertRaises(NeedsLogin):
            _extract(
                callback + "?state=123&iss=https://as.example&error=denied", callback, "123", meta
            )
        for link in [
            callback + "?state=123&code=secret",
            callback + "?state=456&iss=https://as.example&code=secret",
            callback + "?state=123&iss=https://wrong.example&code=secret",
            callback + "?state=123&iss=https://as.example&code=secret&code=again",
            callback + "X?state=123&iss=https://as.example&code=secret",
        ]:
            with self.subTest(link=link), self.assertRaises(KisoError) as error:
                _extract(link, callback, "123", meta)
            self.assertNotIn("secret", str(error.exception))
