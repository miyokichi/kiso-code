"""A shared set of native actions for the menu bar, toolbar and keyboard."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMenu, QSizePolicy, QToolBar, QToolButton, QWidget

from .style import STROKES, icon

# Qt maps Ctrl to Command on macOS. The native application menu also moves
# Preferences, About and Quit to their platform-specific positions.
MENUS = {
    "ファイル(&F)": (
        ("new", "新しい会話", "Ctrl+N", "Ctrl+T"),
        ("newDoc", "新しい Markdown 資料", "Ctrl+Shift+N"),
        ("open", "資料を開く…", "Ctrl+O"),
        ("recent", "最近開いた資料"),
        ("folder", "作業フォルダを開く…", "Ctrl+Shift+O"),
        ("attach", "下書きにファイルを添付…", "Ctrl+Shift+A"),
        (),
        ("save", "保存", "Ctrl+S"),
        ("saveAs", "名前を付けて保存…", "Ctrl+Shift+S"),
        ("draft", "下書きの本文を保存…"),
        ("transcript", "会話を Markdown で保存…"),
        ("word", "資料を Word で書き出す…"),
        ("excel", "選択したシートを Excel で書き出す…"),
        ("csv", "選択したシートを CSV で書き出す…"),
        ("pdf", "PDF で書き出す…", "Ctrl+Shift+E"),
        ("print", "印刷…", "Ctrl+P"),
        (),
        ("close", "閉じる", "Ctrl+W"),
        ("quit", "終了", "Ctrl+Q"),
    ),
    "編集(&E)": (
        ("undo", "元に戻す", "Ctrl+Z"),
        ("redo", "やり直す", "Ctrl+Shift+Z", "Ctrl+Y"),
        (),
        ("cut", "切り取り", "Ctrl+X"),
        ("copy", "コピー", "Ctrl+C"),
        ("paste", "貼り付け", "Ctrl+V"),
        ("all", "すべて選択", "Ctrl+A"),
        (),
        ("findHere", "ページ内を検索…", "Ctrl+F"),
        ("findNext", "次を検索", "F3", "Ctrl+G"),
        ("findPrev", "前を検索", "Shift+F3", "Ctrl+Shift+G"),
        ("find", "会話の本文を検索…", "Ctrl+Shift+F"),
        ("copyReply", "最後の回答をコピー"),
    ),
    "表示(&V)": (
        ("dock", "会話履歴を表示", "Ctrl+B"),
        ("toolbar", "ツールバーを表示"),
        ("status", "ステータスバーを表示"),
        ("session", "タスク・メモ・セッション設定", "Ctrl+I"),
        (),
        ("zoomIn", "拡大", "Ctrl++", "Ctrl+="),
        ("zoomOut", "縮小", "Ctrl+-"),
        ("zoomReset", "実際のサイズ", "Ctrl+0"),
        ("theme", "ダークモード", "Ctrl+Shift+D"),
        ("full", "全画面表示", "F11"),
        (),
        ("next", "次のタブ", "Ctrl+Tab", "Ctrl+PgDown"),
        ("prev", "前のタブ", "Ctrl+Shift+Tab", "Ctrl+PgUp"),
    ),
    "会話(&C)": (
        ("chat", "会話に戻る", "Ctrl+1"),
        ("focus", "入力欄へ移動", "Ctrl+L"),
        ("history", "履歴を検索…", "Ctrl+H"),
        ("rename", "会話の名前を変更…", "F2"),
        ("fork", "ここから会話を分岐", "Ctrl+Shift+B"),
        ("id", "会話 ID をコピー"),
        ("reload", "設定を再読み込み", "Ctrl+R"),
        (),
        ("profiles", "接続先を切り替える"),
        ("browse", "モデルを選択…", "Ctrl+M"),
        ("modes", "実行時の権限"),
        (),
        ("send", "送信", "Ctrl+Return", "Ctrl+Enter"),
        ("stop", "実行を停止", "Ctrl+."),
    ),
    "資料(&D)": (
        ("pasteDoc", "資料のプレビュー・貼り付け…", "Ctrl+2"),
        ("openReply", "最後の回答を資料として開く"),
        (),
        ("source", "原文を表示・編集", "Ctrl+E"),
        ("preview", "プレビュー", "Ctrl+Alt+P"),
        ("copyDoc", "原文をすべてコピー"),
        ("original", "開いたときの本文に戻す…"),
        ("attachDoc", "この資料を下書きに添付"),
    ),
    "作業(&W)": (
        ("work", "業務スキルを選択…", "Ctrl+Shift+K"),
        ("palette", "コマンドを検索…", "Ctrl+K"),
        ("project", "作業フォルダを検索…", "Ctrl+Shift+P"),
        ("mention", "ファイルを参照", "Ctrl+Shift+L"),
        ("pin", "固定メモを作成"),
        (),
        ("diff", "ファイルの変更を確認", "Ctrl+3"),
        ("git", "Git の差分を確認"),
        ("undoFile", "AI の直前のファイル変更を戻す…"),
        (),
        ("test", "検証の設定と結果", "Ctrl+4"),
        ("verify", "検証を実行…"),
        ("fix", "検証して修正を依頼…"),
    ),
    "設定(&S)": (
        ("connections", "接続先・API キー…", "Ctrl+,"),
        ("skills", "スキルを管理…"),
        ("tools", "ツールを管理…"),
        ("mcp", "MCP サーバーを管理…"),
        ("plugins", "プラグインを管理…"),
    ),
    "ヘルプ(&H)": (
        ("guide", "使い方とショートカット", "F1"),
        ("about", "Kiso Code について"),
        ("qt", "Qt について"),
    ),
}
SWITCHES = {"dock", "toolbar", "status", "theme", "full"}
SUBMENUS = {"recent", "profiles", "modes"}
QUICK = {
    "dock": "履歴",
    "newDoc": "新規",
    "open": "開く",
    "save": "保存",
    "attach": "添付",
    "palette": "コマンド",
    "connections": "設定",
    "work": "業務スキル",
    "stop": "停止",
}


class Menus:
    def __init__(self, window):
        self.window = window
        self.actions = {}
        self.submenus = {}
        self.bar = window.menuBar()
        self.bar.setObjectName("mainMenu")
        roles = QAction.MenuRole
        special = {
            "connections": roles.PreferencesRole,
            "quit": roles.QuitRole,
            "about": roles.AboutRole,
        }
        for title, rows in MENUS.items():
            menu = QMenu(title, self.bar)
            menu.setObjectName("mainPopup")
            menu.aboutToShow.connect(window.sync_actions)
            self.bar.addMenu(menu)
            for row in rows:
                if not row:
                    menu.addSeparator()
                    continue
                key, label, *sequences = row
                if key in SUBMENUS:
                    sub = QMenu(label, menu)
                    sub.setObjectName("mainPopup")
                    sub.aboutToShow.connect(lambda name=key: self.populate(name))
                    self.submenus[key] = sub
                    self.actions[key] = menu.addMenu(sub)
                    continue
                action = QAction(label, window)
                self.actions[key] = action
                action.setObjectName("action_" + key)
                action.setMenuRole(special.get(key, roles.NoRole))
                action.setCheckable(key in SWITCHES)
                action.setShortcuts([QKeySequence(keys) for keys in sequences])
                action.setIconText(QUICK.get(key, label))
                shortcut = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                action.setToolTip(label + ("  " + shortcut if shortcut else ""))
                action.triggered.connect(lambda checked=False, name=key: window.perform(name))
                menu.addAction(action)
        self.toolbar = QToolBar("ツールバー", window)
        self.toolbar.setObjectName("quick")
        self.toolbar.setMovable(False)
        self.toolbar.setIconSize(QSize(18, 18))
        window.addToolBar(self.toolbar)
        for key in (
            "dock",
            "-",
            "newDoc",
            "open",
            "save",
            "print",
            "-",
            "undo",
            "redo",
            "-",
            "attach",
            "space",
            "stop",
            "work",
            "palette",
            "-",
            "connections",
        ):
            if key == "-":
                self.toolbar.addSeparator()
            elif key == "space":
                widget = QWidget()
                widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                self.toolbar.addWidget(widget)
            elif key == "stop":
                self.stop_button = QToolButton()
                self.stop_button.setDefaultAction(self.actions[key])
                self.stop = self.toolbar.addWidget(self.stop_button)
                self.stop.setVisible(False)
            else:
                action = self.actions[key]
                self.toolbar.addAction(action)
        self.reflow(window.width())

    def reflow(self, width):
        style = Qt.ToolButtonStyle
        for key in ("open", "save", "attach", "work", "palette", "connections", "stop"):
            button = (
                self.stop_button
                if key == "stop"
                else self.toolbar.widgetForAction(self.actions[key])
            )
            mode = style.ToolButtonTextBesideIcon
            if width < 925 and key in ("open", "save", "attach", "palette"):
                mode = style.ToolButtonIconOnly
            if width < 800:
                mode = style.ToolButtonIconOnly
            button.setToolButtonStyle(mode)

    def colors(self, dark):
        for key in STROKES.keys() & self.actions.keys():
            color = (
                ("#83e8c1" if dark else "#087052")
                if key in {"work", "connections"}
                else ("#d3e7df" if dark else "#385148")
            )
            self.actions[key].setIcon(icon(key, color))

    def populate(self, name):
        menu, window = self.submenus[name], self.window
        menu.clear()
        tab = window.current
        if not tab:
            return
        if name == "recent":
            for path in window.files.recent:
                action = menu.addAction(str(path).replace("&", "&&"))
                action.triggered.connect(lambda checked=False, p=path: window.files.open(tab, p))
            menu.addSeparator()
            menu.addAction("一覧を消去").triggered.connect(window.files.recent.clear)
            return
        key = "mode" if name == "modes" else "profile"
        for value, text in tab.state.get(name, []):
            action = menu.addAction(text.replace("&", "&&"))
            if key == "mode":
                action.setCheckable(True)
                action.setChecked(value == tab.state.get("mode"))
            action.triggered.connect(lambda checked=False, val=value: window.select(key, val))
