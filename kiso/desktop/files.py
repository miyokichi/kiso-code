"""Native file dialogs, document edits and printing for the active conversation."""

from __future__ import annotations

import base64
import sqlite3
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QPageLayout, QPageSize
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import QDialog, QFileDialog

from ..util import KisoError, digest
from .dialogs import message, save_choice
from .documents import (
    ATTACHMENTS,
    DOCUMENTS,
    FORMATS,
    TEXT,
    Binding,
    attachments,
    read_document,
    suggested,
    write,
)
from .runtime import conversation, next_options


class Files:
    """Only a native user action can authorize writing to a specific path."""

    def __init__(self, window):
        self.window = window
        self.recent = []  # In memory only. Never save users' paths in global settings.
        self.directory = None

    def start(self, tab):
        root = tab.agent.config.root if tab.agent else Path(tab.service.options.cwd or ".")
        return self.directory or root

    def error(self, exc):
        message(self.window, "ファイル操作", str(exc), error=True)

    def folder(self, tab):
        root = tab.agent.config.root if tab.agent else Path(tab.service.options.cwd or ".")
        folder = QFileDialog.getExistingDirectory(
            self.window, "新しい会話の作業フォルダを選択", str(root)
        )
        if not folder:
            return
        try:
            options = next_options(tab.service.options, folder=folder)
            self.directory = None
            self.window.open_tab(options)
        except (OSError, KisoError) as exc:
            self.error(exc)

    def remember(self, path):
        self.directory = path.parent
        self.recent = [path, *[entry for entry in self.recent if entry != path][:9]]

    def open(self, tab, path=None, *, new=False):
        if new:
            data, binding = {"name": "無題.md", "kind": "markdown", "text": ""}, None
        else:
            if not path:
                name, _ = QFileDialog.getOpenFileName(
                    self.window, "資料を開く", str(self.start(tab)), DOCUMENTS
                )
                if not name:
                    return
                path = Path(name)
            try:
                data, binding = read_document(path)
            except (OSError, ValueError, KisoError) as exc:
                self.error(exc)
                return

        def opened(doc):
            if isinstance(doc, dict):
                tab.binding, tab.doc_id = binding, doc["id"]
                if path:
                    self.remember(path)
                tab.refresh()

        tab.command("newDoc" if new else "open", data, opened)

    def attach(self, tab):
        paths, _ = QFileDialog.getOpenFileNames(
            self.window, "下書きに添付する資料を選択", str(self.start(tab)), ATTACHMENTS
        )
        if paths:
            try:
                self.directory = Path(paths[0]).parent
                tab.command("attach", attachments([Path(path) for path in paths]))
            except (OSError, ValueError, KisoError) as exc:
                self.error(exc)

    def destination(self, tab, name, suffix):
        if suffix not in FORMATS:
            raise KisoError("この形式では保存できません。")
        label = FORMATS[suffix]
        filename = self.start(tab) / suggested(name, suffix)
        chosen, _ = QFileDialog.getSaveFileName(
            self.window, f"{label} で保存", str(filename), f"{label} (*{suffix})"
        )
        if not chosen or tab.closing:
            return None
        path = Path(chosen)
        if not path.suffix:
            path = path.with_name(path.name + suffix)
            if path.exists() and not message(
                self.window, "上書き保存", f"{path}\nを上書きしますか？", confirm="上書き"
            ):
                return None
        if path.suffix.lower() != suffix:
            raise KisoError(f"拡張子に {suffix} を指定してください。")
        self.directory = path.parent
        return path

    def store(self, path, raw, *, expected=None):
        write(path, raw, expected=expected)
        self.window.notice(f"保存しました　{path.name}")

    def save(self, tab, *, save_as=False):
        # Recheck after the shortcut: the user may just have opened or edited a document.
        def fresh():
            state = tab.state
            if tab.saving:
                return
            if state.get("doc"):
                if state.get("canSave"):
                    self.save_document(tab, state["doc"], save_as)
                else:
                    self.window.notice("本文を入力してください（10 万文字まで）")
            elif not state.get("dialog"):
                if state.get("messages"):
                    self.transcript(tab)
                elif state.get("draft"):
                    self.draft(tab)

        tab.refresh(fresh)

    def confirm_document(self, tab, doc, after_save):
        """A cancelled or failed save must leave the original view open."""
        name = tab.binding.path if tab.doc_id == doc["id"] and tab.binding else doc["name"]
        choice = save_choice(self.window, name, can_save=bool(tab.state.get("canSave")))
        if choice == "save":
            self.save_document(tab, doc, save_as=False, after_save=after_save)
        return choice == "discard"

    def save_document(self, tab, doc, save_as, after_save=None):
        tab.saving = True
        binding = tab.binding if tab.doc_id == doc["id"] else None
        direct = binding is not None and not save_as

        def received(text):
            try:
                if not isinstance(text, str):
                    return
                suffix = ".md" if doc["kind"] == "markdown" else ".txt"
                path = (
                    binding.path
                    if direct
                    else self.destination(tab, Path(doc["name"]).stem, suffix)
                )
                if not path:
                    return
                raw = binding.encode(text) if direct else text.encode()
                self.store(path, raw, expected=binding if direct else None)
                self.remember(path)
                if doc["kind"] != "table" and path.suffix.lower() in TEXT:
                    tab.binding = (
                        Binding(path, digest(raw), binding.bom, binding.newline)
                        if direct
                        else Binding(path, digest(raw))
                    )
                    tab.doc_id = doc["id"]
                tab.command(
                    "saved",
                    {
                        "id": doc["id"],
                        "text": text,
                        "name": path.name if doc["kind"] != "table" else "",
                    },
                    (lambda saved: after_save() if saved else None) if after_save else None,
                )
            except (OSError, ValueError, KisoError) as exc:
                self.error(exc)
            finally:
                tab.saving = False
                self.window.sync_actions()
                tab.refresh()

        tab.command("document", doc["id"], received)

    def transcript(self, tab):
        if not tab.agent:
            return
        try:
            body = conversation(tab.agent.store, tab.agent.sid)
            path = self.destination(tab, self.window.label(tab), ".md")
            if path:
                self.store(path, body.encode())
        except (OSError, ValueError, KisoError, sqlite3.Error) as exc:
            self.error(exc)

    def draft(self, tab):
        def received(body):
            try:
                if not body:
                    self.window.notice("保存する下書きの文章がありません。添付資料は含まれません。")
                    return
                path = self.destination(tab, "下書き", ".md")
                if path:
                    self.store(path, body.encode())
            except (OSError, ValueError, KisoError) as exc:
                self.error(exc)

        tab.command("draft", callback=received)

    def export(self, tab, request):
        # An export from the UI supplies only a suggestion and the bytes, never a path.
        if tab.saving or request == getattr(tab, "last_export", 0):
            return
        tab.last_export = request
        tab.saving = True

        def received(data):
            if isinstance(data, dict):
                tab.command("exportDone", {"id": request, "ok": False})
                tab.saving = False
                doc = tab.state.get("doc")
                if tab == self.window.current and doc and doc["id"] == data.get("documentId"):
                    if data.get("closing"):

                        def dismiss():
                            tab.command("dismissDoc", doc["id"])

                        if self.confirm_document(tab, doc, dismiss):
                            dismiss()
                    else:
                        self.save_document(tab, doc, save_as=True)
                return
            ok = False
            try:
                if tab is not self.window.current or not data:
                    return
                if not isinstance(data, list) or len(data) != 2:
                    raise KisoError("書き出しデータが無効です。")
                name, encoded = data
                if (
                    not isinstance(name, str)
                    or not isinstance(encoded, str)
                    or len(encoded) > 32 << 20
                ):
                    raise KisoError("書き出しデータが無効か、大きすぎます。")
                raw = base64.b64decode(encoded, validate=True)
                path = self.destination(tab, Path(name).stem, Path(name).suffix.lower())
                if path:
                    self.store(path, raw)
                    ok = True
            except (OSError, ValueError, KisoError) as exc:
                self.error(exc)
            finally:
                tab.command("exportDone", {"id": request, "ok": ok})
                tab.saving = False
                self.window.sync_actions()
                tab.refresh()

        tab.command("export", request, received)

    def print_view(self, tab, *, pdf=False):
        if tab.printing or not tab.view:
            return
        if pdf:
            doc = tab.state.get("doc")
            try:
                title = Path(doc["name"]).stem if doc else self.window.label(tab)
                path = self.destination(tab, title, ".pdf")
            except (OSError, ValueError, KisoError) as exc:
                self.error(exc)
                return
            if not path:
                return

            def ready(data):
                tab.printing = None
                if tab.closing:
                    return
                self.window.sync_actions()
                try:
                    raw = bytes(data)
                    if not raw.startswith(b"%PDF-"):
                        raise KisoError("PDF を作成できませんでした。")
                    self.store(path, raw)
                except (OSError, ValueError, KisoError) as exc:
                    self.error(exc)

            tab.printing = path
            tab.view.page().printToPdf(ready)
            return

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        # WebEngine rasterizes physical print jobs. A 1200 dpi default would
        # allocate hundreds of megabytes per page before the spooler runs.
        printer.setResolution(300)
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        printer.setPageOrientation(QPageLayout.Orientation.Portrait)
        dialog = QPrintDialog(printer, self.window)
        dialog.setWindowTitle("印刷")
        result = dialog.exec()
        dialog.deleteLater()
        if result != QDialog.DialogCode.Accepted:
            return
        tab.printing = printer

        def done(ok):
            tab.printing = None
            tab.view.printFinished.disconnect(done)
            self.window.sync_actions()
            self.window.notice("印刷しました" if ok else "印刷できませんでした")

        tab.view.printFinished.connect(done)
        # Keep the printer alive until the asynchronous Chromium render finishes.
        QTimer.singleShot(0, lambda: tab.view.print(printer))
