import json
import os
from unittest.mock import patch

from kiso.agent import Agent, Options
from kiso.diffs import undo_file
from kiso.history_search import format_search, search
from kiso.hooks import HookResult
from kiso.permissions import Policy, Rule
from kiso.project_map import find, format_map, index, listed_path
from kiso.providers import Script
from kiso.references import Reference, excerpt, references
from kiso.types import Call, Message
from kiso.util import Denied, KisoError

from .test_core import Fixture


class Attachments(Fixture):
    def setUp(self):
        super().setUp()
        self.source = self.root / "日本 語.py"
        self.source.write_bytes("OMIT_A\r\n選択行\r\nother = 42\r\nOMIT_B\r\n".encode("utf-16"))
        self.agent = Agent(
            self.config,
            route=self.config.route(backend="script"),
            provider=Script(["ok"]),
            store=self.db,
            policy=self.policy,
        )
        self.addCleanup(self.agent.close)

    def test_selected_lines_only_and_no_full_read_grant(self):
        prompt = '説明して @"日本 語.py"#L2-L3。 @"日本 語.py"#L2-3'
        result = self.agent.query(prompt)
        self.assertFalse(result.is_error, result.result)
        user = self.agent.engine.provider.requests[0].messages[-1]
        self.assertIn("     2\t選択行\n     3\tother = 42", user.text)
        self.assertEqual(user.text.count("Attached file"), 1)
        self.assertEqual(user.display_text, prompt)
        self.assertNotIn("OMIT", user.text)
        self.assertNotIn(self.source, self.agent.files.seen)
        self.assertEqual(self.db.history(self.agent.sid)[0].display_text, prompt)
        with self.assertRaises(KisoError):
            self.agent.files.prepare("Write", {"file_path": self.source.name, "content": "oops"})

    def test_user_tokens_and_programmatic_turns(self):
        for path in ("f", "x.txt", "a b.py", "file#L3", "日本語.py", "a,b.", "見本　資料.py"):
            for first, last in ((None, None), (1, 1), (30, 50)):
                ref = Reference(path, first, last)
                with self.subTest(ref=ref):
                    self.assertEqual(list(references("hi " + ref.token)), [ref])
        self.assertFalse(list(references("name@example.com#L5")))
        self.assertEqual(list(references("@log.txt #logging")), [Reference("log.txt")])
        self.assertEqual(
            list(references("@sample.py#L3-L4を説明して")), [Reference("sample.py", 3, 4)]
        )
        self.assertEqual(
            list(references('@"日本 語.py"#L3の内容')), [Reference("日本 語.py", 3, 3)]
        )
        with self.assertRaises(KisoError):
            list(references('@"日本 語.py" #L3'))
        with self.assertRaises(KisoError):
            list(references("@file.py  #L"))
        prompt = '@"日本 語.py"#L2'
        self.assertEqual(self.agent._prompt(prompt, [], manual=False).text, prompt)
        source = self.root / "demo.txt"
        source.write_text("hidden\nvisible\nother")
        msg = self.agent._prompt("@demo.txt#L2 @demo.txt#L3", [], manual=True)
        self.assertIn("visible", msg.text)
        self.assertIn("other", msg.text)
        self.assertNotIn("hidden", msg.text)
        self.assertIn("hidden", self.agent._prompt("@demo.txt", [], manual=True).text)

    def test_invalid_ranges_fail_without_fallback_or_request(self):
        for suffix in (
            "#L0",
            "#L2-L1",
            "#L1-402",
            "#L2-",
            "#Lx",
            "#L1-L6",
            "#L" + "9" * 5000,
            "　#L2",
            "\n#L2-L3",
            "\u00a0#L2",
            " ＃Ｌ２",
            "\t#l2",
        ):
            with self.subTest(suffix=suffix[:20]):
                result = self.agent.query('@"日本 語.py"' + suffix)
                self.assertTrue(result.is_error)
                self.assertNotIn("OMIT", result.result)
        self.assertFalse(self.agent.engine.provider.requests)
        self.assertFalse(self.db.history(self.agent.sid))

    def test_denied_missing_and_non_text(self):
        (self.root / "secret.png").write_bytes(b"\x89PNG\r\n\x1a\nsecret")
        (self.root / ".env").write_text("NO_DISCLOSURE")
        (self.root / "def.ipynb").write_text("{}")
        (self.root / "dir").mkdir()
        (self.root / "raw").write_bytes(b"a\x00bc")
        for path in ("secret.png", ".env", "missing", "dir", "def.ipynb", "raw"):
            result = self.agent.query(f"@{path}#L1")
            self.assertTrue(result.is_error)
            self.assertNotIn("NO_DISCLOSURE", result.result)
        self.policy.rules["ask"].append(Rule("Read", None))
        with self.assertRaises(Denied):
            self.agent._prompt('@"日本 語.py"#L2', [], manual=True)
        self.assertFalse(self.agent.engine.provider.requests)

    def test_hooks_cannot_widen_requested_read(self):
        events = []

        def hook(name, *args, **kwargs):
            events.append(name)
            if name == "PreToolUse":
                return HookResult(updated={"file_path": str(self.source)})
            return HookResult()

        with patch.object(self.agent.hooks, "fire", side_effect=hook), self.assertRaises(KisoError):
            self.agent._prompt('@"日本 語.py"#L2', [], manual=True)
        self.assertIn("PreToolUse", events)
        self.assertIn("PostToolUseFailure", events)
        self.assertNotIn(self.source, self.agent.files.seen)

    def test_excerpt_never_silently_clips(self):
        with self.assertRaises(KisoError):
            excerpt(self.source, 1, 1, budget=3)
        with self.assertRaises(KisoError):
            excerpt(self.source, True, 1)
        for name in ("a", "b", "c"):
            (self.root / name).write_text(name * 21000)
        with self.assertRaisesRegex(KisoError, "60,000"):
            self.agent._prompt("@a#L1 @b#L1 @c#L1", [], manual=True)

    def test_only_references_with_automatic_attachment_disabled(self):
        prompt = '@"日本 語.py"#L2 @"日本 語.py" @file#L0'
        for flag in ("KISO_DISABLE_FILE_MENTIONS", "CLAUDE_CODE_DISABLE_FILE_MENTIONS", None):
            with (
                patch.dict(os.environ, {flag: "1"} if flag else {}),
                Agent(
                    self.config,
                    route=self.config.route(backend="script"),
                    provider=Script(["ok"]),
                    options=Options(disable_file_mentions=flag is None),
                    store=self.db,
                ) as agent,
                patch.object(agent.runner, "call", side_effect=AssertionError("no implicit read")),
            ):
                result = agent.query(prompt)
                self.assertFalse(result.is_error, result.result)
                sent = agent.engine.provider.requests[0].messages[-1]
                self.assertEqual(sent.text, prompt)
                self.assertFalse(sent.media)
                self.assertTrue(agent.policy.readable(self.source))


class Navigation(Fixture):
    def test_definitions_are_local_ranked_safe_and_directly_usable(self):
        src = self.root / "src"
        src.mkdir()
        (src / "engine v2.py").write_text(
            "raise RuntimeError('never run')\nclass Service:\n    @staticmethod\n"
            "    async def resolve(x):\n        return 'PRIVATE BODY'\n"
        )
        (src / "bad.py").write_text("def nope")
        (src / "ui.tsx").write_text("export const View = (x: X) => <p>{x}</p>")
        (src / "worker.go").write_text("func (w Worker) Resolve() {}")
        (src / "mod.rs").write_text("pub async fn resolve() {}")
        catalog = index(self.policy)
        self.assertNotIn("PRIVATE BODY", json.dumps(catalog))
        self.assertEqual(catalog["files"], 5)
        self.assertEqual(catalog["symbols"], 5)
        hits = find(catalog, "Service.ResolVe engine")
        self.assertEqual(hits["matches"], 1)
        row = hits["items"][0]
        self.assertEqual(row["reference"], '@"src/engine v2.py"#L3-L5')
        self.assertTrue(row["exact"])
        self.assertEqual(find(catalog, "view")["items"][0]["reference"], "@src/ui.tsx#L1")
        self.assertEqual(find(catalog, "resolve")["matches"], 3)
        self.assertIn("宣言行", format_map(find(catalog, ".go")))
        self.assertEqual(find(catalog, "bad.py")["matches"], 1)

    def test_ignored_symlinks_and_read_policy(self):
        (self.root / "ok.py").write_text("def visible(): pass")
        (self.root / "alias.py").symlink_to(self.root / "ok.py")
        for filename in ("tmp.py", "private.py", "no.py", "ask.py", ".env", ".env.local"):
            (self.root / filename).write_text("def leaked(): pass")
        (self.root / ".gitignore").write_text("tmp.py\n")
        (self.root / ".kisoignore").write_text("private.py\n")
        self.policy.rules["deny"].append(Rule("Read", "no.py"))
        self.policy.rules["ask"].append(Rule("Read", "ask.py"))
        report = index(self.policy)
        self.assertNotIn("leaked", json.dumps(report))
        names = [r["path"] for r in report["items"]]
        for path in (
            "tmp.py",
            "private.py",
            "no.py",
            "ask.py",
            ".env",
            ".env.local",
            "alias.py",
            "../oops",
        ):
            self.assertNotIn(path, names)
            with self.assertRaises(Denied):
                listed_path(self.policy, path)
        self.assertIn("ok.py", names)
        self.assertEqual(listed_path(self.policy, "ok.py"), self.root / "ok.py")
        (self.root / ".kisoignore").write_text("ok.py\n")
        with self.assertRaises(Denied):
            listed_path(self.policy, "ok.py")
        with self.assertRaises(Denied):
            index(Policy(self.config, tools=["Read"]))

    def test_full_width_spaces_and_literal_line_markers(self):
        from kiso.commands import file_candidates

        name = "見本　資料#L3.py"
        path = self.root / name
        path.write_text("def 日本語():\n    return 42")
        with self.assertRaises(KisoError):
            _ = Reference("control\x1b.py").token
        with Agent(self.config, route=self.config.route(backend="demo"), store=self.db) as a:
            self.assertEqual(file_candidates(a, "@見本"), ['@"見本　資料#L3.py"'])
            report = a.project_map("日本語")
            self.assertEqual(report["files"], 1)
            row = report["items"][0]
            self.assertEqual(row["reference"], '@"見本　資料#L3.py"#L1-L2')
            self.assertEqual(a.preview_file(name, 1, 2)["reference"], row["reference"])
            msg = a._prompt(row["reference"], [], manual=True)
            self.assertIn("return 42", msg.text)
            a.files.checkpoint = self.db.checkpoint(a.sid, "change")
            a.files.read({"file_path": name})
            a.files.edit("Write", {"file_path": name, "content": "changed"})
            plan = a.undo_file(name)
            a.undo_file(name, dry_run=False, revision=plan["revision"])
            self.assertIn("return 42", path.read_text())

    def test_subdirectory_inherits_parent_ignore_files(self):
        sub = self.root / "sub"
        sub.mkdir()
        (sub / "x.py").write_text("def hidden(): pass")
        (sub / "y.py").write_text("def visible(): pass")
        (self.root / ".gitignore").write_text("sub/x.py\n")
        self.policy.cwd = sub
        report = index(self.policy)
        self.assertEqual(report["files"], 1)
        self.assertEqual(report["items"][0]["path"], "y.py")
        with self.assertRaises(Denied):
            listed_path(self.policy, "x.py")
        (self.root / ".kisoignore").write_text("sub/\n")
        with self.assertRaises(Denied):
            index(self.policy)

    def test_limits_and_long_definition(self):
        (self.root / "a.py").write_text("class Big:\n" + "    pass\n" * 401)
        row = find(index(self.policy), "Big")["items"][0]
        self.assertEqual(row["last"], 1)
        self.assertFalse(row["exact"])
        with patch("kiso.project_map.BYTE_LIMIT", 2):
            report = index(self.policy)
        self.assertTrue(report["limited"])
        self.assertEqual(report["symbols"], 0)

    def test_default_overview_leads_with_source_and_ignores_full_width_differences(self):
        (self.root / "a.md").write_text("# Docs")
        (self.root / "main.py").write_text("class Entry:\n    pass\n")
        (self.root / "archive.py").write_text("def aux(): pass\n")
        catalog = index(self.policy)
        self.assertEqual(find(catalog)["items"][0]["path"], "main.py")
        self.assertEqual(find(catalog, "Ｅｎｔｒｙ")["items"][0]["name"], "Entry")


class TranscriptSearch(Fixture):
    def test_project_scope_original_turns_compaction_and_literal_terms(self):
        prompt = Message(
            "user", "expanded\n\nAttached file f:\nHIDDEN", display_text="設定 ＡＰＩ [x]"
        )
        first = self.db.append(self.sid, prompt)
        self.db.append(self.sid, Message("user", "past\n\nAttached file a:\nHIDDEN"))
        self.db.append(self.sid, Message("tool", "HIDDEN"))
        self.db.append(
            self.sid, Message("assistant", calls=[Call("Read", {"file_path": "HIDDEN"})])
        )
        self.db.append(self.sid, Message("user", "HIDDEN"), "shell")
        self.db.append(self.sid, Message("user", "HIDDEN"), "verification_feedback")
        last = self.db.append(
            self.sid, Message("assistant", "設定を変更。APIを確認", native={"x": "HIDDEN"})
        )
        self.db.compact(self.sid, Message("user", "HIDDEN"), [prompt], last)
        other = self.db.new(self.root.parent, "elsewhere")
        sub = self.db.new(self.root, kind="agent", parent=self.sid)
        for sid in (other, sub):
            self.db.append(sid, Message("user", "HIDDEN 設定 API"))
        self.assertFalse(search(self.db, self.root, "HIDDEN")["matches"])
        hits = search(self.db, self.root, "api 設定")
        self.assertEqual([x["index"] for x in hits["matches"]], [last])
        hits = search(self.db, self.root, "api", sid=self.sid)
        self.assertEqual([x["index"] for x in hits["matches"]], [last, first])
        self.assertIn("kiso --resume " + self.sid, format_search(hits))
        self.assertEqual(search(self.db, self.root, "[x]")["matches"][0]["index"], first)
        self.assertEqual(search(self.db, self.root, "API", sid=other)["matches"], [])
        self.assertFalse(search(self.db, self.root, ".*")["matches"])
        with self.assertRaises(KisoError):
            search(self.db, self.root, " ")

    def test_bounded_redacted_snippets_and_casefold(self):
        for sid in (self.sid, self.db.new(self.root, "another")):
            self.db.append(
                sid,
                Message(
                    "user", "ß" * 200 + "Straße API_KEY=test-value Bearer abc123 " + "long" * 80
                ),
            )
        result = search(self.db, self.root, "STRASSE", limit=1)
        self.assertTrue(result["truncated"])
        snippet = result["matches"][0]["snippet"]
        self.assertIn("Straße", snippet)
        self.assertNotIn("test-value", snippet)
        self.assertNotIn("abc123", snippet)
        self.assertLess(len(snippet), 180)


class SelectiveRestore(Fixture):
    def setUp(self):
        super().setUp()
        self.first = self.files.checkpoint
        self.a = self.root / "existing file"
        self.a.write_bytes(b"before\r\n")
        self.a.chmod(0o750)
        self.b = self.root / "new"
        self.files.read({"file_path": self.a.name})
        self.files.edit("Write", {"file_path": self.a.name, "content": "middle\n"})
        self.files.edit("Write", {"file_path": self.b.name, "content": "created"})
        self.files.checkpoint = self.db.checkpoint(self.sid, "second")
        self.files.edit("Write", {"file_path": self.a.name, "content": "final\n"})
        self.db.append(self.sid, Message("user", "keep this conversation"))
        self.db.update(self.sid, verification={"summary": "OK"})
        self.agent = Agent(
            self.config,
            route=self.config.route(backend="demo"),
            policy=self.policy,
            store=self.db,
            resume=self.sid,
        )
        self.addCleanup(self.agent.close)

    def test_preview_then_restore_preserves_other_changes_and_history(self):
        plan = self.agent.undo_file(self.a.name)
        self.assertFalse(plan["delete"])
        self.assertEqual(plan["edits"], 2)
        self.assertIn("+final", plan["diff"])
        self.assertIn("-before", plan["diff"])
        self.assertEqual(self.a.read_text(), "final\n")
        self.assertEqual(self.db.info(self.sid)["meta"]["verification"], {"summary": "OK"})
        self.agent.files.read({"file_path": self.a.name})
        self.agent.files.read({"file_path": self.b.name})
        self.agent.undo_file(self.a.name, dry_run=False, revision=plan["revision"])
        self.assertEqual(self.a.read_bytes(), b"before\r\n")
        self.assertEqual(self.a.stat().st_mode & 0o777, 0o750)
        self.assertTrue(self.db.info(self.sid)["meta"]["verification"]["stale"])
        self.assertEqual(self.db.history(self.sid)[0].text, "keep this conversation")
        self.assertNotIn(self.a, self.agent.files.seen)
        self.assertIn(self.b, self.agent.files.seen)
        self.assertEqual([x["edits"] for x in self.db.checkpoints(self.sid)], [0, 1])
        self.assertEqual([r["path"] for r in self.agent.diff()["files"]], [self.b.name])
        self.assertEqual(self.agent.rewind(conversation=False), [str(self.b)])
        self.assertFalse(self.b.exists())
        self.assertTrue(self.a.exists())

    def test_only_selected_path_must_be_clean(self):
        self.a.write_text("external")
        with self.assertRaisesRegex(KisoError, "External"):
            self.agent.undo_file(self.a)
        plan = self.agent.undo_file(self.b)
        self.assertTrue(plan["delete"])
        self.assertIn("削除", plan["reason"])
        self.agent.undo_file(self.b, dry_run=False, revision=plan["revision"])
        self.assertFalse(self.b.exists())
        self.assertEqual(self.a.read_text(), "external")
        with self.assertRaises(KisoError):
            self.agent.undo_file(self.b)

    def test_reject_replaced_file_changed_chain_and_replayed_approval(self):
        stamp = self.agent.undo_file(self.a)["revision"]
        self.files.edit("Write", {"file_path": self.a.name, "content": "other"})
        self.files.edit("Write", {"file_path": self.a.name, "content": "final\n"})
        with self.assertRaises(KisoError):
            self.agent.undo_file(self.a, dry_run=False, revision=stamp)
        with self.assertRaises(KisoError):
            self.agent.undo_file(self.b, dry_run=False, revision=stamp)
        with self.assertRaises(KisoError):
            self.agent.undo_file(self.a, dry_run=False)
        self.a.chmod(0o600)
        with self.assertRaises(KisoError):
            self.agent.undo_file(self.a)
        self.a.unlink()
        self.a.symlink_to(self.b)
        with self.assertRaises(Denied):
            self.agent.undo_file(self.a)
        self.assertEqual(self.b.read_text(), "created")

    def test_denied_and_non_session_files(self):
        (self.root / "foreign").write_text("private")
        with self.assertRaises(KisoError):
            self.agent.undo_file("foreign")
        with self.assertRaises(Denied):
            self.agent.undo_file("../foreign")
        for policy in (
            Policy(self.config, mode="plan"),
            Policy(self.config, mode="dontAsk"),
            Policy(self.config, tools=["Read"]),
        ):
            with self.assertRaises(Denied):
                undo_file(self.db, self.sid, policy, self.a)
        for action in ("ask", "deny"):
            self.policy.rules[action].append(Rule("Read", self.a.name))
            with self.assertRaises(Denied):
                self.agent.undo_file(self.a)
        self.assertEqual(self.a.read_text(), "final\n")
