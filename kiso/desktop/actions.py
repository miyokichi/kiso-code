"""Native action availability follows the active tab, including HTML modal dialogs."""

from __future__ import annotations

from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWidgets import QApplication, QLineEdit

from .view import EDIT

SETTINGS = {"connections", "skills", "tools", "mcp", "plugins"}


def enabled(tab):
    state = tab.state
    ready = bool(state.get("ready"))
    regular = not state.get("dialog")
    doc = state.get("doc") if state.get("dialog") == "documentDialog" else None
    clear = ready and regular
    idle = ready and tab.idle() and not state.get("busy")
    current = idle and not state.get("stale")
    switch = current and regular
    printable = bool(
        idle
        and (
            (regular and state.get("page") == "chat" and state.get("messages"))
            or (doc and state.get("canSave"))
        )
    )
    valid = bool(doc and state.get("canSave"))
    agent = tab.agent
    can_save = ready and (valid or (regular and (state.get("messages") or state.get("draft"))))
    return {
        "open": idle and (regular or bool(doc) or state.get("dialog") == "documentDialog"),
        "newDoc": idle and (regular or state.get("dialog") == "documentDialog"),
        "save": can_save and not tab.saving,
        "saveAs": can_save and not tab.saving,
        "transcript": regular and idle and state.get("messages"),
        "draft": clear and state.get("draft"),
        "print": printable,
        "pdf": printable,
        "word": idle and valid and doc["kind"] != "table",
        "excel": idle and valid and doc["kind"] == "table",
        "csv": idle and valid and doc["kind"] == "table",
        "attach": switch and state.get("canAttach"),
        "focus": clear,
        "chat": clear,
        "session": clear,
        "history": bool(agent),
        "id": ready,
        "rename": idle and regular,
        "reload": (
            regular
            and not state.get("busy")
            and not tab.printing
            and not tab.saving
            and (idle or tab.service.error or state.get("crashed"))
        ),
        "fork": bool(switch and agent and agent.store.persist),
        "profiles": switch and state.get("profiles"),
        "modes": switch and state.get("modes"),
        "browse": switch and state.get("canBrowse"),
        "send": switch and state.get("canSend"),
        "stop": state.get("busy"),
        "findHere": ready,
        "findNext": ready,
        "findPrev": ready,
        "find": clear,
        "copyReply": clear and state.get("reply"),
        "openReply": switch and state.get("reply"),
        "pasteDoc": idle and regular,
        "source": idle and doc,
        "preview": idle and doc,
        "copyDoc": valid,
        "original": idle and doc and state.get("canReset"),
        "attachDoc": current and valid and state.get("canAttachDoc"),
        "project": switch and state.get("canProject"),
        "work": switch and state.get("canWork"),
        "palette": switch and state.get("slash"),
        "pin": switch and state.get("slash"),
        "mention": switch and state.get("canMention"),
        "diff": clear,
        "test": clear,
        "git": switch,
        "undoFile": switch and state.get("slash") and state.get("changes"),
        "verify": switch and state.get("canVerify"),
        "fix": switch and state.get("canFix"),
        **dict.fromkeys(SETTINGS, current and (regular or state.get("dialog") == "settingsDialog")),
    }


def line_edit():
    widget = QApplication.focusWidget()
    return widget if isinstance(widget, QLineEdit) else None


def edit_available(tab):
    field = line_edit()
    if field:
        return {
            "undo": field.isUndoAvailable(),
            "redo": field.isRedoAvailable(),
            "copy": field.hasSelectedText(),
            "cut": field.hasSelectedText() and not field.isReadOnly(),
            "paste": not field.isReadOnly(),
            "all": bool(field.text()),
        }
    if not tab.view:
        return dict.fromkeys(EDIT, False)
    return {
        key: tab.view.pageAction(getattr(QWebEnginePage.WebAction, operation)).isEnabled()
        for key, operation in EDIT.items()
    }


def edit(tab, key):
    field = line_edit()
    if field:
        getattr(field, "selectAll" if key == "all" else key)()
    else:
        tab.edit(key)
