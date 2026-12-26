"""The same palette and mark as the conversation view. No external icon or font files."""

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

STROKES = {
    "closeTab": "M6 6l12 12M6 18 18 6",
    "dock": "M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2 M9 4v16",
    "new": "M5 12h14M12 5v14",
    "newDoc": "M5 3h9l5 5v13H5zM14 3v5h5M12 11v6M9 14h6",
    "folder": "M2 7V5q0-1 1-1h6l3 3h9q1 0 1 1v10q0 2-2 2H4q-2 0-2-2z",
    "open": "M3 19V5q0-1 1-1h5l3 3h7q1 0 1 1v2M3 19l3-9h16l-3 9z",
    "save": "M4 3h13l4 4v14H3V3zM7 3v6h9V3M7 21v-8h10v8",
    "attach": "M15 7l-8 8c-2 2 1 5 3 3l10-10c4-4-2-10-6-6L3 13c-5 5 3 13 8 8l9-9",
    "print": "M6 9V3h12v6M6 17H2V9h20v8h-4M6 14h12v7H6zM18 12h1",
    "undo": "M9 5L3 11l6 6M3 11h10q7 0 8 8",
    "redo": "M15 5l6 6-6 6m6-6H11q-7 0-8 8",
    "search": "M17 10a7 7 0 1 1-14 0a7 7 0 1 1 14 0M15 15l6 6",
    "palette": "M5 5h14q2 0 2 2v10q0 2-2 2H5q-2 0-2-2V7q0-2 2-2 M7 9l3 3-3 3m6 0h4",
    "work": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 17.5h7m-3.5-3.5v7",
    "connections": "M3 7h4m6 0h8M7 7a3 3 0 1 1 6 0a3 3 0 1 1-6 0M3 17h9m6 0h3m-9 0a3 3 0 1 1 6 0a3 3 0 1 1-6 0",
    "chat": "M5 4h14q2 0 2 2v9q0 2-2 2H9l-5 4V6q0-2 1-2zM9 9h7m-7 4h4",
    "stop": "M5 5h14v14H5z",
    "reload": "M20 9A8.2 8.2 0 1 0 20 15M20 4v5h-5",
    "theme": "M12 3a9 9 0 1 0 9 9a8 8 0 0 1-9-9",
    "down": "M6 9l6 6 6-6",
}


def vector(body, width, size):
    data = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {width}">{body}</svg>'
    svg = QSvgRenderer(QByteArray(data.encode()))
    pixmap = QPixmap(QSize(size, size) * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    svg.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return pixmap


def icon(key, color="#4a6058", size=18):
    body = (
        f'<path d="{STROKES[key]}" fill="none" stroke="{color}" stroke-width="1.75" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
    )
    return QIcon(vector(body, 24, size))


def logo(size=40):
    body = (
        '<rect width="60" height="60" rx="16" fill="#09664d"/>'
        '<path transform="translate(9 10)" fill="#a7fcd4" '
        'd="M5 4h8v32H5zm12 13L29 4h10L24 20l15 16H28L17 23zM17 4h5l-5 6z"/>'
    )
    return vector(body, 60, size)


def stylesheet(dark=False):
    paper, bg, ink, muted, line, soft, green, wash = (
        ("#192522", "#111a18", "#e8f2ee", "#a4b9b1", "#33433e", "#22342e", "#7fe0bb", "#193e31")
        if dark
        else (
            "#ffffff",
            "#fafbf9",
            "#182925",
            "#5a6b65",
            "#dce3de",
            "#edf3ee",
            "#087052",
            "#e0f3eb",
        )
    )
    return f"""
    QMainWindow#kiso {{ background:{bg}; color:{ink}; }}
    QMainWindow#kiso::separator {{ background:{line}; width:1px; }}
    QMainWindow#kiso::separator:hover {{ background:{green}; }}
    QMenuBar#mainMenu {{ background:{paper};color:{ink};padding:3px 7px }}
    QMenuBar#mainMenu::item {{ padding:4px 8px; border-radius:4px; }}
    QMenuBar#mainMenu::item:selected {{ background:{soft}; }}
    QMenu#mainPopup {{ background:{paper};color:{ink};border:1px solid {line};padding:5px; }}
    QMenu#mainPopup::item {{ padding:6px 32px; border-radius:4px; }}
    QMenu#mainPopup::item:selected {{ background:{wash};color:{green}; }}
    QMenu#mainPopup::item:disabled {{ color:#84958d; }}
    QMenu#mainPopup::separator {{ height:1px;background:{line};margin:4px 9px; }}
    QToolBar#quick {{ background:{paper};border-top:1px solid {line};border-bottom:1px solid {line};padding:5px 10px;spacing:3px; }}
    QToolBar#quick::separator {{ width:1px;background:{line};margin:5px 7px; }}
    QToolBar#quick QToolButton, QToolButton#addTab {{ color:{ink};padding:6px;border:0;border-radius:5px; }}
    QToolBar#quick QToolButton:disabled {{ color:#8c9d96; }}
    QToolBar#quick QToolButton:hover, QToolButton#addTab:hover {{ background:{soft}; }}
    QToolBar#quick QToolButton:checked {{ background:{wash}; }}
    QToolButton#closeTab {{ background:transparent;border:0;border-radius:4px; }}
    QToolButton#closeTab:hover {{ background:{line}; }}
    QToolBar#quick QToolButton:pressed {{ background:{line}; }}
    QTabWidget#tabs::pane {{ border:0;background:{paper}; }}
    QTabWidget#tabs {{ background:{soft}; }}
    QTabBar#tabBar {{ background:{soft}; }}
    QTabBar#tabBar::tab {{ min-width:110px;max-width:220px; padding:9px 12px; background:{soft};color:{muted};border-right:1px solid {line};border-top:2px solid transparent; }}
    QTabBar#tabBar::tab:hover {{ background:{wash}; }}
    QTabBar#tabBar::tab:selected {{ background:{paper};color:{green};border-top:2px solid {green}; }}
    QLabel#loading {{ color:{muted};background:{bg}; }}
    QWidget#warning {{ background:#fff4d2; }}
    QWidget#warning QLabel {{ color:#674800; }}
    QStatusBar#status {{ background:{paper};border-top:1px solid {line};padding:2px 10px;color:{green}; }}
    QStatusBar#status::item {{ border:none; }}
    QStatusBar#status QLabel {{ color:{muted};padding:3px 6px;font-size:12px; }}
    QStatusBar#status QLabel#activity {{ color:{green};font-weight:600; }}
    QWidget#side {{ background:#132924; }}
    QWidget#side QLabel {{ color:#acccc0;font-size:12px; }}
    QWidget#side QLabel#brand {{ color:#f6fffb;font-size:20px;font-weight:700; }}
    QWidget#side QPushButton {{ background:transparent;color:#e4f4ec;border:0;border-radius:7px;padding:8px;text-align:left; }}
    QWidget#side QPushButton:hover {{ background:#26433b; }}
    QWidget#side QPushButton#start {{ color:#103d2f;background:#a1efcc;padding:10px 12px;font-weight:600;text-align:center; }}
    QWidget#side QPushButton#start:hover {{ background:#bbfbdd; }}
    QWidget#side QLineEdit, QWidget#side QComboBox {{ color:#effaf5;background:#1e3831;border:1px solid #34544a;border-radius:7px;padding:7px 8px;selection-background-color:#18765a; }}
    QWidget#side QLineEdit:focus, QWidget#side QComboBox:focus {{ border-color:#87cdad; }}
    QWidget#side QComboBox:disabled {{ color:#8eada2; }}
    QWidget#side QComboBox {{ padding-right:28px; }}
    QWidget#side QComboBox::drop-down {{ border:none;width:0;background:transparent; }}
    QWidget#side QComboBox QAbstractItemView {{ color:#effaf5;background:#1e3831;selection-background-color:#36614e;border:1px solid #45655c; }}
    QWidget#side QListWidget {{ background:transparent;color:#d1e5dc;border:0;outline:0; }}
    QWidget#side QListWidget::item {{ padding:9px 6px;margin:1px 0;border-radius:6px; }}
    QWidget#side QListWidget::item:hover {{ background:#1c3831; }}
    QWidget#side QListWidget::item:selected {{ color:#c6fde1;background:#2a5044; }}
    QWidget#side QScrollBar:vertical {{ background:transparent;width:6px;margin:2px 0; }}
    QWidget#side QScrollBar::handle:vertical {{ background:#426358;border-radius:3px;min-height:25px; }}
    QWidget#side QScrollBar::add-line:vertical, QWidget#side QScrollBar::sub-line:vertical {{ height:0; }}
    """
