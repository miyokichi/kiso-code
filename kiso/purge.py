"""Preview and clear local project state without traversing the project itself."""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import sqlite3
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from .config import find_root, home_dir
from .storage import Store
from .util import KisoError, digest, dumps, terminal
from .workers import RUNNING


@dataclass
class Plan:
    home: Path
    root: Path | None
    keep_memory: bool
    sessions: list
    files: dict

    def report(self, applied=False):
        return {
            "project": str(self.root) if self.root else "*",
            "dry_run": not applied,
            "sessions": [
                {
                    k: r[k]
                    for k in ("id", "root", "kind", "messages", "checkpoints", "tasks", "worker")
                }
                for r in self.sessions
            ],
            "state_files": [str(p) for p in self.files],
            "file_bytes": sum(info[2] for info in self.files.values()),
            "retained": [
                "workspace",
                "settings and project trust",
                "credentials",
                "shared debug logs",
                "exports and reports",
            ],
        }


def _fingerprint(path):
    if path.is_symlink() or path.resolve() != path or not path.is_file():
        raise KisoError(f"Unexpected local state file or symbolic link: {path}")
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _folder(path):
    if path.is_symlink() or path.resolve() != path or (path.exists() and not path.is_dir()):
        raise KisoError(f"Refusing to traverse local state link or file: {path}")
    return path


def _rows(conn, root):
    sql = """SELECT s.id,s.root,s.updated,s.kind,w.state AS worker,w.pid,
        (SELECT count(*) FROM messages WHERE sid=s.id) AS messages,
        (SELECT count(*) FROM checkpoints WHERE sid=s.id) AS checkpoints,
        (SELECT count(*) FROM tasks WHERE sid=s.id) AS tasks
        FROM sessions AS s LEFT JOIN workers AS w ON w.sid=s.id"""
    rows = conn.execute(
        sql + (" WHERE s.root=?" if root else "") + " ORDER BY s.id", (str(root),) if root else ()
    )
    return [dict(r) for r in rows]


def preview(home, root=None, keep_memory=False, *, conn=None):
    """Only include files generated under home. Never trust a stored workspace path as a deletion target."""
    db = home / "sessions.sqlite3"
    sessions = []
    if conn is not None:
        sessions = _rows(conn, root)
    elif db.exists() or db.is_symlink():
        _fingerprint(db)
        with contextlib.closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as database:
            database.row_factory = sqlite3.Row
            sessions = _rows(database, root)
    files = {}
    for row in sessions:
        sid = str(uuid.UUID(row["id"]))
        folder = _folder(home / "workers" / sid)
        if folder.exists():
            for path in sorted(folder.iterdir()):
                if path.name in ("request.json", "stderr.log", "events.jsonl") or re.fullmatch(
                    r"stop-[a-fA-F0-9-]{36}", path.name
                ):
                    files[path] = _fingerprint(path)
    if not keep_memory:
        projects = _folder(home / "projects")
        if root:
            dirs = [projects / digest(str(root).encode())[:20]]
        else:
            dirs = [p for p in sorted(projects.glob("*")) if re.fullmatch("[0-9a-f]{20}", p.name)]
        for parent in dirs:
            folder = _folder(parent / "memory")
            if folder.exists():
                for location in [folder, *sorted(_folder(folder / "agents").glob("*"))]:
                    for path in sorted(_folder(location).glob("*.md")):
                        files[path] = _fingerprint(path)
    return Plan(home, root, keep_memory, sessions, files)


def _running(row):
    if row["worker"] not in RUNNING:
        return False
    if os.name != "posix" or not row["pid"] or row["pid"] < 1:
        return True
    try:
        os.kill(row["pid"], 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def apply(plan):
    """Lock sessions, recheck the plan, then stage files until the SQL commit succeeds."""
    if not plan.sessions and not plan.files:
        return
    for row in plan.sessions:
        if _running(row):
            raise KisoError(f"Stop the running worker before clearing history: {row['id']}")
    with contextlib.ExitStack() as stack:
        exists = (plan.home / "sessions.sqlite3").is_file()
        store = stack.enter_context(contextlib.closing(Store(plan.home, persist=exists)))
        store.db.execute("PRAGMA secure_delete=ON")
        _folder(plan.home / "locks")
        for row in plan.sessions:
            stack.enter_context(store.lease(row["id"]))
        staging = Path(tempfile.mkdtemp(prefix=".purge-", dir=plan.home))
        staged = {}
        try:
            try:
                with store.write() as db:
                    current = preview(plan.home, plan.root, plan.keep_memory, conn=db)
                    if current != plan or any(_running(r) for r in current.sessions):
                        raise KisoError("Local state changed. Inspect the new plan and try again.")
                    for index, (path, info) in enumerate(plan.files.items()):
                        if _fingerprint(path) != info:
                            raise KisoError("Local state file changed during purge")
                        temporary = staging / str(index)
                        path.rename(temporary)
                        staged[path] = temporary
                    db.executemany(
                        "DELETE FROM sessions WHERE id=?", [(r["id"],) for r in plan.sessions]
                    )
            except BaseException:
                for path, temporary in staged.items():
                    if path.exists() or path.is_symlink():
                        raise KisoError(
                            f"Concurrent change. Recover staged files from {staging}"
                        ) from None
                    temporary.rename(path)
                raise
            for path, temporary in staged.items():
                temporary.unlink()
                with contextlib.suppress(OSError):
                    path.parent.rmdir()
            if exists:
                with contextlib.suppress(sqlite3.OperationalError):
                    store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            with contextlib.suppress(OSError):
                staging.rmdir()


def main(argv):
    p = argparse.ArgumentParser(prog="kiso purge", description=__doc__)
    p.add_argument("--home", type=Path)
    p.add_argument("--cwd", type=Path)
    p.add_argument("--output-format", choices=["text", "json"], default="text")
    p.add_argument("path", type=Path, nargs="?")
    p.add_argument("--all", action="store_true", help="Include local state for every project")
    p.add_argument("--keep-memory", action="store_true", help="Keep project and agent notes")
    flags = p.add_mutually_exclusive_group()
    flags.add_argument("--yes", action="store_true", help="Apply the plan without prompting")
    flags.add_argument("--dry-run", action="store_true", help="Only print the plan")
    args = p.parse_args(argv)
    if args.all and args.path:
        raise KisoError("Specify a project path or --all")
    cwd = (args.cwd or Path.cwd()).expanduser().resolve()
    target = (cwd / (args.path or Path(".")).expanduser()).resolve()
    root = None if args.all else find_root(target) if target.is_dir() else target
    plan = preview(home_dir(args.home), root, args.keep_memory)
    pretty = args.output_format == "text"
    interactive = pretty and not args.yes and not args.dry_run and sys.stdin.isatty()
    if interactive:
        print(terminal(dumps(plan.report(), True)))
    if not plan.sessions and not plan.files:
        if not interactive:
            print(dumps(plan.report(), pretty))
        return 1
    confirmed = args.yes or (
        interactive and input("Permanently clear this local history? Type yes: ").strip() == "yes"
    )
    if confirmed:
        apply(plan)
    if confirmed or not interactive:
        print(dumps(plan.report(applied=confirmed), pretty))
    return 0
