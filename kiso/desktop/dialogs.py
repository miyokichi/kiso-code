"""Host-controlled, plain-text prompts for local desktop operations."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox


def message(parent, title, text, *, confirm="", error=False):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setIcon(QMessageBox.Icon.Warning if error or confirm else QMessageBox.Icon.Information)
    if confirm:
        yes = box.addButton(confirm, QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is yes
    box.addButton("閉じる", QMessageBox.ButtonRole.AcceptRole)
    box.exec()
    return False


def save_choice(parent, name, *, can_save):
    """Return an explicit decision. A closed box or Escape never discards a document."""
    box = QMessageBox(parent)
    box.setWindowTitle("資料を閉じる")
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(f"「{name}」の変更を保存しますか？")
    if not can_save:
        box.setInformativeText("保存するには空でない本文を 10 万文字以内で入力してください。")
    box.setIcon(QMessageBox.Icon.Question)
    save = box.addButton("保存", QMessageBox.ButtonRole.AcceptRole)
    save.setEnabled(can_save)
    discard = box.addButton("保存しない", QMessageBox.ButtonRole.DestructiveRole)
    cancel = box.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(save if can_save else cancel)
    box.setEscapeButton(cancel)
    box.exec()
    if box.clickedButton() is save:
        return "save"
    return "discard" if box.clickedButton() is discard else "cancel"
