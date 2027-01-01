"""Desktop application entry point."""

from __future__ import annotations

import sys

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mybible.application.bible_reader import BibleReaderService
from mybible.config import AppPaths
from mybible.storage.backup import BackupService
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.bible_import import BibleArchiveInstaller
from mybible.storage.qt_repository import QTRepository
from mybible.storage.video_repository import VideoRepository
from mybible.storage.hymn_repository import HymnRepository
from mybible.storage.reading_repository import ReadingRepository
from mybible.storage.study_repository import StudyRepository
from mybible.application.qt import QTService
from mybible.storage.database import SQLiteDatabase
from mybible.storage.legacy import adopt_legacy_database
from mybible.ui.screens.main_window import MainWindow
from mybible.ui.screens.player import create_speech_engine
from mybible.ui.screens.web_view import prepare_web_view
from mybible.ui.themes import apply_theme


def main() -> int:
    paths = AppPaths.default()
    paths.ensure_directories()
    prepare_web_view(paths.root / "webview2")  # before the application object
    application = QApplication(sys.argv)
    database = SQLiteDatabase(paths.database)
    adopt_legacy_database(database, paths.backups)
    database.migrate()
    videos = VideoRepository(database)
    videos.seed()
    reading = ReadingRepository(database)
    reading.seed_examples()
    apply_theme(application, "light")
    qt_repository = QTRepository(database, paths.qt_markdown)
    window = MainWindow(BibleReaderService(SQLiteBibleRepository(database)), BibleArchiveInstaller(database), QTService(qt_repository), qt_repository, QSettings("MyBible", "MyBible"),
                        BackupService(database, paths.qt_markdown, paths.backups, paths.documents),
                        create_speech_engine(application), videos,
                        hymns=HymnRepository(database),
                        study=StudyRepository(database), documents=paths.documents,
                        reading=reading)
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
