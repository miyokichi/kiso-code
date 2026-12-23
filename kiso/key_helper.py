"""Lazy, endpoint-bound credentials from an explicitly configured local command."""

from __future__ import annotations

import base64
import json
import math
import os
import subprocess
import threading
import time
from pathlib import Path

from .jobs import run_process
from .util import Cancelled, KisoError, number


def _lifetime(token, ttl):
    """An expiry hint can only shorten the cache. The API verifies the credential."""
    parts = token.split(".")
    if len(parts) != 3 or not parts[1]:
        return ttl
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "==="))
        expiry = payload.get("exp")
        if type(expiry) in (int, float) and math.isfinite(expiry):
            return max(0, min(ttl, expiry - time.time()))
    except (ValueError, TypeError, OverflowError, AttributeError, RecursionError):
        pass
    return ttl


def configured(config, command, target, ttl_ms, *, purpose="apiKeyHelper"):
    if config.safe or config.restricted:
        raise KisoError(f"{purpose} is disabled in safe and restricted modes")
    if isinstance(command, str) and command.strip():
        if os.name == "nt":
            argv = [os.getenv("COMSPEC", "cmd.exe"), "/d", "/s", "/c", command]
        else:
            argv = ["/bin/sh", "-c", command]
    elif isinstance(command, list) and command and all(isinstance(i, str) for i in command):
        argv = command.copy()
    else:
        raise KisoError(f"{purpose} must be a nonempty command or argument array")
    if not argv[0].strip() or any("\0" in item for item in argv):
        raise KisoError(f"Invalid {purpose} command")
    ttl_ms = number(ttl_ms, "apiKeyHelperTtlMs", minimum=0, maximum=86400000, integer=True)
    cache_key = (purpose, target, tuple(argv), ttl_ms)
    return config.key_helpers.setdefault(
        cache_key, KeyHelper(argv, target, ttl_ms / 1000, config.environment, purpose)
    )


class KeyHelper:
    """One cache and a refresh lock per configuration, endpoint and command."""

    def __init__(self, argv, target, ttl, environment, purpose):
        self.purpose = purpose
        self._argv = argv
        self._target = target
        self._ttl = ttl
        self._env = dict(environment)
        self._lock = threading.Lock()
        self._value = ""
        self._valid_until = 0
        self._generation = 0

    def read(self, route, *, cancelled=None, rejected=None):
        if (route.label, route.backend, route.base) != self._target:
            raise KisoError(f"{self.purpose} is bound to a different endpoint")
        while not self._lock.acquire(timeout=0.1):
            if cancelled is not None and cancelled.is_set():
                raise Cancelled("Request cancelled")
        try:
            if cancelled is not None and cancelled.is_set():
                raise Cancelled("Request cancelled")
            if self._generation == rejected:
                self._value = ""
            if not self._value or time.monotonic() >= self._valid_until:
                self._value, ttl = self._run(route, cancelled)
                self._generation += 1
                self._valid_until = time.monotonic() + ttl
            return self._value, self._generation
        finally:
            self._lock.release()

    def _run(self, route, cancelled):
        # Don't merge project-defined environment settings or include command
        # text or subprocess output in errors.
        env = {**os.environ, **self._env}
        for name in ("BASH_ENV", "ENV", "PYTHONSTARTUP", "PROMPT_COMMAND"):
            env.pop(name, None)
        try:
            code, result = run_process(
                self._argv,
                cwd=Path.home(),
                env=env,
                timeout=min(30, route.timeout),
                cancel=cancelled,
                stderr=subprocess.DEVNULL,
                limit=16384,
            )
        except Cancelled:
            raise
        except (OSError, KisoError, ValueError):
            raise KisoError(f"{self.purpose} could not run or timed out") from None
        if self.purpose == "awsCredentialExport":
            from .aws_auth import exported

            if code or len(result) > 16384:
                raise KisoError("awsCredentialExport failed or its output was too large")
            return exported(result, route.base)
        value = result.rstrip("\r\n")
        if (
            code
            or not value
            or len(value) > 16384
            or not value.isascii()
            or not value.isprintable()
            or any(c.isspace() for c in value)
            or "\\0" in value
        ):
            raise KisoError("apiKeyHelper must exit successfully and print a single token")
        return value, _lifetime(value, self._ttl)
