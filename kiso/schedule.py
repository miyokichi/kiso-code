"""Ephemeral interactive-session timers. No system cron entries or daemons."""

from __future__ import annotations

import re
import time

from .util import KisoError, uid


def interval(value):
    m = re.fullmatch(r"(\d+)(s|m|h|d)?", value.strip())
    if not m:
        raise KisoError("Use a duration like 30s, 5m, 2h or 1d")
    seconds = int(m[1]) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m[2] or "m"]
    if not 1 <= seconds <= 365 * 86400:
        raise KisoError("Duration must be between 1s and one year")
    return seconds


def _field(value, lo, hi):
    values = set()
    try:
        for spec in value.split(","):
            bounds, _, raw = spec.partition("/")
            step = int(raw) if raw else 1
            if bounds == "*":
                a, b = lo, hi
            elif "-" in bounds:
                a, b = map(int, bounds.split("-"))
            else:
                a = int(bounds)
                b = hi if raw else a
            if not lo <= a <= b <= hi or step < 1:
                raise ValueError
            values.update(range(a, b + 1, step))
    except ValueError as e:
        raise KisoError(f"Invalid cron field {value}") from e
    return values


def cron_next(expr, now):
    parts = expr.split()
    if len(parts) != 5:
        raise KisoError("Expected five local-time cron fields")
    minute, hour, day, month, weekday = [
        _field(p, *pair) for p, pair in zip(parts, [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)])
    ]
    if 7 in weekday:
        weekday.add(0)
    t = int(now // 60) * 60 + 60
    end = t + 366 * 86400 * 4
    while t < end:
        dt = time.localtime(t)
        md = dt.tm_mday in day
        wd = (dt.tm_wday + 1) % 7 in weekday
        is_day = md or wd if parts[2] != "*" and parts[4] != "*" else md and wd
        if dt.tm_mon not in month or not is_day or dt.tm_hour not in hour:
            t += 60 * (60 - dt.tm_min)
            continue
        if dt.tm_min in minute:
            return t
        t += 60
    raise KisoError("No matching date in the next four years")


class Timers:
    def __init__(self):
        self.items = {}

    def add(self, prompt, *, cron=None, seconds=None, recurring=True, now=None):
        if len(self.items) >= 50:
            raise KisoError("Too many reminders")
        now = time.time() if now is None else now
        before = cron_next(cron, now) if cron else now + seconds
        ident = uid()[:8]
        item = {
            "id": ident,
            "prompt": prompt,
            "cron": cron,
            "seconds": seconds,
            "next": before,
            "recurring": recurring,
        }
        self.items[ident] = item
        return item

    def remove(self, key):
        if key not in self.items:
            raise KisoError("Unknown timer ID")
        return self.items.pop(key)

    def due(self, now=None):
        now = time.time() if now is None else now
        out = []
        for key, item in list(self.items.items()):
            if item["next"] <= now:
                out.append(item.copy())
                if not item["recurring"]:
                    del self.items[key]
                elif item["cron"]:
                    item["next"] = cron_next(item["cron"], now)
                else:
                    item["next"] = now + item["seconds"]
        return out
