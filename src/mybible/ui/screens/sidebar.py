"""Left menu: places to go, translation shortcuts and window commands."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QScrollArea, QVBoxLayout, QWidget

from mybible.domain.bible import BibleTranslation

TOP = (("dashboard", "⌂", "대시보드"),)
# The menu follows the order of use: read, record, study, then media.
GROUPS = (
    ("읽기", (
        ("bible", "✝", "성경"), ("history", "↺", "최근에 읽은 곳"), ("bookmarks", "★", "즐겨찾기"),
        ("plan", "☑", "성경통독표"),
    )),
    ("기록", (("memo", "✎", "노트"), ("documents", "▤", "문서"), ("library", "▥", "서재"))),
    ("연구", (
        ("search", "⌕", "검색"), ("parallel", "⇄", "역본 비교"), ("psalms", "♬", "시편 탐색기"),
        ("units", "≒", "단위 변환기"),
    )),
    ("미디어 · 관리", (("hymns", "♪", "찬송"), ("video", "▶", "낭독 영상"))),
)
BOTTOM = (
    ("help", "?", "도움말"), ("backup", "⟳", "백업"), ("settings", "✱", "설정"), ("theme", "◐", "테마"),
)
_CHECKABLE = {"dashboard", "library", "bible", "documents", "bookmarks", "psalms", "units", "help", "plan"}
WIDE, NARROW = 220, 52
# The translation buttons in the order and under the names the family uses.
TRANSLATIONS = (
    ("kor-krv-user", "개역개정"), ("KLB", "현대인의 성경"), ("BARUN", "바른성경"), ("EASY", "쉬운성경"),
    ("NKSV", "표준새번역"), ("HDB", "현대어성경"), ("KJV", "KJV"), ("NIV", "NIV (1984)"),
)
_ORDER = {key: place for place, (key, _) in enumerate(TRANSLATIONS)}
_NAMES = dict(TRANSLATIONS)


class Sidebar(QFrame):
    chosen = Signal(str)  # a key of PAGES or BOTTOM
    translation_chosen = Signal(str)
    toggle_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("sidebar", True)
        self.collapsed = False
        self.buttons: dict[str, QPushButton] = {}
        self._labels: dict[QPushButton, tuple[str, str]] = {}
        middle = QWidget()
        inner = QVBoxLayout(middle)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(1)
        for key, icon, label in TOP:
            inner.addWidget(self._button(key, icon, label))
        for _, items in GROUPS:
            inner.addSpacing(14)  # groups are told apart by the gap alone
            for key, icon, label in items:
                inner.addWidget(self._button(key, icon, label))
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFixedHeight(1)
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
        # The fold button belongs to the menu it folds, and stays put in both states.
        self.toggle_button = QPushButton()
        self.toggle_button.setProperty("toggle", True)
        self.toggle_button.clicked.connect(lambda _=False: self.toggle_requested.emit())
        top = QHBoxLayout()
        top.addStretch()
        top.addWidget(self.toggle_button)
        layout.addLayout(top)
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
        # One that is not listed goes after the others, under its own short name.
        for translation in sorted(translations, key=lambda t: _ORDER.get(t.translation_id, len(_ORDER))):
            button = QPushButton()
            button.setToolTip(translation.name)
            button.setAccessibleName(translation.name)
            button.setCheckable(True)
            button.setChecked(translation.translation_id == current)
            button.setProperty("translation", translation.translation_id)
            button.clicked.connect(lambda _=False, key=translation.translation_id: self.translation_chosen.emit(key))
            self._labels[button] = ("▪", _NAMES.get(translation.translation_id, translation.abbreviation))
            self._show_text(button)
            self._translations.addWidget(button)
            # Only once it has a parent: shown without one, it opens a window of its own.
            button.setVisible(not self.collapsed)  # a folded menu has no room for names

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
        label = "왼쪽 메뉴 펼치기" if collapsed else "왼쪽 메뉴 접기"
        self.toggle_button.setText("»" if collapsed else "«")
        self.toggle_button.setToolTip(label)
        self.toggle_button.setAccessibleName(label)
        for button in self._labels:
            self._show_text(button)
        for index in range(self._translations.count()):
            self._translations.itemAt(index).widget().setVisible(not collapsed)
