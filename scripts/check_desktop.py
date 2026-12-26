"""End-to-end desktop check. Run with the desktop extra and a display (Xvfb works)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtTest import QTest
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kiso.cli import parser
from kiso.desktop import window
from kiso.desktop.view import Page, allowed, profile
from kiso.desktop.window import Window
from kiso.providers.offline import Demo
from kiso.types import Call, Reply

CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
KEY = Qt.Key


def wait(test, label, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QTest.qWait(28)
        if test():
            return
    raise AssertionError(f"Timed out waiting for {label}")


class Check:
    def __init__(self, win, root, screens):
        self.win = win
        self.root = root
        self.screens = screens

    @property
    def tab(self):
        return self.win.current

    def state(self, **values):
        tab = self.tab
        if tab and tab.view:
            snapshots = []
            tab.refresh(lambda: snapshots.append(True))
            wait(lambda: snapshots or tab != self.tab, "fresh view state")
        wait(
            lambda: self.tab and all(self.tab.state.get(k) == v for k, v in values.items()),
            f"{values}, previously {self.tab.state.get('dialog') if self.tab else 'no tab'}",
        )

    def action(self, name):
        self.win.sync_actions()
        action = self.win.actions[name]
        assert action.isEnabled(), f"Action {name} is disabled"
        action.trigger()
        QTest.qWait(55)

    def shortcut(self, key, modifiers=CTRL):
        # Xvfb without a window manager can leave no active window after a
        # modal dialog. Focus the window before simulating a physical key.
        if not self.win.isActiveWindow():
            self.win.activateWindow()
            wait(self.win.isActiveWindow, "activating the main window")
        target = QApplication.focusWidget() or self.tab.view.focusProxy() or self.tab.view
        QTest.keyClick(target, key, modifiers)
        QTest.qWait(65)

    def js(self, expression):
        replies = []
        self.tab.script(expression, replies.append)
        wait(lambda: replies, f"JavaScript {expression[:50]}")
        return replies[0]

    def screenshot(self, name):
        if self.screens:
            self.win.status.clearMessage()
            QTest.qWait(240)
            self.screens.mkdir(parents=True, exist_ok=True)
            assert self.win.grab().save(str(self.screens / f"{name}.png"))

    def click(self, selector):
        box = self.js(
            f"document.querySelector({json.dumps(selector)}).getBoundingClientRect().toJSON()"
        )
        pos = QPoint(round(box["x"] + box["width"] / 2), round(box["y"] + box["height"] / 2))
        QTest.mouseClick(self.tab.view.focusProxy(), Qt.MouseButton.LeftButton, pos=pos)
        QTest.qWait(160)

    def close_dialog(self):
        self.action("close")
        self.state(dialog="")

    def document(self):
        print("Documents, shortcuts and export", flush=True)
        path = self.root / "展示会の準備.md"
        text = (
            "# 春の展示会　進行メモ\n\n**開催日**　5 月 20 日　　**場所**　展示ホール A\n\n"
            "## 担当と期限\n\n| 項目 | 担当 | 期限 | 状況 |\n"
            "| --- | --- | --- | --- |\n| 会場予約 | 営業部 | 4/24 | 完了 |\n"
            "| 招待状の最終確認 | 広報部 | 5/08 | 確認中 |\n| 受付資料 | 総務部 | 5/14 | 準備中 |\n\n"
            "## 次の予定\n\n- [x] 会場と時間の確定\n- [ ] 参加者に会場案内を送付\n"
        )
        original = text.replace("\n", "\r\n").encode("utf-8-sig")
        path.write_bytes(original)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            self.shortcut(KEY.Key_O)
        self.state(dialog="documentDialog", canSave=True)
        assert self.js("office.read(office.current().id)") == text
        assert not self.js("files.length")
        assert not self.tab.state["messages"]
        self.screenshot("desktop-document")
        self.shortcut(KEY.Key_E)
        self.state(editing=True)
        new = "# 企画案\n\n**確認事項**\n\n- 総務部に見積もりを依頼"
        self.js(
            f'($("docEditor").value={json.dumps(new)},$("docEditor").dispatchEvent(new Event("input")))'
        )
        self.state(dirty=True)
        self.shortcut(KEY.Key_S)
        wait(lambda: path.read_bytes() != original, "Ctrl+S saving Markdown")
        assert path.read_bytes() == new.replace("\n", "\r\n").encode("utf-8-sig")
        self.state(dirty=False)
        self.action("preview")
        self.state(editing=False)
        self.click("#docCopy")
        assert not self.js('$("docError").textContent'), self.js('$("docError").textContent')
        wait(lambda: QApplication.clipboard().text() == new, "copy button in document")
        self.js(
            "void navigator.clipboard.readText().then(()=>window.readAllowed=true,()=>window.readAllowed=false)"
        )
        wait(lambda: self.js("window.readAllowed") is False, "clipboard read is denied")
        QApplication.clipboard().clear()
        self.action("copyDoc")
        wait(lambda: QApplication.clipboard().text() == new, "copying Markdown")

        saved = self.root / "別名.md"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(saved), "")):
            self.shortcut(KEY.Key_S, CTRL | SHIFT)
            wait(saved.exists, "save as")
        assert saved.read_text() == new
        word = self.root / "提出用.docx"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(word), "")):
            self.action("word")
            wait(word.exists, "Word export")
        with zipfile.ZipFile(word) as doc:
            assert "企画案" in doc.read("word/document.xml").decode()
        pdf = self.root / "提出用.pdf"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(pdf), "")):
            self.action("pdf")
            wait(pdf.exists, "PDF export")
        assert pdf.read_bytes().startswith(b"%PDF-") and pdf.stat().st_size > 2500
        if self.screens:
            (self.screens / "proof.pdf").write_bytes(pdf.read_bytes())
        saved.write_text("外部で変更")
        self.action("source")
        self.js('$("docEditor").value="変更テスト"')
        self.js('$("docEditor").dispatchEvent(new Event("input"))')
        self.state(dirty=True)
        with patch("kiso.desktop.files.message") as warning:
            self.action("save")
            wait(lambda: warning.called, "overwrite conflict warning")
        assert saved.read_text() == "外部で変更" and self.tab.state["dirty"]
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")) as picker:
            self.js('$("docSave").click()')
            wait(lambda: picker.called, "canceling export")
            self.state(exportId=0, dirty=True)
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(saved), "")):
            self.action("saveAs")
            self.state(dirty=False)
        assert saved.read_text() == "変更テスト"
        copy = self.root / "画面で別名保存.md"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(copy), "")):
            self.js('$("docSave").click()')
            wait(copy.exists, "Save As button")
            wait(lambda: self.tab.state["doc"]["name"] == copy.name, "new document binding")
        self.js('$("docEditor").value="コピーだけを変更"')
        self.js('$("docEditor").dispatchEvent(new Event("input"))')
        self.state(dirty=True)
        self.shortcut(KEY.Key_S)
        self.state(dirty=False)
        assert saved.read_text() == "変更テスト" and copy.read_text() == "コピーだけを変更"
        self.shortcut(KEY.Key_W)
        self.state(dialog="")
        assert self.tab.binding is None and self.tab.doc_id is None
        self.shortcut(KEY.Key_N, CTRL | SHIFT)
        self.state(dialog="documentDialog", editing=True)
        assert not self.tab.binding
        self.js('$("docEditor").value="未保存の本文"')
        self.js('$("docEditor").dispatchEvent(new Event("input"))')
        self.state(dirty=True)
        with patch("kiso.desktop.files.save_choice", return_value="cancel") as ask:
            self.shortcut(KEY.Key_W)
            wait(lambda: ask.called, "Cancel closing")
            self.state(dirty=True, dialog="documentDialog", exportId=0)
        with (
            patch("kiso.desktop.files.save_choice", return_value="save"),
            patch.object(QFileDialog, "getSaveFileName", return_value=("", "")) as picker,
        ):
            self.js('$("docClose").click()')
            wait(lambda: picker.called, "cancel Save As on close")
            self.state(dirty=True, dialog="documentDialog", exportId=0)
        assert self.js('$("docEditor").value') == "未保存の本文"
        with (
            patch("kiso.desktop.files.save_choice", return_value="save"),
            patch.object(
                QFileDialog, "getSaveFileName", return_value=(str(self.root / "fail.md"), "")
            ),
            patch("kiso.desktop.files.write", side_effect=OSError("fixture")),
            patch("kiso.desktop.files.message") as warning,
        ):
            self.action("close")
            wait(lambda: warning.called, "failed save keeps document")
            self.state(dirty=True, dialog="documentDialog", exportId=0)
        dest = self.root / "閉じる前に保存.md"
        with (
            patch("kiso.desktop.files.save_choice", return_value="save"),
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(dest), "")),
        ):
            self.close_dialog()
        assert dest.read_text() == "未保存の本文"
        self.action("pasteDoc")
        self.state(dialog="documentDialog")
        self.js('$("sampleMarkdown").click()')
        self.js('$("viewPaste").click()')
        self.state(dirty=True)
        with patch("kiso.desktop.files.save_choice", return_value="discard"):
            self.close_dialog()
        self.state(dirty=False)

    def sheet(self):
        print("Entire sheets and print dialog", flush=True)
        original = self.root / "営業データ.csv"
        original.write_text(
            "Product,Sales\n" + "".join(f"Item{i:03d},{i * 10}\n" for i in range(1, 83))
        )
        self.win.files.open(self.tab, original)
        self.state(dialog="documentDialog", canSave=True)
        assert self.js("office.current().kind") == "table"
        assert not self.js('$("tableData").innerText.includes("Item082")')
        assert not self.win.actions["word"].isEnabled()
        for key, suffix in (("csv", "csv"), ("excel", "xlsx"), ("pdf", "pdf")):
            dest = self.root / f"全行.{suffix}"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(dest), "")):
                self.action(key)
                wait(dest.exists, key + " export")
                self.state(exportId=0)
            if key == "csv":
                assert "Item082" in dest.read_text(encoding="utf-8-sig")
            elif key == "excel":
                with zipfile.ZipFile(dest) as workbook:
                    assert "Item082" in workbook.read("xl/worksheets/sheet1.xml").decode()
            else:
                assert dest.read_bytes().startswith(b"%PDF-")
                if self.screens:
                    (self.screens / "sheet.pdf").write_bytes(dest.read_bytes())
        output = self.root / "印刷.pdf"

        def print_to_file(dialog):
            printer = dialog.printer()
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(str(output))
            print("Print at", printer.resolution(), "dpi", flush=True)
            return QDialog.DialogCode.Accepted

        with patch.object(QPrintDialog, "exec", print_to_file):
            self.tab.view.printFinished.connect(lambda ok: print("Print complete", ok, flush=True))
            assert self.win.actions["print"].isEnabled(), "Print remained disabled after PDF export"
            self.shortcut(KEY.Key_P)
            wait(
                lambda: output.exists() and not self.tab.printing,
                "Ctrl+P and Qt print completion",
                15,
            )
        assert output.read_bytes().startswith(b"%PDF-")
        self.close_dialog()

    def pages(self):
        print("Management, permissions and search", flush=True)
        for key in ("connections", "skills", "tools", "mcp", "plugins"):
            self.action(key)
            self.state(dialog="settingsDialog", section=key, blocked=False)
            assert (
                self.js('document.querySelector("#prefTabs [aria-pressed=true]").dataset.section')
                == key
            )
            assert self.js('$("prefBody").childElementCount > 0')
            if key == "skills":
                self.screenshot("desktop-skills")
            self.close_dialog()
        self.action("work")
        self.state(dialog="workDialog")
        self.close_dialog()
        self.action("palette")
        self.state(dialog="palette")
        self.close_dialog()
        for key in ("diff", "test", "chat"):
            self.action(key)
            self.state(page=key)
        self.action("theme")
        assert self.js("document.documentElement.dataset.theme") == "dark"
        self.screenshot("desktop-dark")
        self.action("theme")
        self.action("zoomIn")
        assert abs(self.tab.view.zoomFactor() - 1.1) < 0.001
        self.action("zoomReset")
        self.action("findHere")
        assert self.tab.find.isVisible()
        self.tab.find.field.setText("業務スキル")
        wait(lambda: self.tab.find.count.text().endswith(" / 2"), "Qt page search")
        first = self.tab.find.count.text()
        print("first match", first, flush=True)
        self.action("findNext")
        wait(lambda: self.tab.find.count.text() != first, "Qt next match")
        self.action("findPrev")
        wait(lambda: self.tab.find.count.text() == first, "Qt previous match")
        self.tab.find.field.setText("今日は何を")
        wait(lambda: self.tab.find.count.text() == "1 / 1", "Qt single match")
        self.tab.find.dismiss()
        self.action("dock")
        assert self.win.side.isHidden()
        self.action("history")
        assert self.win.side.filter.hasFocus()
        self.action("focus")
        self.win.select("mode", "plan")
        self.state(mode="plan")
        self.win.select("mode", "default")
        self.state(mode="default")

    def conversation(self):
        print("Native editing, sending, history and tabs", flush=True)
        tab = self.tab
        self.action("focus")
        self.state(dialog="", page="chat")
        QTest.qWait(100)
        self.shortcut(KEY.Key_A, Qt.KeyboardModifier.NoModifier)
        wait(lambda: self.js("input.value") == "a", "keyboard input")
        self.action("undo")
        assert self.js("input.value") == ""
        self.action("redo")
        assert self.js("input.value") == "a"
        self.action("all")
        self.action("cut")
        assert self.js("input.value") == ""
        self.action("paste")
        assert self.js("input.value") == "a"
        draft = "書類を一覧にしてください"
        self.js(f"fill({json.dumps(draft)})")
        self.state(draft=True)
        file = self.root / "下書き.md"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(file), "")):
            self.action("draft")
            wait(file.exists, "draft export")
        assert file.read_text() == draft
        self.shortcut(KEY.Key_N)
        wait(lambda: self.tab is not tab, "Ctrl+N")
        self.state(ready=True)
        assert self.tab.agent.sid != tab.agent.sid and not self.js("input.value")
        self.shortcut(KEY.Key_W)
        wait(lambda: self.tab is tab, "closing second tab")
        assert self.js("input.value") == draft
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(file)], "")):
            self.action("attach")
            self.state(material=True, blocked=False)
        assert not self.js("state.busy")
        self.action("send")
        self.state(reply=True, busy=False, dirty=False)
        self.action("copyReply")
        wait(lambda: "offline demo" in QApplication.clipboard().text(), "copying reply")
        self.action("openReply")
        self.state(dialog="documentDialog")
        self.close_dialog()
        self.screenshot("desktop-chat")
        transcript = self.root / "履歴.md"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(transcript), "")):
            self.action("transcript")
            wait(transcript.exists, "history export")
        body = transcript.read_text()
        assert draft in body and "offline demo" in body and "Attached file " not in body

        def rename():
            box = QApplication.activeModalWidget()
            if isinstance(box, QInputDialog):
                box.setTextValue("金曜の打ち合わせ")
                box.accept()

        QTimer.singleShot(120, rename)
        self.action("rename")
        self.state(name="金曜の打ち合わせ")
        self.action("fork")
        self.state(ready=True, messages=True)
        assert self.tab.agent.sid != tab.agent.sid
        self.action("history")
        self.win.side.filter.setText("金曜")
        self.win.resume(tab.agent.sid)
        assert self.tab is tab
        self.win.side.filter.clear()
        self.action("new")
        self.state(ready=True)
        self.screenshot("desktop")
        self.action("focus")
        self.js("fill('保存しない下書き')")
        self.state(dirty=True)
        with patch.object(window, "message", return_value=False) as ask:
            self.win.close()
            wait(lambda: ask.called, "protecting a draft")
        assert self.win.isVisible() and self.js("input.value") == "保存しない下書き"
        pending = self.tab
        self.win.tabs.setCurrentWidget(tab)
        self.save_profile()
        self.win.tabs.setCurrentWidget(pending)
        self.state(stale=True)
        self.win.sync_actions()
        assert not self.win.actions["send"].isEnabled()
        sid = self.tab.agent.sid
        self.action("reload")
        self.state(ready=True, stale=False, draft=True)
        assert self.js("input.value") == "保存しない下書き" and self.tab.agent.sid == sid
        self.js("fill('')")
        self.state(dirty=False)
        self.win.select("profile", "team")
        wait(lambda: self.tab.agent.engine.route.model == "team-small", "profile from .env")
        wait(lambda: "team-small" in self.tab.state.get("model", ""), "new model visible")
        self.state(busy=False)
        self.win.select("profile", "demo")
        self.state(model="demo:demo")
        wait(lambda: self.tab.agent.engine.route.backend == "demo", "return to demo")

    def save_profile(self):
        print("Saving a fixture profile in the temporary .env", flush=True)
        self.shortcut(KEY.Key_Comma)
        self.state(dialog="settingsDialog", blocked=False)
        self.js('$("prefAddButton").click()')
        self.js('document.querySelector("#prefBody [data-kind=compatible]").click()')
        key = "desktop-fixture-placeholder"
        fields = {
            "connName": "team",
            "connKey": key,
            "connModel": "team-small",
            "connBase": "http://127.0.0.1:32191/v1",
        }
        for name, value in fields.items():
            self.js(
                f'($("{name}").value={json.dumps(value)},$("{name}").dispatchEvent(new Event("input",{{bubbles:true}})))'
            )
        self.js('$("connSave").click()')
        self.state(dialog="prefConfirm")
        path = self.root / ".env"
        assert key not in path.read_text()
        self.js('$("prefYes").click()')
        self.state(dialog="settingsDialog", blocked=False)
        assert not self.js('$("prefError").textContent'), self.js('$("prefError").textContent')
        assert key in path.read_text()
        assert key not in self.js('$("prefBody").innerText')
        assert key not in str(self.tab.state)
        assert key not in (self.root.parent / "home" / "settings.json").read_text()
        self.action("tools")
        self.state(dialog="settingsDialog", section="tools", blocked=False)
        assert (
            self.js('document.querySelector("#prefTabs [aria-pressed=true]").dataset.section')
            == "tools"
        )
        self.close_dialog()

    def layout(self):
        self.win.resize(724, 510)
        QTest.qWait(250)
        assert (
            self.win.side.mode.visibleRegion().boundingRect().height()
            >= self.win.side.mode.height() - 2
        )
        assert self.win.menus.toolbar.widgetForAction(self.win.actions["connections"]).isVisible()
        self.action("connections")
        self.state(dialog="settingsDialog", section="connections", blocked=False)
        assert self.js('$("prefPane").scrollWidth <= $("prefPane").clientWidth+2')
        self.screenshot("desktop-compact")
        self.close_dialog()
        self.win.resize(1250, 835)
        QTest.qWait(225)

    def approval(self):
        print("Approval, stop and AI undo via the menu", flush=True)
        path = self.root / "draft.txt"
        call = Call("Write", {"file_path": "draft.txt", "content": "local draft"})
        with patch.object(
            Demo, "complete", side_effect=[Reply(calls=[call]), Reply("保存しました")]
        ):
            self.js("fill('資料を作成')")
            self.state(canSend=True)
            self.action("send")
            self.state(busy=True, waiting=True)
            assert not path.exists() and not self.win.actions["connections"].isEnabled()
            assert self.win.menus.stop_button.isVisible()
            self.js('$("allow").click()')
            self.state(waiting=False, busy=False, changes=1)
            assert path.read_text() == "local draft"
        with patch.object(window, "message", return_value=False) as confirm:
            self.action("undoFile")
            confirm.assert_called_once()
            assert path.exists()
        with patch.object(window, "message", return_value=True):
            self.action("undoFile")
        self.state(waiting=True)
        self.js('$("allow").click()')
        self.state(busy=False, waiting=False, changes=0)
        assert not path.exists()
        with patch.object(Demo, "complete", return_value=Reply(calls=[call])):
            self.js("fill('中止確認')")
            self.state(canSend=True)
            self.action("send")
            self.state(waiting=True)
            self.action("stop")
            self.state(busy=False, waiting=False)
        assert not path.exists()

    def folder_and_close(self):
        print("Workspace isolation, file search and native save on tab close", flush=True)
        parent = self.tab
        folder = self.root.parent / "別の作業フォルダ"
        folder.mkdir()
        (folder / "notes.txt").write_text("local")
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(folder)):
            self.action("folder")
        self.state(ready=True, project=folder.name)
        assert self.tab.agent.config.root == folder and self.win.side.list.count() == 1
        opened = []
        self.win.actions["project"].triggered.connect(lambda: opened.append(True))
        self.win.sync_actions()
        assert self.win.actions["project"].isEnabled()
        self.shortcut(KEY.Key_P, CTRL | SHIFT)
        assert opened, "Folder search accelerator"
        self.state(dialog="projectDialog")
        self.close_dialog()
        wait(self.tab.idle, "folder scan finished")
        self.action("newDoc")
        self.state(dialog="documentDialog", editing=True)
        self.js('$("docEditor").value="保存後にタブを閉じる"')
        self.js('$("docEditor").dispatchEvent(new Event("input"))')
        self.state(dirty=True)
        target = folder / "報告.md"
        buttons = []

        def accept():
            box = QApplication.activeModalWidget()
            if isinstance(box, QMessageBox):
                button = next((b for b in box.buttons() if b.text() == "保存"), None)
                if not button:
                    box.reject()
                    return
                buttons.append(button.text())
                button.click()

        timer = QTimer()
        timer.timeout.connect(accept)
        timer.start(75)
        try:
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                self.tab.close_button.click()
                wait(lambda: self.tab is parent, "closing after native save confirmation")
        finally:
            timer.stop()
        assert buttons == ["保存"] and target.read_text() == "保存後にタブを閉じる"

    def run(self):
        self.win.show()
        self.win.activateWindow()
        self.state(ready=True)
        assert self.tab.view.page().profile().isOffTheRecord()
        assert self.tab.view.url().host() == "127.0.0.1"
        assert not allowed(QUrl("file:///etc/hosts"), 1234)
        assert not allowed(QUrl("http://127.0.0.1:1111/"), 1234)
        with (
            patch.object(QDesktopServices, "openUrl") as open_url,
            patch.object(window, "message", return_value=False) as prompt,
        ):
            self.win.external(self.tab, QUrl("file:///etc/hosts"))
            self.win.external(self.tab, QUrl("https://example.org/"))
            prompt.assert_called_once()
            open_url.assert_not_called()
        self.screenshot("desktop-start")
        self.layout()
        self.document()
        self.sheet()
        self.pages()
        self.conversation()
        self.approval()
        self.folder_and_close()


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--screens", type=Path)
    ns = args.parse_args()
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(["Kiso desktop check"])
    app.setQuitOnLastWindowClosed(False)
    errors = []

    def console(page, level, line_text, line, source):
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            errors.append(f"line {line}: {line_text[:150]}")
            print(errors[-1], flush=True)

    def python_error(kind, exc, trace):
        errors.append(str(exc))
        sys.__excepthook__(kind, exc, trace)

    sys.excepthook = python_error
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(Page, "javaScriptConsoleMessage", console),
    ):
        base = Path(tmp)
        root = base / "提案資料"
        root.mkdir()
        (root / ".env").write_text("# Local UI test\n")
        opts = parser().parse_args(
            [
                "--desktop",
                "--cwd",
                str(root),
                "--home",
                str(base / "home"),
                "--demo",
                "--env-file",
                str(root / ".env"),
            ]
        )
        private = profile(app)
        win = Window(opts, private)
        check = Check(win, root, ns.screens)
        try:
            check.run()
        finally:
            with (
                patch.object(window, "message", return_value=True),
                patch("kiso.desktop.files.save_choice", return_value="discard"),
            ):
                win.close()
                wait(lambda: win.finished, "stopping all local services", 15)
                QTest.qWait(100)
        assert not win.retired and not errors, errors
        prefs = (base / "home" / "desktop-ui.json").read_text()
        assert str(root) not in prefs and "127.0.0.1" not in prefs
    print("Desktop UI checks passed.")


if __name__ == "__main__":
    main()
