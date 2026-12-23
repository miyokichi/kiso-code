"""Local diagnostics. Analyze metadata without sending transcripts to a model."""

from __future__ import annotations

import collections
import json
import math
import re
from urllib.parse import urlsplit

from .util import KisoError, sensitive, terminal


def _history(a):
    seen = set()
    for session in a.store.sessions(a.config.root, limit=500, include_agents=True):
        for row in a.store.log(session["id"], full=True):
            if row["kind"] == "retained":
                continue
            data = json.loads(row["data"])
            if data["id"] not in seen:
                seen.add(data["id"])
                yield data


def skill_doctor(a):
    counts = collections.Counter()
    for data in _history(a):
        if match := re.match(r"Skill /([\w.:-]+):\n", data["text"]):
            counts[match[1]] += 1
        for call in data.get("calls", []):
            if call["name"] == "Skill":
                counts[call["arguments"].get("skill", "").lstrip("/")] += 1
    active = a.extensions.available()
    return sorted(
        (
            {
                "skill": key,
                "invocations": counts[key],
                "description_tokens": math.ceil(len((key + " — " + doc.description).encode()) / 3.4)
                if key in active
                else 0,
                "body_tokens": math.ceil(len(doc.body.encode()) / 3.4),
                "source": str(doc.path) if doc.path else "bundled",
            }
            for key, doc in a.extensions.skills.items()
        ),
        key=lambda row: (-row["description_tokens"], row["invocations"], row["skill"]),
    )


def permission_report(a):
    """Recommend exact, low-risk literals only. Never infer permission from frequency."""
    eligible = {
        "pwd",
        "ls",
        "ls -la",
        "git status --short",
        "git status",
        "git branch --show-current",
        "git diff --stat",
        "git diff --name-only",
        "python --version",
        "python3 --version",
    }
    counts = collections.Counter()
    for msg in _history(a):
        for call in msg["calls"]:
            if call["name"] == "Bash" and call["arguments"].get("command") in eligible:
                counts[call["arguments"]["command"]] += 1
    result = []
    for command, n in counts.most_common():
        rule = a.policy.decision("Bash", {"command": command})
        if rule.action == "ask" and not rule.locked:
            result.append({"rule": f"Bash({command})", "observed": n})
    return {
        "proposals": result,
        "saved": False,
        "instructions": "Review each command, then /permissions allow Bash(...) for this session.",
    }


def pr_reference(raw):
    """Normalize a local association with a pull or merge request, without contacting its host."""
    if re.fullmatch(r"#?[1-9]\d*", raw):
        return raw.lstrip("#")
    url = urlsplit(raw)
    match = re.fullmatch(
        r"(/.+/(?:pull|pull-requests|merge_requests)/([1-9]\d*))(?:/.*)?", url.path
    )
    if not match or url.scheme != "https" or not url.hostname or url.username is not None:
        raise KisoError(
            "Use a PR number or HTTPS URL ending in /pull/N, /pull-requests/N or /merge_requests/N"
        )
    return "https://" + url.netloc.lower() + match[1]


def sessions_for_pr(store, root, reference):
    ref = pr_reference(reference)
    result = []
    for row in store.sessions(root, -1):
        selected = json.loads(row["meta"]).get("pr", "")
        if selected and (ref == selected or ref.isdigit() and selected.split("/")[-1] == ref):
            result.append(row)
    return result


def labels(values, previous=None):
    tags = dict(previous or {})
    for item in values:
        key, sep, value = item.partition("=")
        if (
            not sep
            or not re.fullmatch(r"[A-Za-z][\w.-]{0,39}", key)
            or sensitive(key)
            or not value
            or len(value) > 120
            or terminal(value) != value
            or "\n" in value
        ):
            raise KisoError("Use a non-secret label in key=value form")
        tags[key] = value
    if len(tags) > 20:
        raise KisoError("Use at most 20 local session labels")
    return tags
