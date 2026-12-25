"""Right-hand QT workspace: the list above, the editor below."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFileDialog, QMessageBox, QSplitter, QVBoxLayout, QWidget

from mybible.application.qt import QTService
from mybible.domain.bible import BibleReference, BibleVerse
from mybible.errors import MyBibleError
from mybible.storage.qt_repository import QTRepository
from mybible.ui.screens.bible_reader import ghost_button
from mybible.ui.screens.qt_editor import QuickQTWidget
from mybible.ui.screens.qt_list import QTListWidget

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
    ) -> None:
        super().__init__(parent)
        self._service = service
        self.list = QTListWidget(repository)
        self.editor = QuickQTWidget(service, format_reference=format_reference, verse_texts=verse_texts)
        self.list.header.addWidget(ghost_button("가져오기", "Markdown 파일을 새 QT로 복사", self.choose_import))
        self.list.header.addWidget(ghost_button("새 QT", "새 QT 작성 (Ctrl+N)", self.new_qt))
        self.list.opened.connect(self.open_qt)
        self.editor.saved.connect(self._after_save)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.addWidget(self.list)
        self.splitter.addWidget(self.editor)
        self.splitter.setSizes([180, 440])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.splitter)

    def set_wide(self, wide: bool) -> None:
        self.list.setVisible(not wide)
        self.editor.set_compact(not wide)

    def new_qt(self) -> None:
        if self.editor.confirm_discard():
            self.editor.new_document()
            self.list.select(None)
            self.editor.markdown_input.setFocus()

    def open_qt(self, qt_id: str) -> None:
        if qt_id == self.editor.qt_id and self.editor.is_dirty:
            return
        if not self.editor.confirm_discard():
            self.list.select(self.editor.qt_id)
            return
        try:
            document = self._service.get(qt_id)
        except _FILE_ERRORS as error:
            QMessageBox.warning(self, "QT를 열지 못함", str(error))
            return
        if document is not None:
            self.editor.load(document)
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
        self._after_save(document.qt_id)

    def _after_save(self, qt_id: str) -> None:
        self.list.refresh()
        self.list.select(qt_id)
        self.changed.emit()
