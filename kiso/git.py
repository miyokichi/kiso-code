"""Local Git inspection and owned worktrees. No implicit push or discard."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .jobs import child_env, run_process
from .util import KisoError, clip, safe_name, uid


def git(config, *args, cwd=None, timeout=60, max_bytes=None):
    rc, text = run_process(
        [
            "git",
            "--no-pager",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "color.ui=false",
            *args,
        ],
        cwd=cwd or config.root,
        env=child_env(config),
        timeout=timeout,
        binary=max_bytes is not None,
        limit=max_bytes or 120000,
        stderr=subprocess.DEVNULL if max_bytes is not None else subprocess.STDOUT,
    )
    if rc:
        if max_bytes is not None:
            raise KisoError("Git could not generate the requested comparison.")
        raise KisoError("Git: " + text.strip())
    return text


def _approved_patches(raw, approved):
    # A literal Git pathspec can still include descendants. If a file became a
    # directory (or vice versa), match each actual patch header against the
    # approved names. Never parse a head/tail excerpt or normalized line endings.
    headers = {f"--git a/{name} b/{name}".encode() for name in approved}
    result = bytearray()
    for block in (b"\n" + raw).split(b"\ndiff ")[1:]:
        if block.partition(b"\n")[0] in headers:
            result.extend(b"diff " + block + b"\n")
    return clip(result.decode("utf-8", "replace").rstrip("\n") + "\n", 120000) if result else ""


def diff(config, base=None, cwd=None, *, policy=None):
    if cwd is not None:
        from dataclasses import replace

        config = replace(config, root=cwd)
    if base:
        if base.startswith("-"):
            raise KisoError("Invalid base reference")
        rev = git(config, "rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip()
    else:
        rev = "HEAD"
    if policy is not None:
        # Never include denied paths or the opposite end of a rename in a
        # model request. Only explicit, literal pathspecs reach git diff.
        root = Path(git(config, "rev-parse", "--show-toplevel").strip())

        def run_diff(*args, paths=()):
            return git(
                config,
                "--literal-pathspecs",
                "-c",
                "core.quotepath=false",
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--no-renames",
                "--no-color",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                *args,
                "--",
                *paths,
                cwd=root,
                max_bytes=16_000_000,
            )

        try:
            names = run_diff("--name-only", "-z", rev)
        except KisoError:
            if base:
                raise
            # An unborn branch has no HEAD. Other failures should be reported.
            try:
                git(config, "rev-parse", "--verify", "HEAD")
            except KisoError:
                pass
            else:
                raise
            rev = "--cached"
            names = run_diff("--name-only", "-z", rev)
        approved = []
        for raw in names.split(b"\0"):
            try:
                name = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            # Git quotes control characters, quotes and backslashes in patch
            # headers. Omit those names instead of guessing a path.
            if (
                name
                and name.isprintable()
                and '"' not in name
                and "\\" not in name
                and policy.readable(root / name)
            ):
                approved.append(name)
                if len(approved) > 400:
                    break
        if not approved:
            return "No readable tracked changes in this comparison."
        paths = approved[:400]
        raw = run_diff("--patch", rev, paths=paths)
        changes = _approved_patches(raw, paths)
        if len(approved) > 400:
            changes += "\n[Only the first 400 readable files included.]"
        return changes or "No readable tracked changes in this comparison."
    status = git(config, "status", "--short", "--untracked-files=normal")
    try:
        changes = git(config, "diff", "--no-ext-diff", "--no-textconv", rev, "--")
    except KisoError:
        if base:
            raise
        changes = git(config, "diff", "--cached", "--no-ext-diff", "--no-textconv", "--")
    return status + changes or "Working tree clean."


def create_worktree(config, name=None, *, ref="HEAD"):
    name = safe_name(name or "work-" + uid()[:8], "worktree name")
    root = Path(git(config, "rev-parse", "--show-toplevel").strip()).resolve()
    parent = root / ".kiso" / "worktrees"
    if parent.resolve() != parent:
        raise KisoError("Refusing a symlinked worktree directory")
    target = parent / name
    if target.exists():
        raise KisoError(f"Worktree path exists: {target}")
    branch = "kiso/" + name
    git(config, "worktree", "add", "-b", branch, str(target), ref, timeout=120)
    return target, branch


def saved_worktree(config, meta):
    """Never fall back to the main checkout if an isolated tree is gone."""
    if path := meta.get("worktree"):
        target = Path(path).resolve()
        if (
            target.parent != config.root / ".kiso/worktrees"
            or not (target / ".git").is_file()
            or str(target) != path
        ):
            raise KisoError(f"Saved worktree is unavailable: {path}. No changes made.")
        return target


def remove_worktree(config, path):
    path = Path(path).resolve()
    parent = config.root / ".kiso/worktrees"
    if path.parent != parent or not (path / ".git").is_file():
        raise KisoError("Only owned worktrees can be removed")
    if git(config, "status", "--porcelain", "--ignored", cwd=path).strip():
        raise KisoError("Worktree has local or ignored files. Kept intact.")
    git(config, "worktree", "remove", str(path))
    return f"Removed clean worktree {path}. Git branch retained."
