"""All public web calls are mocked. No internet or provider accounts are required."""

import io
import os
import unittest
import zipfile
from email.message import Message
from unittest.mock import patch

from kiso import web
from kiso.extensions import Extensions
from kiso.marketplace import catalog, init, lookup, manage
from kiso.util import Denied, KisoError, digest, dumps
from tests.test_core import Fixture


class Response(io.BytesIO):
    def __init__(self, data, typ="text/html", status=200, location=None):
        super().__init__(data)
        self.headers = Message()
        self.headers["Content-Type"] = typ
        self.status = status
        self.reason = "reason"
        if location:
            self.headers["Location"] = location

    def getheader(self, name, default=""):
        return self.headers.get(name, default)


class Web(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_public_dns(self):
        with patch("socket.getaddrinfo") as dns:
            for ip in (
                "127.0.0.1",
                "0.0.0.0",
                "10.0.1.1",
                "192.168.9.2",
                "169.254.169.254",
                "::1",
                "fdab::",
                "::ffff:192.168.0.1",
                "224.0.0.1",
            ):
                dns.return_value = [(0, 0, 0, "", ("8.8.8.8", 443)), (0, 0, 0, "", (ip, 443))]
                with self.assertRaises(Denied):
                    web.fetch("https://example.org/")
            dns.return_value = []
            with self.assertRaises(KisoError):
                web._address("invalid", 443)
            dns.return_value = [(0, 0, 0, "", ("8.8.8.8", 443))]
            self.assertEqual(web._address("example.org", 443), "8.8.8.8")
            for address in (
                "ftp://local",
                "https://user:password@host.invalid",
                "http://localhost\\other",
                "foo",
                "http://host.invalid/with space",
                "https://[fe80::1%25eth0]",
            ):
                with self.assertRaises(Denied):
                    web.fetch(address)

    def test_pinning_and_redirects(self):
        with (
            patch("kiso.web._address", return_value="8.8.8.8"),
            patch("http.client.HTTPSConnection") as conn,
            patch("socket.create_connection") as connect,
        ):
            c = conn.return_value
            c.getresponse.side_effect = [
                Response(b"", status=301, location="/doc"),
                Response(b"<h1>safe</h1><script>hidden</script><style>hide</style><p>end</p>"),
            ]
            result = web.fetch("https://www.example.org/path?x=1", "focus")
            self.assertIn("safe\nend", result)
            self.assertNotIn("hidden", result)
            c._create_connection(("example.org", 443))
            connect.assert_called_once_with(("8.8.8.8", 443))
            c.getresponse.side_effect = [
                Response(b"", status=302, location="https://different.example/"),
                Response(b"", status=401),
                Response(b"gif", "image/gif"),
                Response(b"x" * (web.LIMIT + 1), "text/plain"),
            ]
            for _ in range(4):
                with self.assertRaises(KisoError):
                    web.fetch("https://example.org")

    def test_proxy_path(self):
        os.environ["https_proxy"] = "https://proxy.invalid"
        with (
            patch("kiso.web._address", return_value="8.8.8.8") as check,
            patch(
                "kiso.providers.http.urlopen", return_value=Response(b"test", "text/plain")
            ) as op,
        ):
            self.assertIn("test", web.fetch("https://example.org/日本語"))
            check.assert_called_once_with("example.org", 443)
            self.assertIn("%E6%97%A5", op.call_args.args[0].full_url)

    def test_search_and_filter(self):
        data = """<a href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fdocs.python.org%2F3">Python</a>
          <a href="https://docs.python.org/3">Description</a>
          <a href="https://notpython.org/">irrelevant</a>"""
        with patch("kiso.web.download", return_value=(data, "text/html")) as getter:
            reply = web.search("documentation", allowed_domains=["PYTHON.ORG"])
            self.assertIn("Python", reply)
            self.assertIn("Description", reply)
            self.assertNotIn("irrelevant", reply)
            with self.assertRaises(KisoError):
                web.search("test", blocked_domains=["python.org", "notpython.org"])
            getter.return_value = ("confirm this search was made by a human", "text/html")
            with self.assertRaisesRegex(KisoError, "human verification"):
                web.search("test")
            os.environ["BRAVE_SEARCH_API_KEY"] = "test credential"
            getter.return_value = (
                dumps({"web": {"results": [{"title": "test", "url": "https://example.test"}]}}),
                "application/json",
            )
            self.assertIn("example.test", web.search("docs"))
            self.assertNotIn("test credential", getter.call_args.args[0])
            self.assertEqual(getter.call_args.args[1]["X-Subscription-Token"], "test credential")

    def test_searx(self):
        os.environ["KISO_SEARCH_URL"] = "http://127.0.0.1:8080/search"
        body = {
            "results": [
                {"title": "title", "url": "https://useful.com", "content": "result body"},
                {"title": "unsafe", "url": "javascript:test()"},
            ]
        }
        with patch(
            "kiso.providers.http.urlopen", return_value=Response(dumps(body).encode())
        ) as op:
            response = web.search("query")
            self.assertIn("result body", response)
            self.assertNotIn("unsafe", response)
            self.assertIn("format=json", op.call_args.args[0].full_url)
        os.environ["KISO_SEARCH_URL"] = "http://remote.example"
        with self.assertRaises(KisoError):
            web.search("test")


class Marketplace(Fixture):
    def test_local(self):
        root = self.root / "market"
        package = root / "plugins/tool"
        init(package)
        with self.assertRaises(KisoError):
            init(package)
        item = {"name": "tool", "source": "plugins/tool", "description": "test package"}
        doc = root / "marketplace.json"
        doc.write_text(dumps({"name": "local", "plugins": [item]}))
        settings = {}
        self.assertTrue(manage(settings, self.root, ["add", "market"])[0])
        self.assertIn("tool@local", manage(settings, self.root, ["list"])[1])
        self.assertIn("tool@local", manage(settings, self.root, ["search", "package"])[1])
        self.assertEqual(lookup(settings, "tool@local", self.root), package)
        self.assertFalse(manage(settings, self.root, ["search", "absent"])[1])
        self.assertEqual(lookup(settings, "market/plugins/tool", self.root), package)
        manage(settings, self.root, ["remove", "local"])
        with self.assertRaises(KisoError):
            lookup(settings, "tool@local", self.root)
        for entries in (
            [item, item],
            [dict(item, source="../external")],
            [dict(item, source="/tmp")],
        ):
            doc.write_text(dumps({"name": "bad", "plugins": entries}))
            with self.assertRaises(KisoError):
                catalog(root)

    @patch.dict(os.environ, {"KISO_WEB_DIRECT": "1"})
    def test_temporary_https(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            z.writestr("local/.claude-plugin/plugin.json", '{"name":"local"}')
            z.writestr("local/skills/one/SKILL.md", "first")
        data = stream.getvalue()
        base = "https://example.org/plugin.zip"
        with patch("kiso.web.download", return_value=(data, "application/zip")):
            with self.assertRaises(Denied):
                web.plugin_archive(base + "#sha256=" + "a" * 64)
            with self.assertRaises(Denied):
                web.plugin_archive("http://test.invalid/foo")
            ext = Extensions(
                self.config, self.policy, plugin_dirs=[base + "#sha256=" + digest(data)]
            )
            path = ext.skills["local:one"].path
            self.assertTrue(path.exists())
            ext.close()
            self.assertFalse(path.exists())
        with (
            patch("kiso.web._address", return_value="8.8.8.8"),
            patch("http.client.HTTPSConnection") as conn,
        ):
            conn.return_value.getresponse.side_effect = [
                Response(data, "application/octet-stream"),
                Response(b"bad"),
            ]
            self.assertEqual(web.plugin_archive(base), data)
            with self.assertRaises(KisoError):
                web.plugin_archive(base)
