"""Browse and edit the narration videos of every chapter, for each Bible edition.

The select boxes and the tree edit the same links and follow each other.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox,
    QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from mybible.domain.video import EDITIONS, ChapterVideo, format_time, parse_video_url, read_link
from mybible.storage.video_repository import VideoRepository
from mybible.ui.screens.bible_reader import BibleReaderWidget, ghost_button

_KEY = Qt.ItemDataRole.UserRole  # (edition, book_id, chapter) on chapter rows
_NAME, _URL, _START = range(3)


class _ReadOnly(QStyledItemDelegate):
    def createEditor(self, parent, option, index):  # noqa: N802 - Qt override
        return None


class VideoManagerDialog(QDialog):
    def __init__(self, reader: BibleReaderWidget, repository: VideoRepository, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reader = reader
        self._repository = repository
        self._videos = repository.all()
        self._books = reader.books()
        self._items: dict[tuple[str, str, int], QTreeWidgetItem] = {}
        self.setWindowTitle("낭독 영상 연결")
        self.resize(820, 640)

        self.edition_combo, self.book_combo, self.chapter_combo = QComboBox(), QComboBox(), QComboBox()
        for edition, name in EDITIONS.items():
            self.edition_combo.addItem(name, edition)
        for book in self._books:
            self.book_combo.addItem(book.name_ko, book.book_id)
        self.url_input, self.start_input = QLineEdit(), QLineEdit()
        self.url_input.setPlaceholderText("https://youtu.be/…")
        self.start_input.setPlaceholderText("시작 (예: 1:30)")
        self.start_input.setMaximumWidth(130)
        self.save_button = ghost_button("저장", "선택한 장에 이 주소를 연결", self.save)
        self.save_button.setDefault(True)
        self.delete_button = ghost_button("연결 해제", "선택한 장의 영상 연결 삭제", self.delete)
        self.message_label = QLabel()
        self.message_label.setWordWrap(True)
        self.linked_check = QCheckBox("연결된 장만 보기")

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["성경 / 책 / 장", "영상 주소", "시작"])
        self.tree.setItemDelegateForColumn(_NAME, _ReadOnly(self.tree))
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(_URL, QHeaderView.ResizeMode.Stretch)
        self.tree.setColumnWidth(_NAME, 240)
        self.tree.setColumnWidth(_START, 90)

        selectors = QHBoxLayout()
        for widget in (self.edition_combo, self.book_combo, self.chapter_combo):
            selectors.addWidget(widget)
        selectors.addStretch(1)
        editor = QHBoxLayout()
        editor.addWidget(self.url_input, 1)
        for widget in (self.start_input, self.save_button, self.delete_button):
            editor.addWidget(widget)
        self.restore_button = ghost_button("기본값 복원", "영상 연결을 기본값으로 되돌리기", lambda: None)
        menu = QMenu(self.restore_button)
        for label, depth in (("선택한 장", 3), ("선택한 책", 2), ("선택한 성경 전체", 1), ("전체 (개역개정 + KJV)", 0)):
            menu.addAction(label, lambda depth=depth: self.restore(depth))
        self.restore_button.setMenu(menu)
        self.export_button = ghost_button("기본 데이터로 내보내기…", "배포용: 지금의 연결 전체를 새 기본값으로 만들고 파일로 저장", self.export_defaults)
        footer = QHBoxLayout()
        footer.addWidget(QLabel("주소·시작 칸을 더블클릭하면 바로 고칠 수 있습니다. 주소를 지우면 연결이 해제됩니다."), 1)
        footer.addWidget(self.restore_button)
        footer.addWidget(self.export_button)
        footer.addWidget(ghost_button("닫기", "창 닫기", self.accept))
        layout = QVBoxLayout(self)
        layout.addLayout(selectors)
        layout.addLayout(editor)
        layout.addWidget(self.message_label)
        layout.addWidget(self.linked_check)
        layout.addWidget(self.tree, 1)
        layout.addLayout(footer)

        self._build_tree()
        self.edition_combo.currentIndexChanged.connect(lambda _: self._fill_chapters())
        self.book_combo.currentIndexChanged.connect(lambda _: self._fill_chapters())
        self.chapter_combo.currentIndexChanged.connect(lambda _: self._show_selected())
        self.tree.currentItemChanged.connect(lambda item, _: self._from_tree(item))
        self.tree.itemChanged.connect(self._edited)
        self.linked_check.toggled.connect(lambda _: self._apply_filter())
        self.select(reader.edition(), reader.book_id, reader.chapter or 1)

    # -- select boxes -------------------------------------------------------
    def selected(self) -> tuple[str, str, int] | None:
        chapter = self.chapter_combo.currentData()
        if chapter is None:
            return None
        return self.edition_combo.currentData(), self.book_combo.currentData(), chapter

    def select(self, edition: str, book_id: str | None, chapter: int) -> None:
        for combo, value in ((self.edition_combo, edition), (self.book_combo, book_id)):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(combo.findData(value), 0))
            combo.blockSignals(False)
        self._fill_chapters(chapter)

    def _fill_chapters(self, chapter: int | None = None) -> None:
        chapter = chapter or self.chapter_combo.currentData()
        edition, book_id = self.edition_combo.currentData(), self.book_combo.currentData()
        self.chapter_combo.blockSignals(True)
        self.chapter_combo.clear()
        for number in self._reader.chapters_of(edition, book_id) if book_id else []:
            self.chapter_combo.addItem(f"{number}장", number)
        self.chapter_combo.setCurrentIndex(max(self.chapter_combo.findData(chapter), 0))
        self.chapter_combo.blockSignals(False)
        self._show_selected()

    def _show_selected(self) -> None:
        key = self.selected()
        video = self._videos.get(key) if key else None
        self.url_input.setText(_url(video))
        self.start_input.setText(format_time(video.start_seconds) if video else "")
        self.save_button.setEnabled(key is not None)
        self.delete_button.setEnabled(video is not None)
        self.message_label.setText("")
        item = self._items.get(key)
        if item is not None and self.tree.currentItem() is not item:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(item)
            self.tree.blockSignals(False)
            self.tree.scrollToItem(item)

    def save(self) -> None:
        key = self.selected()
        if key is None:
            return
        message = self._store(key, self.url_input.text(), self.start_input.text())
        if message is None:
            self._show_selected()
            message = "저장했습니다."
        self.message_label.setText(message)

    def delete(self) -> None:
        key = self.selected()
        if key is not None:
            self._remove(key)
            self._show_selected()
            self.message_label.setText("연결을 해제했습니다.")

    # -- defaults -----------------------------------------------------------
    def restore(self, depth: int) -> None:
        """Restore the selected chapter (3), book (2), edition (1) or everything (0)."""
        key = self.selected()
        if key is None and depth:
            return
        scope = key[:depth] if depth else ()
        changes = self._repository.differences(*scope)
        if not changes:
            self.message_label.setText("이미 기본값과 같습니다.")
            return
        names = [EDITIONS[scope[0]]] if scope else ["전체"]
        if depth > 1:
            names.append(self._reader.book_name(scope[1]))
        if depth > 2:
            names.append(f"{scope[2]}장")
        removed = sum(video is None for video in changes.values())
        detail = f"\n이 중 {removed}개 장은 기본값에 없어 연결이 해제됩니다." if removed else ""
        if not self._confirm("기본값 복원", f"{' '.join(names)}: {len(changes)}개 장의 영상 연결을 기본값으로 되돌립니다.{detail}"):
            return
        self._repository.restore(changes)
        self._videos = self._repository.all()
        for changed in changes:
            if changed in self._items:
                self._fill_row(changed)
        self._count()
        self._apply_filter()
        self._show_selected()
        self.message_label.setText(f"{len(changes)}개 장을 기본값으로 되돌렸습니다.")

    def export_defaults(self) -> None:
        """For whoever maintains the content: publish the links as they are now."""
        if not self._videos:
            self.message_label.setText("내보낼 영상 연결이 없습니다.")
            return
        text = f"지금의 영상 연결 {len(self._videos)}개가 새 기본값이 됩니다.\n이전 기본값은 바뀝니다."
        if not self._confirm("기본 데이터로 내보내기", text):
            return
        path = self._choose_export_path()
        if path is None:
            return
        try:
            count = self._repository.export(path)
        except OSError as error:
            self.message_label.setText(f"내보내지 못했습니다: {error}")
            return
        self.message_label.setText(f"{count}개를 기본값으로 저장하고 내보냈습니다: {path}")

    def _choose_export_path(self) -> Path | None:
        name, _ = QFileDialog.getSaveFileName(
            self, "기본 영상 목록 저장", str(self._repository.shipped_file), "CSV 파일 (*.csv)"
        )
        return Path(name) if name else None

    def _confirm(self, title: str, text: str) -> bool:
        buttons = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        answer = QMessageBox.question(self, title, f"{text}\n계속할까요?", buttons, QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    # -- tree ---------------------------------------------------------------
    def item(self, edition: str, book_id: str, chapter: int) -> QTreeWidgetItem:
        return self._items[edition, book_id, chapter]

    def _build_tree(self) -> None:
        for edition in EDITIONS:
            root = QTreeWidgetItem(self.tree)
            root.setData(_NAME, _KEY, edition)
            for book in self._books:
                branch = QTreeWidgetItem(root)
                branch.setData(_NAME, _KEY, book.book_id)
                for chapter in self._reader.chapters_of(edition, book.book_id):
                    leaf = QTreeWidgetItem(branch)
                    leaf.setText(_NAME, f"{chapter}장")
                    leaf.setData(_NAME, _KEY, (edition, book.book_id, chapter))
                    leaf.setFlags(leaf.flags() | Qt.ItemFlag.ItemIsEditable)
                    self._items[edition, book.book_id, chapter] = leaf
                    self._fill_row((edition, book.book_id, chapter))
        self._count()

    def _fill_row(self, key: tuple[str, str, int]) -> None:
        video = self._videos.get(key)
        item = self._items[key]
        self.tree.blockSignals(True)
        item.setText(_URL, _url(video))
        item.setText(_START, format_time(video.start_seconds) if video else "")
        self.tree.blockSignals(False)

    def _count(self) -> None:
        """Show how many chapters are linked on every edition and book row."""
        self.tree.blockSignals(True)
        for root in _children(self.tree.invisibleRootItem()):
            total = linked = 0
            for branch in _children(root):
                keys = [leaf.data(_NAME, _KEY) for leaf in _children(branch)]
                count = sum(key in self._videos for key in keys)
                name = self._reader.book_name(branch.data(_NAME, _KEY))
                branch.setText(_NAME, f"{name} ({count} / {len(keys)})")
                total, linked = total + len(keys), linked + count
            root.setText(_NAME, f"{EDITIONS[root.data(_NAME, _KEY)]} ({linked} / {total}장)")
        self.tree.blockSignals(False)

    def _apply_filter(self) -> None:
        only_linked = self.linked_check.isChecked()
        for root in _children(self.tree.invisibleRootItem()):
            for branch in _children(root):
                shown = 0
                for leaf in _children(branch):
                    hidden = only_linked and leaf.data(_NAME, _KEY) not in self._videos
                    leaf.setHidden(hidden)
                    shown += not hidden
                branch.setHidden(shown == 0)

    def _from_tree(self, item: QTreeWidgetItem | None) -> None:
        key = item.data(_NAME, _KEY) if item else None
        if isinstance(key, (tuple, list)):
            self.select(*key)

    def _edited(self, item: QTreeWidgetItem, column: int) -> None:
        data = item.data(_NAME, _KEY)
        if not isinstance(data, (tuple, list)) or column == _NAME:
            return
        key = tuple(data)
        video = self._videos.get(key)
        message = None
        if column == _URL:
            url = item.text(_URL).strip()
            parsed = parse_video_url(url)
            if not url:
                self._remove(key)
            else:
                # Re-typing the same video keeps its start time unless the address names one.
                keep = video and parsed and parsed == (video.video_id, 0)
                message = self._store(key, url, format_time(video.start_seconds) if keep else "")
        elif video is None:
            message = "영상 주소를 먼저 입력하세요."
        else:
            message = self._store(key, _url(video), item.text(_START))
        self._fill_row(key)
        self.select(*key)
        self.message_label.setText(message or "저장했습니다.")

    # -- links --------------------------------------------------------------
    def _store(self, key: tuple[str, str, int], url: str, start: str) -> str | None:
        link = read_link(url, start)
        if isinstance(link, str):
            return link
        edition, book_id, chapter = key
        video = ChapterVideo(book_id, chapter, *link, edition=edition)
        self._repository.save(video)
        self._videos[key] = video
        self._refresh(key)
        return None

    def _remove(self, key: tuple[str, str, int]) -> None:
        edition, book_id, chapter = key
        self._repository.delete(book_id, chapter, edition)
        self._videos.pop(key, None)
        self._refresh(key)

    def _refresh(self, key: tuple[str, str, int]) -> None:
        if key in self._items:
            self._fill_row(key)
        self._count()
        self._apply_filter()


def _url(video: ChapterVideo | None) -> str:
    return f"https://youtu.be/{video.video_id}" if video else ""


def _children(item: QTreeWidgetItem):
    return (item.child(row) for row in range(item.childCount()))
