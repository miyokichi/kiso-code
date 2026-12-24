from kiso import Agent, KisoError
from kiso.continuity import notes, pins
from kiso.providers import Script
from kiso.types import Call, Message
from tests.test_core import Fixture


class Continuity(Fixture):
    def agent(self, **kwargs):
        a = Agent(
            self.config,
            store=self.db,
            route=self.config.route(backend="demo").change(window=3200),
            provider=Script(["ok", "later"]),
            **kwargs,
        )
        self.addCleanup(a.close)
        return a

    def test_pin_lifetime_and_isolation(self):
        a = self.agent()
        notes(a, "pin", "Python の標準ライブラリのみ")
        notes(a, "pin", "Python の標準ライブラリのみ")
        self.assertEqual(len(pins(a)), 1)
        a.query("hello")
        a.engine.compact()
        b = self.agent(resume=a.sid, fork=True)
        self.assertIn("標準ライブラリ", b.system_prompt())
        self.assertEqual(b.engine.context()["pins"], 1)
        notes(b, "unpin", "1")
        self.assertNotIn("標準ライブラリ", b.system_prompt())
        self.assertEqual(len(pins(self.agent(resume=a.sid))), 1)
        self.assertFalse(pins(self.agent()))
        for value in ("too\nmany", "API_KEY=example", "A" * 601):
            with self.assertRaises(KisoError):
                notes(a, "pin", value)

    def test_automatic_summary_keeps_the_request_and_latest_tool_pair(self):
        a = self.agent()
        req = Message("user", "keep exactly")
        call = Call("Read", {"file_path": "file.txt"})
        for msg in (
            req,
            Message("assistant", calls=[call]),
            Message("tool", "ABC " * 10000, call_id=call.id, name="Read"),
        ):
            self.db.append(a.sid, msg)
        before = a.engine.context()["estimated_tokens"]
        a.engine.compact(automatic=True)
        active = self.db.history(a.sid)
        self.assertEqual(active[-3].id, req.id)
        self.assertEqual(active[-2].calls[0].id, active[-1].call_id)
        self.assertLess(a.engine.context()["estimated_tokens"], before)
        self.assertIn("ABC " * 10000, [m.text for m in self.db.history(a.sid, full=True)])

    def test_manual_summary_keeps_progress(self):
        a = self.agent()
        a.tasks.create(subject="fix import", description="pending")
        self.db.append(a.sid, Message("user", "hello"))
        call = Call("Edit", {"file_path": "source.py"})
        self.db.append(a.sid, Message("assistant", calls=[call]))
        self.db.append(a.sid, Message("tool", "written", name="Edit", call_id=call.id))
        self.db.update(a.sid, verification={"summary": "failure exit 1"})
        a.engine.compact()
        for word in ("edited_paths", "source.py", "fix import", "failure exit 1"):
            self.assertIn(word, self.db.history(a.sid)[0].text)

    def test_concurrent_compaction_cannot_erase_a_new_message(self):
        self.db.append(self.sid, Message("user", "one"))
        last = self.db.log(self.sid)[-1]["idx"]
        self.db.append(self.sid, Message("user", "two"))
        with self.assertRaises(KisoError):
            self.db.compact(self.sid, Message("user", "old"), [], last)
        self.assertEqual([m.text for m in self.db.history(self.sid)], ["one", "two"])
