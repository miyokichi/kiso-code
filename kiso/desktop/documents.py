"""Bounded local imports and save destinations. Paths only come from native pickers."""

from __future__ import annotations

import base64
import codecs
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from .. import office
from ..files import MAX_MEDIA, _mime
from ..permissions import secret_file
from ..util import KisoError, digest

DOCUMENTS = "資料 (*.md *.markdown *.txt *.csv *.tsv *.docx *.xlsx *.pptx)"
ATTACHMENTS = "資料と画像 (*.md *.markdown *.txt *.csv *.tsv *.docx *.xlsx *.pptx *.pdf *.png *.jpg *.jpeg *.gif *.webp)"
FORMATS = {
    ".txt": "テキスト",
    ".md": "Markdown",
    ".markdown": "Markdown",
    ".docx": "Word 文書",
    ".xlsx": "Excel ブック",
    ".csv": "CSV",
    ".pdf": "PDF",
}
TEXT = {".txt", ".md", ".markdown"}


def suggested(name, suffix):
    stem = re.sub(r'[\x00-\x1f\x7f\\/:*?"<>|\u202a-\u202e\u2066-\u2069]', "-", name)
    stem = stem.strip(" .")[:64].rstrip(" .") or "Kiso"
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", stem, re.IGNORECASE):
        stem = "Kiso-" + stem
    return stem + suffix


def local_bytes(path: Path, *, limit=MAX_MEDIA):
    if path.is_symlink() or secret_file(path.resolve()) or not path.is_file():
        raise KisoError("リンクや機密ファイルを除く、通常のファイルを選んでください。")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb") as fd:
        if not stat.S_ISREG(os.fstat(fd.fileno()).st_mode):
            raise KisoError("通常のファイルを選んでください。")
        raw = fd.read(limit + 1)
    if len(raw) > limit:
        raise KisoError("資料は合計 5 MiB までです。")
    return raw


def attachments(paths):
    if not 1 <= len(paths) <= 4:
        raise KisoError("添付は 1〜4 件で選択してください。")
    left = MAX_MEDIA
    items = []
    for path in paths:
        raw = local_bytes(path, limit=left)
        left -= len(raw)
        media = _mime(raw)
        if path.suffix.lower() in office.TEXT_TYPES | office.OFFICE_TYPES:
            media = ""
        elif not media:
            raise KisoError("対応している資料・画像・PDF を選んでください。")
        items.append({"name": path.name, "mime": media, "data": base64.b64encode(raw).decode()})
    return items


@dataclass(frozen=True)
class Binding:
    path: Path
    checksum: str
    bom: bool = False
    newline: str = "\n"

    def encode(self, text):
        raw = text.replace("\n", self.newline).encode()
        return codecs.BOM_UTF8 + raw if self.bom else raw

    def unchanged(self):
        try:
            return digest(local_bytes(self.path)) == self.checksum
        except (OSError, KisoError):
            return False


def read_document(path):
    raw = local_bytes(path)
    if not raw and path.suffix.lower() in TEXT:
        kind = "text" if path.suffix.lower() == ".txt" else "markdown"
        doc = {"name": path.name, "kind": kind, "text": ""}
    else:
        doc = office.import_document(path.name, raw)
    # Offer a direct Save only if decoding and re-encoding the original is
    # lossless. Never replace an Office file, a table or a legacy encoding.
    if path.suffix.lower() in TEXT:
        binding = Binding(
            path, digest(raw), raw.startswith(codecs.BOM_UTF8), "\r\n" if b"\r\n" in raw else "\n"
        )
        if binding.encode(doc["text"]) == raw:
            return doc, binding
    return doc, None


def write(path: Path, raw: bytes, *, expected: Binding | None = None):
    """Atomic replacement with a second conflict check just before commit."""
    from PySide6.QtCore import QIODevice, QSaveFile

    if path.suffix.lower() not in FORMATS or path.is_symlink() or secret_file(path.resolve()):
        raise KisoError("通常の文書の保存先を指定してください。")
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise KisoError("リンクや特殊なファイルには上書きできません。")
    output = QSaveFile(str(path))
    output.setDirectWriteFallback(False)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise KisoError(output.errorString())
    if output.write(raw) != len(raw):
        output.cancelWriting()
        raise KisoError("書き込みに失敗しました。空き容量を確認してください。")
    if expected and (path != expected.path or not expected.unchanged()):
        output.cancelWriting()
        raise KisoError("ほかのアプリで変更されました。名前を付けて保存してください。")
    if not output.commit():
        raise KisoError(output.errorString())
