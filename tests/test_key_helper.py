"""Dynamic credentials: refresh, isolation, cache binding and failure handling."""

import base64
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from kiso.config import Config
from kiso.key_helper import _lifetime
from kiso.providers.anthropic import Anthropic
from kiso.providers.http import ProviderError, authorized
from kiso.util import Cancelled, KisoError, dumps, redact, save_json
from tests.test_core import Fixture


class KeyHelperTest(Fixture):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"PATH": os.defpath}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.cache = self.home / "calls"
        self.command = [
            sys.executable,
            "-I",
            "-S",
            "-c",
            (
                "from pathlib import Path; import sys; p=Path(sys.argv[1]); "
                "n=int(p.read_text())+1 if p.exists() else 1; p.write_text(str(n)); print('trial'+str(n))"
            ),
            str(self.cache),
        ]
        self.cfg = self.load()

    def load(self, **extra):
        settings = {
            "profiles": {
                "rotate": {
                    "backend": "openai",
                    "model": "abc",
                    "baseUrl": "https://gateway.example/v1",
                    "apiKeyHelper": self.command,
                }
            }
        }
        return Config.load(self.root, home=self.home, settings=settings, **extra)

    def test_refresh_is_lazy_serialized_and_bound(self):
        first = self.cfg.route(backend="rotate")
        self.assertFalse(first.auth_required())
        self.assertFalse(self.cache.exists())
        again = self.cfg.route(backend="rotate", model="other")
        self.assertIs(first.key_helper, again.key_helper)
        self.assertIs(first.key_helper, self.cfg.related_route(first, "other").key_helper)

        def read(route):
            return authorized(route, lambda r: r.key)

        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(read, [first, again] * 4)), ["trial1"] * 8)
        self.assertEqual(self.cache.read_text(), "1")
        self.assertEqual(first.key, "")
        self.assertNotIn("trial1", repr(first) + dumps(first.metadata()))
        self.assertNotIn(str(self.cache), dumps(redact(self.cfg.data)))
        wrong = first.change(base="https://other.example/v1")
        with self.assertRaisesRegex(KisoError, "bound"):
            read(wrong)
        changed = self.cfg.route(backend="rotate", base_url=wrong.base)
        self.assertIsNone(changed.key_helper)
        self.assertFalse(changed.key)
        disabled = self.cfg.route(backend="rotate", key_env="")
        self.assertIsNone(disabled.key_helper)
        with self.assertRaisesRegex(KisoError, "credential profile"):
            self.cfg.restored_route(disabled.metadata())

    def test_concurrent_denials_do_not_duplicate_refresh(self):
        route = self.cfg.route(backend="rotate")
        limit = threading.Barrier(4, timeout=5)

        def send(r):
            if r.key == "trial1":
                limit.wait()
                raise ProviderError("unauthorized", status=401)
            return r.key

        with ThreadPoolExecutor(4) as group:
            replies = list(group.map(lambda _: authorized(route, send), range(4)))
        self.assertEqual(replies, ["trial2"] * 4)
        self.assertEqual(self.cache.read_text(), "2")

        def bad(r):
            raise ProviderError("forbidden", status=403)

        with self.assertRaises(ProviderError):
            authorized(route, bad)
        self.assertEqual(self.cache.read_text(), "3")

    def test_invalid_output_errors_do_not_echo_credentials(self):
        for code in (
            "print('')",
            "print('private\\nheader:private')",
            "import sys;print('private');sys.exit(1)",
            "print('private'*8000)",
            "import time; print('private',flush=True);time.sleep(2)",
        ):
            opt = self.cfg.data["profiles"]["rotate"]
            opt["apiKeyHelper"] = [sys.executable, "-I", "-S", "-c", code]
            r = self.cfg.route(backend="rotate", timeout=0.15 if "sleep" in code else 3)
            with self.subTest(code=code), self.assertRaises(KisoError) as err:
                authorized(r, lambda _: self.fail("Credential accepted"))
            self.assertNotIn("private", str(err.exception))
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(Cancelled):
            authorized(r, lambda _: None, cancel)

    def test_scope_and_override_precedence(self):
        save_json(self.root / ".claude/settings.json", {"apiKeyHelper": self.command})
        project = Config.load(self.root, home=self.home, trust=True)
        self.assertIsNone(project.route(backend="anthropic").key_helper)
        self.assertFalse(self.cache.exists())
        normal = Config.load(
            self.root, home=self.home, bare=True, settings={"apiKeyHelper": self.command}
        )
        self.assertEqual(normal.route().backend, "anthropic")
        r = normal.route(backend="anthropic")
        headers = authorized(r, lambda ready: Anthropic(ready).auth())
        self.assertEqual(headers["x-api-key"], "trial1")
        self.assertEqual(headers["Authorization"], "Bearer trial1")
        self.assertIsNone(normal.route(backend="openai").key_helper)
        self.assertIsNone(
            normal.route(backend="anthropic", base_url="https://x.example").key_helper
        )
        os.environ["ANTHROPIC_API_KEY"] = "static"
        r = normal.route(backend="anthropic")
        self.assertIsNone(r.key_helper)
        self.assertEqual(r.key, "static")
        for flag in ("safe", "restricted"):
            with self.assertRaisesRegex(KisoError, "disabled"):
                self.load(**{flag: True}).route(backend="rotate")

    def test_ttl_and_expiration_hint(self):
        os.environ["CLAUDE_CODE_API_KEY_HELPER_TTL_MS"] = "0"
        r = self.cfg.route(backend="rotate")
        self.assertEqual(authorized(r, lambda live: live.key), "trial1")
        self.assertEqual(authorized(r, lambda live: live.key), "trial2")
        token = base64.urlsafe_b64encode(b'{"exp":120}').decode().rstrip("=")
        with patch("kiso.key_helper.time.time", return_value=95):
            self.assertEqual(_lifetime("abc." + token + ".xyz", 300), 25)
            self.assertEqual(_lifetime("abc." + token + ".xyz", 15), 15)
            self.assertEqual(_lifetime("abc.A.xyz", 300), 300)
        self.assertEqual(_lifetime("abc." + token + ".xyz", 300), 0)
