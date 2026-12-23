"""Synchronous inspection of Kiso transcripts, without starting models or plugins."""

from __future__ import annotations

import json
import os
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from ..config import find_root, home_dir
from ..storage import Store
from ..types import Message
from ..util import KisoError, terminal


@dataclass
class SDKSessionInfo:
    session_id: str
    summary: str
    last_modified: int
    custom_title: str | None = None
    first_prompt: str | None = None
    cwd: str | None = None
    tag: str | None = None
    created_at: int | None = None
    git_branch: str | None = None
    file_size: int | None = None


@dataclass
class SessionMessage:
    type: str
    uuid: str
    session_id: str
    message: dict
    parent_tool_use_id: str | None = None
    parent_agent_id: str | None = None


@dataclass
class ForkSessionResult:
    session_id: str


def _match(db, sid, directory):
    sid = str(UUID(sid))
    try:
        info = db.info(sid)
    except KisoError as exc:
        raise FileNotFoundError(sid) from exc
    if directory and info["root"] != str(find_root(Path(directory).resolve())):
        raise FileNotFoundError(sid)
    return info


def _summary(db, info):
    prompts = db.rows("SELECT prompt FROM checkpoints WHERE sid=? ORDER BY idx", info["id"])
    first = prompts[0]["prompt"] if prompts else None
    title = info["name"] or (prompts[-1]["prompt"] if prompts else info["id"])
    return SDKSessionInfo(
        info["id"],
        title,
        int(info["updated"] * 1000),
        info["name"] or None,
        first,
        info["root"],
        info["meta"].get("tag"),
        int(info["created"] * 1000),
    )


def list_sessions(directory=None, limit=None, offset=0, include_worktrees=True, *, home=None):
    if offset < 0 or limit is not None and limit < 0:
        raise ValueError("Negative page bounds")
    with closing(Store(home_dir(home))) as db:
        args = []
        where = "WHERE kind!='agent'"
        if directory:
            root = find_root(Path(directory).resolve())
            where += " AND root=?"
            args.append(str(root))
            if include_worktrees:
                where += " OR (kind!='agent' AND substr(root,1,?)=?)"
                prefix = str(root / ".kiso/worktrees") + os.sep
                args.extend([len(prefix), prefix])
        rows = db.rows(
            "SELECT id FROM sessions " + where + " ORDER BY updated DESC LIMIT ? OFFSET ?",
            *args,
            limit if limit is not None else -1,
            offset,
        )
        return [_summary(db, db.info(row["id"])) for row in rows]


def get_session_info(session_id, directory=None, *, home=None):
    with closing(Store(home_dir(home))) as db:
        try:
            return _summary(db, _match(db, session_id, directory))
        except FileNotFoundError:
            return None


def get_session_messages(session_id, directory=None, limit=None, offset=0, *, home=None):
    if offset < 0 or limit is not None and limit < 0:
        raise ValueError("Negative page bounds")
    with closing(Store(home_dir(home))) as db:
        info = _match(db, session_id, directory)
        result = []
        for row in db.log(info["id"], full=True):
            if row["kind"] == "retained":
                continue
            msg = Message.decode(json.loads(row["data"]))
            public = msg.public()
            result.append(SessionMessage(public["role"], msg.id, info["id"], public))
        return result[offset : None if limit is None else offset + limit]


def rename_session(session_id, title, directory=None, *, home=None):
    title = terminal(title).strip()
    if not title:
        raise ValueError("Empty title")
    with closing(Store(home_dir(home))) as db:
        db.update(_match(db, session_id, directory)["id"], title)


def tag_session(session_id, tag, directory=None, *, home=None):
    if tag is not None:
        tag = terminal(tag).strip()
        if not tag:
            raise ValueError("Empty tag")
    with closing(Store(home_dir(home))) as db:
        db.update(_match(db, session_id, directory)["id"], tag=tag)


def fork_session(session_id, directory=None, up_to_message_id=None, title=None, *, home=None):
    with closing(Store(home_dir(home))) as db:
        info = _match(db, session_id, directory)
        if not db.log(session_id):
            raise ValueError("Empty session")
        name = title or _summary(db, info).summary[:100] + " (fork)"
        try:
            return ForkSessionResult(db.fork(info["id"], name, up_to=up_to_message_id))
        except KisoError as exc:
            raise ValueError(str(exc)) from exc
