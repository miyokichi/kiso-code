"""AWS Signature Version 4 for Bedrock Runtime InvokeModel requests.

This adapter never looks up instance metadata or automatically launches an AWS
client. Credentials come from the environment, .env or an explicit export helper.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import re
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

from .util import KisoError


@dataclass(frozen=True, repr=False)
class Credentials:
    endpoint: str
    access: str
    secret: str
    token: str = ""

    def __post_init__(self):
        for value in (self.access, self.secret, self.token or "-"):
            if not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,16384}", value):
                raise KisoError("Expected valid AWS credentials")
        if not isinstance(self.token, str) or not re.fullmatch("[a-zA-Z0-9]+", self.access):
            raise KisoError("Invalid AWS credential fields")


def exported(raw, endpoint):
    """Accept the flat CLI process format or the nested Credentials object."""
    from .providers.http import parse_object

    try:
        obj = parse_object(raw)
        item = obj.get("Credentials", obj)
        if not isinstance(item, dict):
            raise TypeError
        creds = Credentials(
            endpoint, item["AccessKeyId"], item["SecretAccessKey"], item.get("SessionToken", "")
        )
        ttl = 3600
        if "Expiration" in item:
            expires = dt.datetime.fromisoformat(item["Expiration"])
            if expires.tzinfo is None:
                raise ValueError
            left = (expires - dt.datetime.now(dt.UTC)).total_seconds()
            if left <= 0:
                raise ValueError
            ttl = max(0, left - 300)
        return creds, ttl
    except (ValueError, TypeError, KeyError, OverflowError, KisoError):
        raise KisoError("Invalid or expired awsCredentialExport result") from None


def prepare(config, options, label, base, default):
    """Pin implicit environment credentials to the official regional HTTPS origin."""
    command = options.get("awsCredentialExport")
    if not label and command is None:
        command = config.data.get("awsCredentialExport")
    enabled = options.get("awsSigV4")
    if enabled is False and command is not None:
        raise KisoError("awsCredentialExport requires SigV4")
    if enabled is not None and not isinstance(enabled, bool):
        raise KisoError("awsSigV4 must be a boolean")
    if enabled is False:
        return "", None, None
    if base != default:
        if not enabled and command is not None:
            raise KisoError("Custom awsCredentialExport endpoints require a profile with awsSigV4")
        if not enabled:
            return "", None, None
        if not label or options.get("baseUrl", "").rstrip("/") != base:
            raise KisoError("Pin a custom awsSigV4 endpoint in a named profile")
        if urlsplit(base).scheme != "https" and urlsplit(base).hostname not in {
            "127.0.0.1",
            "localhost",
            "::1",
        }:
            raise KisoError("AWS authentication requires HTTPS or a loopback endpoint")
    region = urlsplit(default).hostname.split(".")[1]
    if command is not None:
        from .key_helper import configured

        helper = configured(
            config, command, (label, "bedrock", base), 3600000, purpose="awsCredentialExport"
        )
        return region, None, helper
    # A key pair and its session token must all come from the same source.
    names = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")
    values = [config.getenv(name, "") for name in names]
    if not any(values) and config.dotenv:
        values = [config.dotenv.get(name, "") for name in names]
    access, secret, token = values
    if not enabled and not (access or secret):
        return "", None, None
    if not access or not secret:
        raise KisoError("Set both AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY for Bedrock SigV4")
    return region, Credentials(base, access, secret, token), None


def sign(route, url, headers, body, *, now=None):
    """Sign the final serialized bytes. The Bedrock runtime has no query parameters."""
    credentials = route.aws_credentials
    parsed = urlsplit(url)
    if (
        not credentials
        or credentials.endpoint != route.base
        or route.backend != "bedrock"
        or not url.startswith(credentials.endpoint + "/model/")
        or parsed.query
        or parsed.fragment
        or not re.fullmatch("[a-z0-9-]+", route.aws_region)
        or any(segment in {".", ".."} for segment in parsed.path.split("/"))
        or "//" in parsed.path
    ):
        raise KisoError("Invalid AWS signing endpoint")
    stamp = (now or dt.datetime.now(dt.UTC)).astimezone(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    date = stamp[:8]
    host = parsed.hostname
    if ":" in host:
        host = f"[{host}]"
    if parsed.port and parsed.port != (443 if parsed.scheme == "https" else 80):
        host += f":{parsed.port}"
    protected = {
        "authorization",
        "host",
        "date",
        "x-amz-date",
        "x-amz-security-token",
        "x-amz-content-sha256",
    }
    lowered = [k.lower() for k in headers]
    if protected.intersection(lowered) or len(lowered) != len(set(lowered)):
        raise KisoError("Reserved or duplicate AWS request header")
    result = {**headers, "Host": host, "X-Amz-Date": stamp}
    if credentials.token:
        result["X-Amz-Security-Token"] = credentials.token
    unsigned = {"user-agent", "expect", "transfer-encoding", "x-amzn-trace-id", "connection"}
    fields = {
        k.lower(): " ".join(v.split()) for k, v in result.items() if k.lower() not in unsigned
    }
    names = sorted(fields)
    signed = ";".join(names)
    canonical = "".join(f"{name}:{fields[name]}\n" for name in names)
    request = "\n".join(
        (
            "POST",
            quote(parsed.path, safe="/-_.~"),
            "",
            canonical,
            signed,
            hashlib.sha256(body).hexdigest(),
        )
    )
    scope = f"{date}/{route.aws_region}/bedrock/aws4_request"
    material = (
        f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n" + hashlib.sha256(request.encode()).hexdigest()
    )
    key = ("AWS4" + credentials.secret).encode()
    for field in (date, route.aws_region, "bedrock", "aws4_request"):
        key = hmac.digest(key, field.encode(), "sha256")
    signature = hmac.digest(key, material.encode(), "sha256").hex()
    result["Authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={credentials.access}/{scope}, SignedHeaders={signed}, Signature={signature}"
    )
    return result
