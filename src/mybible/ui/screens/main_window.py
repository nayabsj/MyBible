"""Application shell: left menu, the Bible area or a page, and the memo panel."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtGui import QActionGroup, QKeySequence, QShortcut
from PySide6.QtTextToSpeech import QTextToSpeech
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QMainWindow, QMenu, QMessageBox, QPushButton, QSplitter,
    QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from mybible.application.app_update import AppUpdater
from mybible.application.bible_reader import BibleReaderService
from mybible.application.qt import QTService
from mybible.application.drive_sync import DriveSync
from mybible.errors import BackupError
from mybible.storage.content_install import ContentInstaller
from mybible.storage.backup import BackupService
from mybible.storage.hymn_repository import HymnRepository
from mybible.storage.qt_repository import QTRepository
from mybible.storage.reading_repository import ReadingRepository
from mybible.storage.study_repository import StudyRepository
from mybible.storage.video_repository import VideoRepository
from mybible.ui.screens.content_setup import ContentSetupDialog
from mybible.ui.screens.drive_panel import DriveController
from mybible.ui.components.verse_view import DEFAULT_FONT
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
from mybible.ui.screens.update_panel import UpdateController
from mybible import __version__, links
from mybible.ui.themes import apply_theme

_OPTIONS = ("show_headings", "show_numbers", "show_highlights", "show_memos")
_NARROW_WINDOW = 1200  # below this the left menu shows icons only
_SIDE_WIDTH = 400  # the side panel until the user drags it; the text gets the rest


# The top menu: title, then (key of the left menu, label).
_TOP_MENUS = (
    ("읽기", (("bible", "성경"), ("bookmarks", "즐겨찾기"), ("plan", "성경통독표"))),
    ("기록", (("memo", "노트"), ("documents", "문서"), ("library", "서재"))),
    ("연구", (("psalms", "시편 탐색기"), ("units", "단위 변환기"))),
    ("미디어·관리", (("hymns", "찬송"), ("video", "낭독 영상"))),
)


class MainWindow(QMainWindow):
    def __init__(
        self,
        bible_reader: BibleReaderService,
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
        drive: DriveSync | None = None,
        content: ContentInstaller | None = None,
        updater: AppUpdater | None = None,
    ) -> None:
        super().__init__()
        if qt_service is not None:
            MarkdownWebEditor.prepare(self)
        self.setWindowTitle("MyBible")
        self.setMinimumSize(960, 640)
        self.resize(1440, 900)
        self._settings = settings
        self._backup = backup
        self._drive_sync = drive
        self._content = content
        self._updater = updater
        self.updates: UpdateController | None = None
        self.drive: DriveController | None = None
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
        if self.side_tabs.count() == 0:
            self.side_column.hide()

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
        self._size_side = True  # until shown once, or a saved width is restored

        self.sidebar = Sidebar()
        self.sidebar.chosen.connect(self.choose_menu)
        self.sidebar.translation_chosen.connect(self.choose_translation)
        self.sidebar.toggle_requested.connect(self.toggle_menu)
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.splitter, 1)
        self.setCentralWidget(central)
        self.sidebar.set_translations(self.reader.translations(), self.reader.translation_combo.currentData())
        self.sidebar.mark_page("bible")
        self.sidebar.buttons["history"].setVisible(study is not None)
        self.reader.translation_combo.currentIndexChanged.connect(
            lambda _: self.sidebar.mark_translation(self.reader.translation_combo.currentData())
        )

        self.back_button = ghost_button("‹", "읽던 곳으로 뒤로", lambda: self.step_history(-1))
        self.forward_button = ghost_button("›", "앞으로", lambda: self.step_history(1))
        self.history_button = ghost_button("기록", "최근에 읽은 곳")
        history_menu = QMenu(self.history_button)
        history_menu.aboutToShow.connect(lambda: self._fill_history(history_menu))
        self.history_button.setMenu(history_menu)
        if study is None:
            self.history_button.hide()
        self.wide_button = ghost_button("넓게 편집", "창 전체에서 서식 편집")
        self.wide_button.setCheckable(True)
        self.wide_button.toggled.connect(self.set_full_editor)
        for index, button in enumerate((self.back_button, self.forward_button)):
            self.reader.toolbar.insertWidget(index, button)
        self.workspace.tab_row.addWidget(self.history_button)
        self.read_button = ghost_button("✓ 읽음", "이 장을 읽었다고 성경통독표에 기록", self.mark_read)
        if reading is None:
            self.read_button.hide()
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
        if self._content is not None:
            self.reader.content_login_requested.connect(
                lambda: self.import_content(first_run=True, link=links.BASE_DATA_ZIP))
            self.reader.content_file_requested.connect(
                lambda: self.import_content(first_run=True, choose_file=True))
            self.reader.offer_content(
                login=self._drive_sync is not None and self._drive_sync.drive.configured, file=True)
        if self.reader.chapter is not None:
            self._record_visit(self.reader.book_id, self.reader.chapter)

        QShortcut(QKeySequence("Ctrl+L"), self, self._focus_search)
        QShortcut(QKeySequence("Ctrl+P"), self, self.toggle_narration)
        QShortcut(QKeySequence("Ctrl+T"), self, self.workspace.new_tab)
        QShortcut(QKeySequence("Ctrl+D"), self, self.reader.toggle_bookmark)
        QShortcut(QKeySequence("Ctrl+="), self, lambda: self.reader.change_font_size(1))
        QShortcut(QKeySequence("Ctrl+-"), self, lambda: self.reader.change_font_size(-1))
        self.escape_shortcut = QShortcut(QKeySequence("Esc"), self.side_column, self.close_current_side)
        self.escape_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._build_place_menus()
        self._build_settings_menu()
        self.set_narration("youtube" if self.video is not None else "windows")
        self._restore_settings()

    def _build_place_menus(self) -> None:
        """The same places as the left menu, grouped along the top."""
        available = set(self.pages)
        if self.qt_panel is not None:
            available.add("memo")
        if self.hymn_page is not None:
            available.add("hymns")
        if self.video is not None:
            available.add("video")
        self.place_menus: dict[str, QMenu] = {}
        for title, places in _TOP_MENUS:
            menu = self.menuBar().addMenu(title)
            self.place_menus[title] = menu
            for key, label in places:
                if key in available:
                    menu.addAction(label, lambda key=key: self.choose_menu(key))
            menu.menuAction().setVisible(not menu.isEmpty())
        if self.qt_panel is not None:  # the note panel has the buttons; this is the key for them
            self.new_note_shortcut = QShortcut(QKeySequence("Ctrl+N"), self, self.new_qt)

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
        themes = settings_menu.addMenu("테마")
        theme_group = QActionGroup(self)
        self.theme_actions = {}
        for theme, label in (("light", "밝게"), ("dark", "어둡게")):
            action = themes.addAction(label, lambda theme=theme: self.set_theme(theme))
            action.setCheckable(True)
            theme_group.addAction(action)
            self.theme_actions[theme] = action
        self.theme_actions["light"].setChecked(True)  # until the saved choice is restored
        if self._backup is not None or self._content is not None:
            self._build_data_menu(settings_menu)
        settings_menu.addAction("About", self.show_about)

    def _build_data_menu(self, settings_menu: QMenu) -> None:
        data_menu = settings_menu.addMenu("데이터")
        if self._content is not None:
            data_menu.addAction("기본 데이터 가져오기…", lambda: self.import_content(first_run=False))
        if self._backup is not None:
            data_menu.addAction("백업 만들기…", self.choose_backup)
            data_menu.addAction("백업에서 복원…", self.choose_restore)
        if self._drive_sync is not None:
            self.drive = DriveController(
                self, self._drive_sync, data_menu, self._settings, self.restore_backup,
                lambda text: self.statusBar().showMessage(text, 10000),
            )
            if self._updater is not None:
                self.updates = UpdateController(self, self._updater, self.drive)

    def about_box(self) -> tuple[QMessageBox, QPushButton | None]:
        """The version, with a way to look for a newer one where Drive is in use."""
        box = QMessageBox(self)
        box.setWindowTitle("About")
        box.setIconPixmap(self.windowIcon().pixmap(48, 48))
        box.setText(f"MyBible {__version__}")
        check = None
        if self.updates is not None and self.updates.updater.drive.signed_in:
            check = box.addButton("업데이트 확인", QMessageBox.ButtonRole.ActionRole)
        box.addButton("닫기", QMessageBox.ButtonRole.RejectRole)
        return box, check

    def show_about(self) -> None:
        box, check = self.about_box()
        box.exec()
        if check is not None and box.clickedButton() is check:
            self.updates.check_now()
        box.deleteLater()

    # -- left menu and pages ---------------------------------------------------
    def choose_menu(self, key: str) -> None:
        if key in self.pages:
            self.show_page(key)
        elif key == "history":
            menu = QMenu(self)
            self._fill_history(menu)
            if menu.isEmpty():
                menu.addAction("아직 읽은 곳이 없습니다").setEnabled(False)
            button = self.sidebar.buttons["history"]
            menu.exec(button.mapToGlobal(button.rect().topRight()))
            menu.deleteLater()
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

    def toggle_menu(self) -> None:
        self._menu_chosen = True
        self.sidebar.set_collapsed(not self.sidebar.collapsed)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._size_side:  # only now does the splitter have its real width
            self._size_side = False
            self.layout().activate()
            self.splitter.setSizes([max(self.splitter.width() - _SIDE_WIDTH, 0), _SIDE_WIDTH])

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

    def close_current_side(self) -> None:
        """Esc: leave the wide editor, then close the note editor, then the side tab."""
        if self.wide_button.isChecked():
            self.wide_button.setChecked(False)
        elif self.qt_panel is not None and self.side_tabs.currentWidget() is self.qt_panel \
                and not self.qt_panel.editor.isHidden():
            self.qt_panel.close_editor()
        elif self.side_tabs.currentIndex() >= 0:
            self.close_side(self.side_tabs.currentIndex())
            self.reader.verse_list.setFocus()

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

    def write_quick_qt(self) -> None:
        """Open the side editor, with whatever was last in it."""
        self.open_quick_qt()
        self.qt_panel.show_editor()
        self.qt_panel.editor.markdown_input.setFocus()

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
            self.qt_panel.close_editor()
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

    def start(self) -> None:
        """Once the window is up: ask for the base data, or look for a newer copy on Drive."""
        content = self._content
        if content is not None and not content.has_bible():
            self.import_content(first_run=True)
            if content.has_bible():
                return
            content = None  # put off: do not ask again as a "newer version"
        # A newer app and the user's own records do not depend on having the text.
        if self.updates is not None:
            self.updates.on_start(lambda: self.drive.on_start(content, self.update_content))
        elif self.drive is not None:
            self.drive.on_start(content, self.update_content)

    def update_content(self, file_id: str) -> None:
        """Fetch the newer version of the shared base data."""
        self.import_content(first_run=False, link=f"https://drive.google.com/file/d/{file_id}/view")

    def import_content(self, first_run: bool, link: str = "", choose_file: bool = False) -> None:
        dialog = ContentSetupDialog(
            self._content, self, first_run=first_run,
            drive=self._drive_sync.drive if self._drive_sync is not None else None,
        )
        self.stop_narration()
        dialog.use_link(link or links.BASE_DATA_ZIP)
        if link:  # an update that was already agreed to starts by itself
            QTimer.singleShot(0, dialog.fetch)
        elif choose_file:
            QTimer.singleShot(0, dialog.choose_file)
        if dialog.exec() != ContentSetupDialog.DialogCode.Accepted:
            return
        self.content_installed(first_run)

    def content_installed(self, first_run: bool) -> None:
        if self._videos is not None:
            self._videos.seed()  # links shipped with this version, if newer than the received ones
        self.reload_bible()
        if self.video is not None:
            self.video.refresh()
        if self.hymn_panel is not None:
            self.hymn_panel.refresh()
        self.statusBar().showMessage("기본 데이터를 가져왔습니다.", 10000)
        if first_run:
            self._offer_records()

    def _offer_records(self) -> None:
        """After the first install, fetch what this user made on another computer."""
        if self.drive is None or not self._drive_sync.drive.configured:
            return
        if self._drive_sync.drive.signed_in:  # signed in to get the base data
            self.drive.check_now(quiet=False)
            return
        box = QMessageBox(self)
        box.setWindowTitle("개인 데이터")
        box.setText("다른 PC에서 쓰던 노트와 기록이 있나요?")
        fetch = box.addButton("Google 로그인해서 불러오기", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("새로 시작", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is fetch:
            self.drive.sign_in()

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
        self.theme_actions["dark" if theme == "dark" else "light"].setChecked(True)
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
                if widget is self.splitter:
                    self._size_side = False
        combo = self.reader.translation_combo
        combo.setCurrentIndex(max(combo.findData(settings.value("reader/translation") or combo.currentData()), 0))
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
        yield "window/main-v2", self.splitter  # v2: narrower side panel by default
        if self.qt_panel is not None and not self.qt_panel.editor.isHidden():
            yield "window/memo", self.qt_panel.splitter

    def closeEvent(self, event) -> None:
        if self.qt_panel is not None and not self.qt_panel.editor.confirm_discard():
            event.ignore()
            return
        self.stop_narration()
        self._save_settings()
        self._auto_backup()
        if self.drive is not None:
            self.drive.on_exit()
        super().closeEvent(event)

