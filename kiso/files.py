"""Bounded file tools with read-before-write, exact edits and checkpoints."""

from __future__ import annotations

import base64
import difflib
import json
import re
import shutil
import stat
import subprocess

from .permissions import file_arg
from .types import Media, Output
from .util import KisoError, clip, digest, uid

MAX_FILE = 8 * 1024 * 1024
MAX_MEDIA = 5 * 1024 * 1024
MAX_OUTPUT = 30_000


def _bytes(p, limit=MAX_FILE):
    if not p.is_file():
        raise KisoError(f"Not a regular file: {p}")
    if p.stat().st_size > limit:
        raise KisoError(f"File exceeds {limit} bytes: {p}")
    with p.open("rb") as fp:
        raw = fp.read(limit + 1)
    if len(raw) > limit:
        raise KisoError(f"File exceeds {limit} bytes: {p}")
    return raw


def _decode(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw[2:].decode("utf-16-le" if raw[:2] == b"\xff\xfe" else "utf-16-be")
    if b"\x00" in raw:
        raise KisoError(
            "Binary file. Read accepts text, notebooks, PNG/JPEG/GIF/WebP images and PDF."
        )
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError as e:
        raise KisoError("Expected UTF-8 text or UTF-16 with byte order mark") from e


def _encode(text, original):
    if original is not None:
        crlf, lf = b"\r\n", b"\n"
        if original[:2] in (b"\xff\xfe", b"\xfe\xff"):
            encoding = "utf-16-le" if original[:2] == b"\xff\xfe" else "utf-16-be"
            crlf, lf = "\r\n".encode(encoding), "\n".encode(encoding)
        if crlf in original and lf not in original.replace(crlf, b""):
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        if original.startswith(b"\xef\xbb\xbf"):
            return text.encode("utf-8-sig")
        if original.startswith(b"\xff\xfe"):
            return b"\xff\xfe" + text.encode("utf-16-le")
        if original.startswith(b"\xfe\xff"):
            return b"\xfe\xff" + text.encode("utf-16-be")
    return text.encode()


def _mime(raw):
    for prefix, mime in (
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"GIF89a", "image/gif"),
        (b"GIF87a", "image/gif"),
        (b"%PDF-", "application/pdf"),
    ):
        if raw.startswith(prefix):
            return mime
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def _pdf(raw, pages):
    if not shutil.which("pdftotext"):
        if pages:
            raise KisoError("PDF page selection requires pdftotext (Poppler)")
        return Output(
            "PDF attached", media=[Media("application/pdf", base64.b64encode(raw).decode())]
        )
    cmd = ["pdftotext", "-layout"]
    if pages:
        match = re.fullmatch(r"([1-9]\d*)(?:-([1-9]\d*))?", str(pages))
        if not match:
            raise KisoError("Use pages like 1-5 or 3")
        a, b = int(match[1]), int(match[2] or match[1])
        if b < a or b - a >= 20:
            raise KisoError("Select up to 20 pages at a time")
        cmd += ["-f", str(a), "-l", str(b)]
    else:
        cmd += ["-l", "20"]
    res = subprocess.run([*cmd, "-", "-"], check=False, input=raw, capture_output=True, timeout=20)
    if res.returncode:
        raise KisoError(clip(res.stderr.decode(errors="replace"), 500))
    return Output(clip(res.stdout.decode(errors="replace")) or "No extractable text in PDF.")


def _notebook(text):
    data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get("cells"), list):
        raise KisoError("Not a Jupyter notebook")
    return data


def _cells(nb):
    parts = []
    for i, cell in enumerate(nb["cells"]):
        parts += [
            f"[{i}] {cell.get('id', '')} ({cell['cell_type']})",
            "".join(cell.get("source", [])),
        ]
        for o in cell.get("outputs", []):
            text = o.get("text") or o.get("data", {}).get("text/plain") or o.get("traceback")
            if text:
                parts.append("[output] " + "".join(text))
    return "\n".join(parts)


def _cell_change(text, args):
    nb = _notebook(text)
    cells, key = nb["cells"], args.get("cell_id", args.get("cell_number"))
    where = next((i for i, c in enumerate(cells) if key is not None and c.get("id") == key), None)
    if where is None and str(key).isdigit():
        where = int(key)
    mode = args.get("edit_mode", "replace")
    if (where is None or not 0 <= where < len(cells)) and not (mode == "insert" and key is None):
        raise KisoError(f"Cell not found: {key}")
    if mode == "delete":
        del cells[where]
    else:
        cell = {} if mode == "insert" else cells[where].copy()
        kind = args.get("cell_type", cell.get("cell_type", "code"))
        if "new_source" not in args:
            raise KisoError("new_source is required")
        cell.update(cell_type=kind, source=args["new_source"].splitlines(True))
        cell.setdefault("metadata", {})
        if nb.get("nbformat_minor", 0) >= 5:
            cell.setdefault("id", uid()[:8])
        if kind == "code":
            cell.update(outputs=[], execution_count=None)
        else:
            cell.pop("outputs", None)
            cell.pop("execution_count", None)
        if mode == "insert":
            cells.insert(0 if where is None else where + 1, cell)
        else:
            cells[where] = cell
    return json.dumps(nb, ensure_ascii=False, indent=1) + "\n"


def _edit(text, args):
    old, new = args["old_string"], args["new_string"]
    if not old:
        raise KisoError("old_string must be non-empty. Use Write for a new file.")
    if old == new:
        raise KisoError("No change: old_string equals new_string")
    if old not in text and "\r\n" in text:
        old = old.replace("\r\n", "\n").replace("\n", "\r\n")
    count = text.count(old)
    if count == 0:
        raise KisoError("old_string not found. Re-read the file and match whitespace exactly.")
    if count > 1 and not args.get("replace_all"):
        raise KisoError(f"{count} matches. Add context or set replace_all.")
    return text.replace(old, new)


class Files:
    def __init__(self, policy, store):
        self.policy, self.store = policy, store
        self.seen = {}
        self.checkpoint = None

    def _viewer_path(self, path):
        if not isinstance(path, str) or not path or not self.policy.readable(path):
            raise KisoError("File unavailable or requires approval")
        p = self.policy.resolve(path)
        if not p.is_file():
            raise KisoError("Expected a regular file")
        return p

    def read_file(self, path, *, max_bytes=1_000_000, encoding="utf-8"):
        """Read bytes for an SDK viewer without seeding tool edit permissions."""
        if type(max_bytes) is not int or max_bytes <= 0 or encoding not in ("utf-8", "base64"):
            raise KisoError("Expected a positive byte count and utf-8 or base64 encoding")
        limit = min(max_bytes, 10_000_000)
        p = self._viewer_path(path)
        with p.open("rb") as source:
            buf = source.read(limit + 1)
        result = {"absPath": str(p), "truncated": len(buf) > limit}
        raw = buf[:limit]
        if encoding == "base64":
            result.update(encoding=encoding, contents=base64.b64encode(raw).decode())
        else:
            try:
                result.update(contents=raw.decode(), lossy=False)
            except UnicodeDecodeError:
                result.update(contents=raw.decode(errors="replace"), lossy=True)
        return result

    def seed_read_state(self, path, mtime):
        """Trust a host's previous read only at the exact recorded millisecond."""
        if type(mtime) is not int:
            raise KisoError("Expected a file timestamp in whole milliseconds")
        p = self._viewer_path(path)
        before = p.stat()
        if before.st_mtime_ns // 1_000_000 != mtime:
            return False
        raw = _bytes(p)
        after = p.stat()
        if (
            before.st_ino != after.st_ino
            or before.st_dev != after.st_dev
            or before.st_mtime_ns != after.st_mtime_ns
            or before.st_ctime_ns != after.st_ctime_ns
        ):
            return False
        self.seen[p] = digest(raw)
        return True

    def read(self, args):
        p = self.policy.resolve(file_arg(args))
        if p.is_dir():
            children = (
                x.name + ("/" if x.is_dir() else "") for x in p.iterdir() if self.policy.readable(x)
            )
            return Output(clip("\n".join(sorted(children)[:1000])) or "(empty directory)")
        raw = _bytes(p)
        mime = _mime(raw)
        if mime == "application/pdf":
            return _pdf(raw, args.get("pages"))
        if mime:
            return Output(
                f"{p.name} ({mime}, {len(raw)} bytes)",
                media=[Media(mime, base64.b64encode(raw).decode())],
            )
        text = _decode(raw)
        if p.suffix == ".ipynb":
            text = _cells(_notebook(text))
        lines = text.splitlines()
        start = max(0, args.get("offset", 1) - 1)
        end = min(len(lines), start + args.get("limit", 2000))
        selected, length = [], 0
        for i in range(start, end):
            line = f"{i + 1:6}\t{clip(lines[i], 4000)}"
            if length + len(line) > MAX_OUTPUT:
                break
            selected.append(line)
            length += len(line) + 1
        result = "\n".join(selected)
        if start or start + len(selected) < len(lines):
            result += f"\n[Lines {start + 1}–{start + len(selected)} of {len(lines)}. Use offset and limit.]"
        if selected or not lines:
            self.seen[p] = digest(raw)
        return Output(result or "(empty file)", details={"path": str(p), "lines": len(lines)})

    def prepare(self, name, args):
        p = self.policy.resolve(file_arg(args), write=True)
        before, mode, text = None, None, ""
        if p.exists():
            before = _bytes(p)
            mode = stat.S_IMODE(p.stat().st_mode)
            if not mode & 0o222:
                raise KisoError("File is read-only")
            if self.seen.get(p) != digest(before):
                raise KisoError(f"Read {p} first. It is new to this session or changed on disk.")
            text = _decode(before)
        elif name != "Write":
            raise KisoError("File does not exist. Use Write to create it.")
        if name == "NotebookEdit":
            new = _cell_change(text, args)
        elif name == "Write":
            new = args["content"]
        else:
            new = text
            for edit in args["edits"] if name == "MultiEdit" else [args]:
                new = _edit(new, edit)
        after = _encode(new, before)
        if len(after) > MAX_FILE:
            raise KisoError("Edited file too large")
        if after == before:
            raise KisoError("No change")
        if max(len(text), len(new)) > 800_000 or max(text.count("\n"), new.count("\n")) > 25000:
            diff = f"{p}: {len(before or b'')} → {len(after)} bytes (large diff omitted)"
        else:
            diff = "\n".join(
                difflib.unified_diff(
                    text.splitlines(),
                    new.splitlines(),
                    fromfile=str(p) if before is not None else "/dev/null",
                    tofile=str(p),
                    lineterm="",
                )
            )
        return p, before, after, mode, diff

    def edit(self, name, args, prepared=None):
        p, before, after, mode, diff = prepared or self.prepare(name, args)
        self.policy.resolve(p, write=True)
        self.store.replace(self.checkpoint, p, before, after, mode)
        self.seen[p] = digest(after)
        return Output(
            f"{'Created' if before is None else 'Updated'} {p} ({len(after)} bytes)\n"
            + clip(diff, 7000),
            details={"path": str(p), "diff": clip(diff, 16000)},
        )
