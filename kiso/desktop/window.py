"""The desktop window. Each tab owns its session and local backend."""

from __future__ import annotations

import sqlite3
import sys

from PySide6.QtCore import QCoreApplication, QSize, Qt, QTimer, qVersion
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QInputDialog,
    QMainWindow,
    QTabBar,
    QTabWidget,
    QToolButton,
)

from .. import __version__
from ..util import KisoError, load_json, save_json
from .actions import edit, edit_available, enabled
from .dialogs import message
from .files import Files
from .menus import Menus
from .runtime import Preferences, next_options, recent
from .sidebar import Sidebar, text_label
from .style import icon, logo, stylesheet
from .view import EDIT, Conversation, profile


class Window(QMainWindow):
    def __init__(self, options, private):
        super().__init__()
        self.setObjectName("kiso")
        self.setWindowTitle("Kiso Code")
        self.setWindowIcon(QIcon(logo(128)))
        self.setMinimumSize(720, 500)
        self.resize(1250, 835)
        self.private = private
        self.preferences = Preferences()
        self.retired = set()
        self.guarding = self.shutting_down = self.finished = False
        self.dark = False
        self.zoom = 100
        self.preference_path = None
        self.restored = False
        self.cycle = 0
        self.files = Files(self)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("tabs")
        self.tabs.tabBar().setObjectName("tabBar")
        self.tabs.tabBar().setExpanding(False)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.tabCloseRequested.connect(self.close_index)
        self.tabs.currentChanged.connect(self.activated)
        self.plus = QToolButton()
        self.plus.setObjectName("addTab")
        self.plus.setFixedSize(QSize(38, 36))
        self.plus.setToolTip("新しい会話")
        self.plus.clicked.connect(lambda: self.perform("new"))
        self.tabs.setCornerWidget(self.plus)
        self.setCentralWidget(self.tabs)
        self.side = Sidebar(self)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.side)
        self.resizeDocks([self.side], [253], Qt.Orientation.Horizontal)
        self.status = self.statusBar()
        self.status.setSizeGripEnabled(False)
        self.status.setObjectName("status")
        self.activity = text_label()
        self.activity.setObjectName("activity")
        self.status.addWidget(self.activity)
        self.connection = text_label()
        self.status.addWidget(self.connection, 1)
        self.tokens, self.cost, self.scale = text_label(), text_label(), text_label()
        for label in (self.tokens, self.cost, self.scale):
            self.status.addPermanentWidget(label)
        self.menus = Menus(self)
        self.actions = self.menus.actions
        self.apply_theme()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(220)
        self.open_tab(options)

    @property
    def current(self):
        return self.tabs.currentWidget()

    def conversations(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "menus"):
            self.menus.reflow(self.width())
            self.connection.setMaximumWidth(max(110, self.width() // 3))

    def notice(self, text):
        self.status.showMessage(text, 4200)

    def restore(self, agent):
        self.restored = True
        if not agent.store.persist:
            return
        path = agent.config.home / "desktop-ui.json"
        if path.is_symlink():
            return
        self.preference_path = path
        if not path.is_file():
            return
        try:
            data = load_json(path, limit=4096)
            width, height = int(data["width"]), int(data["height"])
            screen = self.screen().availableGeometry()
            self.resize(min(width, screen.width()), min(height, screen.height()))
            self.dark = data.get("dark") is True
            self.zoom = min(200, max(60, int(data.get("zoom", 100))))
            self.side.setVisible(data.get("dock") is not False)
            self.menus.toolbar.setVisible(data.get("toolbar") is not False)
            self.status.setVisible(data.get("status") is not False)
            self.apply_theme()
            self.apply_zoom()
        except (OSError, KeyError, TypeError, ValueError, OverflowError, KisoError):
            self.notice("表示設定を初期値に戻しました。")

    def save_preferences(self):
        if not self.preference_path:
            return
        rect = self.normalGeometry()
        try:
            save_json(
                self.preference_path,
                {
                    "width": rect.width(),
                    "height": rect.height(),
                    "dark": self.dark,
                    "zoom": self.zoom,
                    "dock": not self.side.isHidden(),
                    "toolbar": not self.menus.toolbar.isHidden(),
                    "status": not self.status.isHidden(),
                },
            )
        except (OSError, KisoError):
            # Layout is optional. Never prevent cleanup of an agent for this reason.
            pass

    def apply_theme(self):
        self.setStyleSheet(stylesheet(self.dark))
        self.menus.colors(self.dark)
        self.plus.setIcon(icon("new", "#b3ded0" if self.dark else "#385148"))
        for tab in self.conversations():
            tab.close_button.setIcon(icon("closeTab", "#b3ded0" if self.dark else "#5a6b65"))
            tab.command("theme", "dark" if self.dark else "light")

    def apply_zoom(self):
        self.scale.setText(f"{self.zoom}%")
        for tab in self.conversations():
            if tab.view:
                tab.view.setZoomFactor(self.zoom / 100)

    def open_tab(self, options, *, replace=None, draft=""):
        tab = Conversation(options, self.preferences, self.private, self.tabs)
        tab.title = "新しい会話"
        tab.history_key = None
        tab.applied = False
        tab.replaces = replace
        tab.restore_text = draft
        if replace:
            replace.setEnabled(False)
        tab.changed.connect(lambda: self.updated(tab))
        tab.external.connect(lambda url: self.external(tab, url))
        tab.reopen.connect(lambda: self.reload(tab))
        index = self.tabs.addTab(tab, "準備中…")
        tab.close_button = QToolButton()
        tab.close_button.setObjectName("closeTab")
        tab.close_button.setAccessibleName("タブを閉じる")
        tab.close_button.setToolTip("タブを閉じる")
        tab.close_button.setFixedSize(22, 22)
        tab.close_button.setIcon(icon("closeTab", "#b3ded0" if self.dark else "#5a6b65"))
        tab.close_button.clicked.connect(lambda: self.close_index(self.tabs.indexOf(tab)))
        self.tabs.tabBar().setTabButton(index, QTabBar.ButtonPosition.RightSide, tab.close_button)
        self.tabs.setCurrentIndex(index)
        tab.start()
        return tab

    def activated(self, index):
        if index < 0:
            return
        tab = self.tabs.widget(index)
        self.side.list.clear()
        tab.history_key = None
        self.updated(tab)
        tab.refresh()
        if tab.view:
            tab.view.setFocus()

    def tick(self):
        for tab in list(self.retired):
            thread = tab.service.thread
            if not thread or not thread.is_alive():
                self.retired.remove(tab)
                tab.deleteLater()
        if self.shutting_down:
            if not self.retired:
                self.finished = True
                self.timer.stop()
                self.close()
            return
        self.cycle += 1
        for tab in self.conversations():
            if tab == self.current or self.cycle % 4 == 0:
                tab.refresh()
        self.sync_actions()
        self.check_export()

    def check_export(self):
        tab = self.current
        if (
            tab
            and tab.state.get("exportId")
            and not self.guarding
            and not QApplication.activeModalWidget()
            and not tab.saving
        ):
            self.files.export(tab, tab.state["exportId"])

    def label(self, tab):
        return tab.state.get("name") or tab.title

    def updated(self, tab):
        if tab.closing or self.shutting_down or self.tabs.indexOf(tab) < 0:
            return
        state = tab.state
        if tab.service.error and tab.replaces:
            tab.replaces.setEnabled(True)
            tab.replaces = None
        if state.get("ready") and tab.agent:
            if not self.restored:
                self.restore(tab.agent)
            if not tab.applied:
                tab.applied = True
                tab.command("theme", "dark" if self.dark else "light")
                tab.view.setZoomFactor(self.zoom / 100)
                if tab.restore_text:
                    tab.command("restoreDraft", tab.restore_text)
                    tab.restore_text = ""
                if tab.replaces:
                    old, tab.replaces = tab.replaces, None
                    if not old.closing:
                        self.retire(old)
                if tab == self.current:
                    tab.view.setFocus()
            key = (tab.agent.sid, state.get("name"), state.get("messages"), state.get("busy"))
            if key != tab.history_key:
                tab.history_key = key
                self.history(tab)
        doc = state.get("doc")
        name = (
            (doc["name"] if doc else self.label(tab))
            if state.get("ready")
            else ("接続エラー" if tab.service.error or state.get("crashed") else "準備中…")
        )
        mark = "● " if state.get("dirty") else ""
        prefix = "確認待ち  " if state.get("waiting") else "実行中  " if state.get("busy") else ""
        title = prefix + mark + name
        idx = self.tabs.indexOf(tab)
        self.tabs.setTabText(idx, title[:55].replace("&", "&&"))
        root = str(tab.agent.config.root) if tab.agent else ""
        self.tabs.setTabToolTip(idx, f"{root}\n{title}")
        if tab != self.current:
            return
        self.setWindowTitle(f"{title[:80]} — Kiso Code")
        activity = "確認待ち" if state.get("waiting") else state.get("status", "接続中")
        if tab.service.error or state.get("crashed"):
            activity = "接続エラー"
        if state.get("stale"):
            activity = "再読み込みが必要です"
        self.activity.setText(
            "●  " + activity + ("  " + state["elapsed"] if state.get("elapsed") else "")
        )
        self.connection.setText(state.get("model", "")[:60])
        self.tokens.setText(state.get("usage", ""))
        self.cost.setText(state.get("cost", ""))
        self.scale.setText(f"{self.zoom}%")
        self.sync_actions()
        self.side.sync(tab, self.actions["modes"].isEnabled())

    def history(self, tab):
        try:
            rows = recent(tab.agent)
        except (sqlite3.Error, KisoError):
            self.notice("履歴を読み込めませんでした。")
            return
        for row in rows:
            if row["id"] == tab.agent.sid:
                tab.title = row["title"]
                break
        if tab == self.current:
            self.side.show_history(tab.agent, rows)

    def sync_actions(self):
        tab = self.current
        if not tab or self.shutting_down:
            return
        allowed = enabled(tab)
        allowed.update(edit_available(tab))
        allowed["recent"] = allowed["open"] and bool(self.files.recent)
        allowed["next"] = allowed["prev"] = self.tabs.count() > 1
        allowed["zoomIn"], allowed["zoomOut"] = self.zoom < 200, self.zoom > 60
        allowed["zoomReset"] = self.zoom != 100
        for key, action in self.actions.items():
            action.setEnabled(bool(allowed.get(key, True)))
        for key, panel in (
            ("dock", self.side),
            ("toolbar", self.menus.toolbar),
            ("status", self.status),
        ):
            self.actions[key].setChecked(not panel.isHidden())
        self.actions["theme"].setChecked(self.dark)
        self.menus.stop.setVisible(bool(tab.state.get("busy")))
        self.actions["full"].setChecked(self.isFullScreen())
        if tab.state.get("doc"):
            name = "資料を保存"
        elif tab.state.get("messages"):
            name = "会話を保存…"
        elif tab.state.get("draft"):
            name = "下書きの本文を保存…"
        else:
            name = "保存"
        self.actions["save"].setText(name)
        self.actions["close"].setText("画面を閉じる" if tab.state.get("dialog") else "タブを閉じる")

    def perform(self, key):
        tab = self.current
        if not tab or self.shutting_down or self.guarding:
            return
        if key in EDIT:
            edit(tab, key)
        elif key == "new":
            self.open_tab(next_options(tab.service.options))
        elif key == "open":
            self.files.open(tab)
        elif key == "newDoc":
            self.files.open(tab, new=True)
        elif key in ("folder", "transcript", "attach", "draft"):
            getattr(self.files, key)(tab)
        elif key in ("save", "saveAs"):
            self.files.save(tab, save_as=key == "saveAs")
        elif key in ("print", "pdf"):
            self.files.print_view(tab, pdf=key == "pdf")
        elif key == "close":
            tab.refresh(lambda: self.close_visible(tab))
        elif key == "quit":
            self.close()
        elif key == "history":
            self.side.show()
            self.side.filter.selectAll()
            self.side.filter.setFocus()
        elif key == "findHere":
            tab.find.reveal()
        elif key in ("findNext", "findPrev"):
            tab.find.search(key == "findPrev")
        elif key in ("dock", "toolbar", "status"):
            panel = {"dock": self.side, "toolbar": self.menus.toolbar, "status": self.status}[key]
            panel.setVisible(panel.isHidden())
        elif key == "full":
            if self.isFullScreen():
                self.showNormal()
            else:
                self.showFullScreen()
        elif key == "theme":
            self.dark = not self.dark
            self.apply_theme()
        elif key in ("next", "prev"):
            step = 1 if key == "next" else -1
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % self.tabs.count())
        elif key in ("zoomIn", "zoomOut", "zoomReset"):
            self.zoom = {
                "zoomIn": min(200, self.zoom + 10),
                "zoomOut": max(60, self.zoom - 10),
                "zoomReset": 100,
            }[key]
            self.apply_zoom()
        elif key == "rename":
            self.rename(tab)
        elif key == "id" and tab.agent:
            self.copy(tab.agent.sid, "会話 ID をコピーしました")
        elif key == "fork" and tab.agent:
            self.open_tab(next_options(tab.service.options, resume=tab.agent.sid, fork=True))
        elif key == "reload":
            self.reload(tab)
        elif key == "copyDoc":
            doc = tab.state.get("doc")
            if doc:
                tab.command("document", doc["id"], self.copy)
        elif key == "copyReply":
            tab.command("replyText", callback=self.copy)
        elif key == "guide":
            message(
                self,
                "Kiso Code の使い方",
                "1. 「設定」から接続先とモデルを選びます。\n"
                "2. 「業務スキル」で作業を選ぶか、直接依頼を書きます。\n"
                "3. 「開く」で資料を確認し、必要な本文だけを添付して送信します。\n\n"
                "「保存」は表示中の資料、会話、下書きの順に対象を選びます。\n"
                "● は未保存、または未送信の内容があるタブです。\n\n"
                "Ctrl+N　新しい会話　　Ctrl+O　資料を開く\n"
                "Ctrl+S　保存　　　　　Ctrl+P　印刷\n"
                "Ctrl+H　履歴検索　　　Ctrl+F　ページ内検索\n"
                "Ctrl+K　コマンド　　　Ctrl+,　接続先の設定\n"
                "Ctrl+Enter　送信　　　Shift+Enter　改行\n\n"
                "macOS では Ctrl の代わりに ⌘ を使います。",
            )
        elif key == "about":
            message(
                self,
                "Kiso Code について",
                f"Kiso Code　{__version__}\n\nPython {sys.version.split()[0]}  /  Qt {qVersion()}\n"
                "PySide6・Qt WebEngine を使用しています。\n"
                "Qt のライセンスについては「Qt について」をご覧ください。\n"
                "Markdown 表示には Marked（MIT）を使用しています。",
            )
        elif key == "qt":
            QApplication.aboutQt()
        else:
            if key == "original" and not message(
                self,
                "資料の編集",
                "開いたときの本文に戻しますか？\n最後に保存した後の編集も取り消されます。",
                confirm="元に戻す",
            ):
                return
            if key == "undoFile" and not message(
                self,
                "ファイルの変更",
                "AI による直前のファイル変更を元に戻しますか？",
                confirm="変更を戻す",
            ):
                return
            if tab.view:
                tab.view.setFocus()
            tab.command(key)
        self.sync_actions()

    def copy(self, text, notice="本文をコピーしました"):
        if isinstance(text, str) and text:
            QApplication.clipboard().setText(text)
            self.notice(notice)

    def select(self, key, value):
        tab = self.current
        if not tab or not value:
            return
        if enabled(tab).get(key + "s"):
            tab.command(key, value)
        self.side.sync(tab, bool(enabled(tab)["modes"]))

    def rename(self, tab):
        if not tab.agent:
            return
        box = QInputDialog(self)
        box.setWindowTitle("会話の名前を変更")
        box.setLabelText("会話名")
        box.setTextValue(self.label(tab))
        box.setOkButtonText("保存")
        box.setCancelButtonText("キャンセル")
        accepted = box.exec() == QDialog.DialogCode.Accepted
        name = box.textValue().strip()[:100]
        box.deleteLater()
        if accepted and name and tab.agent:
            try:
                tab.agent.store.update(tab.agent.sid, name=name)
                tab.service.control.record({"type": "change"})
                tab.history_key = None
                self.updated(tab)
            except (sqlite3.Error, KisoError) as exc:
                message(self, "会話名を保存できません", str(exc), error=True)

    def resume(self, sid):
        current = self.current
        if not current or not current.agent:
            return
        for tab in self.conversations():
            if (tab.agent and tab.agent.sid == sid) or (
                not tab.agent
                and tab.service.options.resume == sid
                and not tab.service.options.fork_session
            ):
                self.tabs.setCurrentWidget(tab)
                return
        self.open_tab(next_options(current.service.options, resume=sid))

    def external(self, tab, url):
        if (
            tab != self.current
            or not url.isValid()
            or url.scheme() not in {"http", "https"}
            or url.userInfo()
            or not url.host()
            or url.host() == "127.0.0.1"
            and tab.service.url.startswith(f"http://127.0.0.1:{url.port()}/")
        ):
            return
        approved = message(
            self,
            "外部サイト",
            "標準ブラウザで開きますか？\n\n" + url.toDisplayString()[:900],
            confirm="ブラウザで開く",
        )
        if approved and not QDesktopServices.openUrl(url):
            self.notice("ブラウザを開けませんでした。")

    def reload(self, tab):
        if tab.closing or self.guarding or self.shutting_down:
            return

        def fresh():
            if (
                tab.agent
                and not tab.state.get("crashed")
                and (not tab.idle() or tab.state.get("dialog"))
            ):
                self.notice("処理やダイアログを閉じてから再読み込みしてください。")
                return
            sid = tab.agent.sid if tab.agent and tab.agent.store.persist else None
            discard = tab.state.get("material") or (not sid and tab.state.get("messages"))
            if discard and not message(
                self,
                "設定の再読み込み",
                "添付資料と一時会話は引き継がれません。下書きの本文は引き継ぎます。",
                confirm="再読み込み",
            ):
                return

            def open_again(text):
                options = (
                    next_options(tab.service.options, resume=sid)
                    if tab.agent
                    else tab.service.options
                )
                self.open_tab(options, replace=tab, draft=text or "")

            if tab.view and not tab.state.get("crashed"):
                tab.command("draft", callback=open_again)
            else:
                open_again("")

        tab.refresh(fresh)

    def close_visible(self, tab):
        if tab.find.isVisible():
            tab.find.dismiss()
        elif tab.state.get("dialog") or tab.state.get("side"):
            tab.command("close")
        else:
            self.ask_close([tab], self.tabs.count() == 1)

    def close_index(self, index):
        tab = self.tabs.widget(index)
        if tab:
            self.ask_close([tab], self.tabs.count() == 1)

    def ask_close(self, tabs, everything):
        if self.guarding or self.shutting_down:
            return
        self.guarding = True
        pending = set(tabs)

        def ready(tab):
            pending.discard(tab)
            if not pending:
                QTimer.singleShot(0, lambda: self.checked_close(tabs, everything))

        for tab in tabs:
            tab.refresh(lambda t=tab: ready(t))

    def checked_close(self, tabs, everything):
        try:
            affected = []
            for tab in tabs:
                if tab.closing:
                    continue
                if tab.printing or tab.saving:
                    self.notice("印刷・保存が終わるまでお待ちください。")
                    return
                state = tab.state
                reasons = []
                doc = state.get("doc")
                dirty = state.get("dirty")
                if doc and doc["dirty"]:
                    self.tabs.setCurrentWidget(tab)
                    if not self.files.confirm_document(
                        tab, doc, lambda: self.ask_close(tabs, everything)
                    ):
                        return
                    dirty = state.get("otherDirty")
                if dirty:
                    reasons.append("未保存の編集・下書き")
                if state.get("busy") or (tab.agent and state.get("ready") and not tab.idle()):
                    reasons.append("実行中")
                if tab.agent and not tab.agent.store.persist and state.get("messages"):
                    reasons.append("一時会話")
                if reasons:
                    affected.append(f"・{self.label(tab)[:35]}　{'、'.join(reasons)}")
            if affected and not message(
                self,
                "Kiso Code を終了" if everything else "タブを閉じる",
                "実行中の処理は停止し、未保存の内容は失われます。\n\n" + "\n".join(affected[:10]),
                confirm="終了" if everything else "閉じる",
            ):
                return
            if everything:
                self.shutting_down = True
                self.save_preferences()
                self.notice("終了しています…")
                self.setEnabled(False)
            for tab in tabs:
                if not tab.closing:
                    self.retire(tab)
        finally:
            self.guarding = False

    def retire(self, tab):
        if tab.replaces and not tab.replaces.closing:
            tab.replaces.setEnabled(True)
        tab.replaces = None
        tab.stop()
        self.retired.add(tab)
        self.tabs.removeTab(self.tabs.indexOf(tab))

    def closeEvent(self, event):
        if self.finished:
            event.accept()
            return
        event.ignore()
        if not self.shutting_down:
            self.ask_close(self.conversations(), True)


def run(options):
    """Create the application on the main thread. Release pages before their private profile."""
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(["Kiso Code"])
    app.setApplicationName("Kiso Code")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("Kiso")
    private = profile(app)
    window = Window(options, private)
    area = window.screen().availableGeometry()
    window.resize(min(window.width(), area.width()), min(window.height(), area.height()))
    window.show()
    return app.exec()
