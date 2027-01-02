"""Right-hand QT workspace: memo cards, with the editor beside them (below when narrow).

The editor is shown only while a note is being written or read.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox, QSplitter, QVBoxLayout, QWidget

from mybible.application.qt import QTService
from mybible.domain.bible import BibleReference, BibleVerse
from mybible.errors import MyBibleError
from mybible.storage.qt_repository import QTRepository
from mybible.storage.study_repository import StudyRepository
from mybible.ui.screens.bible_reader import ghost_button
from mybible.ui.screens.qt_editor import QuickQTWidget
from mybible.ui.screens.qt_list import QTListWidget

_SIDE_BY_SIDE = 520  # narrower panels put the list above the editor

_FILE_ERRORS = (OSError, UnicodeError, sqlite3.Error, MyBibleError)


class QTPanel(QWidget):
    """One editor instance is kept for the app's lifetime, so drafts survive layout changes."""

    changed = Signal()

    def __init__(
        self,
        service: QTService,
        repository: QTRepository,
        format_reference: Callable[[BibleReference], str],
        verse_texts: Callable[[BibleReference], list[BibleVerse]],
        parent: QWidget | None = None,
        study: StudyRepository | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self.list = QTListWidget(repository, study=study, format_reference=format_reference)
        self.editor = QuickQTWidget(service, format_reference=format_reference, verse_texts=verse_texts)
        self.new_button = ghost_button("새 노트", "새 노트 작성 (Ctrl+N) / Markdown 가져오기")
        menu = QMenu(self.new_button)
        menu.addAction("새 노트", self.new_qt)
        menu.addAction("Markdown 가져오기…", self.choose_import)
        self.new_button.setMenu(menu)
        self.list.header.addWidget(self.new_button)
        self.list.opened.connect(self.open_qt)
        self.editor.saved.connect(self._after_save)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.list)
        self.splitter.addWidget(self.editor)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([220, 380])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self.list.header)
        layout.addWidget(self.splitter, 1)
        self.resume_button = ghost_button("✎ 작성 중인 노트 이어 쓰기", "닫아 둔 초안 다시 열기", self.show_editor)
        layout.addWidget(self.resume_button)
        self.resume_button.hide()
        self.editor.hide()  # the list has the panel until a note is wanted
        self.editor.close_requested.connect(self.close_editor)

    def show_editor(self) -> None:
        if self.editor.isHidden():
            self.editor.show()
            if self.splitter.sizes()[1] < 100:
                self.splitter.setSizes([220, 420])
        self.resume_button.hide()

    def close_editor(self) -> None:
        """Put the editor away. An unsaved draft stays in it and can be taken up again."""
        self.editor.hide()
        self.list.select(None)
        self.list.list_widget.setFocus()
        self.resume_button.setVisible(self.editor.is_dirty)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        wanted = Qt.Orientation.Horizontal if self.width() >= _SIDE_BY_SIDE else Qt.Orientation.Vertical
        if self.splitter.orientation() != wanted:
            self.splitter.setOrientation(wanted)
            self.splitter.setSizes([220, 420])

    def set_wide(self, wide: bool) -> None:
        if wide:
            self.show_editor()
        self.list.setVisible(not wide)
        self.list.search_input.setVisible(not wide)
        self.new_button.setVisible(not wide)
        self.editor.set_compact(not wide)

    def new_qt(self) -> None:
        if self.editor.confirm_discard():
            self.editor.new_document()
            self.list.select(None)
            self.show_editor()
            self.editor.markdown_input.setFocus()

    def open_qt(self, qt_id: str) -> None:
        if self.editor.is_dirty:
            self.show_editor()  # let the draft be seen before asking about it
        if qt_id == self.editor.qt_id and self.editor.is_dirty:
            return
        if not self.editor.confirm_discard():
            self.list.select(self.editor.qt_id)
            return
        try:
            document = self._service.get(qt_id)
        except _FILE_ERRORS as error:
            QMessageBox.warning(self, "노트를 열지 못함", str(error))
            return
        if document is not None:
            self.editor.load(document)
            self.show_editor()
            self.list.select(qt_id)

    def choose_import(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Markdown 가져오기", filter="Markdown (*.md *.markdown *.txt)")
        if filename:
            self.import_file(Path(filename))

    def import_file(self, path: Path) -> None:
        if not self.editor.confirm_discard():
            return
        try:
            document = self._service.import_markdown(path)
        except _FILE_ERRORS as error:
            QMessageBox.warning(self, "가져오지 못함", str(error))
            return
        self.editor.load(document)
        self.show_editor()
        self._after_save(document.qt_id)

    def _after_save(self, qt_id: str) -> None:
        self.list.refresh()
        self.list.select(qt_id)
        self.changed.emit()
