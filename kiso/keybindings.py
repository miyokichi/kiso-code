"""Small, local-only keybinding layer for curses. No command or macro evaluation."""

from __future__ import annotations

import time
from pathlib import Path

from .util import KisoError, load_json, split_list

# Values are renderer events, not strings to insert into the prompt.
ACTIONS = {
    "app:interrupt": "\x03",
    "app:exit": "\x04",
    "app:redraw": "\x0c",
    "app:toggleTodos": "\x14",
    "app:toggleTranscript": "\x0f",
    "app:toggleReplTab": "DIFF",
    "history:search": "\x12",
    "history:previous": "UP",
    "history:next": "DOWN",
    "chat:cancel": "ESC",
    "chat:clearInput": "\x0c",
    "chat:clearScreen": "CLEAR_SCREEN",
    "chat:killAgents": "STOP_AGENTS",
    "chat:cycleMode": "BACKTAB",
    "chat:modelPicker": "MODELS",
    "chat:commandPalette": "PALETTE",
    "chat:verification": "CHECKS",
    "chat:projectMap": "PROJECT_MAP",
    "chat:increaseEffort": "EFFORT_UP",
    "chat:decreaseEffort": "EFFORT_DOWN",
    "chat:fastMode": "FAST",
    "chat:submit": "ENTER",
    "chat:queueSubmit": "ENTER",
    "chat:newline": "BREAK",
    "chat:undo": "\x1f",
    "chat:externalEditor": "\x07",
    "chat:stash": "\x13",
    "chat:imagePaste": "\x16",
    "autocomplete:accept": "\t",
    "transcript:exit": "ESC",
    "select:next": "DOWN",
    "select:previous": "UP",
    "select:pageUp": "PGUP",
    "select:pageDown": "PGDOWN",
    "select:first": "HOME",
    "select:last": "END",
    "select:accept": "ENTER",
    "select:cancel": "ESC",
    "modelPicker:increaseEffort": "EFFORT_UP",
    "modelPicker:decreaseEffort": "EFFORT_DOWN",
}
CONTEXTS = {
    "Global",
    "Chat",
    "Select",
    "Transcript",
    "ModelPicker",
    "MessageSelector",
    "DiffDialog",
    "Scroll",
    "Help",
}
ALT = {
    "p": "MODELS",
    "k": "PALETTE",
    "g": "DIFF",
    "t": "CHECKS",
    "m": "PROJECT_MAP",
    "b": "WORD_BACK",
    "f": "WORD_NEXT",
    "d": "CUT_NEXT",
    "v": "PASTE_IMAGE",
    "y": "YANK_PREVIOUS",
    "o": "FAST",
    "backspace": "CUT_BACK",
}
SPECIAL = {
    "f2": "F2",
    "f3": "F3",
    "f4": "F4",
    "f5": "F5",
    "up": "UP",
    "down": "DOWN",
    "left": "LEFT",
    "right": "RIGHT",
    "home": "HOME",
    "end": "END",
    "esc": "ESC",
    "escape": "ESC",
    "enter": "ENTER",
    "return": "ENTER",
    "tab": "\t",
    "space": " ",
    "backspace": "BACK",
    "delete": "DEL",
    "pageup": "PGUP",
    "pagedown": "PGDOWN",
    "wheelup": "WHEELUP",
    "wheeldown": "WHEELDOWN",
    "shift+tab": "BACKTAB",
    "shift+up": "EFFORT_UP",
    "shift+down": "EFFORT_DOWN",
    "shift+enter": "BREAK",
    "ctrl+left": "WORD_BACK",
    "ctrl+right": "WORD_NEXT",
    "ctrl+_": "\x1f",
    "ctrl+shift+-": "\x1f",
}
CHORDS = {
    ("\x18", "\x0b"): "STOP_AGENTS",
    ("\x18", "\x05"): "\x07",
    ("\x18", "BACK"): "REMOVE_IMAGE",
    ("\x18", "="): "EFFORT_UP",
    ("\x18", "+"): "EFFORT_UP",
    ("\x18", "-"): "EFFORT_DOWN",
    ("\x18", "ENTER"): "ENTER",
}


def keystroke(source):
    key = source.lower().replace("control+", "ctrl+")
    if key in ("ctrl+c", "ctrl+d", "ctrl+m", "ctrl+[", "ctrl+i", "ctrl+h"):
        raise ValueError("予約済みのキーです")
    if key in SPECIAL:
        return SPECIAL[key]
    if key == "ctrl+j":
        return "BREAK"
    if key.startswith("ctrl+") and len(key) == 6 and "a" <= key[-1] <= "z":
        return chr(ord(key[-1]) - 96)
    mode, _, name = key.partition("+")
    if mode in {"meta", "alt", "option", "opt"} and (len(name) == 1 or name == "backspace"):
        return ALT.get(name, "ALT_" + name)
    if mode == "shift" and len(name) == 1 and name.isalpha():
        return name.upper()
    if len(source) == 1 and source.isprintable():
        return source
    raise ValueError("この端末では扱えないキーです")


def parse(data):
    blocks = data.get("bindings", [])
    if not isinstance(blocks, list):
        raise KisoError("keybindings.json の bindings は配列で指定します。")
    actions = {}
    warnings = []
    for block in blocks:
        if not isinstance(block, dict) or not isinstance(block.get("bindings"), dict):
            raise KisoError("context と bindings を指定してください。")
        context = block.get("context")
        if not isinstance(context, str) or context not in CONTEXTS:
            warnings.append(f"未対応の context  {context}")
            continue
        for source, action in block["bindings"].items():
            if action is not None and (not isinstance(action, str) or action not in ACTIONS):
                warnings.append(f"未対応の操作  {action}")
                continue
            try:
                chord = tuple(keystroke(s) for s in source.split())
                if not 1 <= len(chord) <= 4:
                    raise ValueError("キーは 1〜4 個です")
            except ValueError as exc:
                warnings.append(f"{source}  {exc}")
                continue
            if (context, chord) in actions:
                warnings.append(f"{context}  {source} の重複。最後の設定を使います。")
            actions[context, chord] = (source, action)
    return actions, warnings


class Keymap:
    def __init__(self, config, sources="user"):
        self.paths = []
        if not config.bare and not config.safe and "user" in split_list(sources):
            if config.data.get("importClaudeUserSettings"):
                self.paths.append(Path.home() / ".claude/keybindings.json")
            self.paths.append(config.home / "keybindings.json")
        self.signature = None
        self.warn = []
        self.custom = {}
        self.maps = {}
        self.pending = ()
        self.deadline = 0
        self.checked = 0
        self.reload()

    def reload(self, *, force=False):
        now = time.monotonic()
        if not force and now - self.checked < 1:
            return False
        self.checked = now
        latest = []
        for path in self.paths:
            try:
                st = path.lstat()
                latest.append((st.st_ino, st.st_size, st.st_mtime_ns))
            except OSError:
                latest.append(None)
        if not force and latest == self.signature:
            return False
        self.signature = latest
        warnings = []
        mappings = {}
        try:
            for path in self.paths:
                if path.is_symlink():
                    warnings.append("リンクしたキー設定を無視しました。")
                elif path.is_file():
                    custom, issues = parse(load_json(path, label="keybindings.json", limit=131072))
                    mappings.update(custom)
                    warnings.extend(issues)
        except (KisoError, OSError, RecursionError) as exc:
            self.warn = [f"キー設定を更新できません。以前の設定を使います。 {exc}"]
            return True
        self.custom = mappings
        self.maps.clear()
        self.pending = ()
        self.warn = warnings[:8]
        return True

    def describe(self):
        lines = [str(path) for path in self.paths]
        lines.extend(
            f"{ctx}   {name}   →   {action or '無効'}"
            for (ctx, _), (name, action) in self.custom.items()
        )
        return "\n".join([*lines, *self.warn])

    def _map(self, contexts):
        if contexts not in self.maps:
            table = dict(CHORDS) if "Chat" in contexts else {}
            for current in ("Global", *contexts):
                for (context, seq), (_, action) in self.custom.items():
                    if context == current:
                        if len(seq) == 1:
                            table = {k: v for k, v in table.items() if k[0] != seq[0]}
                        table[seq] = ACTIONS.get(action)
            prefixes = {k[:i] for k in table for i in range(1, len(k))}
            self.maps[contexts] = (table, prefixes)
        return self.maps[contexts]

    def expire(self):
        if self.pending and time.monotonic() >= self.deadline:
            self.pending = ()
            return True
        return False

    def resolve(self, key, contexts):
        if key in ("\x03", "\x04"):
            self.pending = ()
            return key
        self.expire()
        if key == "ESC" and self.pending:
            self.pending = ()
            return None
        canonical = {"\n": "ENTER", "\r": "ENTER", "\x7f": "BACK", "\x08": "BACK"}.get(key, key)
        seq = (*self.pending, canonical)
        table, prefixes = self._map(contexts)
        if seq in prefixes:
            self.pending = seq
            self.deadline = time.monotonic() + 3
            return None
        self.pending = ()
        return table.get(seq, key if len(seq) == 1 else None)
