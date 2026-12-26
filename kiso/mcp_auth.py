"""Explicit OAuth login for MCP HTTP transports.

Network discovery runs only during login. Credentials are bound to a specific
server name, URL and OAuth settings. The provider never sees authorization
codes or tokens and MCP redirects are never followed.
"""

from __future__ import annotations

import base64
import contextlib
import getpass
import hashlib
import http.client
import http.server
import json
import re
import secrets
import sqlite3
import sys
import time
import urllib.error
import urllib.parse as url
import urllib.request

from .config import validate_endpoint
from .providers.http import urlopen
from .util import KisoError, digest, dumps, number, secure_dir

MAX_BYTES = 512 * 1024
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class NeedsLogin(KisoError):
    """An explicit user action is needed, never ask during tool discovery."""


def _endpoint(value, *, source=None):
    if (
        not isinstance(value, str)
        or not value.isascii()
        or any(ord(c) < 33 or ord(c) == 127 for c in value)
        or "\\" in value
    ):
        raise KisoError("Invalid OAuth endpoint")
    validate_endpoint(value)
    parsed = url.urlsplit(value)
    if "%" in parsed.netloc or "?" in value or "#" in value:
        raise KisoError("OAuth endpoints cannot contain encoded hosts, queries or fragments")
    if source:
        parent = url.urlsplit(source)
        if parsed.scheme == "http" and parent.scheme != "http":
            raise KisoError("OAuth endpoint is not HTTPS")
        if parsed.hostname in LOOPBACK and parent.hostname not in LOOPBACK:
            raise KisoError("Remote OAuth metadata cannot request a loopback connection")
    return value


def _origin(value):
    p = url.urlsplit(value)
    return p.scheme + "://" + p.netloc.lower()


def _obj(address, data=None, headers=None, *, ignore_missing=False, empty=False):
    _endpoint(address)
    request = urllib.request.Request(
        address, data, {"Accept": "application/json", **(headers or {})}
    )
    try:
        with urlopen(request, 15) as response:
            if empty:
                return {}
            raw = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        e.close()
        if ignore_missing and e.code in (404, 405):
            return None
        raise KisoError(f"OAuth request returned HTTP {e.code}") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise KisoError("Could not reach OAuth server") from None
    if len(raw) > MAX_BYTES:
        raise KisoError("Oversized OAuth response")
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError):
        raise KisoError("Invalid OAuth JSON response") from None
    if not isinstance(obj, dict) or "error" in obj:
        raise KisoError("OAuth server returned an invalid response or refused the request")
    return obj


def _challenge(address):
    # A GET may be a stream. Only inspect the response headers.
    req = urllib.request.Request(address, headers={"Accept": "application/json, text/event-stream"})
    try:
        with urlopen(req, 12):
            return {}
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (401, 403):
            for line in exc.headers.get_all("WWW-Authenticate", []):
                if line.lower().startswith("bearer "):
                    return urllib.request.parse_keqv_list(urllib.request.parse_http_list(line[7:]))
    except (OSError, http.client.HTTPException, ValueError):
        pass
    return {}


def _discover(address, options):
    parent = _origin(address)
    path = url.urlsplit(address).path.rstrip("/")
    pinned = options.get("authServerMetadataUrl")
    scope = None
    if pinned:
        meta = _obj(_endpoint(pinned, source=address))
        issuer = _endpoint(meta.get("issuer"), source=address)
        if _origin(issuer) != _origin(pinned):
            raise KisoError("Configured OAuth metadata and issuer must share an origin")
    else:
        header = _challenge(address)
        scope = header.get("scope")
        prefix = parent + "/.well-known/oauth-protected-resource"
        hint = header.get("resource_metadata")
        candidates = [hint] if hint else [prefix + path, prefix]
        resource = None
        for link in dict.fromkeys(candidates):
            _endpoint(link, source=address)
            if _origin(link) != parent:
                raise KisoError("Use authServerMetadataUrl for a separate resource metadata host")
            resource = _obj(link, ignore_missing=True)
            if resource is not None:
                break
        if resource is None:
            raise KisoError("No protected resource metadata. Set oauth.authServerMetadataUrl.")
        claimed = _endpoint(resource.get("resource"), source=address)
        if _origin(claimed) != parent or url.urlsplit(claimed).path.rstrip("/") not in ("", path):
            raise KisoError("OAuth resource does not match the configured MCP server")
        issuers = resource.get("authorization_servers")
        if not isinstance(issuers, list) or not issuers:
            raise KisoError("Missing MCP authorization server. Set oauth.authServerMetadataUrl.")
        issuer = _endpoint(issuers[0], source=address)
        root = _origin(issuer)
        suffix = url.urlsplit(issuer).path.rstrip("/")
        oidc = "/.well-known/openid-configuration"
        urls = [
            root + "/.well-known/oauth-authorization-server" + suffix,
            root + oidc + suffix,
            root + suffix + oidc,
        ]
        for candidate in dict.fromkeys(urls):
            meta = _obj(candidate, ignore_missing=True)
            if meta is not None:
                break
        if not meta or meta.get("issuer") != issuer:
            raise KisoError("Missing OAuth metadata or unexpected issuer")
        if not scope:
            supported = resource.get("scopes_supported", [])
            if isinstance(supported, list) and all(isinstance(s, str) for s in supported):
                scope = " ".join(supported)
    methods = meta.get("code_challenge_methods_supported")
    if not isinstance(methods, list) or "S256" not in methods:
        raise KisoError("MCP OAuth requires advertised PKCE support for S256")
    for field in ("authorization_endpoint", "token_endpoint"):
        _endpoint(meta.get(field), source=issuer)
    if not scope and pinned and isinstance(meta.get("scopes_supported"), list):
        scope = " ".join(meta["scopes_supported"])
    scope = options.get("scopes", scope or "")
    if (
        not isinstance(scope, str)
        or len(scope) > 4096
        or not re.fullmatch(r"[\x20\x21\x23-\x5b\x5d-\x7e]*", scope)
    ):
        raise KisoError("Expected space-separated OAuth scopes")
    return meta, " ".join(scope.split())


def _extract(callback, expected, state, meta):
    if len(callback) > 16384 or not callback.startswith(expected + "?") or "#" in callback:
        raise KisoError("Unexpected callback URL")
    fields = url.parse_qs(url.urlsplit(callback).query, keep_blank_values=True, max_num_fields=24)
    if any(len(v) != 1 for v in fields.values()):
        raise KisoError("Repeated OAuth callback parameter")
    if not secrets.compare_digest(fields.get("state", [""])[0].encode(), state.encode()):
        raise KisoError("Unexpected OAuth state")
    if (
        "iss" in fields or meta.get("authorization_response_iss_parameter_supported")
    ) and fields.get("iss") != [meta["issuer"]]:
        raise KisoError("Unexpected or missing OAuth issuer")
    if "error" in fields:
        raise NeedsLogin("OAuth authorization was denied")
    code = fields.get("code", [""])[0]
    if not code:
        raise KisoError("Missing OAuth authorization code")
    return code


class _Callback(http.server.BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(3)
        super().setup()

    def do_GET(self):
        server = self.server
        ok = False
        if self.headers.get("Host") == url.urlsplit(server.redirect).netloc:
            try:
                server.result = _extract(
                    "http://" + self.headers["Host"] + self.path,
                    server.redirect,
                    server.state,
                    server.meta,
                )
                ok = True
            except NeedsLogin as exc:
                server.result = exc
            except (ValueError, KisoError):
                pass
        self.send_response(200 if ok else 400)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.end_headers()
        self.wfile.write(
            b"Return to Kiso. This page can be closed."
            if ok
            else b"Invalid or denied authorization."
        )

    def log_message(self, *args):
        pass


def _authorization_code(
    address, meta, scopes, options, *, paste, timeout, secret, display, cancelled=None
):
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    port = number(
        options.get("callbackPort", 0), "OAuth callback port", maximum=65535, integer=True
    )
    with http.server.HTTPServer(("127.0.0.1", port), _Callback) as server:
        server.result = None
        server.state = state
        server.meta = meta
        server.redirect = redirect = f"http://localhost:{server.server_port}/callback"
        client = options.get("clientId")
        if secret and (
            not client
            or not options.get("authServerMetadataUrl")
            or _origin(meta["token_endpoint"]) != _origin(meta["issuer"])
        ):
            raise KisoError(
                "For a secret, pin the client ID and authServerMetadataUrl on the token endpoint origin"
            )
        if not client:
            if not meta.get("registration_endpoint"):
                raise KisoError("No dynamic registration endpoint. Configure oauth.clientId.")
            registration = _obj(
                _endpoint(meta["registration_endpoint"], source=meta["issuer"]),
                dumps(
                    {
                        "client_name": "Kiso Code",
                        "redirect_uris": [redirect],
                        "grant_types": ["authorization_code", "refresh_token"],
                        "response_types": ["code"],
                        "token_endpoint_auth_method": "none",
                    }
                ).encode(),
                {"Content-Type": "application/json"},
            )
            client = registration.get("client_id")
            if registration.get("token_endpoint_auth_method", "none") != "none":
                raise KisoError(
                    "The server requires a pre-registered client. Specify oauth.clientId."
                )
        if not isinstance(client, str) or not client or len(client) > 2048:
            raise KisoError("Invalid OAuth client id")
        params = {
            "response_type": "code",
            "client_id": client,
            "redirect_uri": redirect,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "resource": address,
        }
        if scopes:
            params["scope"] = scopes
        display(meta["authorization_endpoint"] + "?" + url.urlencode(params))
        if paste:
            callback = (
                getpass.getpass("Paste the complete callback URL: ")
                if sys.stdin.isatty()
                else sys.stdin.readline(16385)
            )
            code = _extract(callback.strip(), redirect, state, meta)
        else:
            end = time.monotonic() + timeout
            while server.result is None:
                if cancelled and cancelled():
                    raise KisoError("OAuth login cancelled")
                left = end - time.monotonic()
                if left <= 0:
                    raise KisoError("OAuth login timed out")
                server.timeout = min(0.5, left)
                server.handle_request()
            if isinstance(server.result, NeedsLogin):
                raise server.result
            code = server.result
    return client, {
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": redirect,
        "code_verifier": verifier,
    }


def _exchange(data, fields, *, revoke=False):
    endpoint = data["revoke"] if revoke else data["token"]
    _endpoint(endpoint, source=data["issuer"])
    params = dict(fields)
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if data.get("secret"):
        if _origin(endpoint) != _origin(data["issuer"]):
            raise KisoError("Refusing to send an OAuth secret to a different origin")
        basic = url.quote_plus(data["client"]) + ":" + url.quote_plus(data["secret"])
        headers["Authorization"] = "Basic " + base64.b64encode(basic.encode()).decode()
    else:
        params["client_id"] = data["client"]
    if not revoke:
        params["resource"] = data["resource"]
    result = _obj(endpoint, url.urlencode(params).encode(), headers, empty=revoke)
    if revoke:
        return
    access = result.get("access_token")
    refresh = result.get("refresh_token", data.get("refresh"))
    if (
        not isinstance(access, str)
        or len(access) > 16384
        or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", access)
        or str(result.get("token_type", "")).lower() != "bearer"
    ):
        raise KisoError("Expected an OAuth Bearer token")
    if refresh is not None and (not isinstance(refresh, str) or len(refresh) > 16384):
        raise KisoError("Invalid refresh token")
    expiration = None
    if result.get("expires_in") is not None:
        try:
            duration = float(result["expires_in"])
        except (TypeError, ValueError, OverflowError):
            duration = -1
        if not 0 < duration <= 1e10:
            raise KisoError("Invalid OAuth token lifetime")
        expiration = time.time() + duration - min(30, duration / 10)
    data.update(access=access, refresh=refresh, expires=expiration)


def _display(link):
    print("Check the issuer and open this private authorization URL:\n" + link, flush=True)


class OAuth:
    """Retain only the endpoint binding in memory. Serialize refreshes across processes."""

    def __init__(self, home, name, server):
        self.path = home / "mcp-oauth.sqlite3"
        self.name = name
        self.server = server
        self.options = server.get("oauth", {})
        if not isinstance(self.options, dict):
            raise KisoError("MCP oauth must be an object")
        key = json.dumps([name, server.get("url"), self.options], sort_keys=True)
        self.key = digest(key.encode())

    @contextlib.contextmanager
    def _transaction(self):
        secure_dir(self.path.parent)
        if self.path.is_symlink():
            raise KisoError("Refusing to follow MCP credential database symlink")
        self.path.touch(mode=0o600, exist_ok=True)
        self.path.chmod(0o600)
        try:
            with contextlib.closing(sqlite3.connect(self.path, timeout=20)) as db, db:
                db.execute("PRAGMA secure_delete=ON")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS logins (k TEXT PRIMARY KEY, info TEXT NOT NULL)"
                )
                db.execute("BEGIN IMMEDIATE")
                result = db.execute("SELECT info FROM logins WHERE k=?", (self.key,)).fetchone()
                data = json.loads(result[0]) if result else {}
                current = dict(data)
                yield data
                if data != current:
                    if data:
                        db.execute(
                            "INSERT OR REPLACE INTO logins VALUES (?,?)", (self.key, dumps(data))
                        )
                    else:
                        db.execute("DELETE FROM logins WHERE k=?", (self.key,))
        except sqlite3.Error:
            raise KisoError("Unable to access the private MCP login database") from None

    def login(self, *, paste=False, timeout=300, secret="", display=_display, cancelled=None):
        if self.server.get("type", "http") not in (
            "http",
            "streamable-http",
            "streamableHttp",
            "sse",
        ):
            raise KisoError("MCP OAuth requires HTTP or SSE")
        if has_header(self.server):
            raise KisoError("Remove the configured Authorization header before signing in")
        address = _endpoint(self.server.get("url"))
        address = _origin(address) + url.urlsplit(address).path
        if url.urlsplit(address).path == "/":
            address = address[:-1]
        meta, scope = _discover(address, self.options)
        if secret and "client_secret_basic" not in meta.get(
            "token_endpoint_auth_methods_supported", ["client_secret_basic"]
        ):
            raise KisoError("This client requires client_secret_basic support")
        client, fields = _authorization_code(
            address,
            meta,
            scope,
            self.options,
            paste=paste,
            timeout=number(timeout, "OAuth timeout", minimum=1, maximum=1800),
            secret=secret,
            display=display,
            cancelled=cancelled,
        )
        info = {
            "issuer": meta["issuer"],
            "token": meta["token_endpoint"],
            "client": client,
            "resource": address,
            "secret": secret,
        }
        if meta.get("revocation_endpoint"):
            info["revoke"] = _endpoint(meta["revocation_endpoint"], source=meta["issuer"])
        _exchange(info, fields)
        with self._transaction() as data:
            data.clear()
            data.update(info)
        return {
            "server": self.name,
            "signedIn": True,
            "requestedScopes": scope,
            "refreshable": bool(info.get("refresh")),
        }

    def logout(self, *, revoke=True):
        data = {}
        if self.path.exists():
            with self._transaction() as saved:
                data.update(saved)
                saved.clear()
        report = {
            "server": self.name,
            "signedIn": False,
            "removed": bool(data),
            "revocation": "not-requested",
        }
        if not data or not revoke:
            return report
        if not data.get("revoke"):
            report["revocation"] = "unavailable"
            return report
        report["revocation"] = "requested"
        for key in ("refresh", "access"):
            if data.get(key):
                try:
                    _exchange(
                        data, {"token": data[key], "token_type_hint": key + "_token"}, revoke=True
                    )
                except KisoError:
                    report["revocation"] = "failed"
        return report

    def _check(self, data):
        if not data:
            return False
        if data.get("resource", "").rstrip("/") != (
            _origin(self.server["url"]) + url.urlsplit(self.server["url"]).path
        ).rstrip("/"):
            raise NeedsLogin(f"Changed MCP resource. Run kiso mcp login {self.name}")
        return True

    def bearer(self, *, rejected=None):
        if not self.path.exists():
            return None
        with self._transaction() as info:
            if not self._check(info):
                return None
            if (
                info.get("expires")
                and time.time() >= info["expires"]
                or (rejected and info["access"] == rejected)
            ):
                if not info.get("refresh"):
                    raise NeedsLogin(f"Expired login. Run kiso mcp login {self.name}")
                try:
                    _exchange(
                        info, {"grant_type": "refresh_token", "refresh_token": info["refresh"]}
                    )
                except KisoError:
                    raise NeedsLogin(
                        f"Cannot refresh credentials. Run kiso mcp login {self.name}"
                    ) from None
            return info["access"]


def has_header(server):
    return any(str(k).lower() == "authorization" for k in server.get("headers", {}))
