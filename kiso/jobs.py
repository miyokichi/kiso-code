"""Owned background jobs and bounded, cancellable child processes."""

from __future__ import annotations

import codecs
import collections
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from .types import Output
from .util import Cancelled, KisoError, clip, sensitive, terminal, uid


def child_env(config, extra=None):
    # Keep common build and proxy settings. Do not pass model key variables.
    private = {
        opt.get("apiKeyEnv")
        for opt in config.data.get("profiles", {}).values()
        if isinstance(opt, dict)
    }
    for opt in config.data.get("profiles", {}).values():
        if isinstance(opt, dict):
            private.update(opt.get("headerEnv", {}).values())
    private.update(config.secret_vars)
    private.add("AWS_ACCESS_KEY_ID")
    env = {
        k: v
        for k, v in {**os.environ, **config.environment}.items()
        if not sensitive(k)
        and k not in private
        and k not in {"BASH_ENV", "ENV", "PYTHONSTARTUP", "NODE_OPTIONS", "PROMPT_COMMAND"}
    }
    for source in (config.data.get("env", {}), extra or {}):
        for key, value in source.items():
            env[str(key)] = str(value)
    env.update(
        {
            "KISO_PROJECT_DIR": str(config.root),
            "CLAUDE_PROJECT_DIR": str(config.root),
            "GIT_TERMINAL_PROMPT": "0",
            "PAGER": "cat",
            "GIT_PAGER": "cat",
        }
    )
    return env


def terminate(process, *, force=False):
    with contextlib.suppress(ProcessLookupError, PermissionError):
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
        elif force:
            process.kill()
        else:
            process.terminate()


def _sandbox(command, policy, options):
    if sys.platform != "linux" or not shutil.which("bwrap"):
        raise KisoError("sandbox.enabled needs Linux and bubblewrap. No unsandboxed retry.")
    args = [
        "bwrap",
        "--die-with-parent",
        "--unshare-all",
        "--new-session",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--setenv",
        "HOME",
        "/tmp",
    ]
    for path in [
        "/usr",
        "/bin",
        "/sbin",
        "/lib",
        "/lib64",
        "/etc/alternatives",
        "/etc/ld.so.cache",
        "/etc/passwd",
        "/etc/group",
        "/etc/ssl/certs",
        "/etc/localtime",
    ]:
        p = Path(path)
        if p.is_symlink():
            args.extend(["--symlink", os.readlink(p), path])
        elif p.exists():
            args.extend(["--ro-bind", path, path])
    if options.get("allowNetwork"):
        args.append("--share-net")
        for name in ("/etc/hosts", "/etc/resolv.conf", "/etc/nsswitch.conf"):
            args.extend(["--ro-bind-try", name, name])
    for root in policy.roots:
        args.extend(["--ro-bind" if options.get("readOnly") else "--bind", str(root), str(root)])
        for sub in (".git", ".ssh", ".aws", ".kiso", ".claude"):
            if (root / sub).is_dir() and not (root / sub).is_symlink():
                args.extend(["--tmpfs", str(root / sub)])
        if policy.home.is_relative_to(root) and policy.home.exists():
            args.extend(["--tmpfs", str(policy.home)])
    return [*args, "--chdir", str(policy.cwd), "--", *command]


def run_process(
    argv,
    *,
    cwd,
    env,
    timeout,
    cancel=None,
    on_data=None,
    input_data=None,
    limit=60000,
    stderr=subprocess.STDOUT,
    binary=False,
):
    """Read continuously. Text keeps its head and tail, binary fails on overflow."""
    try:
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=stderr,
            start_new_session=os.name == "posix",
        )
    except OSError as e:
        raise KisoError(f"Could not start {argv[0]}: {e}") from e
    head = tail = ""
    count = 0
    done = threading.Event()
    errors = []
    payload = bytearray()
    started = time.monotonic()

    def read():
        nonlocal head, tail, count
        decode = codecs.getincrementaldecoder("utf-8")("replace")
        try:
            with proc.stdout:
                while True:
                    raw = proc.stdout.read1(16384)
                    if binary:
                        if not raw:
                            return
                        if len(payload) + len(raw) > limit:
                            raise KisoError(f"Output exceeds {limit} bytes")
                        payload.extend(raw)
                        continue
                    value = decode.decode(raw, final=not raw).replace("\x00", r"\0")
                    if value:
                        count += len(value)
                        front = value[: max(0, limit // 2 - len(head))]
                        head += front
                        if limit:
                            tail = (tail + value[len(front) :])[-limit // 2 :]
                        if on_data:
                            on_data(value)
                    if not raw:
                        return
        except Exception as exc:  # noqa: BLE001 - The process owner re-raises errors from on_data.
            errors.append(exc)
        finally:
            done.set()

    def write():
        with contextlib.suppress(BrokenPipeError, OSError), proc.stdin:
            proc.stdin.write(input_data)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    if input_data is not None:
        threading.Thread(target=write, daemon=True).start()
    try:
        while proc.poll() is None or not done.is_set():
            if cancel and cancel.is_set():
                raise Cancelled("Cancelled")
            if time.monotonic() - started > timeout:
                raise KisoError(f"Command timed out after {timeout:g}s\n" + clip(head + tail, 2000))
            if errors:
                raise KisoError(str(errors[0]))
            if done.is_set():
                time.sleep(0.015)
            else:
                done.wait(0.03)
        if errors:
            raise KisoError(str(errors[0]))
    except BaseException:
        terminate(proc)
        try:
            proc.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass
        terminate(proc, force=True)
        proc.wait()
        reader.join(timeout=1)
        raise
    if binary:
        return proc.returncode, bytes(payload)
    cut = f"\n… [{count - limit} characters omitted] …\n" if count > limit else ""
    return proc.returncode, head + cut + tail


class Job:
    def __init__(self, name, kind, owner):
        self.id, self.name, self.kind, self.owner = uid()[:10], name, kind, owner
        self.cancel = threading.Event()
        self.done = threading.Event()
        self.status, self.output = "running", None
        self.log = ""
        self.started = time.time()
        self.meta = {}

    def record(self, text):
        self.log = (self.log + text)[-32000:]

    def info(self):
        return {
            "task_id": self.id,
            "description": self.name,
            "type": self.kind,
            "status": self.status,
            "started": self.started,
            **self.meta,
        }

    def wait(self, timeout=30, check=None):
        deadline = time.monotonic() + timeout
        while not self.done.is_set() and (remaining := deadline - time.monotonic()) > 0:
            if check:
                check()
            self.done.wait(min(0.1, remaining) if check else remaining)
        if self.output is not None:
            return self.output
        return Output(f"Still running: {self.id}\n" + self.log, details=self.info())


class Jobs:
    def __init__(self, max_workers=8):
        self.lock = threading.RLock()
        self.items = {}
        self.queue = collections.deque(maxlen=250)
        self.max_workers = max_workers

    def start(self, owner, kind, name, func, *, notify=True):
        with self.lock:
            if sum(not j.done.is_set() for j in self.items.values()) >= self.max_workers:
                raise KisoError("Too many background tasks. Wait for a task to finish.")
            job = Job(name, kind, owner)
            self.items[job.id] = job

        def run():
            try:
                job.output = func(job)
                job.status = "failed" if job.output.error else "completed"
            except Exception as e:  # noqa: BLE001 - Store errors from arbitrary job functions.
                job.output = Output(str(e), error=True)
                job.status = "failed"
            finally:
                if job.cancel.is_set():
                    job.status = "stopped"
                if notify:
                    with self.lock:
                        self.queue.append(
                            (
                                owner,
                                {
                                    **job.info(),
                                    "result": clip(job.output.text, 6000) if job.output else "",
                                },
                            )
                        )
                job.done.set()

        threading.Thread(target=run, name="kiso-" + job.id, daemon=True).start()
        return job

    def notices(self, owner):
        with self.lock:
            out = [x[1] for x in self.queue if x[0] == owner]
            self.queue = collections.deque((x for x in self.queue if x[0] != owner), maxlen=250)
            return out

    def get(self, owner, task_id):
        with self.lock:
            if task_id not in self.items or self.items[task_id].owner != owner:
                raise KisoError(f"Background task {task_id} not found")
            return self.items[task_id]

    def list(self, owner):
        with self.lock:
            return [j.info() for j in self.items.values() if j.owner == owner]

    def stop(self, owner, task_id):
        job = self.get(owner, task_id)
        job.cancel.set()
        job.done.wait(1)
        return job.info()

    def close(self, owner=None):
        with self.lock:
            jobs = [
                x
                for x in self.items.values()
                if (not owner or x.owner == owner) and not x.done.is_set()
            ]
        for j in jobs:
            j.cancel.set()
        for j in jobs:
            j.done.wait(2)


class Shell:
    def __init__(self, config, policy, jobs, sid, change_dir=None):
        self.config, self.policy, self.jobs, self.sid = config, policy, jobs, sid
        self.change_dir = change_dir
        self.hook_env = {}

    def run(self, name, args, *, cancel=None):
        powershell = name == "PowerShell"
        command = args.get("command", "")
        marker = "KISO_CWD_" + uid()
        background = name == "Monitor" or args.get("run_in_background", False)
        if powershell:
            argv = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]
        else:
            binary = shutil.which("bash") or shutil.which("sh")
            if not binary:
                raise KisoError("No Bash or POSIX shell found")
            if not background and self.change_dir:
                command = "trap 'printf \"\\n" + marker + '%s\\n" "$(pwd -P)"\' EXIT\n' + command
            argv = [binary, "-c", command]
        opts = self.config.data.get("sandbox", {})
        if opts.get("enabled"):
            argv = _sandbox(argv, self.policy, opts)
        where = self.policy.cwd
        timeout = min(
            args.get("timeout", 600000 if background else 120000) / 1000,
            float(self.config.data.get("maxCommandSeconds", 3600)),
        )
        env = child_env(self.config, self.hook_env)

        def execute(job=None):
            partial = ""

            def emit(data):
                nonlocal partial
                job.record(data)
                if name == "Monitor":
                    partial += data
                    while "\n" in partial:
                        line, partial = partial.split("\n", 1)
                        if line:
                            with self.jobs.lock:
                                self.jobs.queue.append(
                                    (self.sid, {**job.info(), "line": clip(line, 2000)})
                                )
                    partial = partial[-4000:]

            rc, text = run_process(
                argv,
                cwd=where,
                env=env,
                timeout=timeout,
                cancel=job.cancel if job else cancel,
                on_data=emit if job else None,
            )
            if not background and self.change_dir:
                out, sep, folder = text.rpartition("\n" + marker)
                if sep:
                    text = out
                    new = folder.rstrip("\n")
                    if new and Path(new) != where:
                        try:
                            self.change_dir(new)
                        except (OSError, KisoError):
                            text += "\nWorking directory reset to " + str(where)
            return Output(
                f"Exit code {rc}\n" + clip(terminal(text)), error=rc != 0, details={"exit_code": rc}
            )

        if background:
            job = self.jobs.start(
                self.sid, name, args.get("description") or clip(command, 80), execute
            )
            return Output("Background task started: " + job.id, details=job.info())
        return execute()
