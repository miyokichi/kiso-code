from unittest.mock import patch

from kiso import Config
from kiso.keybindings import Keymap, keystroke, parse
from kiso.util import save_json

from .test_core import Fixture

CHAT = ("Scroll", "Chat")


class Bindings(Fixture):
    def configure(self, **contexts):
        save_json(
            self.home / "keybindings.json",
            {
                "bindings": [
                    {"context": scope, "bindings": entries} for scope, entries in contexts.items()
                ]
            },
        )

    def test_contexts_reserved_and_unbind(self):
        self.configure(
            Global={
                "ctrl+f": "app:toggleTranscript",
                "ctrl+d": None,
                "ctrl+c": "chat:externalEditor",
            },
            Chat={"ctrl+f": "chat:modelPicker", "ctrl+s": None, "alt+l": "app:toggleTodos"},
            Select={"j": "select:next", "k": "select:previous"},
            ModelPicker={"alt+n": "select:last"},
        )
        mapping = Keymap(self.config)
        self.assertEqual(len(mapping.warn), 2)
        self.assertEqual(mapping.resolve("\x06", CHAT), "MODELS")
        self.assertEqual(mapping.resolve("\x06", ("Select",)), "\x0f")
        self.assertIsNone(mapping.resolve("\x13", CHAT))
        self.assertEqual(mapping.resolve("\x03", CHAT), "\x03")
        self.assertEqual(mapping.resolve("\x04", CHAT), "\x04")
        self.assertEqual(mapping.resolve("ALT_l", CHAT), "\x14")
        self.assertEqual(mapping.resolve("j", ("Select",)), "DOWN")
        self.assertEqual(mapping.resolve("j", CHAT), "j")
        self.assertEqual(mapping.resolve("ALT_n", ("Select", "ModelPicker")), "END")
        self.assertIn("ctrl+s", mapping.describe())

    def test_chord_timeout_and_interrupt(self):
        self.configure(
            Chat={"ctrl+k ctrl+e": "chat:externalEditor", "ctrl+x ctrl+b": "app:toggleReplTab"}
        )
        m = Keymap(self.config)
        for first, second, expected in (
            ("\x0b", "\x05", "\x07"),
            ("\x18", "\x02", "DIFF"),
            ("\x18", "\x0b", "STOP_AGENTS"),
            ("\x18", "ESC", None),
            ("\x18", "\x03", "\x03"),
        ):
            self.assertIsNone(m.resolve(first, CHAT))
            self.assertEqual(m.resolve(second, CHAT), expected)
            self.assertFalse(m.pending)
        m.resolve("\x0b", CHAT)
        with patch("kiso.keybindings.time.monotonic", return_value=m.deadline + 1):
            self.assertEqual(m.resolve("\x05", CHAT), "\x05")
        self.assertFalse(m.pending)

    def test_reload_keeps_previous_good_settings_until_fixed(self):
        m = Keymap(self.config)
        self.assertEqual(m.resolve("\x06", CHAT), "\x06")
        self.configure(Chat={"ctrl+f": "chat:stash"})
        m.checked = 0
        self.assertTrue(m.reload())
        self.assertEqual(m.resolve("\x06", CHAT), "\x13")
        file = self.home / "keybindings.json"
        file.write_text("{")
        self.assertTrue(m.reload(force=True))
        self.assertTrue(m.warn)
        self.assertEqual(m.resolve("\x06", CHAT), "\x13")
        self.configure(Chat={"ctrl+f": "chat:undo"})
        m.reload(force=True)
        self.assertEqual(m.resolve("\x06", CHAT), "\x1f")
        file.unlink()
        m.reload(force=True)
        self.assertEqual(m.resolve("\x06", CHAT), "\x06")

    def test_bindings_never_loaded_from_the_project(self):
        self.configure(Chat={"ctrl+f": "chat:stash"})
        (self.root / ".kiso").mkdir()
        fake = self.root / ".kiso/keybindings.json"
        save_json(fake, {"bindings": [{"context": "Chat", "bindings": {"ctrl+f": "chat:submit"}}]})
        for cfg, sources in (
            (Config.load(self.root, home=self.home, bare=True), "user"),
            (Config.load(self.root, home=self.home, safe=True), "user"),
            (self.config, "project,local"),
        ):
            self.assertEqual(Keymap(cfg, sources).resolve("\x06", CHAT), "\x06")
        self.assertEqual(Keymap(self.config).resolve("\x06", CHAT), "\x13")

    def test_names_and_typo_warnings(self):
        for key, expected in (
            ("meta+p", "MODELS"),
            ("Ctrl+J", "BREAK"),
            ("return", "ENTER"),
            ("control+W", "\x17"),
            ("shift+tab", "BACKTAB"),
            ("shift+j", "J"),
        ):
            self.assertEqual(keystroke(key), expected)
        out, warn = parse(
            {
                "bindings": [
                    {
                        "context": "Chat",
                        "bindings": {
                            "bad+key": "chat:stash",
                            "ctrl+r": "run:!echo test",
                            "g": "chat:submit",
                        },
                    },
                    {"context": "Chat", "bindings": {"g": "chat:undo"}},
                    {"context": "Confirmation", "bindings": {"y": "confirm:yes"}},
                ]
            }
        )
        self.assertEqual(out[("Chat", ("g",))][1], "chat:undo")
        self.assertEqual(len(warn), 4)
        self.assertEqual(len(out), 1)
