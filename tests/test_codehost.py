"""Transport fixtures only. These tests never contact a repository host."""

import contextlib
import io
import json
import os
import sys
import urllib.error
from unittest.mock import patch

from kiso import Agent, Call, Config, KisoError, Policy
from kiso.cli import main
from kiso.codehost import CodeHost, comments
from kiso.jobs import child_env
from kiso.util import Denied, dumps, save_json
from tests.test_core import Fixture

SHA = "d" * 40
TOKEN = "not-a-real-token"


def spec(kind="github", writes=False):
    return {
        "provider": kind,
        "repository": {"gitlab": "org/team/project", "azure": "org/team/repo"}.get(
            kind, "org/project"
        ),
        "pullRequest": 13,
        "tokenEnv": "PR_ACCESS_VAR",
        "allowWrites": writes,
    }


class Replies:
    def __init__(self, *data):
        self.data = list(data)
        self.calls = []

    def __call__(self, req, timeout):
        self.calls.append(
            (
                req.get_method(),
                req.full_url,
                json.loads(req.data) if req.data else None,
                dict(req.header_items()),
            )
        )
        item = self.data.pop(0)
        if isinstance(item, Exception):
            raise item
        response = io.BytesIO(dumps(item).encode())
        response.status = 200 if req.get_method() == "GET" else 201
        return response


class CodeHostTests(Fixture):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"PATH": os.defpath, "PR_ACCESS_VAR": TOKEN}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        net = patch(
            "kiso.codehost.urlopen", side_effect=AssertionError("Unexpected network request")
        )
        net.start()
        self.addCleanup(net.stop)

    def config_for(self, kind="github", writes=False, **kw):
        return Config.load(
            self.root, home=self.home, settings={"codeHost": spec(kind, writes)}, **kw
        )

    def agent(self, kind="github", writes=False, approve=None, mode="default", allow=(), deny=()):
        c = self.config_for(kind, writes)
        a = Agent(
            c,
            route=c.route(backend="demo"),
            store=self.db,
            approve=approve,
            policy=Policy(c, mode=mode, allow=allow, deny=deny),
        )
        self.addCleanup(a.close)
        a.start()
        return a

    def test_setting_validation_and_isolation(self):
        for change in (
            {"repository": "../repo"},
            {"repository": "https://untrusted.example"},
            {"repository": "org/user/proj"},
            {"pullRequest": False},
            {"pullRequest": "1/notes"},
            {"allowWrites": "true"},
            {"provider": "other"},
            {"tokenEnv": "A B"},
            {"baseUrl": "https://other.example"},
            {"token": "secret"},
        ):
            with self.subTest(change=change), self.assertRaises(KisoError):
                CodeHost.load({**spec(), **change})
        save_json(self.root / ".kiso/settings.json", {"codeHost": spec(writes=True)})
        cfg = Config.load(self.root, home=self.home, trust=True)
        self.assertIsNone(cfg.code_host)
        with Agent(cfg, route=cfg.route(backend="demo"), store=self.db) as a:
            self.assertNotIn("CodeHost", a.runner.available())
        for opt in ({"safe": True}, {"restricted": True}):
            c = self.config_for(**opt)
            self.assertIsNone(c.code_host)
            with self.assertRaises(Denied):
                comments(c, Policy(c), "13")
        self.assertNotIn("PR_ACCESS_VAR", child_env(self.config_for()))
        with self.assertRaises(KisoError):
            comments(self.config_for(), self.policy, "14")

    def test_normalized_github_pr_without_a_model(self):
        remote = Replies(
            {
                "title": "change",
                "head": {"sha": SHA},
                "html_url": "https://github.com/org/project/pull/13",
            },
            [{"user": {"login": "a"}, "body": "first"}],
            [{"user": {"login": "reviewer"}, "body": "check this", "path": "file.py", "line": 25}],
            [{"user": {"login": "b"}, "body": "summary"}],
            {"workflow_runs": [{"id": 21, "name": "CI", "conclusion": "failure"}]},
        )
        out = io.StringIO()
        with (
            patch("kiso.codehost.urlopen", remote),
            contextlib.redirect_stdout(out),
            patch.object(Agent, "query", side_effect=AssertionError),
        ):
            rc = main(
                [
                    "pr-comments",
                    "#13",
                    "--cwd",
                    str(self.root),
                    "--home",
                    str(self.home),
                    "--bare",
                    "--settings",
                    dumps({"codeHost": spec()}),
                    "--output-format",
                    "json",
                ]
            )
        self.assertEqual(rc, 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["pull_request"], 13)
        self.assertEqual(result["comments"][1]["line"], 25)
        self.assertEqual(result["checks"][0]["check_id"], 21)
        self.assertIn("untrusted", result["notice"])
        self.assertEqual(len(remote.calls), 5)
        self.assertNotIn(TOKEN, out.getvalue())
        for method, url, body, headers in remote.calls:
            self.assertEqual(method, "GET")
            self.assertTrue(url.startswith("https://api.github.com/repos/org/project/"))
            self.assertIsNone(body)
            self.assertEqual(headers["Authorization"], "Bearer " + TOKEN)

    def test_other_service_reads(self):
        examples = {
            "gitlab": (
                {"title": "MR", "head_pipeline": {"id": 7}},
                [
                    {
                        "id": "abc",
                        "notes": [
                            {"author": {"username": "alex"}, "body": "hi", "resolvable": True},
                            {"system": True},
                        ],
                    }
                ],
                [{"id": 21, "name": "tests", "status": "failed"}],
            ),
            "bitbucket": (
                {"title": "PR"},
                {
                    "values": [
                        {"id": 42, "user": {"display_name": "alex"}, "content": {"raw": "hi"}}
                    ],
                    "next": "https://do-not-follow.example",
                },
                {"values": [{"name": "tests", "state": "FAILED"}]},
            ),
            "azure": (
                {"title": "PR"},
                {
                    "value": [
                        {
                            "id": 1,
                            "status": "active",
                            "comments": [{"author": {"displayName": "alex"}, "content": "hi"}],
                        }
                    ]
                },
                {"value": [{"context": {"name": "tests"}, "state": "failed"}]},
            ),
        }
        for kind, data in examples.items():
            with self.subTest(kind=kind):
                c = self.config_for(kind)
                remote = Replies(*data)
                with patch("kiso.codehost.urlopen", remote):
                    report = comments(c, Policy(c))
                self.assertEqual(len(remote.calls), 3)
                self.assertEqual(report["checks"][0]["name"], "tests")
                self.assertEqual(report["comments"][0]["author"], "alex")
                self.assertTrue(report["comments"][0]["thread_id"])
                self.assertEqual(report["possibly_truncated"], kind == "bitbucket")
                self.assertNotIn(TOKEN, dumps(report))
                if kind == "gitlab":
                    self.assertIn("org%2Fteam%2Fproject", remote.calls[0][1])
                    self.assertEqual(remote.calls[0][-1]["Private-token"], TOKEN)
                if kind == "azure":
                    self.assertIn("api-version=7.1", remote.calls[0][1])
                    self.assertTrue(remote.calls[0][-1]["Authorization"].startswith("Basic "))

    def test_write_protection_even_with_blanket_grant_or_hook(self):
        payload = {"action": "comment", "body": "test"}
        a = self.agent()
        self.assertTrue(a.runner.call(Call("CodeHost", payload)).error)
        for mode in ("default", "auto", "dontAsk", "bypassPermissions"):
            a = self.agent(writes=True, mode=mode, allow=["CodeHost"])
            a.on("PermissionRequest", lambda _: {"permissionDecision": "allow"})
            a.on("PreToolUse", lambda _: {"permissionDecision": "allow"})
            result = a.runner.call(Call("CodeHost", payload))
            self.assertTrue(result.error)
            self.assertTrue(result.details["denied"])
        restricted = self.agent(writes=True, approve=lambda *a: True, deny=["CodeHost(comment)"])
        self.assertTrue(restricted.runner.call(Call("CodeHost", payload)).error)
        restricted.change_mode("plan")
        self.assertNotIn("CodeHost", restricted.runner.available())

        def edit(name, args, context):
            return {"behavior": "allow", "updatedInput": dict(payload, body="different")}

        modified = self.agent(writes=True, approve=edit)
        self.assertIn("changed", modified.runner.call(Call("CodeHost", payload)).text)

    def test_typed_approval_and_fixed_destinations(self):
        seen = []

        def approve(name, args, context):
            seen.append(context["reason"])
            return True

        for kind, body, path in (
            ("github", {"body": "提案"}, "/issues/13/comments"),
            ("gitlab", {"body": "提案"}, "/merge_requests/13/notes"),
            ("bitbucket", {"content": {"raw": "提案"}}, "/pullrequests/13/comments"),
            (
                "azure",
                {
                    "comments": [{"content": "提案", "parentCommentId": 0, "commentType": 1}],
                    "status": 1,
                },
                "/pullRequests/13/threads",
            ),
        ):
            a = self.agent(kind, writes=True, approve=approve)
            remote = Replies({}, {})
            with patch("kiso.codehost.urlopen", remote):
                result = a.runner.call(Call("CodeHost", {"action": "comment", "body": "提案"}))
            self.assertFalse(result.error, result.text)
            self.assertIn("accepted", result.text)
            self.assertIn("#13", seen[-1])
            self.assertIn(kind, seen[-1])
            method, url, actual, _ = remote.calls[-1]
            self.assertEqual(method, "POST")
            self.assertIn(path, url)
            self.assertEqual(actual, body)
            self.assertEqual(sum(c[0] == "POST" for c in remote.calls), 1)

    def test_resolve_and_invalid_arguments(self):
        for kind, ident, method in (
            ("gitlab", "abc123", "PUT"),
            ("bitbucket", "5", "POST"),
            ("azure", "6", "PATCH"),
        ):
            a = self.agent(kind, writes=True, approve=lambda *a: True)
            remote = Replies({})
            with patch("kiso.codehost.urlopen", remote):
                result = a.runner.call(Call("CodeHost", {"action": "resolve", "thread_id": ident}))
            self.assertFalse(result.error, result.text)
            self.assertIn(ident, remote.calls[-1][1])
            self.assertEqual(remote.calls[-1][0], method)
            for args in (
                {"action": "resolve", "thread_id": "../4"},
                {"action": "comment", "body": "   "},
                {"action": "comment", "body": "\x1b[10m"},
                {"action": "read", "thread_id": "1"},
                {"action": "read", "url": "https://other.example"},
            ):
                self.assertTrue(a.runner.call(Call("CodeHost", args)).error)

    def test_retry_is_bound_to_failed_job(self):
        for kind, pr, job, path in (
            (
                "github",
                {"head": {"sha": SHA}},
                {"head_sha": SHA, "conclusion": "failure"},
                "/actions/runs/32/rerun-failed-jobs",
            ),
            (
                "gitlab",
                {"head_pipeline": {"id": 22}},
                {"pipeline": {"id": 22}, "status": "failed"},
                "/jobs/32/retry",
            ),
            (
                "azure",
                {"repository": {"id": "r"}},
                {
                    "repository": {"id": "r"},
                    "sourceBranch": "refs/pull/13/merge",
                    "result": "failed",
                },
                "/build/builds/32?retry=true",
            ),
        ):
            a = self.agent(kind, writes=True, approve=lambda *a: True)
            payload = Call("CodeHost", {"action": "retry", "check_id": 32})
            blocked = Replies(pr, {})
            with patch("kiso.codehost.urlopen", blocked):
                self.assertTrue(a.runner.call(payload).error)
            self.assertTrue(all(method == "GET" for method, *_ in blocked.calls))
            allowed = Replies(pr, job, {})
            with patch("kiso.codehost.urlopen", allowed):
                result = a.runner.call(payload)
            self.assertFalse(result.error, result.text)
            self.assertIn(path, allowed.calls[-1][1])
            self.assertEqual(len(allowed.calls), 3)

    def test_no_retry_or_secret_in_failure(self):
        a = self.agent("gitlab", writes=True, approve=lambda *a: True)
        for exc in (
            OSError("private error " + TOKEN),
            urllib.error.HTTPError("example", 429, TOKEN, {}, None),
        ):
            remote = Replies(exc)
            with patch("kiso.codehost.urlopen", remote):
                result = a.runner.call(Call("CodeHost", {"action": "comment", "body": "try"}))
            self.assertTrue(result.error)
            self.assertNotIn(TOKEN, result.text)
            self.assertEqual(len(remote.calls), 1)

    def test_explicit_gh_command(self):
        remote = self.home / "gh.py"
        remote.write_text(
            """import json,sys
args=sys.argv[1:]
assert '--method' in args and 'GET' in args or args[:2]==['pr','view']
if args[0]=='api':
    print(json.dumps([{'user':{'login':'alice'},'body':'on line 4','line':4}]))
else:
    print(json.dumps({'title':'PR','comments':[],'reviews':[],'number':13,'url':'https://github.com/org/repo/pull/13','statusCheckRollup':[]}))
""",
            encoding="utf-8",
        )
        from kiso.jobs import run_process

        def simulated(argv, **kw):
            return run_process([sys.executable, "-S", str(remote), *argv[1:]], **kw)

        with (
            patch("kiso.codehost.shutil.which", return_value="gh"),
            patch("kiso.codehost.run_process", side_effect=simulated),
        ):
            result = comments(self.config, self.policy, "https://github.com/org/repo/pull/13")
            self.assertEqual(result["comments"][0]["line"], 4)
            with patch("kiso.git.git", side_effect=["git@github.com:org/repo.git\n", "feature\n"]):
                self.assertEqual(comments(self.config, self.policy)["pull_request"], 13)
            for value in ("--help", "https://other.example/org/repo/pull/13", "-R foo/bar"):
                with self.assertRaises(KisoError):
                    comments(self.config, self.policy, value)
