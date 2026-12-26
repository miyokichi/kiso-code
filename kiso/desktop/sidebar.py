"""Workspace, searchable conversation history and connection controls."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .style import icon, logo


def text_label(text=""):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


class Selector(QComboBox):
    def __init__(self):
        super().__init__()
        self.indicator = QLabel(self)
        self.indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.indicator.setPixmap(icon("down", "#afcfbf", 16).pixmap(16, 16))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.indicator.setGeometry(self.width() - 24, (self.height() - 16) // 2, 16, 16)

    def wheelEvent(self, event):
        # Scrolling the sidebar must not switch a model or change execution policy.
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


def combo(label):
    box = Selector()
    box.setAccessibleName(label)
    box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    box.setMinimumContentsLength(8)
    return box


def set_choices(box, items, value):
    if box.view().isVisible():
        return
    if items != [(box.itemData(i), box.itemText(i)) for i in range(box.count())]:
        box.clear()
        for key, title in items:
            box.addItem(title, key)
    box.setCurrentIndex(max(0, box.findData(value)))
    box.setToolTip(box.currentText())


class Sidebar(QDockWidget):
    def __init__(self, window):
        super().__init__("会話履歴", window)
        self.window = window
        self.setObjectName("history")
        self.setTitleBarWidget(QWidget())
        self.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self.setMinimumWidth(216)
        self.setMaximumWidth(440)
        body = QWidget()
        body.setObjectName("side")
        self.setWidget(body)
        layout = QVBoxLayout(body)
        self.column = layout
        layout.setContentsMargins(15, 17, 15, 17)
        layout.setSpacing(8)

        head = QHBoxLayout()
        mark = text_label()
        mark.setPixmap(logo(31))
        head.addWidget(mark)
        brand = text_label("Kiso Code")
        brand.setObjectName("brand")
        head.addWidget(brand, 1)
        layout.addLayout(head)
        layout.addSpacing(6)

        self.plus = QPushButton(icon("new", "#103d2f"), "  新しい会話")
        self.plus.setObjectName("start")
        self.plus.clicked.connect(lambda: window.perform("new"))
        layout.addWidget(self.plus)
        self.project = QPushButton(icon("folder", "#b9dcce"), "  作業フォルダ")
        self.project.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.project.clicked.connect(lambda: window.perform("folder"))
        layout.addWidget(self.project)
        layout.addSpacing(4)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("履歴を検索")
        self.filter.setAccessibleName("作業フォルダの会話履歴を検索")
        self.filter.setClearButtonEnabled(True)
        self.filter.addAction(icon("search", "#9cb6ac"), QLineEdit.ActionPosition.LeadingPosition)
        palette = self.filter.palette()
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#b1c6bc"))
        self.filter.setPalette(palette)
        self.filter.textChanged.connect(self.apply_filter)
        self.filter.returnPressed.connect(self.activate_match)
        layout.addWidget(self.filter)
        layout.addSpacing(7)
        self.heading = text_label("最近の会話")
        layout.addWidget(self.heading)
        self.list = QListWidget()
        self.list.setMinimumHeight(35)
        self.list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.list.setAccessibleName("最近の会話")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setIconSize(QSize(16, 16))
        self.list.itemClicked.connect(self.activate)
        self.list.itemActivated.connect(self.activate)
        layout.addWidget(self.list, 1)
        self.chat_icon = icon("chat", "#9bcbb9", 16)

        layout.addWidget(text_label("接続先・モデル"))
        self.profile = combo("接続先を切り替える")
        self.profile.activated.connect(lambda i: window.select("profile", self.profile.itemData(i)))
        layout.addWidget(self.profile)
        layout.addSpacing(3)
        layout.addWidget(text_label("実行時の権限"))
        self.mode = combo("実行時の権限を変更")
        self.mode.activated.connect(lambda i: window.select("mode", self.mode.itemData(i)))
        layout.addWidget(self.mode)
        self.root = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "column"):
            compact = self.height() < 480
            v = 7 if compact else 17
            self.column.setContentsMargins(15, v, 15, v)
            self.column.setSpacing(3 if compact else 8)

    def activate(self, item):
        sid = item.data(Qt.ItemDataRole.UserRole)
        if sid:
            self.window.resume(sid)

    def activate_match(self):
        for i in range(self.list.count()):
            item = self.list.item(i)
            if not item.isHidden():
                self.activate(item)
                return

    def apply_filter(self):
        key = self.filter.text().strip().casefold()
        count = 0
        for i in range(self.list.count()):
            item = self.list.item(i)
            visible = key in item.data(Qt.ItemDataRole.UserRole + 1)
            item.setHidden(not visible)
            count += int(visible)
        self.heading.setText(f"検索結果　{count} 件" if key else "最近の会話")

    def show_history(self, agent, rows):
        if self.root != agent.config.root:
            self.root = agent.config.root
            self.filter.clear()
        bar = self.list.verticalScrollBar()
        position = bar.value()
        self.list.clear()
        for record in rows:
            sid = record["id"]
            title = record["title"]
            item = QListWidgetItem(self.chat_icon, title, self.list)
            when = datetime.fromtimestamp(record["updated"]).strftime("%Y/%m/%d %H:%M")
            item.setToolTip(f"{when}　{title}")
            item.setData(Qt.ItemDataRole.UserRole, sid)
            item.setData(Qt.ItemDataRole.UserRole + 1, f"{title} {sid}".casefold())
            if sid == agent.sid:
                self.list.setCurrentItem(item)
        self.apply_filter()
        bar.setValue(position)

    def sync(self, tab, enabled):
        state = tab.state
        name = state.get("project") or "作業フォルダ"
        name = self.project.fontMetrics().elidedText(
            name, Qt.TextElideMode.ElideRight, max(130, self.project.width() - 48)
        )
        self.project.setText("  " + name.replace("&", "&&"))
        path = str(tab.agent.config.root) if tab.agent else ""
        self.project.setToolTip("作業フォルダを開く…\n" + path)
        items = [("", state.get("model") or "準備中…")]
        items.extend((key, title) for key, title in state.get("profiles", []))
        set_choices(self.profile, items, "")
        self.profile.setEnabled(enabled and len(items) > 1)
        set_choices(
            self.mode, [(key, title) for key, title in state.get("modes", [])], state.get("mode")
        )
        self.mode.setEnabled(enabled and self.mode.count() > 0)
        self.list.setEnabled(bool(tab.agent and state.get("ready")))
