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
from mybible.application.qt import QTService
from mybible.storage.database import SQLiteDatabase
from mybible.ui.screens.main_window import MainWindow
from mybible.ui.themes import apply_theme


def main() -> int:
    application = QApplication(sys.argv)
    paths = AppPaths.default()
    paths.ensure_directories()
    database = SQLiteDatabase(paths.database)
    database.migrate()
    apply_theme(application, "light")
    qt_repository = QTRepository(database, paths.qt_markdown)
    window = MainWindow(BibleReaderService(SQLiteBibleRepository(database)), BibleArchiveInstaller(database), QTService(qt_repository), qt_repository, QSettings("MyBible", "MyBible"),
                        BackupService(database, paths.qt_markdown, paths.backups))
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
