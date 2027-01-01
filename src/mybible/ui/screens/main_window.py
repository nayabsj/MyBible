"""Application shell: left menu, the Bible area or a page, and the memo panel."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtGui import QActionGroup, QKeySequence, QShortcut
from PySide6.QtTextToSpeech import QTextToSpeech
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QMainWindow, QMenu, QMessageBox, QSplitter,
    QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from mybible.application.bible_reader import BibleReaderService
from mybible.application.qt import QTService
from mybible.errors import BackupError, BibleImportValidationError
from mybible.storage.backup import BackupService
from mybible.storage.bible_import import BibleArchiveInstaller
from mybible.storage.hymn_repository import HymnRepository
from mybible.storage.qt_repository import QTRepository
from mybible.storage.reading_repository import ReadingRepository
from mybible.storage.study_repository import StudyRepository
from mybible.storage.video_repository import VideoRepository
from mybible.ui.components.verse_view import DEFAULT_FONT
from mybible.ui.screens.bible_install import BibleInstallWidget
from mybible.ui.screens.bible_reader import BibleReaderWidget, ghost_button
from mybible.ui.screens.hymn_panel import HymnPanel
from mybible.ui.screens.markdown_web_editor import MarkdownWebEditor
from mybible.ui.screens.pages import (
    BookmarksPage, DashboardPage, DocumentsPage, HelpPage, LibraryPage, PsalmPage, UnitsPage,
)
from mybible.ui.screens.player import BiblePlayer
from mybible.ui.screens.video_manager import VideoManagerDialog
from mybible.ui.screens.qt_panel import QTPanel
from mybible.ui.screens.reading_plan import AUTO_SECONDS, ReadingPlanPage
from mybible.ui.screens.sidebar import Sidebar
from mybible.ui.screens.video_player import VideoPlayer, create_web_view
from mybible.ui.screens.workspace import BibleWorkspace
from mybible.ui.themes import apply_theme

_OPTIONS = ("show_headings", "show_numbers", "show_highlights", "show_memos")
_NARROW_WINDOW = 1200  # below this the left menu shows icons only


class MainWindow(QMainWindow):
    def __init__(
        self,
        bible_reader: BibleReaderService,
        bible_installer: BibleArchiveInstaller | None = None,
        qt_service: QTService | None = None,
        qt_repository: QTRepository | None = None,
        settings: QSettings | None = None,
        backup: BackupService | None = None,
        speech: QTextToSpeech | None = None,
        videos: VideoRepository | None = None,
        view_factory=create_web_view,
        hymns: HymnRepository | None = None,
        study: StudyRepository | None = None,
        documents: Path | None = None,
        reading: ReadingRepository | None = None,
    ) -> None:
        super().__init__()
        if qt_service is not None:
            MarkdownWebEditor.prepare(self)
        self.setWindowTitle("MyBible")
        self.setMinimumSize(960, 640)
        self.resize(1440, 900)
        self._bible_installer = bible_installer
        self._settings = settings
        self._backup = backup
        self._videos = videos
        self._study = study
        self._reading = reading
        self._qt_repository = qt_repository
        self._visited: list[tuple[str, int]] = []  # this run, for back and forward
        self._visit = -1
        self._menu_chosen = False  # the user folded or unfolded the left menu
        self.theme = "light"
        self.reader = BibleReaderWidget(
            bible_reader, linked_verses=qt_repository.linked_verses if qt_repository else None, study=study
        )
        self.qt_panel: QTPanel | None = None

        self.side_tabs = QTabWidget()
        if qt_service is not None and qt_repository is not None:
            self.qt_panel = QTPanel(
                qt_service, qt_repository, self.reader.format_reference, self.reader.verse_texts, study=study
            )
            self.qt_panel.setMinimumWidth(320)
            self.qt_panel.list.place_requested.connect(self._show_passage)
            self.reader.study_changed.connect(self.qt_panel.list.refresh)
            self.reader.selection_changed.connect(self.qt_panel.editor.set_selection)
            self.reader.chapter_changed.connect(self.qt_panel.list.set_chapter)
            self.qt_panel.editor.full_requested.connect(self.open_full_editor)
            self.qt_panel.editor.back_requested.connect(self.open_quick_qt)
            self.qt_panel.changed.connect(self.reader.refresh_links)
            self.qt_panel.editor.reference_activated.connect(self._show_passage)
            if self.reader.chapter is not None:
                self.qt_panel.list.set_chapter(self.reader.book_id, self.reader.chapter)
        self.hymn_panel: HymnPanel | None = None
        if hymns is not None:
            self.hymn_panel = HymnPanel(hymns, view_factory, before_play=self._stop_bible_audio)
        self.workspace = BibleWorkspace(self.reader, bible_reader)
        self.side_column = QWidget()
        side_layout = QVBoxLayout(self.side_column)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.addWidget(self.side_tabs, 1)
        self.player = BiblePlayer(self.reader, speech)
        self.player.play_button.clicked.connect(lambda _=False: self._stop_hymn())
        self.video: VideoPlayer | None = None

        bible_page = QWidget()
        bible_layout = QVBoxLayout(bible_page)
        bible_layout.setContentsMargins(0, 0, 0, 0)
        bible_layout.addWidget(self.workspace, 1)
        if videos is not None:
            self.video = VideoPlayer(self.reader, videos, view_factory, before_play=self._before_video)
            bible_layout.addWidget(self.video.screen)
            bible_layout.addWidget(self.video)
        bible_layout.addWidget(self.player)

        # Each side tool is a tab of its own that can be closed and opened again.
        self.side_pages: list[tuple[QWidget, str]] = []
        self.hymn_page: QWidget | None = None
        if self.qt_panel is not None:
            self.side_pages.append((self.qt_panel, "노트"))
        if self.hymn_panel is not None:
            self.hymn_page = QWidget()
            hymn_layout = QVBoxLayout(self.hymn_page)
            hymn_layout.setContentsMargins(0, 0, 0, 0)
            hymn_layout.addWidget(self.hymn_panel, 1)
            hymn_layout.addWidget(self.hymn_panel.screen)
            self.side_pages.append((self.hymn_page, "찬송"))
        if self.side_pages:
            self.side_tabs.addTab(*self.side_pages[0])
        self.side_tabs.setTabsClosable(True)
        self.side_tabs.tabCloseRequested.connect(self.close_side)
        self.side_tabs.currentChanged.connect(self._side_changed)
        self.side_add_button = ghost_button("＋", "닫은 탭 다시 열기")
        add_menu = QMenu(self.side_add_button)
        add_menu.aboutToShow.connect(lambda: self._fill_side_menu(add_menu))
        self.side_add_button.setMenu(add_menu)
        self.side_tabs.setCornerWidget(self.side_add_button)
        self.side_column.setVisible(self.side_tabs.count() > 0)

        self.center = QStackedWidget()
        self.center.addWidget(bible_page)
        self.pages = {
            "bible": bible_page,
            "dashboard": DashboardPage(self.reader, study, qt_repository),
            "library": LibraryPage(self.reader),
            "documents": DocumentsPage(documents),
            "bookmarks": BookmarksPage(self.reader, study),
            "psalms": PsalmPage(self.reader),
            "units": UnitsPage(),
            "help": HelpPage(),
            "plan": ReadingPlanPage(reading),
        }
        for key, page in self.pages.items():
            if key == "bible":
                continue
            self.center.addWidget(page)
            page.place_requested.connect(self.open_place)
            page.memo_requested.connect(self.open_memo)
        self.pages["library"].translation_requested.connect(self.choose_translation)
        self.pages["bookmarks"].changed.connect(self.reader.apply_marks)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.center)
        self.splitter.addWidget(self.side_column)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setSizes([700, 560])

        self.sidebar = Sidebar()
        self.sidebar.chosen.connect(self.choose_menu)
        self.sidebar.translation_chosen.connect(self.choose_translation)
        self.sidebar.find_requested.connect(self.find)
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.splitter, 1)
        self.setCentralWidget(central)
        self.sidebar.set_translations(self.reader.translations(), self.reader.translation_combo.currentData())
        self.sidebar.mark_page("bible")
        self.reader.translation_combo.currentIndexChanged.connect(
            lambda _: self.sidebar.mark_translation(self.reader.translation_combo.currentData())
        )

        self.navigator_button = ghost_button("☰", "왼쪽 메뉴 접기·펼치기", self.toggle_menu)
        self.back_button = ghost_button("‹", "읽던 곳으로 뒤로", lambda: self.step_history(-1))
        self.forward_button = ghost_button("›", "앞으로", lambda: self.step_history(1))
        self.history_button = ghost_button("기록", "최근에 읽은 곳")
        history_menu = QMenu(self.history_button)
        history_menu.aboutToShow.connect(lambda: self._fill_history(history_menu))
        self.history_button.setMenu(history_menu)
        self.history_button.setVisible(study is not None)
        self.wide_button = ghost_button("넓게 편집", "창 전체에서 서식 편집")
        self.wide_button.setCheckable(True)
        self.wide_button.toggled.connect(self.set_full_editor)
        for index, button in enumerate((self.navigator_button, self.back_button, self.forward_button)):
            self.reader.toolbar.insertWidget(index, button)
        self.workspace.tab_row.addWidget(self.history_button)
        self.read_button = ghost_button("✓ 읽음", "이 장을 읽었다고 성경통독표에 기록", self.mark_read)
        self.read_button.setVisible(reading is not None)
        self.workspace.tab_row.addWidget(self.read_button)
        # The chapter being stayed on, the seconds spent there, and whether it has been marked already.
        self._staying: tuple[str, int] | None = None
        self._stayed = 0
        self._stay_marked = False
        self.stay_timer = QTimer(self)
        self.stay_timer.setInterval(1000)
        self.stay_timer.timeout.connect(self._count_stay)
        if reading is not None:
            self.stay_timer.start()
        if self.qt_panel is not None:
            self.qt_panel.list.header.addWidget(self.wide_button)  # it belongs to the memo editor

        self.reader.chapter_changed.connect(self._record_visit)
        self.reader.chapter_changed.connect(self._restart_stay)
        self.reader.verse_list.memo_clicked.connect(self._open_memo_at)
        self.reader.new_memo_requested.connect(self.new_qt_if_possible)
        if self.reader.chapter is not None:
            self._record_visit(self.reader.book_id, self.reader.chapter)

        QShortcut(QKeySequence("Ctrl+L"), self, self._focus_search)
        QShortcut(QKeySequence("Ctrl+P"), self, self.toggle_narration)
        QShortcut(QKeySequence("Ctrl+T"), self, self.workspace.new_tab)
        QShortcut(QKeySequence("Ctrl+D"), self, self.reader.toggle_bookmark)
        QShortcut(QKeySequence("Ctrl+="), self, lambda: self.reader.change_font_size(1))
        QShortcut(QKeySequence("Ctrl+-"), self, lambda: self.reader.change_font_size(-1))
        if self.qt_panel is not None:
            menu = self.menuBar().addMenu("노트")
            menu.addAction("옆에서 간단히 쓰기", self.open_quick_qt)
            menu.addAction("넓게 편집", self.open_full_editor)
            new_action = menu.addAction("새 노트", self.new_qt)
            new_action.setShortcut(QKeySequence("Ctrl+N"))
            menu.addAction("Markdown 가져오기…", self.qt_panel.choose_import)
        self._build_settings_menu()
        self.set_narration("youtube" if self.video is not None else "windows")
        self._restore_settings()

    def _build_settings_menu(self) -> None:
        settings_menu = self.menuBar().addMenu("설정")
        self.settings_menu = settings_menu
        narration = settings_menu.addMenu("낭독 방식")
        group = QActionGroup(self)
        self.narration_actions = {}
        for source, label in (("youtube", "YouTube (기본)"), ("windows", "Windows 음성 합성")):
            action = narration.addAction(label, lambda source=source: self.set_narration(source))
            action.setCheckable(True)
            action.setEnabled(source != "youtube" or self.video is not None)
            group.addAction(action)
            self.narration_actions[source] = action
        if self.video is not None:
            settings_menu.addAction("낭독 영상 연결…", self.open_video_manager)
        if self._bible_installer is None and self._backup is None:
            return
        data_menu = settings_menu.addMenu("데이터")
        if self._bible_installer is not None:
            data_menu.addAction("성경 본문 설치…", self._open_bible_installer)
            data_menu.addAction("KJV 본문 설치…", self.choose_kjv)
            data_menu.addAction("NIV (1984) 본문 설치…", self.choose_niv)
            data_menu.addAction("현대인의 성경(KLB) 본문 설치…", self.choose_klb)
            data_menu.addAction("현대인의 성경 각주 설치…", self.choose_klb_notes)
            data_menu.addAction("현대어성경 본문 설치…", self.choose_hdb)
            data_menu.addAction("표준새번역 본문 설치…", self.choose_nksv)
            data_menu.addAction("쉬운성경 본문 설치…", self.choose_easy)
            data_menu.addAction("바른성경 본문 설치…", self.choose_barun)
        if self._backup is not None:
            data_menu.addAction("백업 만들기…", self.choose_backup)
            data_menu.addAction("백업에서 복원…", self.choose_restore)

    # -- left menu and pages ---------------------------------------------------
    def choose_menu(self, key: str) -> None:
        if key in self.pages:
            self.show_page(key)
        elif key == "search":
            self._focus_search()
        elif key == "memo" and self.qt_panel is not None:
            self.open_quick_qt()
        elif key == "parallel":
            self.show_page("bible")
            self.reader.parallel_button.toggle()
        elif key == "hymns" and self.hymn_page is not None:
            self.show_page("bible")
            self.open_side(self.hymn_page)
        elif key == "video":
            self.show_page("bible")
            self.toggle_narration()
        elif key == "backup" and self._backup is not None:
            self.choose_backup()
        elif key == "settings":
            button = self.sidebar.buttons["settings"]
            self.settings_menu.exec(button.mapToGlobal(button.rect().topRight()))
        elif key == "theme":
            self.toggle_theme()

    def show_page(self, key: str) -> None:
        if self.wide_button.isChecked():
            self.wide_button.setChecked(False)
        if key != "bible" and self.video is not None:
            self.video.stop()  # a hidden video must not keep playing
        page = self.pages[key]
        if key != "bible":
            page.refresh()
        self.center.setCurrentWidget(page)
        self.sidebar.mark_page(key)

    def open_place(self, book_id: str, chapter: int, verse: int) -> None:
        self.show_page("bible")
        self.reader.go_to(book_id, chapter, verse)

    def open_memo(self, qt_id: str) -> None:
        if self.qt_panel is not None:
            self._show_qt()
            self.qt_panel.open_qt(qt_id)

    def _open_memo_at(self, reference) -> None:
        """The mark beside a verse opens the note linked to it."""
        if self._qt_repository is None:
            return
        for summary in self._qt_repository.list_summaries("", reference.book_id, reference.chapter):
            document = self._qt_repository.get(summary.qt_id)
            if document and any(
                (r.book_id, r.chapter) == (reference.book_id, reference.chapter)
                and r.overlaps(reference.verse, reference.last_verse) for r in document.references
            ):
                self.open_memo(summary.qt_id)
                return

    def choose_translation(self, translation_id: str) -> None:
        self.show_page("bible")
        index = self.reader.translation_combo.findData(translation_id)
        if index >= 0:
            self.reader.translation_combo.setCurrentIndex(index)
        self.sidebar.mark_translation(self.reader.translation_combo.currentData())

    def find(self, query: str) -> None:
        self.show_page("bible")
        self.reader.search_input.setText(query)
        self.reader.submit_query(query)

    def toggle_menu(self) -> None:
        self._menu_chosen = True
        self.sidebar.set_collapsed(not self.sidebar.collapsed)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not getattr(self, "_menu_chosen", True):
            self.sidebar.set_collapsed(self.width() < _NARROW_WINDOW)

    def _restart_stay(self, book_id: str, chapter: int) -> None:
        if (book_id, chapter) != self._staying:
            self._staying, self._stayed, self._stay_marked = (book_id, chapter), 0, False

    def _count_stay(self) -> None:
        """Called every second; a chapter stayed on long enough is marked once."""
        if self.reader.chapter is None:
            return
        here = (self.reader.book_id, self.reader.chapter)
        if here != self._staying:
            self._staying, self._stayed, self._stay_marked = here, 0, False
        if self._stay_marked or not self.pages["plan"].auto_check.isChecked() or not self._is_reading():
            return
        self._stayed += 1
        if self._stayed >= AUTO_SECONDS:
            self.mark_read()

    def _is_reading(self) -> bool:
        """The chapter is in front of the reader, or being read aloud."""
        if self.isMinimized() or self.center.isHidden() or self.center.currentIndex() != 0:
            return False
        listening = self.player.state == "playing" or bool(self.video is not None and self.video.playing)
        return listening or self.isActiveWindow()

    def mark_read(self) -> None:
        if self._reading is None or self.reader.chapter is None:
            return
        here = (self.reader.book_id, self.reader.chapter)
        if self._stay_marked and self._staying == here:
            self.statusBar().showMessage("이 장은 방금 읽음으로 기록했습니다.")
            return
        self._staying, self._stay_marked = here, True
        plans = self._reading.read_chapter(self.reader.book_id, self.reader.chapter)
        today = self._reading.day_stats()[0]
        where = f"{self.reader.book_name(self.reader.book_id)} {self.reader.chapter}장"
        marked = f"통독표 {plans}개에 표시했습니다" if plans else "기록했습니다 (이 장이 있는 통독표는 없습니다)"
        self.statusBar().showMessage(f"{where}: {marked}. 오늘 {today.times}번 · {today.chapters}장")

    # -- visit history ---------------------------------------------------------
    def _record_visit(self, book_id: str, chapter: int) -> None:
        if self._study is not None:
            self._study.visit(book_id, chapter)
        if not (0 <= self._visit < len(self._visited) and self._visited[self._visit] == (book_id, chapter)):
            del self._visited[self._visit + 1:]
            self._visited.append((book_id, chapter))
            self._visit = len(self._visited) - 1
        self.back_button.setEnabled(self._visit > 0)
        self.forward_button.setEnabled(self._visit < len(self._visited) - 1)

    def step_history(self, step: int) -> None:
        index = self._visit + step
        if 0 <= index < len(self._visited):
            self._visit = index
            self.show_page("bible")
            self.reader.go_to(*self._visited[index])
            self._record_visit(*self._visited[index])

    def _fill_history(self, menu: QMenu) -> None:
        menu.clear()
        for place in self._study.history(20) if self._study else []:
            menu.addAction(
                f"{self.reader.book_name(place.book_id)} {place.chapter}장",
                lambda place=place: self.open_place(place.book_id, place.chapter, 1),
            )

    # -- narration -------------------------------------------------------------
    def set_narration(self, source: str) -> None:
        if self.video is None:
            source = "windows"
        elif source != "windows":
            source = "youtube"
        self.stop_narration()
        self.narration = source
        self.narration_actions[source].setChecked(True)
        self.player.setVisible(source == "windows")
        if self.video is not None:
            self.video.setVisible(source == "youtube")

    def open_video_manager(self) -> None:
        self.stop_narration()
        VideoManagerDialog(self.reader, self._videos, self).exec()
        self.video.refresh()

    # Only one thing is heard at a time.
    def _stop_bible_audio(self) -> None:
        self.player.stop()
        if self.video is not None:
            self.video.stop()

    def _before_video(self) -> None:
        self.player.stop()
        self._stop_hymn()

    def _stop_hymn(self) -> None:
        if self.hymn_panel is not None:
            self.hymn_panel.stop()

    def toggle_narration(self) -> None:
        if self.wide_button.isChecked():
            return  # the player is hidden in the full editor
        if self.narration == "youtube" and self.center.currentIndex() != 0:
            self.show_page("bible")  # the video has to be seen while it plays
        self._stop_hymn()
        (self.video if self.narration == "youtube" else self.player).toggle()

    def stop_narration(self) -> None:
        self._stop_hymn()
        self.player.stop()
        if self.video is not None:
            self.video.stop()

    # -- side tabs -------------------------------------------------------------
    def open_side(self, widget: QWidget) -> None:
        if self.side_tabs.indexOf(widget) < 0:
            order = [page for page, _ in self.side_pages]
            before = sum(self.side_tabs.indexOf(page) >= 0 for page in order[:order.index(widget)])
            self.side_tabs.insertTab(before, widget, self.side_pages[order.index(widget)][1])
        self._show_side(True)
        self.side_tabs.setCurrentWidget(widget)

    def close_side(self, index: int) -> None:
        """Put a tool away; what was being written in it is kept."""
        if self.side_tabs.widget(index) is self.hymn_page:
            self._stop_hymn()
        self.side_tabs.removeTab(index)
        if self.side_tabs.count() == 0:
            self._show_side(False)

    def open_sides(self) -> list[str]:
        return [self.side_tabs.tabText(index) for index in range(self.side_tabs.count())]

    def restore_sides(self, names: list[str], current: int) -> None:
        pages = {title: widget for widget, title in self.side_pages}
        names = ["노트" if name == "QT 메모" else name for name in names]  # saved before the tab was renamed
        wanted = [pages[name] for name in names if name in pages]
        while self.side_tabs.count():
            self.side_tabs.removeTab(0)
        for widget, title in self.side_pages:
            if widget in wanted:
                self.side_tabs.addTab(widget, title)
        if not wanted:
            self._show_side(False)
        elif 0 <= current < self.side_tabs.count():
            self.side_tabs.setCurrentIndex(current)

    def _side_changed(self, _: int) -> None:
        if self.side_tabs.currentWidget() is not self.hymn_page:
            self._stop_hymn()  # a hidden video must not keep playing

    def _fill_side_menu(self, menu: QMenu) -> None:
        menu.clear()
        for widget, title in self.side_pages:
            if self.side_tabs.indexOf(widget) < 0:
                menu.addAction(title, lambda widget=widget: self.open_side(widget))
        if menu.isEmpty():
            menu.addAction("모두 열려 있습니다").setEnabled(False)

    def _show_side(self, visible: bool) -> None:
        if visible and self.side_tabs.count() == 0 and self.side_pages:
            self.side_tabs.addTab(*self.side_pages[0])
        if not visible:
            self._stop_hymn()  # a hidden video must not keep playing
        self.side_column.setVisible(visible)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized() and getattr(self, "video", None):
            self.video.stop()
        super().changeEvent(event)

    # -- QT ---------------------------------------------------------------
    def open_quick_qt(self) -> None:
        self.wide_button.setChecked(False)
        self._show_qt()

    def open_full_editor(self) -> None:
        self._show_qt()
        self.wide_button.setChecked(True)

    def new_qt_if_possible(self) -> None:
        if self.qt_panel is not None:
            self.new_qt()

    def new_qt(self) -> None:
        self._show_qt()
        self.qt_panel.new_qt()

    def set_full_editor(self, full: bool) -> None:
        """Give the whole window to the same editor, so the draft is never recreated."""
        if self.qt_panel is None:
            return
        if full:
            self._show_qt()
            self.stop_narration()  # hidden players must not keep playing
        self.qt_panel.set_wide(full)
        self.center.setVisible(not full)
        self.sidebar.setVisible(not full)
        self.side_tabs.tabBar().setVisible(not full)
        self.side_add_button.setVisible(not full)
        self.wide_button.setVisible(not full)  # the editor has its own way back

    def _show_passage(self, reference) -> None:
        self.show_page("bible")
        self.reader.go_to(reference.book_id, reference.chapter, reference.verse, reference.end_verse)

    def _show_qt(self) -> None:
        self.open_side(self.qt_panel)
        self.qt_panel.editor.markdown_input.setFocus()

    # -- backup ---------------------------------------------------------------
    def choose_backup(self) -> None:
        suggested = self._backup.backup_dir / "mybible-backup.zip"
        filename, _ = QFileDialog.getSaveFileName(self, "백업 저장", str(suggested), "ZIP files (*.zip)")
        if not filename:
            return
        try:
            info = self._backup.create(Path(filename))
        except BackupError as error:
            QMessageBox.warning(self, "백업 실패", str(error))
            return
        warning = f"\n주의: 원본 파일이 없는 노트 {len(info.missing)}개는 포함되지 않았습니다." if info.missing else ""
        QMessageBox.information(self, "백업 완료", f"노트 {info.qts}개와 개인 데이터를 저장했습니다. 성경 본문 같은 기본 데이터는 포함되지 않습니다.\n{info.path}{warning}")

    def choose_restore(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "복원할 백업 선택", str(self._backup.backup_dir), "ZIP files (*.zip)"
        )
        if not filename:
            return
        answer = QMessageBox.question(
            self, "백업에서 복원",
            "현재 데이터를 선택한 백업의 내용으로 바꿉니다.\n현재 데이터는 먼저 따로 백업합니다. 계속할까요?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.restore_backup(Path(filename))

    def restore_backup(self, path: Path) -> bool:
        if self.qt_panel is not None and not self.qt_panel.editor.confirm_discard():
            return False
        self.stop_narration()
        try:
            report = self._backup.restore(path)
        except BackupError as error:
            QMessageBox.warning(self, "복원 실패", str(error))
            return False
        if self.qt_panel is not None:
            self.qt_panel.editor.new_document()
            self.qt_panel.list.refresh()
        self.reload_bible()
        if self._reading is not None:
            self._reading.seed_examples()  # a backup from before the plans has none
        if self.video is not None:
            self.video.refresh()
        if self.hymn_panel is not None:
            self.hymn_panel.refresh()
        self.statusBar().showMessage(f"복원 완료: 노트 {report.qts}개. 이전 데이터: {report.previous}")
        return True

    def reload_bible(self) -> None:
        """Show what was just installed or restored."""
        self.reader.reload()
        self.workspace.reload()
        self.sidebar.set_translations(self.reader.translations(), self.reader.translation_combo.currentData())
        self.show_page("bible")

    def _auto_backup(self) -> None:
        if self._backup is None:
            return
        try:
            self._backup.auto_backup()
        except BackupError as error:
            QMessageBox.warning(self, "자동 백업 실패", str(error))

    # -- appearance and settings -------------------------------------------
    def toggle_theme(self) -> None:
        self.set_theme("dark" if self.theme == "light" else "light")

    def set_theme(self, theme: str) -> None:
        self.theme = theme
        apply_theme(QApplication.instance(), theme)
        self.reader.verse_list.set_theme(theme)
        if self.workspace.second is not None:
            self.workspace.second.verse_list.set_theme(theme)
        if self.qt_panel is not None:
            self.qt_panel.editor.set_theme(theme)

    def _focus_search(self) -> None:
        self.show_page("bible")
        self.reader.search_input.setFocus()
        self.reader.search_input.selectAll()

    def _restore_settings(self) -> None:
        settings = self._settings
        if settings is None:
            return
        self.set_theme("dark" if settings.value("theme") == "dark" else "light")
        self.reader.verse_list.set_font_size(int(settings.value("font_size", DEFAULT_FONT)))
        self.set_narration(settings.value("speech/source", "youtube"))
        self.player.rate_combo.setCurrentIndex(int(settings.value("speech/rate", 1)))
        self.player.continue_check.setChecked(settings.value("speech/continue") in (True, "true"))
        if self.video is not None:
            self.video.continue_check.setChecked(settings.value("video/continue", True) in (True, "true"))
            self.video.hide_check.setChecked(settings.value("video/hidden", True) in (True, "true"))
        self.pages["plan"].auto_check.setChecked(settings.value("plan/auto", True) in (True, "true"))
        for key, widget in self._persisted_splitters():
            state = settings.value(key)
            if state:
                widget.restoreState(state)
        combo = self.reader.translation_combo
        combo.setCurrentIndex(max(combo.findData(settings.value("reader/translation")), 0))
        self.reader.set_parallel_translation(settings.value("reader/parallel_translation"))
        self.reader.notes_button.setChecked(settings.value("reader/notes") in (True, "true"))
        self.reader.parallel_button.setChecked(settings.value("reader/parallel") in (True, "true"))
        for name in _OPTIONS:
            self.reader.option_actions[name].setChecked(settings.value(f"reader/{name}", True) in (True, "true"))
        self.reader.columns_action.setChecked(settings.value("reader/columns") in (True, "true"))
        if settings.value("menu/collapsed") is not None:
            self._menu_chosen = True
            self.sidebar.set_collapsed(settings.value("menu/collapsed") in (True, "true"))
        if settings.value("side/open") is not None:
            try:
                names = json.loads(settings.value("side/open"))
            except (TypeError, ValueError):
                names = []
            self.restore_sides(names, int(settings.value("side/current", 0)))
        book_id, chapter = settings.value("book_id"), settings.value("chapter")
        if book_id and chapter:
            self.reader.go_to(book_id, int(chapter))
        try:
            states = json.loads(settings.value("tabs", "[]"))
        except (TypeError, ValueError):
            states = []
        self.workspace.restore_tabs(states, int(settings.value("tab", 0)))

    def _save_settings(self) -> None:
        settings = self._settings
        if settings is None:
            return
        settings.setValue("theme", self.theme)
        settings.setValue("plan/auto", self.pages["plan"].auto_check.isChecked())
        settings.setValue("speech/source", self.narration)
        if self.video is not None:
            settings.setValue("video/continue", self.video.continue_check.isChecked())
            settings.setValue("video/hidden", self.video.hide_check.isChecked())
        settings.setValue("speech/rate", self.player.rate_combo.currentIndex())
        settings.setValue("speech/continue", self.player.continue_check.isChecked())
        settings.setValue("font_size", self.reader.verse_list.font_size)
        if not self.wide_button.isChecked():
            for key, widget in self._persisted_splitters():
                settings.setValue(key, widget.saveState())
        settings.setValue("reader/translation", self.reader.translation_combo.currentData())
        settings.setValue("reader/parallel", self.reader.parallel_button.isChecked())
        settings.setValue("reader/notes", self.reader.notes_button.isChecked())
        settings.setValue("reader/parallel_translation", self.reader.parallel_combo.currentData())
        for name in _OPTIONS:
            settings.setValue(f"reader/{name}", self.reader.option_actions[name].isChecked())
        settings.setValue("reader/columns", self.reader.columns_action.isChecked())
        if self._menu_chosen:
            settings.setValue("menu/collapsed", self.sidebar.collapsed)
        settings.setValue("side/open", json.dumps(self.open_sides(), ensure_ascii=False))
        settings.setValue("side/current", self.side_tabs.currentIndex())
        settings.setValue("tabs", json.dumps(self.workspace.tab_states()))
        settings.setValue("tab", self.workspace.tabs.currentIndex())
        if self.reader.chapter is not None:
            settings.setValue("book_id", self.reader.book_id)
            settings.setValue("chapter", self.reader.chapter)

    def _persisted_splitters(self):
        yield "window/main", self.splitter
        if self.qt_panel is not None:
            yield "window/memo", self.qt_panel.splitter

    def closeEvent(self, event) -> None:
        if self.qt_panel is not None and not self.qt_panel.editor.confirm_discard():
            event.ignore()
            return
        self.stop_narration()
        self._save_settings()
        self._auto_backup()
        super().closeEvent(event)

    def choose_kjv(self) -> None:
        self._choose_text("KJV", self.install_kjv)

    def choose_niv(self) -> None:
        self._choose_text("NIV", self.install_niv)

    def choose_klb(self) -> None:
        self._choose_text("현대인의 성경", self.install_klb, "압축 파일 (*.zip)")

    def choose_hdb(self) -> None:
        self._choose_text("현대어성경", self.install_hdb)

    def choose_nksv(self) -> None:
        self._choose_text("표준새번역", self.install_nksv)

    def choose_easy(self) -> None:
        self._choose_text("쉬운성경", self.install_easy)

    def choose_barun(self) -> None:
        self._choose_text("바른성경", self.install_barun)

    def choose_klb_notes(self) -> None:
        self._choose_text("현대인의 성경 각주", self.install_klb_notes, "각주 파일 (*.tsv)")

    def _choose_text(self, name: str, install, files: str = "텍스트 파일 (*.txt)") -> None:
        path, _ = QFileDialog.getOpenFileName(self, f"{name} 파일 선택", "", files)
        if path:
            install(Path(path))

    def install_kjv(self, path: Path) -> bool:
        return self._install_text("KJV", self._bible_installer.install_kjv, path)

    def install_niv(self, path: Path) -> bool:
        return self._install_text("NIV", self._bible_installer.install_niv, path)

    def install_klb(self, path: Path) -> bool:
        return self._install_text("현대인의 성경", self._bible_installer.install_klb, path)

    def install_hdb(self, path: Path) -> bool:
        return self._install_text("현대어성경", self._bible_installer.install_hdb, path)

    def install_nksv(self, path: Path) -> bool:
        return self._install_text("표준새번역", self._bible_installer.install_nksv, path)

    def install_easy(self, path: Path) -> bool:
        return self._install_text("쉬운성경", self._bible_installer.install_easy, path)

    def install_barun(self, path: Path) -> bool:
        return self._install_text("바른성경", self._bible_installer.install_barun, path)

    def install_klb_notes(self, path: Path) -> bool:
        try:
            count = self._bible_installer.install_klb_notes(path)
        except (BibleImportValidationError, OSError, UnicodeDecodeError) as error:
            QMessageBox.warning(self, "각주 설치 실패", str(error))
            return False
        self.reload_bible()
        self.statusBar().showMessage(f"현대인의 성경 각주 {count:,}개를 설치했습니다. ‘각주’ 버튼으로 볼 수 있습니다.")
        return True

    def _install_text(self, name: str, install, path: Path) -> bool:
        try:
            report = install(path)
        except (BibleImportValidationError, OSError, UnicodeDecodeError, zipfile.BadZipFile) as error:
            QMessageBox.warning(self, f"{name} 설치 실패", str(error))
            return False
        self.stop_narration()
        self.reload_bible()
        self.statusBar().showMessage(f"{name} {report.verses:,}절을 설치했습니다. ‘대조 보기’로 함께 볼 수 있습니다.")
        return True

    def _open_bible_installer(self) -> None:
        if self._bible_installer is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("성경 본문 설치")
        dialog.resize(620, 360)
        widget = BibleInstallWidget(self._bible_installer, dialog)
        widget.installed.connect(self.stop_narration)
        widget.installed.connect(self.reload_bible)
        layout = QVBoxLayout(dialog)
        layout.addWidget(widget)
        dialog.exec()
