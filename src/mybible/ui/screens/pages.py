"""Pages that take the place of the Bible text: dashboard, library, documents and tools."""

from __future__ import annotations

import math
import shutil
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QBoxLayout, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QScrollArea, QSplitter, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout,
    QWidget,
)

from mybible.domain.reference_data import (
    DEFAULT_UNITS, MODERN_UNITS, PSALM_AUTHORS, PSALM_BOOKS, PSALM_GROUPS, UNITS, psalm_author,
)
from mybible.storage.qt_repository import QTRepository
from mybible.storage.study_repository import StudyRepository
from mybible.ui.components.verse_view import plain_text
from mybible.ui.screens.bible_reader import BibleReaderWidget, ghost_button

_DATA = Qt.ItemDataRole.UserRole
_TEXT_FILES = {".md", ".markdown", ".txt"}


class Page(QWidget):
    place_requested = Signal(str, int, int)  # book_id, chapter, verse
    memo_requested = Signal(str)  # qt_id

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(24, 16, 24, 16)
        self.body.setSpacing(10)
        heading = QLabel(title)
        heading.setProperty("role", "title")
        self.body.addWidget(heading)

    def refresh(self) -> None:
        pass

    def _note(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "secondary")
        label.setWordWrap(True)
        self.body.addWidget(label)
        return label

    def _list(self, heading: str = "") -> QListWidget:
        if heading:
            label = QLabel(heading)
            label.setProperty("role", "heading")
            self.body.addWidget(label)
        widget = QListWidget()
        widget.setWordWrap(True)
        widget.itemClicked.connect(self._open)
        widget.itemActivated.connect(self._open)
        self.body.addWidget(widget, 1)
        return widget

    @staticmethod
    def _add(widget: QListWidget, text: str, data=None) -> None:
        item = QListWidgetItem(text)
        item.setData(_DATA, data)
        widget.addItem(item)

    def _open(self, item: QListWidgetItem) -> None:
        data = item.data(_DATA)
        if isinstance(data, str):
            self.memo_requested.emit(data)
        elif data:
            self.place_requested.emit(*data)


class DashboardPage(Page):
    def __init__(self, reader: BibleReaderWidget, study: StudyRepository | None, notes: QTRepository | None) -> None:
        super().__init__("대시보드")
        self._reader, self._study, self._notes = reader, study, notes
        self.summary = self._note("")
        self.history_list = self._list("최근 읽은 곳")
        self.memo_list = self._list("최근 노트")

    def refresh(self) -> None:
        self.history_list.clear()
        self.memo_list.clear()
        memos = self._notes.list_summaries() if self._notes else []
        places = self._study.history(8) if self._study else []
        for place in places:
            name = f"{self._reader.book_name(place.book_id)} {place.chapter}장"
            self._add(self.history_list, f"{name}  ·  {place.created_at[:10]}", (place.book_id, place.chapter, 1))
        for memo in memos[:8]:
            self._add(self.memo_list, f"{memo.title}  ·  {memo.updated_at.astimezone().date().isoformat()}", memo.qt_id)
        marks = len(self._study.all_highlights()) if self._study else 0
        stars = len(self._study.bookmarks()) if self._study else 0
        self.summary.setText(f"노트 {len(memos)}개  ·  형광펜 {marks}곳  ·  즐겨찾기 {stars}곳")


class BookmarksPage(Page):
    changed = Signal()  # a bookmark was removed here

    def __init__(self, reader: BibleReaderWidget, study: StudyRepository | None) -> None:
        super().__init__("즐겨찾기")
        self._reader, self._study = reader, study
        self.hint = self._note("절을 고르고 도구줄의 ☆ 를 누르면 여기에 모입니다. 줄 끝의 ✕ 나 Delete 키로 뺍니다.")
        self.places = self._list()
        key = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.places, self.remove_current)
        key.setContext(Qt.ShortcutContext.WidgetShortcut)

    def refresh(self) -> None:
        self.places.clear()
        if self._study is None:
            return
        for place in self._study.bookmarks():
            name = f"{self._reader.book_name(place.book_id)} {place.chapter}:{place.verse}"
            spot = (place.book_id, place.chapter, place.verse)
            self._add(self.places, "", spot)
            # Clicks on the label fall through to the list, which opens the place.
            row = QWidget()
            row.setStyleSheet("background: transparent;")
            layout = QHBoxLayout(row)
            layout.setContentsMargins(8, 0, 4, 0)
            layout.addWidget(QLabel(f"★ {name}"), 1)
            layout.addWidget(ghost_button("✕", f"{name} 즐겨찾기에서 빼기", lambda spot=spot: self.remove(*spot)))
            item = self.places.item(self.places.count() - 1)
            item.setSizeHint(row.sizeHint() + QSize(0, 18))  # the list pads each item by 8
            self.places.setItemWidget(item, row)

    def remove(self, book_id: str, chapter: int, verse: int) -> None:
        if self._study and verse in self._study.bookmarked_verses(book_id, chapter):
            self._study.toggle_bookmark(book_id, chapter, verse)
            self.refresh()
            self.changed.emit()

    def remove_current(self) -> None:
        item = self.places.currentItem()
        if item:
            self.remove(*item.data(_DATA))


class LibraryPage(Page):
    translation_requested = Signal(str)

    def __init__(self, reader: BibleReaderWidget) -> None:
        super().__init__("서재")
        self._reader = reader
        self._note("설치된 성경입니다. 누르면 그 번역으로 성경을 엽니다. 설치는 ‘설정 → 데이터’에서 합니다.")
        self.books = self._list()

    def refresh(self) -> None:
        self.books.clear()
        for translation in self._reader.translations():
            item = QListWidgetItem(f"{translation.name}  ({translation.abbreviation})")
            item.setData(_DATA, translation.translation_id)
            item.setToolTip(translation.source_info)
            self.books.addItem(item)

    def _open(self, item: QListWidgetItem) -> None:
        self.translation_requested.emit(item.data(_DATA))


class DocumentsPage(Page):
    """Copies of the user's own study files, kept with the app's data."""

    def __init__(self, folder: Path | None) -> None:
        super().__init__("문서")
        self.folder = Path(folder) if folder else None
        self._note("설교 노트나 공부 자료를 넣어 두는 곳입니다. 원본은 그대로 두고 사본을 보관하며, 백업에 함께 들어갑니다.")
        row = QHBoxLayout()
        row.addWidget(ghost_button("파일 추가…", "문서 사본 넣기", self.choose_files))
        row.addWidget(ghost_button("폴더 열기", "문서 폴더를 탐색기에서 열기", self.open_folder))
        row.addStretch()
        self.body.addLayout(row)
        self.files, self.viewer = QListWidget(), QTextBrowser()
        self.viewer.setOpenLinks(False)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.files)
        split.addWidget(self.viewer)
        split.setSizes([220, 520])
        self.body.addWidget(split, 1)
        self.files.currentItemChanged.connect(lambda item, _: self._preview(item))
        self.files.itemDoubleClicked.connect(self._open_outside)

    def refresh(self) -> None:
        self.files.clear()
        if self.folder and self.folder.is_dir():
            for path in sorted(p for p in self.folder.iterdir() if p.is_file()):
                self._add(self.files, path.name, str(path))

    def add_file(self, source: Path) -> Path:
        """Copy a file in, without replacing one of the same name."""
        self.folder.mkdir(parents=True, exist_ok=True)
        target, number = self.folder / source.name, 1
        while target.exists():
            number += 1
            target = self.folder / f"{source.stem} ({number}){source.suffix}"
        shutil.copyfile(source, target)
        self.refresh()
        return target

    def choose_files(self) -> None:
        if self.folder is None:
            return
        names, _ = QFileDialog.getOpenFileNames(self, "문서 추가")
        try:
            for name in names:
                self.add_file(Path(name))
        except OSError as error:
            QMessageBox.warning(self, "문서를 넣지 못함", str(error))

    def open_folder(self) -> None:
        if self.folder:
            self.folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))

    def _preview(self, item: QListWidgetItem | None) -> None:
        self.viewer.clear()
        if item is None:
            return
        path = Path(item.data(_DATA))
        if path.suffix.lower() not in _TEXT_FILES:
            self.viewer.setPlainText("두 번 누르면 Windows의 기본 프로그램으로 엽니다.")
            return
        try:
            data = path.read_bytes()[:2_000_000]
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("cp949", errors="replace")
        except OSError as error:
            self.viewer.setPlainText(str(error))
            return
        if path.suffix.lower() == ".txt":
            self.viewer.setPlainText(text)
        else:
            self.viewer.setMarkdown(text)

    def _open_outside(self, item: QListWidgetItem) -> None:
        # Only documents: a program or script copied here is not started from the list.
        path = Path(item.data(_DATA))
        if path.suffix.lower() in _TEXT_FILES | {".pdf", ".docx", ".doc", ".hwp", ".hwpx", ".pptx", ".xlsx",
                                                 ".jpg", ".jpeg", ".png"}:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class PsalmPage(Page):
    def __init__(self, reader: BibleReaderWidget) -> None:
        super().__init__("시편 탐색기")
        self._reader = reader
        self._note("저자는 히브리어 성경의 표제를, 갈래는 전통적인 분류를 따랐습니다.")
        self.book_combo, self.author_combo, self.group_combo = QComboBox(), QComboBox(), QComboBox()
        self.book_combo.addItem("모든 권", None)
        for name, first, last in PSALM_BOOKS:
            self.book_combo.addItem(f"{name} ({first}–{last}편)", (first, last))
        self.author_combo.addItem("모든 저자", None)
        for name, numbers in PSALM_AUTHORS.items():
            self.author_combo.addItem(name, numbers)
        self.group_combo.addItem("모든 갈래", None)
        for name, numbers in PSALM_GROUPS.items():
            self.group_combo.addItem(name, numbers)
        row = QHBoxLayout()
        for combo in (self.book_combo, self.author_combo, self.group_combo):
            row.addWidget(combo)
            combo.currentIndexChanged.connect(lambda _: self.refresh())
        row.addStretch()
        self.body.addLayout(row)
        self.count = self._note("")
        self.psalms = self._list()

    def refresh(self) -> None:
        self.psalms.clear()
        span, author, group = (c.currentData() for c in (self.book_combo, self.author_combo, self.group_combo))
        first, last = span or (1, 150)
        translation_id = self._reader.translation_combo.currentData()
        for number in range(first, last + 1):
            if (author and number not in author) or (group and number not in group):
                continue
            verses = self._reader.chapter_verses("PSA", number) if translation_id else []
            opening = plain_text(verses[0])[:50] if verses else ""
            self._add(self.psalms, f"{number}편  ·  {psalm_author(number)}\n{opening}", ("PSA", number, 1))
        self.count.setText(f"{self.psalms.count()}편")


def format_amount(value: float) -> str:
    """Six meaningful digits for small values, two decimals for large ones."""
    if abs(value) >= 1000:
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    return f"{value:.6g}"


_SAMPLES = (1, 5, 10, 50, 100)


class UnitsPage(Page):
    """A converter card beside a quick table, both for the kind chosen above."""

    def __init__(self) -> None:
        super().__init__("단위 변환기")
        content = QWidget()
        outer, self.body = self.body, QVBoxLayout(content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(12)
        scroll = QScrollArea()  # a small window scrolls instead of squeezing
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        self._note("성경의 도량형을 오늘의 단위와 서로 바꿔 봅니다. 시대와 지역에 따라 달라 대략의 값입니다.")
        self.kind_combo = QComboBox()
        self.kind_combo.addItems(list(UNITS))
        row = QHBoxLayout()
        row.addWidget(self.kind_combo)
        row.addStretch()
        self.body.addLayout(row)

        self.amount, self.result = QLineEdit("1"), QLineEdit()
        self.amount.setPlaceholderText("값을 입력하세요")
        self.result.setPlaceholderText("결과")
        self.result.setReadOnly(True)
        self.unit_combo, self.target_combo = QComboBox(), QComboBox()
        self.swap_button = ghost_button("⇅", "변환 전과 후 바꾸기", self.swap)
        self.swap_button.setStyleSheet("font-size: 20px; min-width: 40px; border: 1px solid rgba(128, 128, 128, 0.35); border-radius: 18px;")
        self.card_title, card = self._card()
        for label, value, unit in (("변환 전", self.amount, self.unit_combo), ("변환 후", self.result, self.target_combo)):
            card.addWidget(QLabel(label))
            line = QHBoxLayout()
            line.addWidget(value, 1)
            line.addWidget(unit, 1)
            card.addLayout(line)
            if value is self.amount:
                card.addWidget(self.swap_button, 0, Qt.AlignmentFlag.AlignHCenter)
        card.addStretch()
        self.table_title, side = self._card()
        self.table = QTableWidget(len(_SAMPLES), 2)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setShowGrid(False)
        self.table.setFixedHeight(36 * (len(_SAMPLES) + 1) + 4)
        self.table.verticalHeader().setDefaultSectionSize(36)
        side.addWidget(self.table)
        side.addStretch()
        self.cards = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.cards.setSpacing(16)
        self.cards.addWidget(self.card_title.parentWidget(), 1)
        self.cards.addWidget(self.table_title.parentWidget(), 1)
        self.body.addLayout(self.cards)
        self.converted: float | None = None  # the value shown in the result box
        self.body.addStretch()

        self.kind_combo.currentIndexChanged.connect(lambda _: self._fill_units())
        self.unit_combo.currentIndexChanged.connect(lambda _: self._convert())
        self.target_combo.currentIndexChanged.connect(lambda _: self._convert())
        self.amount.textChanged.connect(lambda _: self._convert())
        self._fill_units()

    def _card(self) -> tuple[QLabel, QVBoxLayout]:
        frame = QFrame(self)  # owned from the start, or it is collected before it is placed
        frame.setProperty("panel", True)
        frame.setStyleSheet("QLabel { background: transparent; border: 0; }")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(8)
        title = QLabel()
        title.setProperty("role", "heading")
        layout.addWidget(title)
        return title, layout

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        wide = self.width() >= 640
        self.cards.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)

    def _fill_units(self) -> None:
        kind = self.kind_combo.currentText()
        first, target = DEFAULT_UNITS[kind]
        for combo, chosen in ((self.unit_combo, first), (self.target_combo, target)):
            combo.blockSignals(True)
            combo.clear()
            for name, value in (*UNITS[kind][1], *MODERN_UNITS[kind]):
                combo.addItem(name, value)
            combo.setCurrentIndex(combo.findText(chosen))
            combo.blockSignals(False)
        self.card_title.setText(f"{kind} 변환")
        self.table_title.setText(f"{kind} 빠른 환산표")
        self._convert()

    def swap(self) -> None:
        first, target = self.unit_combo.currentIndex(), self.target_combo.currentIndex()
        result = self.converted
        for combo, index in ((self.unit_combo, target), (self.target_combo, first)):
            combo.blockSignals(True)
            combo.setCurrentIndex(index)
            combo.blockSignals(False)
        if result is not None:
            self.amount.setText(f"{result:.12g}")
        self._convert()

    def _convert(self) -> None:
        rate = self.unit_combo.currentData() / self.target_combo.currentData()
        try:
            value = float(self.amount.text().replace(",", "")) * rate
        except ValueError:
            value = math.nan
        self.converted = value if math.isfinite(value) else None
        self.result.setText("" if self.converted is None else format_amount(value))
        source, target = self.unit_combo.currentText(), self.target_combo.currentText()
        self.table.setHorizontalHeaderLabels([source, target])
        for row, sample in enumerate(_SAMPLES):
            for column, text in enumerate((str(sample), format_amount(sample * rate))):
                item = QTableWidgetItem(text)
                side = Qt.AlignmentFlag.AlignLeft if column == 0 else Qt.AlignmentFlag.AlignRight
                item.setTextAlignment(side | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, column, item)


_HELP = """
<h3>화면</h3>
<p>왼쪽 메뉴에서 화면을 고릅니다. 책과 장은 도구줄의 <b>‘○○서 1장 ▾’</b>를 눌러 고릅니다.
<b>＋</b>는 새 탭, <b>화면 분할</b>은 두 본문 나란히 보기, <b>표시</b>는 소제목·절 번호·2단 보기 설정입니다.</p>
<h3>형광펜과 즐겨찾기</h3>
<p>한 절 안에서 글자를 드래그하거나 절을 선택한 뒤 <b>형광펜</b>(펜 모양) 버튼에서 색을 고릅니다. 지우기도 같은 곳에 있습니다.
<b>☆</b>는 즐겨찾기입니다. 절을 오른쪽 클릭해도 됩니다.</p>
<h3>노트와 찬송</h3>
<p>오른쪽의 두 탭은 <b>✕</b>로 닫고, 왼쪽 메뉴나 <b>＋</b>로 다시 엽니다. 찬송은 찬송 탭이 보이는 동안 재생됩니다.</p>
<p>절을 선택하고 오른쪽 편집기에 적은 뒤 저장합니다. 절 왼쪽의 노란 표시를 누르면 연결된 노트가 열립니다.</p>
<h3>성경통독표</h3>
<p>통독표의 칸을 누르면 읽은 횟수가 1씩 올라가고 색이 바뀝니다(9회까지). 오른쪽 단추로 횟수를 고치거나 본문을 엽니다.
성경 본문에 30초 이상 머물면 그 장이 자동으로 기록됩니다(통독표 화면에서 끌 수 있습니다). 여러 장짜리 칸을 일부만 읽으면
<b>(1/3장)</b>처럼 표시되고, 마우스를 올리면 장별 상태가 보입니다. 성경 화면의 <b>✓ 읽음</b>은 지금 장을 모든 통독표에 표시합니다. 잘못 누르면 <b>되돌리기</b>를 누르세요.</p>
<p>‘횟수 고치기’는 그 통독표만 바꾸며, 올린 횟수는 통계에 더해지지 않습니다.</p>
<h3>단축키</h3>
<table cellpadding="4">
<tr><td>Ctrl+L</td><td>구절·검색어 입력</td></tr><tr><td>Alt+← / →</td><td>이전 장 / 다음 장</td></tr>
<tr><td>Ctrl+T</td><td>새 탭</td></tr><tr><td>Ctrl+D</td><td>즐겨찾기</td></tr>
<tr><td>Ctrl+P</td><td>낭독 재생·정지</td></tr><tr><td>Ctrl+N / Ctrl+S</td><td>새 노트 / 저장</td></tr>
<tr><td>Ctrl+= / Ctrl+-</td><td>글자 크게 / 작게</td></tr>
</table>
"""


class HelpPage(Page):
    def __init__(self) -> None:
        super().__init__("도움말")
        text = QTextBrowser()
        text.setHtml(_HELP)
        self.body.addWidget(text, 1)
