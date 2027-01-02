"""Bible reader: the chapter text under one toolbar, with books and chapters in a popup."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
    QTabBar, QVBoxLayout, QWidget, QWidgetAction,
)

from mybible.application.bible_reader import BibleReaderService
from mybible.application.reference_parser import parse_reference
from mybible.domain.bible import BibleBook, BibleReference, BibleVerse, split_headings
from mybible.storage.study_repository import HIGHLIGHT_COLORS, Highlight, StudyRepository
from mybible.ui.components.verse_view import (
    BOOKMARK_ROLE, HIGHLIGHT_ROLE, LABEL_ROLE, LINKED_ROLE, PARALLEL_ROLE, SPEAKING_ROLE, VERSE_ROLE,
    VerseListWidget, paint_of, plain_text,
)


_ICONS = Path(__file__).resolve().parent.parent / "themes" / "icons"


def ghost_button(text: str, tooltip: str, on_click: Callable[[], object] | None = None) -> QPushButton:
    button = QPushButton(text)
    button.setProperty("variant", "ghost")
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip)
    if on_click is not None:
        button.clicked.connect(lambda _=False: on_click())
    return button

# Opened until the reader picks another: 개역개정.
DEFAULT_TRANSLATION = "kor-krv-user"
# Translations with recordings of their own; other Korean ones are read by the 개역개정 videos.
_OWN_EDITIONS = {"KJV": "en", "NIV": "niv", "KLB": "klb"}
# Korean translations that no recording reads.
_WITHOUT_VIDEOS = {"HDB", "NKSV", "EASY", "BARUN"}


class BibleReaderWidget(QWidget):
    verse_selected = Signal(BibleReference)
    selection_changed = Signal(tuple)  # contiguous BibleReference ranges
    chapter_changed = Signal(str, int)  # book_id, chapter
    study_changed = Signal()  # a highlight or bookmark was added or removed
    new_memo_requested = Signal()
    content_login_requested = Signal()  # the two ways offered while there is no text
    content_file_requested = Signal()

    def __init__(
        self,
        service: BibleReaderService,
        parent: QWidget | None = None,
        linked_verses: Callable[[str, int], set[int]] | None = None,
        study: StudyRepository | None = None,
        compact: bool = False,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._study = study
        self._compact = compact  # the second pane of a split view
        self._linked_verses = linked_verses
        self._books: list[BibleBook] = []
        self.book_id: str | None = None
        self.chapter: int | None = None
        self.showing_results = False
        self._speaking: BibleReference | None = None

        self.translation_combo = QComboBox()
        self._translations = []
        self.parallel_button = ghost_button("대조", "다른 번역을 나란히 보기")
        self.parallel_button.setCheckable(True)
        # Which translation to compare with; only needed when there is a choice.
        self.parallel_combo = QComboBox()
        self.parallel_combo.setToolTip("대조할 번역")
        self.parallel_combo.setVisible(False)
        self.notes_button = ghost_button("각주", "각주 설명을 절 아래에 보이기")
        self.notes_button.setCheckable(True)
        self.testament_tabs = QTabBar()
        self.testament_tabs.addTab("구약")
        self.testament_tabs.addTab("신약")
        self.book_list = QListWidget()
        self.chapter_list = QListWidget()
        self.chapter_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.chapter_list.setMovement(QListWidget.Movement.Static)
        self.chapter_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.chapter_list.setGridSize(QSize(44, 38))
        self.search_input = QLineEdit()
        self.search_input.setProperty("search", True)
        self.search_input.setPlaceholderText("구절·검색어")
        self.search_input.setMinimumWidth(90)
        self.title_label = QLabel()
        self.title_label.setProperty("role", "title")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label = QLabel()
        self.status_label.setProperty("role", "secondary")
        self.verse_list = VerseListWidget()
        self.previous_button = ghost_button("◀", "이전 장 (Alt+←)", lambda: self.step_chapter(-1))
        self.next_button = ghost_button("▶", "다음 장 (Alt+→)", lambda: self.step_chapter(1))
        self._build_ui()

        self.translation_combo.currentIndexChanged.connect(lambda _: self._offer_parallel())
        self.translation_combo.currentIndexChanged.connect(lambda _: self._show_chapter(self.book_id, self.chapter))
        self.parallel_button.toggled.connect(lambda _: self._show_chapter(self.book_id, self.chapter))
        self.parallel_button.toggled.connect(lambda _: self._offer_parallel())
        self.notes_button.toggled.connect(self.verse_list.set_show_notes)
        self.parallel_combo.currentIndexChanged.connect(lambda _: self._show_chapter(self.book_id, self.chapter))
        self.testament_tabs.currentChanged.connect(lambda _: self._fill_books())
        self.book_list.itemClicked.connect(lambda item: self._show_chapter(item.data(VERSE_ROLE), 1))
        self.book_list.itemActivated.connect(lambda item: self._show_chapter(item.data(VERSE_ROLE), 1))
        self.chapter_list.itemClicked.connect(lambda item: self._show_chapter(self.book_id, item.data(VERSE_ROLE)))
        self.chapter_list.itemActivated.connect(lambda item: self._show_chapter(self.book_id, item.data(VERSE_ROLE)))
        self.search_input.returnPressed.connect(lambda: self.submit_query(self.search_input.text()))
        self.verse_list.currentItemChanged.connect(self._emit_selected_verse)
        self.verse_list.itemSelectionChanged.connect(lambda: self.selection_changed.emit(self.selected_references()))
        self.verse_list.itemClicked.connect(self._open_result)
        self.verse_list.itemActivated.connect(self._open_result)
        if not compact:
            for keys, step in (("Alt+Left", -1), ("Alt+Right", 1)):
                QShortcut(QKeySequence(keys), self, lambda step=step: self.step_chapter(step))
        self.verse_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.verse_list.customContextMenuRequested.connect(self._verse_menu)
        self.reload()

    def _build_ui(self) -> None:
        # Books and chapters open over the text when asked for.
        self.navigator = QFrame(self, Qt.WindowType.Popup)
        self.navigator.setProperty("panel", True)
        # Without these the window behind the rounded corners would show as a square.
        self.navigator.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.navigator.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint)
        self.navigator.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.navigator.setFixedSize(460, 480)
        nav = QVBoxLayout(self.navigator)
        nav.setContentsMargins(8, 8, 8, 8)
        nav.addWidget(self.testament_tabs)
        lists = QHBoxLayout()
        lists.addWidget(self.book_list, 2)
        lists.addWidget(self.chapter_list, 3)
        nav.addLayout(lists)
        self.chapter_list.itemClicked.connect(lambda _: self.navigator.hide())

        # Wide enough for the longest translation name, or the year at its end is cut off.
        self.translation_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.reference_button = ghost_button("", "성경 책과 장 고르기", self.show_navigator)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 4)
        layout.setSpacing(6)
        self.toolbar = QHBoxLayout()
        self.toolbar.setSpacing(2)
        self.toolbar.addWidget(self.translation_combo)
        self.toolbar.addWidget(self.reference_button)
        self.toolbar.addWidget(self.search_input, 1)
        self.toolbar.addWidget(self.previous_button)
        self.toolbar.addWidget(self.next_button)

        self.view_toolbar = QHBoxLayout()
        self.view_toolbar.setSpacing(2)
        self.star_button = ghost_button("☆", "즐겨찾기 추가·해제 (Ctrl+D)", self.toggle_bookmark)
        self.pen_button = ghost_button("", "형광펜: 선택한 글자나 절에 칠하기")
        self.pen_button.setIcon(QIcon(str(_ICONS / "highlighter.svg")))
        self.pen_button.setIconSize(QSize(18, 18))
        pen_menu = QMenu(self.pen_button)
        self._fill_pen_menu(pen_menu)
        self.pen_button.setMenu(pen_menu)
        self.display_button = ghost_button("표시", "본문에 무엇을 어떻게 보일지")
        self.display_menu = QMenu(self.display_button)
        self.display_button.setMenu(self.display_menu)
        self.option_actions = {}
        for name, label in (("show_headings", "소제목"), ("show_numbers", "절 번호"),
                            ("show_highlights", "형광펜"), ("show_memos", "노트 표시")):
            action = self.display_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(True)
            action.toggled.connect(lambda on, name=name: self.verse_list.set_option(name, on))
            self.option_actions[name] = action
        self.display_menu.addSeparator()
        self.columns_action = self.display_menu.addAction("2단 보기 (옆으로 넘기기)")
        self.columns_action.setCheckable(True)
        self.columns_action.toggled.connect(lambda on: self.verse_list.set_columns(2 if on else 1))
        self.display_menu.addSeparator()
        self.display_menu.addAction("글자 크게", lambda: self.change_font_size(1))
        self.display_menu.addAction("글자 작게", lambda: self.change_font_size(-1))
        for widget in (self.star_button, self.pen_button, self.notes_button, self.parallel_button,
                       self.parallel_combo, self.display_button):
            self.view_toolbar.addWidget(widget)
        self.toolbar.addLayout(self.view_toolbar)

        layout.addLayout(self.toolbar)
        layout.addWidget(self.title_label)
        layout.addWidget(self.status_label)
        self.login_content_button = QPushButton("Google 로그인해서 받기")
        self.login_content_button.clicked.connect(self.content_login_requested.emit)
        self.file_content_button = QPushButton("받은 ZIP 파일 선택…")
        self.file_content_button.clicked.connect(self.content_file_requested.emit)
        self._content_ways = (False, False)  # by login, from a file
        self.content_actions = QWidget()
        actions = QHBoxLayout(self.content_actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.addWidget(self.login_content_button)
        actions.addWidget(self.file_content_button)
        actions.addStretch()
        self.content_actions.hide()
        layout.addWidget(self.content_actions)
        layout.addWidget(self.verse_list, 1)
        deselect = QShortcut(QKeySequence("Esc"), self, self.clear_selection)
        deselect.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.deselect_shortcut = deselect
        if self._compact:
            for widget in (self.search_input, self.star_button, self.pen_button, self.parallel_button, self.display_button):
                widget.setVisible(False)
            self.toolbar.addStretch()
        self.star_button.setVisible(self._study is not None and not self._compact)
        self.pen_button.setVisible(self._study is not None and not self._compact)

    def show_navigator(self) -> None:
        self.navigator.move(self.reference_button.mapToGlobal(self.reference_button.rect().bottomLeft()))
        self.navigator.show()
        if self.chapter_list.currentItem():
            self.chapter_list.scrollToItem(self.chapter_list.currentItem())
        if self.book_list.currentItem():
            self.book_list.scrollToItem(self.book_list.currentItem(), QListWidget.ScrollHint.PositionAtCenter)

    # -- highlights and bookmarks ----------------------------------------
    def _fill_pen_menu(self, menu: QMenu) -> None:
        """A row of colour swatches, then the eraser."""
        row = QWidget(menu)
        row.setStyleSheet("background: transparent;")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(8)
        swatches = {}
        for color, label in HIGHLIGHT_COLORS.items():
            swatch = swatches[color] = QPushButton(row)
            swatch.setFixedSize(34, 22)
            swatch.setCursor(Qt.CursorShape.PointingHandCursor)
            swatch.setToolTip(label)
            swatch.setAccessibleName(f"{label} 형광펜")
            swatch.clicked.connect(lambda _=False, color=color: (menu.close(), self.highlight(color)))
            layout.addWidget(swatch)

        def paint() -> None:  # on opening, as the theme may have changed since
            for color, swatch in swatches.items():
                swatch.setStyleSheet(
                    f"QPushButton {{ background: {paint_of(color, self.verse_list.theme)}; min-width: 0; padding: 0;"
                    " border: 1px solid rgba(128, 128, 128, 90); border-radius: 7px; min-height: 0; }"
                    "QPushButton:hover, QPushButton:focus { border: 2px solid #8A8A8F; }"
                )

        menu.aboutToShow.connect(paint)
        paint()
        action = QWidgetAction(menu)
        action.setDefaultWidget(row)
        menu.addAction(action)
        menu.addAction("형광펜 지우기", lambda: self.highlight(None))

    def highlight(self, color: str | None) -> None:
        """Paint the dragged words, or else the selected verses; ``None`` erases."""
        if self._study is None or self.showing_results or self.chapter is None:
            return
        translation_id = self.translation_combo.currentData()
        dragged = self.verse_list.selected_text()
        if dragged:
            row, start, end = dragged
            targets = [(self.verse_list.item(row).data(VERSE_ROLE), start, end)]
        else:
            targets = [(item.data(VERSE_ROLE), 0, 0) for item in self.verse_list.selectedItems()]
        if not targets:
            self.status_label.setText("칠할 절을 먼저 고르거나 글자를 드래그하세요.")
            return
        for verse, start, end in targets:
            place = verse.reference
            if color is None:
                self._study.remove_highlights(self.book_id, self.chapter, place.verse, translation_id, start, end)
            else:
                shown = plain_text(verse)
                self._study.add_highlight(Highlight(
                    self.book_id, self.chapter, place.verse, translation_id, start, end, color,
                    shown[start:end] if end else shown,
                ))
        self.apply_marks()  # the selection stays, to try another colour or erase
        self.study_changed.emit()

    def clear_selection(self) -> None:
        self.verse_list.clear_text_selection()
        self.verse_list.clearSelection()

    def toggle_bookmark(self) -> None:
        if self._study is None or self.showing_results or self.chapter is None:
            return
        selected = self.selected_references()
        verse = selected[0].verse if selected else 1
        added = self._study.toggle_bookmark(self.book_id, self.chapter, verse)
        self.apply_marks()
        where = f"{self.book_name(self.book_id)} {self.chapter}:{verse}"
        self.status_label.setText(f"{where} 즐겨찾기에 {'추가했습니다' if added else '서 뺐습니다'}.".replace("에 서", "에서"))
        self.study_changed.emit()

    def apply_marks(self) -> None:
        if self._study is None or self.showing_results or self.chapter is None:
            return
        marks = self._study.highlights(self.book_id, self.chapter, self.translation_combo.currentData())
        bookmarked = self._study.bookmarked_verses(self.book_id, self.chapter)
        for row in range(self.verse_list.count()):
            item = self.verse_list.item(row)
            reference = item.data(VERSE_ROLE).reference
            item.setData(HIGHLIGHT_ROLE, [(m.start, m.end, m.color) for m in marks if reference.overlaps(m.verse, m.verse)])
            item.setData(BOOKMARK_ROLE, any(reference.overlaps(v, v) for v in bookmarked))
        self.star_button.setText("★" if bookmarked else "☆")

    def copy_selection(self) -> None:
        blocks = []
        for reference in self.selected_references():
            lines = " ".join(plain_text(v) for v in self.verse_texts(reference))
            blocks.append(f"{lines} ({self.format_reference(reference)})")
        if blocks:
            QApplication.clipboard().setText("\n".join(blocks))

    def _verse_menu(self, point) -> None:
        item = self.verse_list.itemAt(point)
        if item is None or self.showing_results:
            return
        if not item.isSelected():
            self.verse_list.setCurrentItem(item)
        menu = QMenu(self)
        if self._study is not None:
            self._fill_pen_menu(menu)
            menu.addSeparator()
            menu.addAction("즐겨찾기 추가·해제", self.toggle_bookmark)
        menu.addAction("말씀 복사", self.copy_selection)
        menu.addAction("이 구절로 새 노트", self.new_memo_requested.emit)
        menu.exec(self.verse_list.viewport().mapToGlobal(point))

    # -- navigation -----------------------------------------------------
    def offer_content(self, *, login: bool, file: bool) -> None:
        """Which ways of getting the base data to show on the empty screen."""
        self._content_ways = (login, file)
        self.login_content_button.setVisible(login)
        self.file_content_button.setVisible(file)
        self.reload()

    def reload(self) -> None:
        current = self.translation_combo.currentData()
        self.translation_combo.blockSignals(True)
        self.translation_combo.clear()
        self._translations = list(self._service.translations())
        for translation in self._translations:
            self.translation_combo.addItem(translation.name, translation.translation_id)
        self.translation_combo.setCurrentIndex(
            max(self.translation_combo.findData(current or DEFAULT_TRANSLATION), 0)
        )
        self.translation_combo.blockSignals(False)
        self.parallel_button.setVisible(len(self._translations) > 1 and not self._compact)
        self._offer_parallel()
        self._books = list(self._service.books())
        book_id = self.book_id or (self._books[0].book_id if self._books else None)
        self._show_chapter(book_id, self.chapter or 1)

    def go_to(self, book_id: str, chapter: int, verse: int | None = None, end_verse: int | None = None) -> None:
        self._show_chapter(book_id, chapter)
        if verse is None or self.book_id != book_id or self.chapter != chapter:
            return
        first = None
        for row in range(self.verse_list.count()):
            item = self.verse_list.item(row)
            if item.data(VERSE_ROLE).reference.overlaps(verse, end_verse or verse):
                if first is None:
                    first = item
                    self.verse_list.setCurrentItem(item)
                item.setSelected(True)
        if first is not None:
            self.verse_list.scrollToItem(first, VerseListWidget.ScrollHint.PositionAtCenter)

    def step_chapter(self, step: int) -> None:
        """Move one chapter, crossing into the neighbouring book at either end."""
        if self.book_id and self.chapter:
            neighbour = self.neighbour_chapter(self.book_id, self.chapter, step)
            if neighbour:
                self._show_chapter(*neighbour)

    def neighbour_chapter(self, book_id: str, chapter: int, step: int) -> tuple[str, int] | None:
        translation_id = self.translation_combo.currentData()
        if not translation_id:
            return None
        chapters = list(self._service.chapters(translation_id, book_id))
        if chapter in chapters:
            index = chapters.index(chapter) + step
            if 0 <= index < len(chapters):
                return book_id, chapters[index]
        index = next((i for i, book in enumerate(self._books) if book.book_id == book_id), 0) + step
        while 0 <= index < len(self._books):
            chapters = list(self._service.chapters(translation_id, self._books[index].book_id))
            if chapters:
                return self._books[index].book_id, chapters[0 if step > 0 else -1]
            index += step
        return None

    def chapter_verses(self, book_id: str, chapter: int) -> list[BibleVerse]:
        """Verses to read aloud: those of the translation on screen."""
        translation_id = self.translation_combo.currentData()
        return list(self._service.verses(translation_id, book_id, chapter)) if translation_id else []

    def language_of(self, translation_id: str) -> str:
        return next((t.language_code for t in self._translations if t.translation_id == translation_id), "ko")

    def edition(self) -> str:
        """Which narration videos belong to the text on screen; empty if there are none.

        A recording reads one translation's text, so editions are told apart by translation.
        """
        translation_id = self.translation_combo.currentData()
        if translation_id in _WITHOUT_VIDEOS:
            return ""
        if translation_id in _OWN_EDITIONS:
            return _OWN_EDITIONS[translation_id]
        return "ko" if self.language_of(translation_id) == "ko" else ""

    def books(self) -> list[BibleBook]:
        return list(self._books)

    def translations(self) -> list:
        return list(self._translations)

    def chapters_of(self, edition: str, book_id: str) -> list[int]:
        """Chapter numbers of a book, from that edition's text when it is installed."""
        translation_id = next(
            (t.translation_id for t in self._translations
             if _OWN_EDITIONS.get(t.translation_id, t.language_code) == edition),
            self.translation_combo.currentData(),
        )
        return list(self._service.chapters(translation_id, book_id)) if translation_id else []

    def mark_speaking(self, reference: BibleReference | None) -> None:
        """Highlight the verse being read aloud, without changing the selection."""
        self._speaking = reference
        for row in range(self.verse_list.count()):
            item = self.verse_list.item(row)
            speaking = self._is_spoken(item.data(VERSE_ROLE).reference, reference)
            item.setData(SPEAKING_ROLE, speaking)
            if speaking and not self.showing_results:
                self.verse_list.scrollToItem(item)

    def submit_query(self, query: str) -> None:
        translation_id = self.translation_combo.currentData()
        if not (translation_id and query.strip()):
            return
        parsed = parse_reference(query, self._books)
        if parsed is not None:
            if parsed.chapter in self._service.chapters(translation_id, parsed.book_id):
                self.go_to(parsed.book_id, parsed.chapter, parsed.verse, parsed.end_verse)
            else:
                self.status_label.setText(f"없는 장입니다: {query.strip()}")
            return
        translation_id = self._search_in(query)
        verses = self._service.search(translation_id, query)
        self.showing_results = True
        self.verse_list.clear()
        self.title_label.setText(f"‘{query.strip()}’ 검색")
        limit = " (처음 200개만 표시)" if len(verses) >= 200 else ""
        self.status_label.setText(f"{len(verses)}건{limit}" if verses else "검색 결과가 없습니다. 다른 검색어를 입력하세요.")
        for verse in verses:
            reference = verse.reference
            label = f"{self.book_name(reference.book_id)[:4]} {reference.chapter}:{reference.verse_label}"
            chapter = list(self._service.verses(translation_id, reference.book_id, reference.chapter))
            texts = self._parallel_texts(chapter)
            parallel = next((text for v, text in zip(chapter, texts) if v.reference == reference), None)
            self._add_verse(verse, label, parallel)

    def _search_in(self, query: str) -> str:
        """Show the translation written in the language of the words searched for."""
        language = "ko" if re.search("[가-힣]", query) else "en" if re.search("[A-Za-z]", query) else None
        current = self.translation_combo.currentData()
        if language and self.language_of(current) != language:
            other = next((t.translation_id for t in self._translations if t.language_code == language), None)
            if other:
                self.translation_combo.setCurrentIndex(self.translation_combo.findData(other))
        return self.translation_combo.currentData()

    # -- display ---------------------------------------------------------
    def book_name(self, book_id: str) -> str:
        return next((book.name_ko for book in self._books if book.book_id == book_id), book_id)

    def format_reference(self, reference: BibleReference) -> str:
        end = f"-{reference.end_verse}" if reference.end_verse else ""
        return f"{self.book_name(reference.book_id)} {reference.chapter}:{reference.verse}{end}"

    def selected_references(self) -> tuple[BibleReference, ...]:
        if self.showing_results:
            return ()
        ranges: list[tuple[BibleVerse, int]] = []
        for row in range(self.verse_list.count()):
            item = self.verse_list.item(row)
            if not item.isSelected():
                continue
            verse: BibleVerse = item.data(VERSE_ROLE)
            if ranges and verse.reference.verse == ranges[-1][1] + 1:
                ranges[-1] = (ranges[-1][0], verse.reference.last_verse)
            else:
                ranges.append((verse, verse.reference.last_verse))
        return tuple(
            BibleReference(r.translation_id, r.book_id, r.chapter, r.verse, end if end > r.verse else None)
            for r, end in ((verse.reference, end) for verse, end in ranges)
        )

    def verse_texts(self, reference: BibleReference) -> list[BibleVerse]:
        verses = self._service.verses(reference.translation_id, reference.book_id, reference.chapter)
        return [v for v in verses if v.reference.overlaps(reference.verse, reference.last_verse)]

    def change_font_size(self, step: int) -> None:
        self.verse_list.set_font_size(self.verse_list.font_size + step)

    def refresh_links(self) -> None:
        if self.showing_results or self._linked_verses is None or self.chapter is None:
            return
        linked = self._linked_verses(self.book_id, self.chapter)
        for row in range(self.verse_list.count()):
            item = self.verse_list.item(row)
            reference = item.data(VERSE_ROLE).reference
            is_linked = any(reference.overlaps(number, number) for number in linked)
            item.setData(LINKED_ROLE, is_linked)
            item.setToolTip("연결된 노트가 있습니다" if is_linked else "")

    @staticmethod
    def _is_spoken(shown: BibleReference, spoken: BibleReference | None) -> bool:
        """The same place counts, whichever translation is on screen."""
        return spoken is not None and (shown.book_id, shown.chapter) == (spoken.book_id, spoken.chapter) and shown.overlaps(spoken.verse, spoken.verse)

    def _parallel_texts(self, verses: list[BibleVerse]) -> list[tuple[str, str] | None]:
        """Pair one chapter's verses with another translation; none of its verses is dropped."""
        nothing: list[tuple[str, str] | None] = [None] * len(verses)
        other = self.parallel_combo.currentData()
        if not (self.parallel_button.isChecked() and verses and other):
            return nothing
        first = verses[0].reference
        grouped: list[list[BibleVerse]] = [[] for _ in verses]
        for verse in self._service.verses(other, first.book_id, first.chapter):
            row = max((i for i, v in enumerate(verses) if v.reference.verse <= verse.reference.verse), default=0)
            grouped[row].append(verse)
        texts: list[tuple[str, str] | None] = []
        for mine, theirs in zip(verses, grouped):
            numbered = len(theirs) > 1 or any(v.reference.verse != mine.reference.verse for v in theirs)
            text = " ".join(
                (f"{v.reference.verse_label} " if numbered else "") + " ".join(body for _, body in split_headings(v.text) if body)
                for v in theirs
            )
            texts.append((other, text) if text else None)
        return texts

    def set_parallel_translation(self, translation_id: str | None) -> None:
        index = self.parallel_combo.findData(translation_id)
        if index >= 0:
            self.parallel_combo.setCurrentIndex(index)

    def _offer_parallel(self) -> None:
        """List the translations other than the one on screen, keeping the choice if possible."""
        current = self.translation_combo.currentData()
        chosen = self.parallel_combo.currentData()
        self.parallel_combo.blockSignals(True)
        self.parallel_combo.clear()
        for translation in self._translations:
            if translation.translation_id != current:
                self.parallel_combo.addItem(translation.abbreviation, translation.translation_id)
        self.parallel_combo.setCurrentIndex(max(self.parallel_combo.findData(chosen), 0))
        self.parallel_combo.blockSignals(False)
        self.parallel_combo.setVisible(self.parallel_button.isChecked() and self.parallel_combo.count() > 1)

    def _add_verse(self, verse: BibleVerse, label: str | None = None, parallel: tuple[str, str] | None = None) -> None:
        item = QListWidgetItem(f"{verse.reference.verse_label}  {verse.text}")
        item.setData(VERSE_ROLE, verse)
        item.setData(LABEL_ROLE, label)
        item.setData(SPEAKING_ROLE, self._is_spoken(verse.reference, self._speaking))
        item.setData(PARALLEL_ROLE, parallel)
        self.verse_list.addItem(item)

    def _fill_books(self) -> None:
        testament = "old" if self.testament_tabs.currentIndex() == 0 else "new"
        self.book_list.clear()
        for book in self._books:
            if book.testament != testament:
                continue
            item = QListWidgetItem(book.name_ko)
            item.setData(VERSE_ROLE, book.book_id)
            self.book_list.addItem(item)
            if book.book_id == self.book_id:
                self.book_list.setCurrentItem(item)

    def _show_chapter(self, book_id: str | None, chapter: int | None) -> None:
        translation_id = self.translation_combo.currentData()
        self.notes_button.setVisible(bool(translation_id) and self._service.has_notes(translation_id))
        chapters = list(self._service.chapters(translation_id, book_id)) if translation_id and book_id else []
        self.showing_results = False
        self.book_id = book_id
        self.chapter = (chapter if chapter in chapters else chapters[0]) if chapters else None

        book = next((b for b in self._books if b.book_id == book_id), None)
        if book is not None:
            self.testament_tabs.blockSignals(True)
            self.testament_tabs.setCurrentIndex(0 if book.testament == "old" else 1)
            self.testament_tabs.blockSignals(False)
        self._fill_books()
        self.chapter_list.clear()
        for number in chapters:
            item = QListWidgetItem(str(number))
            item.setData(VERSE_ROLE, number)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.chapter_list.addItem(item)
            if number == self.chapter:
                self.chapter_list.setCurrentItem(item)

        self.verse_list.clear()
        self.content_actions.setVisible(self.chapter is None and any(self._content_ways))
        self.previous_button.setEnabled(bool(chapters))
        self.next_button.setEnabled(bool(chapters))
        if self.chapter is None:
            self.title_label.setText("")
            self.reference_button.setText("책 선택 ▾")
            self.status_label.setText(
                "성경 본문이 아직 없습니다. 받는 방법을 골라 주세요." if any(self._content_ways)
                else "허가된 성경 데이터가 아직 없습니다. ‘설정 → 데이터 → 기본 데이터 가져오기’로 받으세요."
            )
            return
        verses = self._service.verses(translation_id, book_id, self.chapter)
        self.title_label.setText(f"{self.book_name(book_id)} {self.chapter}장")
        self.reference_button.setText(f"{self.book_name(book_id)} {self.chapter}장 ▾")
        self.status_label.setText(f"{len(verses)}절")
        for verse, parallel in zip(verses, self._parallel_texts(list(verses))):
            self._add_verse(verse, parallel=parallel)
        self.refresh_links()
        self.apply_marks()
        self.verse_list.scrollToTop()
        self.chapter_changed.emit(book_id, self.chapter)

    def _emit_selected_verse(self, item: QListWidgetItem | None) -> None:
        if item is not None and not self.showing_results:
            verse: BibleVerse = item.data(VERSE_ROLE)
            self.verse_selected.emit(verse.reference)

    def _open_result(self, item: QListWidgetItem) -> None:
        if self.showing_results:
            reference = item.data(VERSE_ROLE).reference
            self.go_to(reference.book_id, reference.chapter, reference.verse)
