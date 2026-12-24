"""Transactional session log, file checkpoints, task lists and local mailboxes."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import stat
import threading
import time
import uuid
import zlib
from pathlib import Path

from .types import Message
from .util import KisoError, atomic_write, digest, dumps, secure_dir, uid

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
 id TEXT PRIMARY KEY, root TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
 created REAL NOT NULL, updated REAL NOT NULL, parent TEXT, kind TEXT NOT NULL,
 meta TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS recent ON sessions(root,updated DESC);
CREATE TABLE IF NOT EXISTS messages(
 idx INTEGER PRIMARY KEY, sid TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
 kind TEXT NOT NULL, data TEXT NOT NULL, stamp REAL NOT NULL);
CREATE INDEX IF NOT EXISTS history ON messages(sid,idx);
CREATE TABLE IF NOT EXISTS checkpoints(
 idx INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
 anchor INTEGER NOT NULL, prompt TEXT NOT NULL, stamp REAL NOT NULL);
CREATE TABLE IF NOT EXISTS changes(
 idx INTEGER PRIMARY KEY, checkpoint INTEGER NOT NULL REFERENCES checkpoints(idx) ON DELETE CASCADE,
 path TEXT NOT NULL, before BLOB, before_mode INTEGER, after_hash TEXT, undone INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tasks(
 sid TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, number INTEGER NOT NULL, data TEXT NOT NULL,
 PRIMARY KEY(sid,number));
CREATE TABLE IF NOT EXISTS inbox(
 idx INTEGER PRIMARY KEY, sid TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
 sender TEXT NOT NULL, text TEXT NOT NULL, stamp REAL NOT NULL, seen INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS usage(
 idx INTEGER PRIMARY KEY, sid TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
 model TEXT NOT NULL, stats TEXT NOT NULL, cost REAL, stamp REAL NOT NULL);
CREATE TABLE IF NOT EXISTS workers(
 sid TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE, pid INTEGER, state TEXT, info TEXT);
"""


def _unpack(blob):
    return None if blob is None else zlib.decompress(blob)


def _identity(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class Store:
    def __init__(self, home: Path, persist=True):
        self.home = home
        self.persist = persist
        self.lock = threading.RLock()
        path = ":memory:"
        if persist:
            path = secure_dir(home) / "sessions.sqlite3"
            if path.is_symlink():
                raise KisoError("Refusing to follow session database symlink")
            path.touch(mode=0o600, exist_ok=True)
            path.chmod(0o600)
        self.db = sqlite3.connect(path, timeout=10, check_same_thread=False, isolation_level=None)
        try:
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys=ON")
            if persist:
                self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(_SCHEMA)
        except BaseException:
            self.db.close()
            raise

    def close(self):
        with self.lock:
            self.db.close()

    @contextlib.contextmanager
    def write(self):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise

    def rows(self, sql, *args):
        with self.lock:
            return [dict(x) for x in self.db.execute(sql, args).fetchall()]

    def new(self, root, name="", *, sid=None, parent=None, kind="main"):
        sid = sid or uid()
        try:
            sid = str(uuid.UUID(sid))
        except (TypeError, ValueError) as e:
            raise KisoError("Session ID must be a UUID") from e
        now = time.time()
        try:
            with self.write() as db:
                db.execute(
                    "INSERT INTO sessions(id,root,name,created,updated,parent,kind) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (sid, str(root), name, now, now, parent, kind),
                )
        except sqlite3.IntegrityError as e:
            raise KisoError(f"Session {sid} already exists. Use --resume.") from e
        return sid

    def sessions(self, root, limit=50, *, include_agents=False):
        sql = "SELECT * FROM sessions WHERE root=?"
        if not include_agents:
            sql += " AND kind!='agent'"
        return self.rows(sql + " ORDER BY updated DESC LIMIT ?", str(root), limit)

    def children(self, sid):
        result = self.rows(
            "WITH RECURSIVE family(id) AS (SELECT ? UNION "
            "SELECT s.id FROM sessions s JOIN family f ON s.parent=f.id WHERE s.kind='agent') "
            "SELECT * FROM sessions WHERE id IN (SELECT id FROM family) AND id!=? "
            "ORDER BY updated DESC",
            sid,
            sid,
        )
        for row in result:
            row["meta"] = json.loads(row["meta"])
        return result

    def resolve(self, root, selector=None, *, include_agents=False):
        entries = self.sessions(root, -1, include_agents=include_agents)
        if not selector and entries:
            # Opening the terminal or running /status alone should not shadow
            # the last actual conversation for --continue.
            used = {
                v["sid"]
                for v in self.rows(
                    "SELECT s.id AS sid FROM sessions s WHERE s.root=? "
                    "AND EXISTS(SELECT 1 FROM messages WHERE sid=s.id)",
                    str(root),
                )
            }
            return next((r["id"] for r in entries if r["id"] in used), entries[0]["id"])
        if selector:
            for match in (
                lambda r: r["id"] == selector,
                lambda r: r["name"] == selector,
                lambda r: r["id"].startswith(selector),
            ):
                found = [r for r in entries if match(r)]
                if len(found) == 1:
                    return found[0]["id"]
                if len(found) > 1:
                    raise KisoError("Ambiguous session. Specify a longer session ID.")
        raise KisoError(f"No matching session in {root}")

    def info(self, sid):
        rows = self.rows("SELECT * FROM sessions WHERE id=?", sid)
        if not rows:
            raise KisoError(f"Unknown session {sid}")
        data = rows[0]
        data["meta"] = json.loads(data["meta"])
        return data

    def update(self, sid, name=None, **fields):
        with self.write() as db:
            row = db.execute("SELECT name,meta FROM sessions WHERE id=?", (sid,)).fetchone()
            meta = {**json.loads(row["meta"]), **fields}
            db.execute(
                "UPDATE sessions SET name=?,meta=?,updated=? WHERE id=?",
                (row["name"] if name is None else name, dumps(meta), time.time(), sid),
            )

    def message_index(self, sid, mid):
        for row in self.log(sid, full=True):
            if json.loads(row["data"]).get("id") == mid:
                return row["idx"]
        raise KisoError("No matching message in this session")

    def invalidate_check(self, sid):
        """Keep historical results but stop treating them as a current check."""
        with self.write() as db:
            row = db.execute("SELECT meta FROM sessions WHERE id=?", (sid,)).fetchone()
            meta = json.loads(row["meta"])
            report = meta.get("verification")
            if not report or report.get("stale"):
                return
            report["stale"] = True
            report["summary"] = "再検証を推奨 · 前回の" + report.get("summary", "")
            db.execute("UPDATE sessions SET meta=? WHERE id=?", (dumps(meta), sid))

    def checkpoint_for(self, sid, mid):
        idx = self.message_index(sid, mid)
        rows = self.rows(
            "SELECT idx FROM checkpoints WHERE sid=? AND anchor<? ORDER BY idx DESC LIMIT 1",
            sid,
            idx,
        )
        if not rows:
            raise KisoError("No checkpoint for this message")
        return rows[0]["idx"]

    def fork(self, sid, name="", *, kind="main", up_to=None):
        src = self.info(sid)
        stop = self.message_index(sid, up_to) if up_to else None
        new = self.new(src["root"], name, parent=sid, kind=kind)
        with self.write() as db:
            db.execute(
                "INSERT INTO messages(sid,kind,data,stamp) "
                "SELECT ?,kind,data,stamp FROM messages WHERE sid=? AND (? IS NULL OR idx<=?) "
                "ORDER BY idx",
                (new, sid, stop, stop),
            )
            if stop is None:
                db.execute(
                    "INSERT INTO tasks SELECT ?,number,data FROM tasks WHERE sid=?", (new, sid)
                )
            db.execute("UPDATE sessions SET meta=? WHERE id=?", (dumps(src["meta"]), new))
        return new

    def append(self, sid, msg: Message, kind=None):
        now = time.time()
        with self.write() as db:
            row = db.execute(
                "INSERT INTO messages(sid,kind,data,stamp) VALUES(?,?,?,?)",
                (sid, kind or msg.role, dumps(msg.encode()), now),
            )
            db.execute("UPDATE sessions SET updated=? WHERE id=?", (now, sid))
            return row.lastrowid

    def log(self, sid, *, full=False):
        query = "SELECT idx,kind,data,stamp FROM messages WHERE sid=?"
        args = [sid]
        if not full:
            query += " AND idx>=COALESCE((SELECT max(idx) FROM messages WHERE sid=? AND kind='summary'),0)"
            args.append(sid)
        return self.rows(query + " ORDER BY idx", *args)

    def history(self, sid, *, full=False):
        return [Message.decode(json.loads(r["data"])) for r in self.log(sid, full=full)]

    def conversation_texts(self, sid):
        """Yield original turns, newest first. Never return native payloads or tool arguments."""
        with self.lock:
            try:
                self.db.execute("SELECT json_valid('{}')")
                extract = (
                    "CASE WHEN json_valid(data) THEN COALESCE("
                    "json_extract(data, '$.display_text'), json_extract(data, '$.text')) END"
                )
            except sqlite3.OperationalError:
                # Python also runs with older SQLite builds without JSON1.
                extract = "data"
            rows = self.db.execute(
                f"SELECT idx, stamp, kind, {extract} AS body FROM messages "
                "WHERE sid=? AND kind IN ('user', 'assistant') ORDER BY idx DESC",
                (sid,),
            )
            try:
                for row in rows:
                    body = row["body"]
                    if extract == "data":
                        try:
                            data = json.loads(body)
                        except ValueError:
                            continue
                        body = data.get("display_text", data.get("text"))
                    if body and isinstance(body, str):
                        if row["kind"] == "user":
                            # Older sessions may predate display_text.
                            body = body.partition("\n\nAttached file ")[0]
                        yield row["idx"], row["stamp"], row["kind"], body
            finally:
                rows.close()

    def compact(self, sid, summary, retained, expected):
        """Publish a summary and its complete suffix in a single transaction."""
        with self.write() as db:
            last = db.execute("SELECT max(idx) FROM messages WHERE sid=?", (sid,)).fetchone()[0]
            if last != expected:
                raise KisoError("Conversation changed while compacting. Try again.")
            now = time.time()
            db.executemany(
                "INSERT INTO messages(sid,kind,data,stamp) VALUES(?,?,?,?)",
                [
                    (sid, "summary" if i == 0 else "retained", dumps(m.encode()), now)
                    for i, m in enumerate([summary, *retained])
                ],
            )
            db.execute("UPDATE sessions SET updated=? WHERE id=?", (now, sid))

    def recent(self, sid, limit=60, *, full=False):
        """Newest first. Strip native payloads and media bytes as each row is decoded."""
        query = "SELECT kind,stamp,data FROM messages WHERE sid=?"
        args = [sid]
        if not full:
            query += " AND idx>=COALESCE((SELECT max(idx) FROM messages WHERE sid=? AND kind='summary'),0)"
            args.append(sid)
        query += " ORDER BY idx DESC LIMIT ?"
        result = []
        with self.lock:
            for row in self.db.execute(query, [*args, limit]):
                data = json.loads(row["data"])
                data.pop("native", None)
                data["media"] = [{"mime": m["mime"]} for m in data.get("media", ())]
                result.append({"stamp": row["stamp"], "kind": row["kind"], "data": data})
        return result

    @staticmethod
    def _interrupted(history):
        pending = {}
        for msg in history:
            if msg.role == "assistant":
                pending = {c.id: c.name for c in msg.calls}
            elif msg.role == "tool":
                pending.pop(msg.call_id, None)
        for cid, name in pending.items():
            yield Message(
                "tool",
                "Interrupted. Outcome unknown. Inspect state before retrying.",
                call_id=cid,
                name=name,
                error=True,
            )

    def repair(self, sid):
        """Resolve interrupted calls explicitly. A crash never replays side effects."""
        for msg in self._interrupted(self.history(sid)):
            self.append(sid, msg)

    def import_history(self, root, name, history, *, source, remote_id):
        """Commit the session, portable transcript and interruption markers together."""
        sid, now = uid(), time.time()
        meta = dumps({"remote_source": source, "remote_id": remote_id})
        with self.write() as conn:
            conn.execute(
                "INSERT INTO sessions(id,root,name,created,updated,kind,meta) "
                "VALUES(?,?,?,?,?,'main',?)",
                (sid, str(root), name, now, now, meta),
            )
            for msg in [*history, *self._interrupted(history)]:
                conn.execute(
                    "INSERT INTO messages(sid,kind,data,stamp) VALUES(?,?,?,?)",
                    (sid, msg.role, dumps(msg.encode()), now),
                )
        return sid

    @contextlib.contextmanager
    def lease(self, sid):
        """Hold a kernel lock across one agent run, automatically released on crash."""
        if not self.persist:
            yield
            return
        p = secure_dir(self.home / "locks") / f"{uuid.UUID(sid)}.lock"
        with p.open("ab") as f:
            try:
                if os.name == "posix":
                    import fcntl

                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                elif os.name == "nt":
                    import msvcrt

                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as e:
                raise KisoError("This session is busy. Resume later or use --fork-session.") from e
            yield

    def checkpoint(self, sid, prompt):
        with self.write() as db:
            anchor = db.execute(
                "SELECT COALESCE(max(idx),0) FROM messages WHERE sid=?", (sid,)
            ).fetchone()[0]
            return db.execute(
                "INSERT INTO checkpoints(sid,anchor,prompt,stamp) VALUES(?,?,?,?)",
                (sid, anchor, prompt[:180], time.time()),
            ).lastrowid

    def checkpoints(self, sid):
        return self.rows(
            "SELECT c.*, count(x.idx) AS edits FROM checkpoints c LEFT JOIN changes x "
            "ON x.checkpoint=c.idx AND x.undone=0 WHERE c.sid=? GROUP BY c.idx ORDER BY c.idx DESC",
            sid,
        )

    def replace(self, checkpoint, path: Path, before, after: bytes, mode):
        """Log the original bytes and serialize writes across workers."""
        with self.write() as db:
            if path.is_symlink() or (path.read_bytes() if path.exists() else None) != before:
                raise KisoError("File changed on disk. Read it again before editing.")
            if checkpoint is not None:
                db.execute(
                    "INSERT INTO changes(checkpoint,path,before,before_mode,after_hash) "
                    "VALUES(?,?,?,?,?)",
                    (
                        checkpoint,
                        str(path),
                        zlib.compress(before) if before is not None else None,
                        mode,
                        digest(after),
                    ),
                )
            atomic_write(path, after, mode=mode)

    def rewind(
        self,
        sid,
        checkpoint,
        *,
        verify,
        files=True,
        conversation=True,
        dry_run=False,
        only_path=None,
        revision=None,
    ):
        """Preflight every affected file and the hash chain before restoring any."""
        with self.write() as db:
            query = (
                "SELECT x.* FROM changes x JOIN checkpoints c ON x.checkpoint=c.idx "
                "WHERE c.sid=? AND x.undone=0"
            )
            if only_path is not None:
                if conversation or not files or checkpoint is not None:
                    raise KisoError("Select just one file or a checkpoint")
                query += " AND x.path=?"
                params = (sid, str(only_path))
            else:
                row = db.execute(
                    "SELECT anchor FROM checkpoints WHERE idx=? AND sid=?", (checkpoint, sid)
                ).fetchone()
                if not row:
                    raise KisoError("Unknown checkpoint for this session")
                query += " AND c.idx>=?"
                params = (sid, checkpoint)
            targets, current, identities = {}, {}, {}
            ids = []
            total = 0
            if files:
                for x in db.execute(query + " ORDER BY x.idx DESC", params):
                    ids.append((x["idx"],))
                    p = Path(x["path"])
                    if p not in current:
                        verify(p)
                        if p.is_symlink() or not p.is_file() or p.resolve() != p:
                            raise KisoError(f"Cannot rewind missing or replaced file: {p}")
                        info = p.stat()
                        if only_path is not None and info.st_size > 8 * 1024 * 1024:
                            raise KisoError("File is too large to restore")
                        identities[p] = _identity(info)
                        current[p] = (p.read_bytes(), stat.S_IMODE(info.st_mode))
                    after = targets.get(p, current[p])[0]
                    if after is None or digest(after) != x["after_hash"]:
                        raise KisoError(f"External changes detected. Nothing restored: {p}")
                    if only_path is not None:
                        mode = x["before_mode"] if x["before_mode"] is not None else 0o600
                        if targets.get(p, current[p])[1] != mode:
                            raise KisoError(
                                "ファイルの権限が変更されています。復元を中止しました。"
                            )
                    before = _unpack(x["before"])
                    total += len(before or b"")
                    if only_path is not None and total > 64 * 1024 * 1024:
                        raise KisoError("復元対象の履歴が大きすぎます。")
                    targets[p] = (before, x["before_mode"])
            if only_path is not None:
                if not ids:
                    raise KisoError(
                        "この会話で復元できる編集が見つかりません。/diff で確認してください。"
                    )
                before = targets[only_path][0]
                after = current[only_path][0]
                stamp = digest(
                    dumps(
                        [
                            sid,
                            str(only_path),
                            ids,
                            identities[only_path],
                            digest(before) if before is not None else None,
                            digest(after),
                        ]
                    ).encode()
                )
                if dry_run:
                    return {"before": before, "after": after, "revision": stamp, "edits": len(ids)}
                if not revision or revision != stamp:
                    raise KisoError(
                        "確認後にファイルまたは編集履歴が変わりました。再度確認してください。"
                    )
            if dry_run:
                return [str(p) for p in targets]
            restored = []
            try:
                for p, (before, mode) in targets.items():
                    if (
                        p.is_symlink()
                        or p.resolve() != p
                        or _identity(p.stat()) != identities[p]
                        or p.read_bytes() != current[p][0]
                    ):
                        raise KisoError(f"File changed during restore: {p}")
                    if before is None:
                        p.unlink()
                    else:
                        atomic_write(p, before, mode=mode)
                    restored.append(p)
                if files:
                    db.executemany("UPDATE changes SET undone=1 WHERE idx=?", ids)
                if conversation:
                    db.execute("DELETE FROM messages WHERE sid=? AND idx>?", (sid, row["anchor"]))
                    db.execute("DELETE FROM checkpoints WHERE sid=? AND idx>=?", (sid, checkpoint))
            except BaseException:
                for p in reversed(restored):
                    atomic_write(p, current[p][0], mode=current[p][1])
                raise
            return [str(p) for p in targets]

    def account(self, sid, model, stats, cost):
        with self.write() as db:
            db.execute(
                "INSERT INTO usage(sid,model,stats,cost,stamp) VALUES(?,?,?,?,?)",
                (sid, model, dumps(stats), cost, time.time()),
            )

    def usage(self, sid):
        result = {}
        for row in self.rows("SELECT * FROM usage WHERE sid=?", sid):
            rec = result.setdefault(row["model"], {"requests": 0, "cost_usd": 0.0})
            rec["requests"] += 1
            for k, v in json.loads(row["stats"]).items():
                rec[k] = (rec.get(k, False) or v) if isinstance(v, bool) else rec.get(k, 0) + v
            if row["cost"] is None:
                rec["cost_usd"] = None
            elif rec["cost_usd"] is not None:
                rec["cost_usd"] += row["cost"]
        return result

    def send(self, sid, sender, text):
        with self.write() as db:
            db.execute(
                "INSERT INTO inbox(sid,sender,text,stamp) VALUES(?,?,?,?)",
                (sid, sender, text, time.time()),
            )

    def receive(self, sid, *, peek=False):
        with self.write() as db:
            rows = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM inbox WHERE sid=? AND seen=0 ORDER BY idx", (sid,)
                )
            ]
            if not peek:
                db.execute("UPDATE inbox SET seen=1 WHERE sid=?", (sid,))
            return rows
