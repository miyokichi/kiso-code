"""Unicode-aware line editing and wrapping for the optional fullscreen interface."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .types import Media
from .util import terminal

MAX_DRAFT = 200_000


def cells(c):
    if unicodedata.combining(c) or c in "\u200d\ufe0f":
        return 0
    return 2 if unicodedata.east_asian_width(c) in ("F", "W") else 1


def fit(text, width):
    cost = 0
    for i, c in enumerate(text):
        cost += cells(c)
        if cost > width:
            return text[:i]
    return text


def wrap(text, width, cursor=None):
    """Hard-wrap without splitting CJK characters. Return logical cursor cell."""
    lines = []
    start = x = 0
    position = None
    width = max(width, 2)
    for i, c in enumerate(text):
        w = cells(c)
        if x + w > width and c != "\n":
            lines.append(text[start:i])
            x, start = 0, i
        if cursor == i:
            position = len(lines), x
        if c == "\n":
            lines.append(text[start:i])
            x, start = 0, i + 1
        else:
            x += w
    lines.append(text[start:])
    if cursor is not None and x == width:
        lines.append("")
        x = 0
    if position is None:
        position = len(lines) - 1, x
    return lines, position


def word_distance(text):
    """Distance over punctuation and the next run of letters and digits."""
    match = re.search(r"[^\W_]+", text)
    return match.end() if match else len(text)


@dataclass
class Editor:
    text: str = ""
    cursor: int = 0
    history: list[str] = field(default_factory=list)
    offset: int = 0
    draft: str = ""
    last_search: str | None = None
    column: int | None = None
    edits: list[tuple[str, int]] = field(default_factory=list)
    kills: list[str] = field(default_factory=list)
    yank: tuple[int, int] | None = None
    media: list[Media] = field(default_factory=list)

    def set(self, text):
        self.text = terminal(text).replace("\t", "    ")[:MAX_DRAFT]
        self.cursor = len(self.text)
        self.column = self.last_search = self.yank = None

    def replace(self, start, end, value="", *, cut=False):
        room = MAX_DRAFT - len(self.text) + end - start
        value = terminal(value).replace("\t", "    ")[:room]
        if self.text[start:end] != value:
            self.edits.append((self.text, self.cursor))
            if len(self.edits) > 64:
                self.edits.pop(0)
            while sum(len(s) for s, _ in self.edits) > MAX_DRAFT * 5:
                self.edits.pop(0)
            if cut and end > start:
                self.kills = [self.text[start:end], *self.kills[:9]]
            self.text = self.text[:start] + value + self.text[end:]
        self.cursor = start + len(value)
        self.column = self.last_search = self.yank = None

    def insert(self, char):
        self.replace(self.cursor, self.cursor, char)

    def previous(self, direction):
        if not self.offset:
            self.draft = self.text
        target = min(len(self.history), max(0, self.offset + direction))
        if self.offset == target:
            return
        self.offset = target
        self.set(self.history[-self.offset] if self.offset else self.draft)

    def search(self):
        query = self.last_search if self.last_search is not None else self.text
        for offset in range(self.offset + 1, len(self.history) + 1):
            if query.casefold() in self.history[-offset].casefold():
                if not self.offset:
                    self.draft = self.text
                self.offset = offset
                self.set(self.history[-offset])
                self.last_search = query
                break

    def take(self, remember=False):
        value = self.text.strip()
        if remember and value and (not self.history or self.history[-1] != value):
            self.history.append(value)
            del self.history[:-300]
        self.offset = 0
        self.draft = ""
        self.edits.clear()
        self.media.clear()
        self.set("")
        return value

    def discard(self):
        self.replace(0, len(self.text))
        self.offset = 0
        self.draft = ""
        self.media.clear()

    def vertical(self, direction, width):
        # Move by displayed columns, so a short row does not lose the column
        # for a subsequent move to a longer row. Only then traverse history.
        rows, (y, x) = wrap(self.text, width, self.cursor)
        target = y + direction
        if not 0 <= target < len(rows):
            self.previous(-direction)
            return
        if self.column is None:
            self.column = x
        start = 0
        for row in rows[:target]:
            start += len(row)
            if self.text[start : start + 1] == "\n":
                start += 1
        length = len(fit(rows[target], self.column))
        # A caret just after the last character of a soft-wrapped line belongs
        # to the next row. A hard line break has its own cursor position.
        if (
            length == len(rows[target])
            and target + 1 < len(rows)
            and self.text[start + length : start + length + 1] != "\n"
        ):
            length = max(0, length - 1)
        self.cursor = start + length

    def key(self, key, width=MAX_DRAFT * 2 + 1):
        text, i = self.text, self.cursor
        if key != "\x12":
            self.last_search = None
        if key != "YANK_PREVIOUS":
            self.yank = None
        if key not in ("UP", "DOWN", "\x10", "\x0e"):
            self.column = None
        if key in ("LEFT", "\x02"):
            self.cursor = max(0, i - 1)
        elif key in ("RIGHT", "\x06"):
            self.cursor = min(len(text), i + 1)
        elif key == "HOME":
            self.cursor = 0
        elif key == "END":
            self.cursor = len(text)
        elif key == "\x01":
            self.cursor = text.rfind("\n", 0, i) + 1
        elif key == "\x05":
            self.cursor = text.find("\n", i)
            if self.cursor == -1:
                self.cursor = len(text)
        elif key in ("BACK", "\x08", "\x7f"):
            if i:
                self.replace(i - 1, i)
        elif key in ("DEL", "\x04"):
            self.replace(i, min(len(text), i + 1))
        elif key == "\x0b":
            end = text.find("\n", i)
            self.replace(i, len(text) if end == -1 else max(end, i + 1), cut=True)
        elif key == "\x15":
            start = text.rfind("\n", 0, i) + 1
            self.replace(max(0, min(start, i - 1)), i, cut=True)
        elif key == "\x17":
            left = text[:i].rstrip()
            start = len(left)
            while start and not left[start - 1].isspace():
                start -= 1
            self.replace(start, i, cut=True)
        elif key == "\x19" and self.kills:
            self.insert(self.kills[0])
            self.yank = (i, 0)
        elif key == "YANK_PREVIOUS" and self.yank:
            start, index = self.yank
            index = (index + 1) % len(self.kills)
            self.replace(start, i, self.kills[index])
            self.yank = (start, index)
        elif key in ("WORD_BACK", "CUT_BACK"):
            start = i - word_distance(text[:i][::-1])
            if key == "CUT_BACK":
                self.replace(start, i, cut=True)
            else:
                self.cursor = start
        elif key in ("WORD_NEXT", "CUT_NEXT"):
            end = i + word_distance(text[i:])
            if key == "CUT_NEXT":
                self.replace(i, end, cut=True)
            else:
                self.cursor = end
        elif key in ("UP", "\x10"):
            self.vertical(-1, width)
        elif key in ("DOWN", "\x0e"):
            self.vertical(1, width)
        elif key == "\x12":
            self.search()
        elif key == "\x1f" and self.edits:
            self.text, self.cursor = self.edits.pop()
        elif key == "BREAK":
            self.insert("\n")
        elif isinstance(key, str) and len(key) == 1 and key.isprintable():
            self.insert(key)
