"""Search original visible conversation text in the current project, entirely locally."""

from __future__ import annotations

import contextlib
import re
import time
import unicodedata

from .util import KisoError, redact, terminal

_CREDENTIAL = re.compile(
    r"""\b[\w-]{0,80}(?:api[_-]?key|token|password|secret|authorization)["']?\s*[:=]\s*"""
    r"""(?:"[^"\n]*"|'[^'\n]*'|\S+)|\b(?:sk-|gh[pousr]_|github_pat_)[a-zA-Z0-9_-]{12,}""",
    re.IGNORECASE,
)


def _safe(text):
    value = unicodedata.normalize("NFKC", terminal(text))
    return " ".join(_CREDENTIAL.sub("[hidden]", redact(value)).split())


def _snippet(text, words):
    text = _safe(text)
    folded = text.casefold()
    if not all(word in folded for word in words):
        return None
    pos = folded.index(words[0])
    # Case folding may expand characters (e.g. ß to ss).
    if len(folded) != len(text):
        n = 0
        for i, char in enumerate(text):
            n += len(char.casefold())
            if n > pos:
                pos = i
                break
    start = max(0, pos - 48)
    end = start + 176
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def search(store, root, query, *, sid=None, limit=30):
    """One latest hit per conversation, or all recent hits within a selected session."""
    if not isinstance(query, str) or type(limit) is not int or not 1 <= limit <= 500:
        raise KisoError("Expected a text query and a result limit between 1 and 500")
    words = unicodedata.normalize("NFKC", query).casefold().split()
    if not words or len(query) > 512 or len(words) > 24:
        raise KisoError("検索する語句を指定してください。例  /search 認証 タイムアウト")
    hits = []
    sessions = store.rows(
        "SELECT id,name FROM sessions WHERE root=? AND kind='main' AND (? IS NULL OR id=?) "
        "ORDER BY updated DESC",
        str(root),
        sid,
        sid,
    )
    for row in sessions:
        with contextlib.closing(store.conversation_texts(row["id"])) as turns:
            for idx, stamp, role, text in turns:
                snippet = _snippet(text, words)
                if snippet is None:
                    continue
                if len(hits) >= limit:
                    return {"matches": hits, "truncated": True}
                hits.append(
                    {
                        "session_id": row["id"],
                        "name": _safe(row["name"])[:100],
                        "index": idx,
                        "stamp": stamp,
                        "role": role,
                        "snippet": snippet,
                    }
                )
                if sid is None:
                    break
    return {"matches": hits, "truncated": False}


def title(hit):
    date = time.strftime("%Y-%m-%d %H:%M", time.localtime(hit["stamp"]))
    sender = "あなた" if hit["role"] == "user" else "アシスタント"
    return f"{date}  ·  {hit['name'] or '名前なし'}  ·  {sender}"


def format_search(report, *, interactive=False):
    rows = []
    command = "/resume" if interactive else "kiso --resume"
    for hit in report["matches"]:
        rows.append(f"{title(hit)}\n  {hit['snippet']}\n  {command} {hit['session_id']}")
    if report["truncated"]:
        rows.append("一部を表示しています。語句を追加すると絞り込めます。")
    return "\n\n".join(rows) or "このプロジェクトに一致する会話はありません。"
