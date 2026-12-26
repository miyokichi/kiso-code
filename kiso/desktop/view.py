"""A WebEngine conversation with a private origin, no general purpose web-to-Python bridge."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QShortcut
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .runtime import Service

EDIT = {
    "undo": "Undo",
    "redo": "Redo",
    "cut": "Cut",
    "copy": "Copy",
    "paste": "Paste",
    "all": "SelectAll",
}


def profile(parent):
    private = QWebEngineProfile(parent)
    # No persistent WebEngine storage, download manager or password autofill.
    private.downloadRequested.connect(lambda request: request.cancel())
    attr = QWebEngineSettings.WebAttribute
    for option in (
        attr.LocalContentCanAccessFileUrls,
        attr.LocalContentCanAccessRemoteUrls,
        attr.NavigateOnDropEnabled,
        attr.PluginsEnabled,
        attr.PdfViewerEnabled,
        attr.DnsPrefetchEnabled,
        attr.AutoLoadIconsForPage,
        attr.JavascriptCanPaste,
        attr.HyperlinkAuditingEnabled,
    ):
        private.settings().setAttribute(option, False)
    # Qt permits sanitized writes independently of clipboard reads. Keep Paste
    # off and deny ClipboardReadWrite permission requests in Page.
    private.settings().setAttribute(attr.JavascriptCanAccessClipboard, True)
    return private


def allowed(url, port):
    return (
        url.scheme() == "http"
        and url.host() == "127.0.0.1"
        and url.port() == port
        and not url.userInfo()
        and (url.path() == "/" or url.path().startswith("/api/"))
    )


class Restrict(QWebEngineUrlRequestInterceptor):
    def __init__(self, page, port):
        super().__init__(page)
        self.port = port

    def interceptRequest(self, info):
        url = info.requestUrl()
        if url.scheme() in ("data", "blob"):
            return
        if not allowed(url, self.port):
            info.block(True)


class Page(QWebEnginePage):
    external = Signal(QUrl)

    def __init__(self, private, parent, port):
        super().__init__(private, parent)
        self.port = port
        self.interceptor = Restrict(self, port)
        self.setUrlRequestInterceptor(self.interceptor)
        self.newWindowRequested.connect(self._new_window)
        self.permissionRequested.connect(lambda permission: permission.deny())

    def _new_window(self, request):
        link = request.requestedUrl()
        if request.isUserInitiated() and link.scheme() in ("http", "https"):
            self.external.emit(link)

    def acceptNavigationRequest(self, url, kind, main):
        if main and allowed(url, self.port) and url.path() == "/" and not url.hasQuery():
            return kind == self.NavigationType.NavigationTypeTyped
        if (
            main
            and kind == self.NavigationType.NavigationTypeLinkClicked
            and url.scheme() in ("https", "http")
        ):
            self.external.emit(url)
        return False

    def javaScriptConsoleMessage(self, level, message, line, source):
        # Console output may include a private URL or the contents of an attachment.
        return

    def javaScriptConfirm(self, origin, message):
        box = QMessageBox(self.view() if hasattr(self, "view") else self.parent())
        box.setWindowTitle("Kiso Code")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        ok = box.addButton("続ける", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() is ok


class Web(QWebEngineView):
    def contextMenuEvent(self, event):
        menu = QMenu(self)
        for key, title in (
            ("Undo", "元に戻す"),
            ("Redo", "やり直す"),
            ("Cut", "切り取り"),
            ("Copy", "コピー"),
            ("Paste", "貼り付け"),
            ("SelectAll", "すべて選択"),
        ):
            if key in ("Cut", "SelectAll"):
                menu.addSeparator()
            action = self.pageAction(getattr(QWebEnginePage.WebAction, key))
            entry = menu.addAction(title)
            entry.setEnabled(action.isEnabled())
            entry.triggered.connect(action.trigger)
        menu.exec(event.globalPos())
        menu.deleteLater()


class Find(QWidget):
    """A page-local search remains useful inside a document or settings dialog."""

    def __init__(self, tab):
        super().__init__(tab)
        self.tab = tab
        self.field = QLineEdit()
        self.field.setPlaceholderText("ページ内を検索")
        self.field.setClearButtonEnabled(True)
        self.field.setMaximumWidth(360)
        self.count = QLabel()
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 5, 10, 5)
        row.addStretch(1)
        row.addWidget(self.field, 2)
        row.addWidget(self.count)
        for label, action in (
            ("前へ", lambda: self.search(True)),
            ("次へ", self.search),
            ("閉じる", self.dismiss),
        ):
            button = QPushButton(label)
            button.clicked.connect(action)
            row.addWidget(button)
        self.field.textChanged.connect(lambda _: self.search())
        self.field.returnPressed.connect(self.search)
        for key, action in (("Esc", self.dismiss), ("Shift+Return", lambda: self.search(True))):
            shortcut = QShortcut(key, self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(action)
        self.hide()

    def reveal(self):
        self.show()
        self.field.selectAll()
        self.field.setFocus()
        self.search()

    def dismiss(self):
        self.hide()
        self.tab.view.page().findText("")
        self.tab.view.setFocus()

    def search(self, backwards=False):
        if not self.isVisible():
            self.reveal()
            return
        page = self.tab.view.page()
        flags = QWebEnginePage.FindFlag
        term = self.field.text()

        def found(result):
            if not self.tab.closing and term == self.field.text():
                text = f"{result.activeMatch()} / {result.numberOfMatches()}" if term else ""
                self.count.setText(text)

        page.findText(term, flags.FindBackward if backwards else flags(0), found)


class Conversation(QWidget):
    """Qt owns the view. Only the worker thread opens/closes its Agent and HTTP server."""

    changed = Signal()
    serviceChanged = Signal()
    external = Signal(QUrl)
    reopen = Signal()

    def __init__(self, options, preferences, private, parent):
        super().__init__(parent)
        self.private = private
        self.service = Service(options, preferences)
        self.serviceChanged.connect(self._service_changed, Qt.ConnectionType.QueuedConnection)
        self.view = None
        self.state = {}
        self.closing = self.loading_state = False
        self.binding = None
        self.doc_id = None
        self.saving = False
        self.printing = None
        self.message = QLabel("会話を準備しています…")
        self.message.setObjectName("loading")
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setMargin(36)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.message)
        self.banner = QWidget()
        self.banner.setObjectName("warning")
        row = QHBoxLayout(self.banner)
        warning = QLabel("別タブで設定が変更されました。送信前に再読み込みしてください。")
        warning.setWordWrap(True)
        row.addWidget(warning, 1)
        reload_button = QPushButton("再読み込み")
        reload_button.clicked.connect(self.reopen)
        row.addWidget(reload_button)
        self.banner.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.banner)
        self.find = Find(self)
        layout.addWidget(self.find)
        layout.addWidget(self.pages, 1)

    @property
    def agent(self):
        return self.service.control.agent if self.service.control else None

    def start(self):
        self.service.start(self.serviceChanged.emit)

    def _service_changed(self):
        if self.closing:
            return
        if self.service.error:
            self.message.setText("会話を開けませんでした\n\n" + self.service.error)
            self.pages.setCurrentWidget(self.message)
        elif self.service.url and self.view is None:
            self.view = Web(self)
            url = QUrl(self.service.url)
            page = Page(self.private, self.view, url.port())
            self.view.setPage(page)
            page.external.connect(self.external)
            self.view.loadFinished.connect(self._loaded)
            page.renderProcessTerminated.connect(self._crashed)
            self.pages.addWidget(self.view)
            self.view.load(url)
        self.changed.emit()

    def _loaded(self, ok):
        if self.closing:
            return
        if not ok:
            if not self.state:
                self.message.setText("画面を読み込めません。会話メニューから再読み込みできます。")
                self.state = {"crashed": True}
                self.changed.emit()
            return
        self.view.history().clear()
        self.pages.setCurrentWidget(self.view)
        self.refresh()

    def _crashed(self, *args):
        if not self.closing:
            self.message.setText(
                "表示プロセスが終了しました。会話メニューから再読み込みしてください。"
            )
            self.pages.setCurrentWidget(self.message)
            self.state = {"dirty": True, "crashed": True}
            self.changed.emit()

    def script(self, source, callback=None):
        if not self.view or self.closing:
            return

        def returned(result):
            if not self.closing and callback:
                callback(json.loads(result) if isinstance(result, str) and result else None)

        # PySide versions differ in how they convert JS objects to QVariant.
        if callback:
            self.view.page().runJavaScript("JSON.stringify(" + source + ")", 0, returned)
        else:
            self.view.page().runJavaScript(source)

    def command(self, name, data=None, callback=None):
        # Encode arguments as data. Never splice document text into executable code.
        args = json.dumps([name, data], ensure_ascii=True, allow_nan=False)
        self.script("window.kisoDesktop?.execute(..." + args + ")", callback)

    def refresh(self, callback=None):
        if self.closing:
            return
        if not self.view or self.pages.currentWidget() != self.view or self.state.get("crashed"):
            if callback:
                callback()
            return
        if self.loading_state and not callback:
            return
        self.loading_state = True

        def accept(result):
            self.loading_state = False
            if isinstance(result, dict) and result:
                if self.doc_id is not None and not result.get("doc") and self.state.get("doc"):
                    self.doc_id = self.binding = None
                result["stale"] = self.service.stale
                if result != self.state:
                    self.state = result
                    self.banner.setVisible(result["stale"])
                    self.changed.emit()
            if callback:
                callback()

        self.script("window.kisoDesktop?.status()", accept)

    def edit(self, key):
        if self.view:
            self.view.triggerPageAction(getattr(QWebEnginePage.WebAction, EDIT[key]))

    def stop(self):
        self.closing = True
        if self.view:
            self.view.stop()
            self.view.hide()
        self.service.stop()

    def idle(self):
        c = self.service.control
        return not (c and (c.busy or c.managing or c.listing or c.scanning)) and not (
            self.state.get("blocked") or self.saving or self.printing
        )
