"""Offline Bedrock authentication and strict endpoint separation."""

import datetime as dt
import os
import sys
from unittest.mock import patch

from kiso.aws_auth import exported, sign
from kiso.config import Config
from kiso.jobs import child_env
from kiso.providers.http import authorized
from kiso.util import KisoError, dumps
from tests.test_core import Fixture


class BedrockAuth(Fixture):
    def setUp(self):
        super().setUp()
        clean = patch.dict(os.environ, {"PATH": os.defpath}, clear=True)
        clean.start()
        self.addCleanup(clean.stop)
        self.cfg = Config.load(self.root, home=self.home, bare=True)
        self.cfg.environment.update(
            AWS_REGION="ap-northeast-1",
            AWS_ACCESS_KEY_ID="EXAMPLEACCESSKEY",
            AWS_SECRET_ACCESS_KEY="example-secret-for-offline-tests",
            AWS_SESSION_TOKEN="test-token",
        )
        self.item = {
            "AccessKeyId": "SAMPLEKEY",
            "SecretAccessKey": "example-secret",
            "SessionToken": "sample-token",
        }

    def test_matches_sdk(self):
        # Reference vector generated independently by botocore 1.45.7.
        c = self.cfg
        r = c.route(backend="bedrock", model="abc:0")
        self.assertFalse(r.auth_required())
        self.assertEqual(r.aws_region, "ap-northeast-1")
        self.assertEqual(r.base, "https://bedrock-runtime.ap-northeast-1.amazonaws.com")
        now = dt.datetime(2026, 1, 6, 3, 4, 5, tzinfo=dt.UTC)
        hdrs = {"Content-Type": "application/json"}
        result = sign(r, r.base + "/model/abc%3A0/invoke", hdrs, b"{}", now=now)
        self.assertEqual(
            result["Authorization"],
            "AWS4-HMAC-SHA256 Credential=EXAMPLEACCESSKEY/20260106/ap-northeast-1/bedrock/aws4_request, "
            "SignedHeaders=content-type;host;x-amz-date;x-amz-security-token, "
            "Signature=b0aac5d13d788a07fa52be67d9c9acd130321b2dd4580b72ce604daee1025b20",
        )
        self.assertEqual(result["X-Amz-Security-Token"], "test-token")
        self.assertNotIn("Authorization", hdrs)
        self.assertEqual(c.restored_route(r.metadata()).aws_region, r.aws_region)
        self.assertIs(c.related_route(r, "other").aws_credentials, r.aws_credentials)
        for item in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
            self.assertNotIn(item, child_env(c))
            self.assertNotIn(
                c.getenv(item), dumps(r.metadata()) + repr(r) + repr(r.aws_credentials)
            )

    def test_do_not_sign_unrelated_origins_or_mixed_authentication(self):
        c = self.cfg
        r = c.route(backend="bedrock")
        elsewhere = "https://different.example"
        self.assertIsNone(c.route(backend="bedrock", base_url=elsewhere).aws_credentials)
        self.assertIsNone(c.route(backend="bedrock", key_env="").aws_credentials)
        self.assertIsNone(c.route(backend="openai").aws_credentials)
        for route, url, headers in (
            (r, elsewhere + "/model/x/invoke", {}),
            (r.change(base=elsewhere), elsewhere + "/model/x/invoke", {}),
            (r, r.base + "/model/x/invoke", {"authorization": "test"}),
            (r, r.base + "/model/x/invoke?url=data", {}),
            (r, r.base + "/model/../x/invoke", {}),
        ):
            with self.assertRaises(KisoError):
                sign(route, url, headers, b"{}")
        c.environment["AWS_BEARER_TOKEN_BEDROCK"] = "api-key"
        bearer = c.route(backend="bedrock")
        self.assertEqual(bearer.key, "api-key")
        self.assertFalse(bearer.aws_credentials)
        with self.assertRaises(KisoError):
            c.restored_route(r.metadata())

    def test_missing_or_invalid_credentials(self):
        del self.cfg.environment["AWS_ACCESS_KEY_ID"]
        with self.assertRaisesRegex(KisoError, "Set both"):
            self.cfg.route(backend="bedrock")
        for bad in (
            {"Credentials": False},
            {"AccessKeyId": "id"},
            dict(self.item, Expiration="2001-01-01T12:00:00Z"),
            dict(self.item, Expiration="bad-date"),
            dict(self.item, SessionToken="first\nsecond"),
        ):
            with self.assertRaisesRegex(KisoError, "expired") as exc:
                exported(dumps(bad), "test")
            self.assertNotIn("example-secret", str(exc.exception))

    def test_export_command_and_cache(self):
        future = (dt.datetime.now(dt.UTC) + dt.timedelta(seconds=900)).isoformat()
        _, ttl = exported(dumps(dict(self.item, Expiration=future)), "test")
        self.assertTrue(590 < ttl <= 600)
        cfg = self.cfg
        cfg.data["awsCredentialExport"] = [
            sys.executable,
            "-I",
            "-S",
            "-c",
            f"print({dumps({'Credentials': self.item})!r})",
        ]
        route = cfg.route(backend="bedrock")
        self.assertIsNone(route.aws_credentials)

        def read(r):
            return r.aws_credentials

        first = authorized(route, read)
        self.assertEqual(first.access, "SAMPLEKEY")
        self.assertIs(authorized(route, read), first)
        self.assertNotIn("example-secret", dumps(route.metadata()) + repr(route))
        cfg.restricted = True
        with self.assertRaisesRegex(KisoError, "disabled"):
            cfg.route(backend="bedrock")
