"""The Bible area: reading tabs over one reader, with an optional second pane."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QSplitter, QTabBar, QVBoxLayout, QWidget

from mybible.application.bible_reader import BibleReaderService
from mybible.ui.screens.bible_reader import BibleReaderWidget, ghost_button


class BibleWorkspace(QWidget):
    """A tab remembers a translation and a place; the one reader shows the current tab."""

    def __init__(self, reader: BibleReaderWidget, service: BibleReaderService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.reader = reader
        self._service = service
        self.second: BibleReaderWidget | None = None
        self.sync_check: QCheckBox | None = None
        self._applying = False
        self._current = 0

        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.setDocumentMode(True)
        self.tabs.addTab("")  # a single tab has no close button
        self.tabs.setTabData(0, self._state())
        self.add_button = ghost_button("＋", "새 탭 (Ctrl+T)", self.new_tab)
        self.split_button = ghost_button("화면 분할", "두 본문을 나란히 놓기")
        self.split_button.setCheckable(True)

        self.tab_row = QHBoxLayout()
        self.tab_row.setContentsMargins(0, 0, 0, 0)
        self.tab_row.addWidget(self.tabs)
        self.tab_row.addWidget(self.add_button)
        self.tab_row.addStretch()
        self.tab_row.addWidget(reader.translation_combo)
        self.tab_row.addWidget(self.split_button)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(reader)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(self.tab_row)
        layout.addWidget(self.splitter, 1)

        self.tabs.currentChanged.connect(self._switch)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.split_button.toggled.connect(self.set_split)
        reader.chapter_changed.connect(self._remember)
        self._label(0)

    # -- tabs -------------------------------------------------------------
    def _state(self) -> dict:
        reader = self.reader
        return {"translation": reader.translation_combo.currentData(), "book": reader.book_id, "chapter": reader.chapter}

    def _label(self, index: int) -> None:
        state = self.tabs.tabData(index) or {}
        short = next((t.abbreviation for t in self.reader.translations() if t.translation_id == state.get("translation")), "")
        where = f"{self.reader.book_name(state['book'])} {state['chapter']}장" if state.get("chapter") else "성경"
        self.tabs.setTabText(index, f"{where} · {short}" if short else where)
        self.tabs.setTabsClosable(self.tabs.count() > 1)

    def _remember(self, *_) -> None:
        if not self._applying:
            self.tabs.setTabData(self._current, self._state())
            self._label(self._current)
            self._follow()

    def _apply(self, state: dict) -> None:
        reader = self.reader
        self._applying = True
        try:
            index = reader.translation_combo.findData(state.get("translation"))
            if index >= 0:
                reader.translation_combo.setCurrentIndex(index)
            if state.get("book") and state.get("chapter"):
                reader.go_to(state["book"], state["chapter"])
        finally:
            self._applying = False
        self._remember()

    def _switch(self, index: int) -> None:
        if index < 0 or self._applying:
            return
        self._current = index
        self._apply(self.tabs.tabData(index) or self._state())

    def new_tab(self) -> None:
        state = self._state()
        self._applying = True
        index = self.tabs.addTab("")
        self.tabs.setTabData(index, state)
        self._applying = False
        self._label(index)
        self.tabs.setCurrentIndex(index)

    def close_tab(self, index: int) -> None:
        if self.tabs.count() < 2:
            return
        current = self.tabs.currentIndex()
        self._applying = True
        self.tabs.removeTab(index)
        self._applying = False
        self._current = self.tabs.currentIndex()
        self._label(self._current)
        if index == current:
            self._apply(self.tabs.tabData(self._current))

    def tab_states(self) -> list[dict]:
        return [self.tabs.tabData(index) for index in range(self.tabs.count())]

    def restore_tabs(self, states: list[dict], current: int) -> None:
        states = [s for s in states if isinstance(s, dict)]
        if not states:
            return
        self._applying = True
        while self.tabs.count() > 1:
            self.tabs.removeTab(1)
        self.tabs.setTabData(0, states[0])
        for state in states[1:]:
            self.tabs.setTabData(self.tabs.addTab(""), state)
        current = current if 0 <= current < len(states) else 0
        self.tabs.setCurrentIndex(current)
        self._applying = False
        for index in range(len(states)):
            self._label(index)
        self._current = current
        self._apply(states[current])

    # -- second pane ------------------------------------------------------
    def set_split(self, on: bool) -> None:
        if self.split_button.isChecked() != on:
            self.split_button.setChecked(on)
            return
        if on and self.second is None:
            self.second = BibleReaderWidget(self._service, compact=True)
            self.sync_check = QCheckBox("연동")
            self.sync_check.setChecked(True)
            self.sync_check.setToolTip("왼쪽 본문을 넘기면 함께 넘어갑니다")
            self.sync_check.toggled.connect(lambda _: self._follow())
            self.second.view_toolbar.addWidget(self.sync_check)
            main = self.reader.translation_combo.currentData()
            other = next((t.translation_id for t in self.reader.translations() if t.translation_id != main), main)
            self.second.translation_combo.setCurrentIndex(self.second.translation_combo.findData(other))
            self.splitter.addWidget(self.second)
            self.second.verse_list.set_theme(self.reader.verse_list.theme)
            self.second.verse_list.set_font_size(self.reader.verse_list.font_size)
            self.splitter.setSizes([500, 500])
        if self.second is not None:
            self.second.setVisible(on)
            self._follow()

    def _follow(self) -> None:
        reader = self.reader
        if self.second is None or not self.split_button.isChecked() or not self.sync_check.isChecked():
            return
        if reader.chapter is not None:
            self.second.go_to(reader.book_id, reader.chapter)

    def reload(self) -> None:
        if self.second is not None:
            self.second.reload()
