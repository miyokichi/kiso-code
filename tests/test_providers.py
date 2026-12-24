import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from kiso.config import Config, Route
from kiso.providers import ProviderError, create
from kiso.providers.http import event_lines
from kiso.types import Call, Media, Message, Request, Tool
from kiso.util import KisoError, dumps


def req():
    return Request(
        "system",
        [Message("user", "テスト")],
        [Tool("Read", "Read", {"type": "object", "properties": {}})],
    )


EVENTS = {
    "anthropic": [
        {"type": "message_start", "message": {"usage": {"input_tokens": 10}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "日本語"},
        },
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {"type": "tool_use", "name": "Read", "input": {}, "id": "abc"},
        },
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "input_json_delta", "partial_json": '{"a":'},
        },
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "input_json_delta", "partial_json": "1}"},
        },
        {
            "type": "message_delta",
            "delta": {"stop_reason": "tool_use"},
            "usage": {"output_tokens": 2},
        },
        {"type": "message_stop"},
    ],
    "openai": [
        {
            "choices": [
                {
                    "delta": {
                        "content": "日本語",
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "abc",
                                "function": {"name": "Read", "arguments": '{"a":'},
                            }
                        ],
                    }
                }
            ]
        },
        {
            "choices": [
                {
                    "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "1}"}}]},
                    "finish_reason": "tool_calls",
                }
            ]
        },
        {"usage": {"prompt_tokens": 10, "completion_tokens": 2}, "choices": []},
    ],
    "responses": [
        {"type": "response.output_text.delta", "delta": "日本語"},
        {
            "type": "response.output_item.added",
            "item": {"type": "function_call", "call_id": "abc", "name": "Read", "arguments": ""},
        },
        {"type": "response.function_call_arguments.delta", "delta": '{"a":1}'},
        {
            "type": "response.completed",
            "response": {"usage": {"input_tokens": 10, "output_tokens": 2}},
        },
    ],
    "ollama": [
        {"message": {"content": "日本語"}},
        {
            "message": {
                "tool_calls": [{"id": "abc", "function": {"name": "Read", "arguments": {"a": 1}}}]
            },
            "done": True,
            "prompt_eval_count": 10,
            "eval_count": 2,
        },
    ],
    "gemini": [
        {"candidates": [{"content": {"parts": [{"text": "日本語"}]}}]},
        {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "functionCall": {"id": "abc", "name": "Read", "args": {"a": 1}},
                                "thoughtSignature": "signed",
                            }
                        ]
                    },
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 2},
        },
    ],
}


class ProviderTest(unittest.TestCase):
    def test_tool_round_trip(self):
        for name, events in EVENTS.items():
            with self.subTest(name=name):
                p = create(Route(name, "mock"))
                seen = []
                r = p.decode(events, seen.append)
                self.assertEqual(r.text, "日本語")
                self.assertEqual(seen, ["日本語"])
                self.assertEqual(r.usage.input_tokens, 10)
                self.assertEqual(r.usage.output_tokens, 2)
                self.assertEqual(r.calls, [Call("Read", {"a": 1}, "abc")])
                request = req()
                request.messages.extend(
                    [r.message(), Message("tool", "ok", call_id="abc", name="Read")]
                )
                payload = dumps(p.payload(request)[2])
                self.assertIn("ok", payload)
                self.assertIn("Read", payload)
                if name == "gemini":
                    self.assertIn("signed", payload)
                if name != "openai":
                    self.assertNotIn(
                        "signed", dumps(create(Route("openai", "x")).payload(request)[2])
                    )

    def test_incomplete_streams_never_run_tools(self):
        for kind, ev in EVENTS.items():
            with self.subTest(kind=kind), self.assertRaises(ProviderError):
                create(Route(kind, "x")).decode(ev[:1], lambda _: None)

    def test_responses_replay_after_switch_with_tools_disabled(self):
        msgs = [
            Message("user", "Read color.txt"),
            Message("assistant", calls=[Call("Read", {"file_path": "color.txt"}, id="a")]),
            Message("tool", "ultramarine", call_id="a", name="Read"),
            Message("assistant", "Noted."),
            Message("user", "What color?"),
        ]
        body = create(Route("responses", "local")).payload(Request("", msgs))[2]
        self.assertNotIn("tools", body)
        self.assertEqual(
            [i["type"] for i in body["input"]],
            ["message", "function_call", "function_call_output", "message", "message"],
        )
        self.assertEqual(body["input"][2]["call_id"], "a")
        self.assertEqual(body["input"][2]["output"], "ultramarine")
        self.assertEqual(body["input"][3]["role"], "assistant")

    def test_duplicate_text_in_completed_response(self):
        e = {
            "type": "response.completed",
            "response": {
                "output": [{"type": "message", "content": [{"type": "output_text", "text": "a"}]}]
            },
        }
        p = create(Route("responses", "r"))
        seen = []
        r = p.decode([{"type": "response.output_text.delta", "delta": "a"}, e], seen.append)
        self.assertEqual(r.text, "a")
        self.assertEqual(seen, ["a"])

    def test_chat_multiple_and_media_order(self):
        a = Message("assistant", calls=[Call("Read", {}, id="a"), Call("Read", {}, id="b")])
        ms = [
            Message("user", "show"),
            a,
            Message("tool", "image", call_id="a", media=[Media("image/png", "AA==")]),
            Message("tool", "text", call_id="b"),
        ]
        body = create(Route("openai", "x")).payload(Request("", ms))[2]
        self.assertEqual(
            [m["role"] for m in body["messages"]], ["user", "assistant", "tool", "tool", "user"]
        )
        body = create(Route("anthropic", "x")).payload(Request("", ms))[2]
        self.assertEqual(len(body["messages"][-1]["content"]), 2)

    def test_sse(self):
        fp = io.BytesIO(b":ping\r\n\r\nevent: chunk\r\ndata: first\r\ndata: second\r\n\r\ndata:end")
        self.assertEqual(list(event_lines(fp)), [("chunk", "first\nsecond"), ("", "end")])

    def test_settings(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            here = Path(tmp)
            (here / ".kiso").mkdir()
            (here / ".kiso/settings.json").write_text(
                dumps(
                    {
                        "profiles": {"prod": {"backend": "demo"}},
                        "permissions": {"defaultMode": "acceptEdits"},
                    }
                )
            )
            settings = {
                "profiles": {"prod": {"backend": "openai", "model": "m", "apiKeyEnv": "API"}}
            }
            c = Config.load(tmp, home=here / "user", settings=settings)
            self.assertTrue(c.warnings)
            self.assertNotIn("permissions", c.data)
            c = Config.load(tmp, home=here / "user", settings=settings, trust=True)
            self.assertEqual(c.data["permissions"]["defaultMode"], "acceptEdits")
            self.assertEqual(c.route("prod").backend, "openai")
            self.assertEqual(c.route("prod").model, "m")
            self.assertEqual(c.route("ollama:qwen3:4b").model, "qwen3:4b")
            with self.assertRaises(KisoError):
                c.route(base_url="http://example.org/v1")


class LocalHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                self.server.requests.append((self.path, self.headers, json.loads(raw)))
                self.respond()

            def do_GET(self):
                self.server.requests.append((self.path, self.headers, None))
                self.respond()

            def respond(self):
                res = self.server.response
                code, typ, body = res.pop(0) if isinstance(res, list) else res
                self.send_response(code)
                self.send_header("Content-Type", typ)
                self.send_header("Content-Length", str(len(body)))
                if code == 307:
                    self.send_header("Location", "/redirect-target")
                self.end_headers()
                self.wfile.write(body)

        try:
            cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        except PermissionError as e:
            raise unittest.SkipTest(f"Loopback sockets unavailable: {e}")
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.server.requests = []

    def test_only_selected_lines_cross_the_provider_boundary(self):
        from kiso.agent import Agent, Options

        message = {"role": "assistant", "content": "ok"}
        content = [{"type": "text", "text": "ok"}]
        replies = {
            "openai": {"choices": [{"message": message, "finish_reason": "stop"}]},
            "responses": {
                "status": "completed",
                "output": [{"type": "message", "content": [{"type": "output_text", "text": "ok"}]}],
            },
            "anthropic": {"type": "message", "content": content, "stop_reason": "end_turn"},
            "gemini": {
                "candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}]
            },
            "ollama": {"message": message, "done": True},
        }
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            root = Path(tmp)
            (root / "日本 語.py").write_text("omit_first\nselected_value\nomit_last\n")
            config = Config.load(root, home=root / "state", bare=True)
            for backend, reply in replies.items():
                route = Route(
                    backend, "mock", self.base, key="fixture-key", stream=False, retries=0
                )
                self.server.response = (200, "application/json", dumps(reply).encode())
                for mode in ("excerpt", "literal", "detached"):
                    with self.subTest(backend=backend, mode=mode):
                        self.server.requests.clear()
                        options = Options(persist=False, disable_file_mentions=mode == "literal")
                        space = "　" if mode == "detached" else ""
                        with Agent(config, route=route, options=options) as agent:
                            result = agent.query(f'説明して @"日本 語.py"{space}#L2')
                        if mode == "detached":
                            self.assertTrue(result.is_error)
                            self.assertFalse(self.server.requests)
                            continue
                        self.assertFalse(result.is_error, result.result)
                        self.assertEqual(len(self.server.requests), 1)
                        body = dumps(self.server.requests[0][2])
                        self.assertIn("日本 語.py", body)
                        self.assertIn("#L2", body)
                        self.assertEqual("selected_value" in body, mode == "excerpt")
                        for private in ("omit_first", "omit_last", "fixture-key"):
                            self.assertNotIn(private, body)

    def test_bench_uses_real_http_adapters_and_detects_incomplete_edits(self):
        from kiso.bench import cases, trial

        case = cases(0)[2]
        for backend in ("openai", "ollama"):
            route = Route(backend, "local", base=self.base, prices=[2, 4], stream=False, retries=0)
            for value, expected in (("2000", "passed"), ("2001", "wrong_result")):
                self.server.response = []
                self.server.requests = []
                for i, (tool, args) in enumerate(
                    (
                        ("Read", {"file_path": "policy.txt"}),
                        ("Read", {"file_path": "client.ini"}),
                        (
                            "Edit",
                            {"file_path": "client.ini", "old_string": "1500", "new_string": value},
                        ),
                        (None, {}),
                    )
                ):
                    message = {"role": "assistant", "content": "done" if not tool else ""}
                    if tool:
                        message["tool_calls"] = [
                            {
                                "id": "read" + str(i),
                                "type": "function",
                                "function": {
                                    "name": tool,
                                    "arguments": args if backend == "ollama" else dumps(args),
                                },
                            }
                        ]
                    obj = (
                        {
                            "message": message,
                            "done": True,
                            "prompt_eval_count": 25,
                            "eval_count": 10,
                        }
                        if backend == "ollama"
                        else {
                            "choices": [
                                {
                                    "message": message,
                                    "finish_reason": "tool_calls" if tool else "stop",
                                }
                            ],
                            "usage": {"prompt_tokens": 25, "completion_tokens": 10},
                        }
                    )
                    self.server.response.append((200, "application/json", dumps(obj).encode()))
                report = trial(route, case, cap=1)
                self.assertEqual(report["status"], expected, report)
                self.assertAlmostEqual(report["cost_usd"], 0.00036)
                self.assertEqual(len(self.server.requests), 4)
                for _, _, request in self.server.requests:
                    self.assertEqual(
                        {t["function"]["name"] for t in request["tools"]}, {"Read", "Edit"}
                    )

    def test_dotenv_headers_are_scoped_to_the_requested_provider(self):
        from kiso.providers.discovery import list_models

        self.server.response = [
            (200, "application/json", b'{"data":[{"id":"one"}]}'),
            (
                200,
                "application/json",
                b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}',
            ),
            (401, "application/json", b'{"error":{"message":"bad local-test-secret"}}'),
        ]
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            project = Path(tmp)
            (project / ".env").write_text(
                "OPENAI_API_KEY=do-not-forward\nLAB_KEY=local-test-secret\n"
                "GEMINI_API_KEY=unrelated-secret\n"
            )
            c = Config.load(tmp, home=project / "state", local_models_only=True)
            route = c.route("openai:one", base_url=self.base + "/v1", stream=False, retries=0)
            self.assertEqual(list_models(route)["models"], [{"id": "one"}])
            self.assertNotIn("Authorization", self.server.requests[0][1])
            selected = c.route(
                "openai:one", base_url=route.base, key_env="LAB_KEY", stream=False, retries=0
            )
            provider = create(selected)
            self.assertEqual(provider.complete(req(), lambda _: None).text, "ok")
            with self.assertRaises(ProviderError) as failure:
                provider.complete(req(), lambda _: None)
            self.assertIn("401", str(failure.exception))
            self.assertNotIn("local-test-secret", str(failure.exception))
            for url, headers, body in self.server.requests[1:]:
                self.assertEqual(headers["Authorization"], "Bearer local-test-secret")
                self.assertNotIn("local-test-secret", url + dumps(body))
                self.assertNotIn("do-not-forward", str(headers) + dumps(body))
                self.assertNotIn("unrelated-secret", str(headers) + dumps(body))

    def test_numeric_loopback_ignores_environment_proxy(self):
        from kiso.providers.discovery import list_models

        self.server.response = [
            (200, "application/json", b'{"data":[{"id":"one"}]}'),
            (
                200,
                "application/json",
                b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}',
            ),
        ]
        with (
            patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1"}, clear=True),
            patch("urllib.request.proxy_bypass", return_value=False),
            tempfile.TemporaryDirectory() as temp,
        ):
            c = Config.load(temp, home=Path(temp) / "private", local_models_only=True)
            route = c.route("openai:one", base_url=self.base + "/v1", stream=False, retries=0)
            self.assertEqual(list_models(route)["models"], [{"id": "one"}])
            self.assertEqual(create(route).complete(req(), lambda _: None).text, "ok")
            self.assertEqual(
                [x[0] for x in self.server.requests], ["/v1/models", "/v1/chat/completions"]
            )

    def test_signed_bedrock_eventstream_over_http(self):
        import sys

        credentials = dumps(
            {
                "Credentials": {
                    "AccessKeyId": "TESTAWSID",
                    "SecretAccessKey": "test-secret-aws",
                    "SessionToken": "session-key-test",
                },
            }
        )
        settings = {
            "profiles": {
                "lab": {
                    "backend": "bedrock",
                    "baseUrl": self.base,
                    "region": "us-east-1",
                    "model": "abc:0",
                    "awsSigV4": True,
                    "awsCredentialExport": [
                        sys.executable,
                        "-I",
                        "-S",
                        "-c",
                        f"print({credentials!r})",
                    ],
                }
            }
        }
        with tempfile.TemporaryDirectory() as tmp:
            c = Config.load(tmp, home=Path(tmp) / "home", settings=settings, bare=True)
            route = c.route(backend="lab")
            wire = b"".join(aws_frame(e) for e in EVENTS["anthropic"])
            self.server.response = 200, "application/vnd.amazon.eventstream", wire
            reply = create(route).complete(req(), lambda _: None)
            self.assertEqual(reply.text, "日本語")
            self.assertEqual(reply.calls[0].name, "Read")
            path, headers, body = self.server.requests[-1]
            self.assertEqual(path, "/model/abc%3A0/invoke-with-response-stream")
            self.assertIn("AWS4-HMAC-SHA256 Credential=TESTAWSID/", headers["Authorization"])
            self.assertIn("us-east-1/bedrock/aws4_request", headers["Authorization"])
            self.assertEqual(headers["X-Amz-Security-Token"], "session-key-test")
            self.assertNotIn("test-secret-aws", str(headers) + dumps(body))
            self.assertNotIn("stream", body)
            self.assertNotIn("model", body)
            self.assertFalse(route.aws_credentials)
            self.server.response = (
                400,
                "application/json",
                b'{"message":"error: TESTAWSID test-secret-aws session-key-test"}',
            )
            with self.assertRaises(ProviderError) as error:
                create(route).complete(req(), lambda _: None)
            for secret in ("TESTAWSID", "test-secret-aws", "session-key-test"):
                self.assertNotIn(secret, str(error.exception))

    def test_dynamic_model_credential_uses_one_refresh_for_http_errors(self):
        import sys

        from kiso.providers.discovery import list_models

        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "counter"
            command = [
                sys.executable,
                "-I",
                "-S",
                "-c",
                (
                    "import sys;from pathlib import Path;p=Path(sys.argv[1]);"
                    "k=(p.read_text() if p.exists() else 'trial')+'x';p.write_text(k);print(k)"
                ),
                str(file),
            ]
            c = Config.load(
                tmp,
                home=Path(tmp) / "home",
                bare=True,
                settings={
                    "profiles": {
                        "local": {
                            "backend": "openai",
                            "apiKeyHelper": command,
                            "baseUrl": self.base + "/v1",
                            "stream": False,
                            "retries": 0,
                        }
                    }
                },
            )
            r = c.route(backend="local")
            self.server.response = [
                (401, "application/json", b'{"error":{"message":"bad trialx"}}'),
                (200, "application/json", b'{"data":[{"id":"one"}]}'),
                (403, "application/json", b'{"error":{"message":"bad trialxx"}}'),
                (
                    200,
                    "application/json",
                    b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}',
                ),
                (401, "application/json", b'{"error":{"message":"bad trialxxx"}}'),
                (401, "application/json", b'{"error":{"message":"bad trialxxxx"}}'),
            ]
            self.assertEqual(list_models(r)["models"], [{"id": "one"}])
            client = create(r)
            self.assertEqual(client.complete(req(), lambda _: None).text, "ok")
            with self.assertRaises(ProviderError) as error:
                client.complete(req(), lambda _: None)
            self.assertNotIn("trial", str(error.exception))
            self.assertEqual(
                [h["Authorization"] for _, h, _ in self.server.requests],
                ["Bearer trial" + "x" * i for i in (1, 2, 2, 3, 3, 4)],
            )
            self.assertFalse(r.key)
            self.assertFalse(self.server.response)

    def test_constrained_step_transport(self):
        value = dumps({"step": {"answer": "了解"}})
        examples = {
            "openai": {"choices": [{"message": {"content": value}, "finish_reason": "stop"}]},
            "responses": {
                "status": "completed",
                "output": [
                    {"type": "message", "content": [{"type": "output_text", "text": value}]}
                ],
            },
            "ollama": {"message": {"content": value}, "done": True},
        }
        for name, sample in examples.items():
            with self.subTest(name=name):
                self.server.response = 200, "application/json", dumps(sample).encode()
                client = create(
                    Route(name, "local", self.base, stream=False, options={"toolFormat": "schema"})
                )
                answer = client.complete(req(), lambda x: None)
                self.assertEqual(answer.text, "了解")
                _, _, payload = self.server.requests[-1]
                self.assertNotIn("tools", payload)
                if name == "openai":
                    schema = payload["response_format"]["json_schema"]["schema"]
                elif name == "responses":
                    schema = payload["text"]["format"]["schema"]
                else:
                    schema = payload["format"]
                self.assertEqual(
                    schema["properties"]["step"]["anyOf"][0]["properties"]["name"]["enum"], ["Read"]
                )

    def test_model_discovery(self):
        from kiso.providers.discovery import list_models

        for kind, path, field, body in (
            ("ollama", "/api/tags", "Authorization", {"models": [{"name": "foo:7b", "size": 42}]}),
            ("openai", "/models", "Authorization", {"data": [{"id": "foo:7b"}]}),
            ("responses", "/models", "Authorization", {"data": [{"id": "foo:7b"}]}),
            (
                "gemini",
                "/models?pageSize=1000",
                "x-goog-api-key",
                {
                    "models": [
                        {"name": "models/foo:7b"},
                        {"name": "models/foo", "supportedGenerationMethods": ["embedText"]},
                    ]
                },
            ),
            ("anthropic", "/v1/models?limit=1000", "x-api-key", {"data": [{"id": "foo:7b"}]}),
        ):
            self.server.response = 200, "application/json", dumps(body).encode()
            result = list_models(Route(kind, "foo", self.base, key="hidden"), "FOO")
            self.assertEqual([m["id"] for m in result["models"]], ["foo:7b"])
            actual, headers, data = self.server.requests[-1]
            self.assertEqual(actual, path)
            self.assertIn("hidden", headers[field])
            self.assertIsNone(data)
            self.assertNotIn("hidden", dumps(result))

    def test_listing_pagination_and_redirect(self):
        from kiso.providers.discovery import list_models

        def page(**obj):
            return 200, "application/json", dumps(obj).encode()

        route = Route("gemini", "foo", self.base, key="sensitive-credential-value")
        first = page(models=[{"name": "models/one", "inputTokenLimit": 55000}], nextPageToken="a&b")
        self.server.response = [first, page(models=[{"name": "models/two"}])]
        result = list_models(route)
        self.assertEqual([m["id"] for m in result["models"]], ["one", "two"])
        self.assertEqual(result["models"][0]["input_tokens"], 55000)
        self.assertEqual(self.server.requests[-1][0], "/models?pageSize=1000&pageToken=a%26b")
        self.server.response = first
        with self.assertRaisesRegex(ProviderError, "cursor"):
            list_models(route)
        self.server.response = (
            307,
            "application/json",
            b'{"error":{"message":"sensitive-credential-value"}}',
        )
        with self.assertRaises(ProviderError) as err:
            list_models(route)
        self.assertNotIn("sensitive-credential-value", str(err.exception))
        self.assertEqual(len(self.server.requests), 5)

    def test_listing_cli(self):
        import contextlib

        from kiso.cli import main

        out = io.StringIO()
        self.server.response = 200, "application/json", b'{"data":[{"id":"custom"},{"id":"other"}]}'
        with contextlib.redirect_stdout(out):
            self.assertEqual(
                main(
                    [
                        "models",
                        "list",
                        "cus",
                        "--bare",
                        "--backend",
                        "openai",
                        "--base-url",
                        self.base,
                        "--output-format",
                        "json",
                    ]
                ),
                0,
            )
        self.assertEqual(json.loads(out.getvalue())["models"], [{"id": "custom"}])

    def test_streams(self):
        for name, events in EVENTS.items():
            with self.subTest(name=name):
                typ, prefix, end = "text/event-stream", "data: ", "\n\n"
                if name == "ollama":
                    typ, prefix, end = "application/x-ndjson", "", "\n"
                self.server.response = (
                    200,
                    typ,
                    "".join(prefix + dumps(e) + end for e in events).encode(),
                )
                p = create(Route(name, "test", self.base, key="sekret", retries=0))
                r = p.complete(req(), lambda _: None)
                self.assertEqual(r.calls, [Call("Read", {"a": 1}, "abc")])
                path, headers, data = self.server.requests[-1]
                self.assertNotIn("sekret", path)
                self.assertNotIn("sekret", dumps(data))
                self.assertIn("sekret", str(headers))

    def test_plain_json(self):
        self.server.response = (
            200,
            "application/json",
            b'{"choices":[{"message":{"role":"assistant","content":"ok"}}]}',
        )
        p = create(Route("openai", "test", self.base, stream=False))
        self.assertEqual(p.complete(req(), lambda _: None).text, "ok")

    def test_redirect_and_error_redaction(self):
        for code in (307, 401):
            self.server.response = (code, "application/json", b'{"error":{"message":"secret123"}}')
            p = create(Route("openai", "test", self.base, key="secret123"))
            with self.assertRaises(ProviderError) as error:
                p.complete(req(), lambda _: None)
            self.assertNotIn("secret123", str(error.exception))
        self.assertEqual(len(self.server.requests), 2)


class CodecTest(unittest.TestCase):
    def test_ambiguous_json_is_never_an_action(self):
        from kiso.providers import Script
        from kiso.providers.codec import ToolCodec
        from kiso.providers.http import parse_call, parse_object

        for invalid in (
            '{"file_path":"a","file_path":"b"}',
            '{"nested":{"x":1,"x":2}}',
            '{"x":NaN}',
            '{"x":1e400}',
        ):
            direct = parse_call("Read", invalid)
            self.assertTrue(direct.error)
            self.assertFalse(direct.arguments)
            with self.assertRaises(ProviderError):
                parse_object(invalid.encode())
            action = '{"name":"Read","arguments":' + invalid + "}"
            for mode, text in (
                ("qwen", action),
                ("hermes", "<tool_call>" + action + "</tool_call>"),
                ("json", '{"tool_calls":[' + action + "]}"),
            ):
                codec = ToolCodec(Script([text]), mode, False)
                result = codec.complete(req(), lambda _: None)
                self.assertFalse(result.calls)
        with self.assertRaises(ProviderError):
            codec = ToolCodec(Script(['{"name":[],"arguments":{}}']), "qwen", False)
            codec.complete(req(), lambda _: None)

    def test_compact_initial_read_in_constrained_mode(self):
        from kiso.catalog import BUILTINS
        from kiso.providers import Script
        from kiso.providers.codec import ToolCodec

        original = BUILTINS["Read"]
        model = ToolCodec(Script([]), "schema", False)
        request = Request("", [Message("user", "read")], [original])

        def properties(wire):
            return wire.response_schema["properties"]["step"]["anyOf"][0]["properties"][
                "parameters"
            ]["properties"]

        self.assertEqual(list(properties(model.text_request(request))), ["file_path"])
        self.assertIn("limit", original.schema["properties"])
        full = "     1\tdef total():\n     2\t    return 4"
        request.messages.append(Message("tool", full, name="Read", call_id="id"))
        later = model.text_request(request)
        self.assertIn("limit", properties(later))
        self.assertIn(r"def total():\n    return 4", later.messages[-1].text)
        self.assertNotIn(r"1\tdef", later.messages[-1].text)
        self.assertEqual(request.messages[-1].text, full)

    def test_constrained_tool_grammar(self):
        from kiso.providers import Script
        from kiso.providers.codec import ToolCodec

        encoded = '{"step":{"name":"Read","parameters":{}}}'
        script = Script([encoded, '{"step":{"answer":"読めました"}}'])
        model = ToolCodec(script, "schema", False)
        first = req()
        call = model.complete(first, lambda _: self.fail("Action exposed as text"))
        self.assertEqual(call.calls[0].name, "Read")
        self.assertFalse(call.text)
        first.messages.extend(
            [call.message(), Message("tool", "value", name="Read", call_id=call.calls[0].id)]
        )
        deltas = []
        final = model.complete(first, deltas.append)
        self.assertEqual(deltas, ["読めました"])
        self.assertEqual(final.text, "読めました")
        self.assertEqual(json.loads(script.requests[-1].messages[1].text), json.loads(encoded))
        for invalid in (
            encoded.replace("Read", "Write"),
            "```json\n" + encoded + "\n```",
            '{"step":{"name":"Read","parameters":{},"answer":"done"}}',
            '{"step":{"answer":"a","answer":"b"}}',
            '{"step":{"name":"Read","parameters":"x"}}',
            "I finished.",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ProviderError):
                ToolCodec(Script([invalid]), "schema", False).complete(req(), lambda _: None)

    def test_offline_inventory(self):
        from kiso.providers.discovery import inventory

        with tempfile.TemporaryDirectory() as tmp, patch("kiso.providers.discovery.urlopen") as get:
            c = Config.load(tmp, home=Path(tmp) / "home", bare=True)
            r = c.route(backend="ollama")
            self.assertIn("ollama", inventory(c, r)["backends"])
            self.assertEqual(
                inventory(c, c.route(backend="demo"), "list")["models"], [{"id": "demo"}]
            )
            with self.assertRaises(KisoError):
                inventory(c, Route("bedrock", "foo"), "list")
            with self.assertRaises(KisoError):
                inventory(c, r, "bogus")
            get.assert_not_called()

    def test_explicit_tool_formats(self):
        from kiso.providers import Script
        from kiso.providers.codec import ToolCodec

        value = '{"name":"Read","arguments":{"file_path":"x"}}'
        wrapper = "<tool_call>\n" + value + "\n</tool_call>"
        for mode, body in (
            ("hermes", wrapper),
            ("qwen", value),
            ("qwen", wrapper),
            ("json", '{"tool_calls":[' + value + "]}"),
        ):
            p = ToolCodec(Script(["<think></think>\n" + body]), mode, False)
            out = p.complete(req(), lambda _: self.fail("Intermediate call leaked"))
            self.assertEqual(out.calls[0].name, "Read")
        for body in ("prefix " + wrapper, wrapper + " extra", "```\n" + wrapper + "\n```", value):
            reply = ToolCodec(Script([body]), "hermes", False).complete(req(), lambda _: None)
            self.assertEqual(reply.calls, [])
            self.assertEqual(reply.text, body)
        with self.assertRaises(ProviderError):
            ToolCodec(Script([wrapper.replace("Read", "Write")]), "qwen", False).complete(
                req(), lambda _: None
            )


def aws_frame(event, headers=()):
    import base64
    import struct
    import zlib

    def header(k, v):
        k, v = k.encode(), v.encode()
        return bytes([len(k)]) + k + b"\x07" + struct.pack(">H", len(v)) + v

    raw = b"".join(
        header(k, v) for k, v in headers or ((":message-type", "event"), (":event-type", "chunk"))
    )
    payload = dumps({"bytes": base64.b64encode(dumps(event).encode()).decode()}).encode()
    prelude = struct.pack(">II", 16 + len(raw) + len(payload), len(raw))
    message = prelude + struct.pack(">I", zlib.crc32(prelude)) + raw + payload
    return message + struct.pack(">I", zlib.crc32(message))


class HostedProvider(unittest.TestCase):
    def test_endpoints(self):
        env = {
            "AWS_REGION": "ap-northeast-1",
            "AWS_BEARER_TOKEN_BEDROCK": "aws",
            "ANTHROPIC_VERTEX_PROJECT_ID": "project-id",
            "VERTEX_ACCESS_TOKEN": "gcp",
            "ANTHROPIC_FOUNDRY_RESOURCE": "example",
            "ANTHROPIC_FOUNDRY_API_KEY": "azure",
        }
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, env, clear=True):
            c = Config.load(d, bare=True, home=Path(d) / "user")
            url, h, body = create(c.route(model="bedrock:model:0")).payload(req())
            self.assertEqual(
                url,
                "https://bedrock-runtime.ap-northeast-1.amazonaws.com/model/model%3A0/invoke-with-response-stream",
            )
            self.assertNotIn("model", body)
            self.assertNotIn("stream", body)
            self.assertEqual(body["anthropic_version"], "bedrock-2023-05-31")
            self.assertEqual(h["Authorization"], "Bearer aws")
            url, h, body = create(c.route(model="vertex:model", stream=False)).payload(req())
            self.assertEqual(
                url,
                "https://aiplatform.googleapis.com/v1/projects/project-id/locations/global/publishers/anthropic/models/model:rawPredict",
            )
            self.assertEqual(body["anthropic_version"], "vertex-2023-10-16")
            self.assertNotIn("model", body)
            self.assertEqual(h["Authorization"], "Bearer gcp")
            os.environ["CLOUD_ML_REGION"] = "us-east5"
            route = c.route(model="vertex:m")
            self.assertIn("us-east5-aiplatform", route.base)
            self.assertEqual(c.related_route(route, "other").base, route.base)
            url, h, body = create(c.route(model="foundry:deployment")).payload(req())
            self.assertEqual(url, "https://example.services.ai.azure.com/anthropic/v1/messages")
            self.assertEqual(body["model"], "deployment")
            self.assertEqual(h["x-api-key"], "azure")
            os.environ["ANTHROPIC_FOUNDRY_AUTH_TOKEN"] = "entra"
            self.assertEqual(
                create(c.route(model="foundry:deployment")).payload(req())[1]["Authorization"],
                "Bearer entra",
            )
            for var, backend in (
                ("AWS_REGION", "bedrock"),
                ("CLOUD_ML_REGION", "vertex"),
                ("ANTHROPIC_FOUNDRY_RESOURCE", "foundry"),
            ):
                os.environ[var] = "other.example/extra"
                with self.assertRaises(KisoError):
                    c.route(backend=backend)

    def test_aws_events(self):
        from kiso.providers.cloud import bedrock_records

        events = EVENTS["anthropic"]
        wire = b"".join(aws_frame(e) for e in events)
        self.assertEqual(list(bedrock_records(io.BytesIO(wire))), events)
        reply = create(Route("bedrock", "test")).decode(
            bedrock_records(io.BytesIO(wire)), lambda _: None
        )
        self.assertEqual(reply.calls[0].name, "Read")
        self.assertEqual(reply.text, "日本語")
        for index in (0, 9, 25, len(wire) - 1):
            altered = bytearray(wire)
            altered[index] ^= 1
            with self.assertRaises(ProviderError):
                list(bedrock_records(io.BytesIO(altered)))
        with self.assertRaises(ProviderError):
            list(bedrock_records(io.BytesIO(wire[:-1])))
        error = aws_frame(
            {}, ((":message-type", "exception"), (":exception-type", "throttlingException"))
        )
        with self.assertRaises(ProviderError) as e:
            list(bedrock_records(io.BytesIO(error)))
        self.assertTrue(e.exception.transient)
