"""Private QT list with search over title, body and tags."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from mybible.storage.qt_repository import QTRepository


class QTListWidget(QWidget):
    opened = Signal(str)  # qt_id

    def __init__(self, repository: QTRepository, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._repository = repository
        self._chapter: tuple[str, int] | None = None
        self.search_input, self.list_widget = QLineEdit(), QListWidget()
        self.search_input.setPlaceholderText("제목, 본문, 태그 검색")
        self.chapter_only = QCheckBox("이 장만")
        self.empty_label = QLabel()
        self.empty_label.setProperty("role", "secondary")
        self.empty_label.setWordWrap(True)
        self.search_input.textChanged.connect(lambda _: self.refresh())
        self.chapter_only.toggled.connect(lambda _: self.refresh())
        self.list_widget.itemClicked.connect(self._open)
        self.list_widget.itemActivated.connect(self._open)
        self.header = QHBoxLayout()
        self.header.addWidget(self.search_input, 1)
        self.header.addWidget(self.chapter_only)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addLayout(self.header)
        layout.addWidget(self.empty_label)
        layout.addWidget(self.list_widget, 1)
        self.refresh()

    def set_chapter(self, book_id: str, chapter: int) -> None:
        self._chapter = (book_id, chapter)
        if self.chapter_only.isChecked():
            self.refresh()

    def refresh(self) -> None:
        self.list_widget.clear()
        chapter = self._chapter if self.chapter_only.isChecked() else None
        for item in self._repository.list_summaries(self.search_input.text(), *(chapter or ())):
            visibility = "🔒 비공개" if item.visibility == "private" else "👥 공유"
            label = f"{item.title}\n{item.updated_at.astimezone().date().isoformat()} · {visibility}"
            row = QListWidgetItem(label)
            row.setData(256, item.qt_id)
            self.list_widget.addItem(row)
        filtered = bool(chapter or self.search_input.text().strip())
        self.empty_label.setText("조건에 맞는 QT가 없습니다." if filtered else "아직 QT가 없습니다. 절을 선택하고 아래에 작성해 보세요.")
        self.empty_label.setVisible(self.list_widget.count() == 0)

    def select(self, qt_id: str | None) -> None:
        self.list_widget.clearSelection()
        for row in range(self.list_widget.count()):
            if self.list_widget.item(row).data(256) == qt_id:
                self.list_widget.setCurrentRow(row)

    def _open(self, item: QListWidgetItem) -> None:
        self.opened.emit(item.data(256))
