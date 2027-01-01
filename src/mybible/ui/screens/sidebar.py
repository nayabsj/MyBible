"""Left menu: places to go, translation shortcuts and window commands."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget

from mybible.domain.bible import BibleTranslation

PAGES = (
    ("dashboard", "⌂", "대시보드"), ("library", "▥", "서재"), ("search", "⌕", "검색"), ("bible", "✝", "성경"),
    ("memo", "✎", "노트"), ("documents", "▤", "문서"), ("bookmarks", "★", "즐겨찾기"), ("psalms", "♬", "시편 탐색기"),
    ("units", "≒", "단위 변환기"), ("parallel", "⇄", "역본 비교"), ("hymns", "♪", "찬송"), ("video", "▶", "낭독 영상"),
    ("plan", "☑", "성경통독표"),
)
BOTTOM = (
    ("help", "?", "도움말"), ("backup", "⟳", "백업"), ("settings", "✱", "설정"), ("theme", "◐", "테마"),
)
_CHECKABLE = {"dashboard", "library", "bible", "documents", "bookmarks", "psalms", "units", "help", "plan"}
WIDE, NARROW = 176, 52


class Sidebar(QFrame):
    chosen = Signal(str)  # a key of PAGES or BOTTOM
    translation_chosen = Signal(str)
    find_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("sidebar", True)
        self.collapsed = False
        self.buttons: dict[str, QPushButton] = {}
        self._labels: dict[QPushButton, tuple[str, str]] = {}
        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText("구절 또는 검색어")
        self.find_input.returnPressed.connect(lambda: self.find_requested.emit(self.find_input.text()))

        middle = QWidget()
        inner = QVBoxLayout(middle)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(1)
        for key, icon, label in PAGES:
            inner.addWidget(self._button(key, icon, label))
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        inner.addWidget(line)
        self._translations = QVBoxLayout()
        self._translations.setSpacing(1)
        inner.addLayout(self._translations)
        inner.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(middle)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 8, 6, 8)
        layout.setSpacing(1)
        layout.addWidget(self.find_input)
        layout.addWidget(scroll, 1)
        for key, icon, label in BOTTOM:
            layout.addWidget(self._button(key, icon, label))
        self.set_collapsed(False)

    def _button(self, key: str, icon: str, label: str) -> QPushButton:
        button = QPushButton()
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.setCheckable(key in _CHECKABLE)
        button.clicked.connect(lambda _=False, key=key: self.chosen.emit(key))
        self.buttons[key] = button
        self._labels[button] = (icon, label)
        self._show_text(button)
        return button

    def _show_text(self, button: QPushButton) -> None:
        icon, label = self._labels[button]
        button.setText(icon if self.collapsed else f"{icon}  {label}")

    def set_translations(self, translations: list[BibleTranslation], current: str | None) -> None:
        while self._translations.count():
            widget = self._translations.takeAt(0).widget()
            self._labels.pop(widget, None)
            widget.deleteLater()
        for translation in translations:
            button = QPushButton()
            button.setToolTip(translation.name)
            button.setAccessibleName(translation.name)
            button.setCheckable(True)
            button.setChecked(translation.translation_id == current)
            button.setProperty("translation", translation.translation_id)
            button.clicked.connect(lambda _=False, key=translation.translation_id: self.translation_chosen.emit(key))
            self._labels[button] = ("▪", translation.abbreviation)
            self._show_text(button)
            button.setVisible(not self.collapsed)  # a folded menu has no room for names
            self._translations.addWidget(button)

    def mark_translation(self, current: str | None) -> None:
        for index in range(self._translations.count()):
            button = self._translations.itemAt(index).widget()
            button.setChecked(button.property("translation") == current)

    def mark_page(self, page: str) -> None:
        for key in _CHECKABLE:
            self.buttons[key].setChecked(key == page)

    def set_collapsed(self, collapsed: bool) -> None:
        self.collapsed = collapsed
        self.setFixedWidth(NARROW if collapsed else WIDE)
        self.find_input.setVisible(not collapsed)
        for button in self._labels:
            self._show_text(button)
        for index in range(self._translations.count()):
            self._translations.itemAt(index).widget().setVisible(not collapsed)
