import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from kiso.agent import Agent
from kiso.config import Config
from kiso.lsp import Languages
from kiso.mcp import MCP, configs
from kiso.permissions import Policy
from kiso.providers import Script
from kiso.server import create_server
from kiso.types import Call, Reply
from kiso.util import dumps
from tests.test_core import Fixture

PEER = Path(__file__).with_name("rpc_fixture.py").resolve()
SERVER = {"command": sys.executable, "args": [str(PEER), "mcp"], "timeout": 3}
DYNAMIC = {**SERVER, "args": [str(PEER), "dynamic"]}


class TestRPC(Fixture):
    def test_stdio(self):
        m = MCP(self.config, {"local": SERVER})
        self.addCleanup(m.close)
        self.assertEqual(len(m.discover()), 2, m.failures)
        self.assertEqual(m.call("mcp__local__echo", {"text": "こんにちは"}).text, "こんにちは")
        self.assertTrue(m.call("mcp__local__fault", {}).error)
        self.assertEqual(len(m.notices()), 2)
        self.assertEqual(m.resources()[0]["uri"], "test:///foo")
        self.assertEqual(m.read("local", "test:///foo").text, "body")
        self.assertEqual(m.prompt("mcp__local__hello", "world"), "Hi world")
        m.disconnect("local")
        self.assertFalse(m.tools)
        self.assertFalse(m.prompts)

    def test_refresh_catalog_is_atomic_and_recovers(self):
        m = MCP(self.config, {"changing": DYNAMIC, "steady": SERVER})
        self.addCleanup(m.close)
        m.interactive = True
        m.discover()
        self.assertEqual(len(m.tools), 4, m.failures)
        rpc = m.clients["changing"]
        with patch.object(rpc, "request", wraps=rpc.request) as requests:
            m.call("mcp__changing__echo", {"stage": "new"})
            notes = m.notices()
            methods = [c.args[0] for c in requests.call_args_list]
            self.assertEqual(methods.count("tools/list"), 1)
            self.assertEqual(methods.count("prompts/list"), 1)
            self.assertEqual(len(notes), 5)
            self.assertEqual(m.notices(), [])
        self.assertNotIn("mcp__changing__fault", m.tools)
        self.assertIn("mcp__changing__new", m.tools)
        self.assertIn("mcp__steady__fault", m.tools)
        self.assertIn("mcp__changing__new", m.prompts)
        self.assertEqual(m.resources("changing")[0]["uri"], "test:///new")
        original = m.tools.copy(), m.prompts.copy(), m.mapping.copy()
        for stage in ("broken", "collision"):
            m.call("mcp__changing__echo", {"stage": stage})
            events = m.notices()
            self.assertEqual(events[-1]["method"], "notifications/kiso/refresh_error")
            self.assertIn("refresh_error", m.status()["changing"])
            self.assertEqual((m.tools, m.prompts, m.mapping), original)
            self.assertFalse(m.call("mcp__changing__new", {}).error)
        m.call("mcp__changing__echo", {"stage": "restored"})
        m.refresh()
        self.assertNotIn("refresh_error", m.status()["changing"])
        self.assertNotIn("mcp__changing__new", m.mapping)
        self.assertIn("mcp__changing__restored", m.mapping)
        self.assertIs(m.clients["changing"], rpc)

    def test_noninteractive_refresh_is_visible_next_model_request(self):
        cfg = Config.load(self.root, home=self.home, settings={"mcpServers": {"sample": DYNAMIC}})
        old = "mcp__sample__echo"
        new = "mcp__sample__fresh"
        script = Script(
            [
                Reply(calls=[Call(old, {"stage": "fresh"})]),
                Reply(calls=[Call(new, {})]),
                "done",
            ]
        )
        with Agent(
            cfg, store=self.db, provider=script, policy=Policy(cfg, allow=[old], deny=[new])
        ) as a:
            result = a.query("refresh")
            self.assertFalse(result.is_error, result.result)
            self.assertIn(new, a.mcp.tools)
            self.assertIn("mcp__sample__hello", a.mcp.prompts)
            self.assertNotIn(new, a.mcp.prompts)
            self.assertNotIn(new, [t.name for t in script.requests[1].tools])
            self.assertEqual(result.tool_successes, {old: 1})
            self.assertTrue(script.requests[2].messages[-1].error)
            self.assertTrue(a.mcp_events)
            a.policy.rules["deny"].clear()
            self.assertIn(new, [t.name for t in a.runner.advertised()])
            self.assertNotIn("mcp__sample__fault", [t.name for t in a.runner.advertised()])

    def test_project_trust_and_strict(self):
        (self.root / ".mcp.json").write_text(dumps({"mcpServers": {"test": SERVER}}))
        self.assertEqual(configs(self.config), {})
        c = Config.load(self.root, home=self.home, trust=True)
        self.assertIn("test", configs(c))
        self.assertNotIn("test", configs(c, [{"mcpServers": {"cli": SERVER}}], strict=True))
        self.assertIn("cli", configs(c, [{"mcpServers": {"cli": SERVER}}], strict=True))

    def test_agent_and_tool_search(self):
        cfg = Config.load(
            self.root,
            home=self.home,
            settings={"toolSearchThreshold": 0, "mcpServers": {"local": SERVER}},
        )
        script = Script(
            [
                Reply(calls=[Call("ToolSearch", {"query": "select:mcp__local__echo"})]),
                Reply(calls=[Call("mcp__local__echo", {"text": "bonjour"})]),
                "done",
            ]
        )
        with Agent(
            cfg, provider=script, policy=Policy(cfg, allow=["mcp__local__echo"]), store=self.db
        ) as a:
            r = a.query("echo")
            self.assertFalse(r.is_error, r.result)
            self.assertNotIn("mcp__local__echo", [t.name for t in script.requests[0].tools])
            self.assertIn("mcp__local__echo", [t.name for t in script.requests[1].tools])
            self.assertIn("bonjour", [m.text for m in script.requests[2].messages])

    def test_lsp(self):
        server = {
            "command": sys.executable,
            "args": [str(PEER), "lsp"],
            "timeout": 2,
            "extensionToLanguage": {".py": "python"},
        }
        lang = Languages(self.config, self.policy, {"test": server})
        self.addCleanup(lang.close)
        (self.root / "test.py").write_text("🍎test")
        result = json.loads(
            lang.run({"filePath": "test.py", "operation": "hover", "line": 1, "character": 2})
        )
        self.assertEqual(result["position"], {"line": 0, "character": 2})
        self.assertIn(
            "fixture diagnostic", lang.run({"filePath": "test.py", "operation": "diagnostics"})
        )

    def test_mcp_server_loopback(self):
        src = Path(__file__).resolve().parents[1]
        script = "import sys;sys.path.insert(0,sys.argv[1]);from kiso.cli import main;main(['mcp','serve','--home',sys.argv[2]])"
        m = MCP(
            self.config,
            {"peer": {"command": sys.executable, "args": ["-c", script, str(src), str(self.home)]}},
        )
        self.addCleanup(m.close)
        self.assertEqual(len(m.discover()), 3, m.failures)
        (self.root / "doc.txt").write_text("hello")
        self.assertIn("hello", m.call("mcp__peer__Read", {"file_path": "doc.txt"}).text)
        self.assertNotIn("mcp__peer__Bash", m.tools)


class TestHTTP(Fixture):
    def start(self, server):
        self.addCleanup(server.server_close)
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        self.addCleanup(th.join, 2)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def test_stream_http(self):
        events = []

        class Remote(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_DELETE(self):
                events.append(("delete", self.headers.get("Mcp-Session-Id")))
                self.send_response(204)
                self.end_headers()

            def do_POST(self):
                msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                method = msg["method"]
                events.append((method, self.headers.get("Mcp-Session-Id")))
                if "id" not in msg:
                    self.send_response(202)
                    self.end_headers()
                    return
                if method == "initialize":
                    result = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}}}
                elif method == "tools/list":
                    result = {"tools": [{"name": "ping", "inputSchema": {"type": "object"}}]}
                else:
                    result = {"content": [{"type": "text", "text": "pong"}]}
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Mcp-Session-Id", "s42")
                self.end_headers()
                self.wfile.write(
                    (
                        "event: message\ndata: "
                        + dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result})
                        + "\n\n"
                    ).encode()
                )

        try:
            server = HTTPServer(("127.0.0.1", 0), Remote)
        except PermissionError:
            self.skipTest("local networking unavailable")
        url = self.start(server)
        m = MCP(self.config, {"remote": {"type": "http", "url": url, "timeout": 3}})
        try:
            self.assertEqual(len(m.discover()), 1, m.failures)
            self.assertEqual(m.call("mcp__remote__ping", {}).text, "pong")
        finally:
            m.close()
        self.assertEqual(events[-1], ("delete", "s42"))
        self.assertTrue(all(e[1] == "s42" for e in events[1:]))

    def test_control_auth(self):
        a = Agent(self.config, provider=Script(["ok"]), store=self.db)
        self.addCleanup(a.close)
        try:
            server = create_server(a)
        except PermissionError:
            self.skipTest("local networking unavailable")
        url = self.start(server)
        self.addCleanup(server.control.close)
        for headers, code in [
            ({}, 401),
            ({"Host": "malicious.test"}, 403),
            ({"Origin": "https://bad.invalid"}, 403),
        ]:
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(urllib.request.Request(url + "/api/state", headers=headers))
            self.assertEqual(err.exception.code, code)
            err.exception.close()
        headers = {"Authorization": "Bearer " + server.control.token}
        with urllib.request.urlopen(
            urllib.request.Request(url + "/api/state", headers=headers)
        ) as fp:
            self.assertEqual(json.load(fp)["session_id"], a.sid)
        with urllib.request.urlopen(url + "/") as fp:
            self.assertNotIn(server.control.token, fp.read().decode())
            self.assertIn("frame-ancestors 'none'", fp.headers["Content-Security-Policy"])

    def test_legacy_sse(self):
        import queue
        from http.server import ThreadingHTTPServer

        responses = queue.Queue()

        class Legacy(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b"event: endpoint\ndata: /post?session=local\n\n")
                self.wfile.flush()
                while True:
                    try:
                        obj = responses.get(timeout=4)
                    except queue.Empty:
                        break
                    if obj is None:
                        break
                    self.wfile.write(("event: message\ndata: " + dumps(obj) + "\n\n").encode())
                    self.wfile.flush()

            def do_POST(self):
                obj = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(202)
                self.end_headers()
                if "id" not in obj:
                    return
                if obj["method"] == "initialize":
                    value = {"capabilities": {"tools": {}}}
                elif obj["method"] == "tools/list":
                    value = {"tools": [{"name": "ping", "inputSchema": {"type": "object"}}]}
                else:
                    value = {"content": [{"type": "text", "text": "pong"}]}
                responses.put({"jsonrpc": "2.0", "id": obj["id"], "result": value})

        try:
            srv = ThreadingHTTPServer(("127.0.0.1", 0), Legacy)
        except PermissionError:
            self.skipTest("local networking unavailable")
        url = self.start(srv)
        client = MCP(self.config, {"old": {"url": url + "/events", "type": "sse", "timeout": 3}})
        try:
            self.assertEqual(len(client.discover()), 1, client.failures)
            self.assertEqual(client.call("mcp__old__ping", {}).text, "pong")
        finally:
            client.close()
            responses.put(None)
