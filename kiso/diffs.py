"""Read-only per-session and per-prompt patches, including untracked files.

The checkpoint log already contains each file's pre-image and the digest after
every write. The following write's pre-image, or the current file at the end
of the chain, is usable only if the digest matches. No extra snapshots needed.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

from .files import _bytes, _decode
from .storage import _unpack
from .util import Denied, KisoError, clip, digest, printable_path

MAX_PATHS = 400
MAX_TEXT = 120000


def _pair(store, sid, entry):
    """Check every link so unrelated external changes are never shown as edits."""
    first, last = entry["start"], entry["end"]
    with store.lock:
        rows = store.db.execute(
            """SELECT x.idx, x.before, x.after_hash
               FROM changes x JOIN checkpoints c ON c.idx=x.checkpoint
               WHERE c.sid=? AND x.undone=0 AND x.path=? AND x.idx>=?
               ORDER BY x.idx""",
            (sid, entry["path"], first),
        )
        original = expected = None
        seen_last = False
        total = 0
        for row in rows:
            previous = _unpack(row["before"])
            total += len(previous or b"")
            if total > 64 * 1024 * 1024:
                raise KisoError("比較する編集履歴が大きすぎます。")
            if expected is not None and (previous is None or digest(previous) != expected):
                raise KisoError("編集の間に別の変更があるため差分を確定できません。")
            if row["idx"] == first:
                original = previous
            elif expected is None:
                raise KisoError("編集中に履歴が変化しました。")
            if row["idx"] > last:
                if not seen_last:
                    raise KisoError("編集中に履歴が変化しました。")
                return original, previous
            seen_last = row["idx"] == last
            expected = row["after_hash"]
    path = Path(entry["path"])
    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        raise KisoError("編集後のファイルがありません。")
    final = _bytes(path)
    if not seen_last or expected is None or digest(final) != expected:
        raise KisoError("最後の編集後にファイルが変更されています。")
    return original, final


def _patch(label, before, after):
    old, new = _decode(before or b""), _decode(after)
    if before == after:
        return "unchanged", 0, 0, "編集前と同じ内容です。"
    if max(len(old), len(new)) > 800000 or max(old.count("\n"), new.count("\n")) > 25000:
        return (
            "omitted",
            None,
            None,
            f"大きな差分を省略しました。{len(before or b'')} → {len(after)} bytes",
        )
    parts = []
    added = removed = 0
    for i, line in enumerate(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=("/dev/null" if before is None else "a/" + label),
            tofile="b/" + label,
        )
    ):
        added += int(i >= 2 and line.startswith("+"))
        removed += int(i >= 2 and line.startswith("-"))
        parts.append(line.rstrip("\r\n"))
        if not line.endswith(("\n", "\r")):
            parts.append(r"\ No newline at end of file")
    fallback = (
        "空のファイルを作成しました。" if before is None else "文字コードまたは改行のみの変更です。"
    )
    return "added" if before is None else "modified", added, removed, "\n".join(parts) or fallback


def session_diff(store, sid, policy, checkpoint=None):
    with store.lease(sid):
        return _report(store, sid, policy, checkpoint)


def undo_file(store, sid, policy, name, *, dry_run=True, revision=None):
    """Restore just the selected path back to its first active pre-image."""
    if not isinstance(name, (str, Path)) or not str(name).strip() or not printable_path(str(name)):
        raise KisoError("例  /undo-file src/app.py")
    # Match the labels in /diff even after changing the session's cwd.
    path = policy.root / name

    def verify(p):
        if policy.resolve(p, write=True) != p or not policy.readable(p):
            raise Denied("このファイルの読み取りまたは復元は許可されていません")
        decision = policy.decision("Edit", {"file_path": str(p)})
        if decision.action == "deny" or (decision.action == "ask" and policy.mode == "dontAsk"):
            raise Denied("このファイルの復元は許可されていません")

    verify(path)
    label = str(path.relative_to(policy.root) if path.is_relative_to(policy.root) else path)
    with store.lease(sid):
        result = store.rewind(
            sid,
            None,
            verify=verify,
            conversation=False,
            only_path=path,
            dry_run=dry_run,
            revision=revision,
        )
        if not dry_run:
            store.invalidate_check(sid)
            return {"path": label, "restored": True}
    before, after = result.pop("before"), result.pop("after")
    state, added, removed, patch = _patch(label, before, after)
    action = (
        "この会話で新規作成したファイルを削除"
        if before is None
        else "この会話での最初の編集前に復元"
    )
    return {
        **result,
        "path": label,
        "delete": before is None,
        "dry_run": True,
        "state": state,
        "added": added,
        "removed": removed,
        "diff": clip(patch, MAX_TEXT),
        "reason": f"{label} を{action}します。他のファイルと会話はそのままです。",
    }


def _report(store, sid, policy, checkpoint):
    if checkpoint is not None:
        if not str(checkpoint).isdecimal() or not 0 < int(checkpoint) < 2**63:
            raise KisoError("Expected a checkpoint number")
        checkpoint = int(checkpoint)
        if not store.rows("SELECT 1 FROM checkpoints WHERE sid=? AND idx=?", sid, checkpoint):
            raise KisoError("Unknown checkpoint for this session")
    sql = """SELECT x.path, MIN(x.idx) AS start, MAX(x.idx) AS end, COUNT(*) AS edits
             FROM changes x JOIN checkpoints c ON x.checkpoint=c.idx
             WHERE c.sid=? AND x.undone=0"""
    args = [sid]
    if checkpoint is not None:
        sql += " AND c.idx=?"
        args.append(checkpoint)
    items = store.rows(sql + " GROUP BY x.path ORDER BY start LIMIT ?", *args, MAX_PATHS + 1)
    truncated = len(items) > MAX_PATHS
    remaining = MAX_TEXT
    files = []
    for entry in items[:MAX_PATHS]:
        path = Path(entry["path"])
        if not policy.readable(path) or path.resolve() != path:
            continue
        label = str(path.relative_to(policy.root) if path.is_relative_to(policy.root) else path)
        if remaining < 256:
            truncated = True
            break
        try:
            state, added, removed, patch = _patch(label, *_pair(store, sid, entry))
        except (KisoError, OSError, UnicodeError) as e:
            state, added, removed, patch = "unavailable", None, None, str(e)
        if len(patch) > remaining:
            patch = clip(patch, remaining)
            truncated = True
        remaining -= len(patch)
        files.append(
            {
                "path": label,
                "state": state,
                "edits": entry["edits"],
                "added": added,
                "removed": removed,
                "diff": patch,
            }
        )
    return {"session_id": sid, "checkpoint": checkpoint, "files": files, "truncated": truncated}


def stats(entry):
    if entry["added"] is None:
        return "省略" if entry["state"] == "omitted" else "比較不可"
    return f"+{entry['added']}  -{entry['removed']}"


def format_diff(report):
    lines = []
    for change in report["files"]:
        lines.append(f"{change['path']}   {stats(change)}\n{change['diff']}")
    if not lines:
        lines.append("この範囲で表示できる編集はありません。")
    if report["truncated"]:
        lines.append("出力上限のため一部の差分を省略しました。")
    return "\n\n".join(lines)


def split_git(text):
    """Turn a pre-filtered Git diff into rows for the read-only terminal viewer."""
    for section in re.split(r"(?m)(?=^diff --git )", text):
        if not section.strip():
            continue
        lines = section.splitlines()
        match = re.search(r"(?m)^\+\+\+ b/(.+)$", section) or re.search(
            r"(?m)^--- a/(.+)$", section
        )
        label = match[1].strip() if match else lines[0]
        yield {
            "path": label,
            "diff": section,
            "added": sum(line.startswith("+") and not line.startswith("+++ ") for line in lines),
            "removed": sum(line.startswith("-") and not line.startswith("--- ") for line in lines),
        }
