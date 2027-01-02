"""Base data from a received ZIP: checked first, and the user's records stay."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest

from mybible.application.bible_reader import BibleReaderService
from mybible.domain.bible import BibleBook, BibleReference, BibleTranslation, BibleVerse
from mybible.errors import ContentInstallError, DriveError
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.content_install import ContentInstaller
from mybible.storage.database import SQLiteDatabase
from mybible.storage.study_repository import StudyRepository
from mybible.storage.video_repository import VideoRepository
from mybible.ui.screens.content_setup import ContentSetupDialog
from mybible.ui.screens.main_window import MainWindow


def _archive(tmp_path: Path, client: bool = False) -> Path:
    source = SQLiteDatabase(tmp_path / "admin" / "user.db")
    source.migrate()
    bible = SQLiteBibleRepository(source)
    bible.upsert_translation(BibleTranslation("sample", "검증용 번역", "ko", "TEST", "test-only", "none"))
    bible.upsert_book(BibleBook("GEN", 1, "창세기", "old"))
    bible.upsert_verse(BibleVerse(BibleReference("sample", "GEN", 1, 1), "검증용 본문"))
    path = tmp_path / "default.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.write(source.content_path, "content.db")
        if client:
            archive.writestr("google-client.json", json.dumps({"installed": {"client_id": "id"}}))
    return path


def _new_computer(tmp_path: Path) -> tuple[SQLiteDatabase, ContentInstaller]:
    database = SQLiteDatabase(tmp_path / "pc" / "user.db")
    database.migrate()
    return database, ContentInstaller(database, tmp_path / "pc" / "backups", tmp_path / "pc" / "google-client.json")


def test_the_received_data_is_installed_and_records_stay(tmp_path: Path) -> None:
    archive = _archive(tmp_path, client=True)
    database, installer = _new_computer(tmp_path)
    StudyRepository(database).toggle_bookmark("GEN", 1, 1)
    assert not installer.has_bible()
    assert installer.inspect(archive).translations == ("검증용 번역",)
    assert not installer.has_bible()  # looking changes nothing

    installer.install(archive)
    assert installer.has_bible()
    assert (tmp_path / "pc" / "google-client.json").is_file()
    assert StudyRepository(database).bookmarked_verses("GEN", 1) == {1}
    assert list((tmp_path / "pc" / "backups").glob("content-before-import-*.db"))


def test_a_wrong_file_changes_nothing(tmp_path: Path) -> None:
    database, installer = _new_computer(tmp_path)
    installer.install(_archive(tmp_path))
    for name, data in (("other.txt", b"x"), ("content.db", b"not a database")):
        wrong = tmp_path / "wrong.zip"
        with zipfile.ZipFile(wrong, "w") as archive:
            archive.writestr(name, data)
        with pytest.raises(ContentInstallError):
            installer.install(wrong)
    assert installer.has_bible()


def test_first_run_dialog_leads_to_a_readable_bible(qtbot, tmp_path: Path) -> None:
    archive = _archive(tmp_path)
    database, installer = _new_computer(tmp_path)
    window = MainWindow(BibleReaderService(SQLiteBibleRepository(database)), content=installer,
                        videos=VideoRepository(database))
    qtbot.addWidget(window)
    dialog = ContentSetupDialog(installer, window)
    dialog.select(archive)
    assert dialog.install_button.isEnabled()
    dialog.install()
    assert dialog.result() == ContentSetupDialog.DialogCode.Accepted
    window.content_installed(first_run=False)
    assert window.reader.verse_list.count() == 1


def test_a_shared_link_signs_in_downloads_and_installs(qtbot, tmp_path: Path) -> None:
    archive = _archive(tmp_path)
    _, installer = _new_computer(tmp_path)

    class Drive:
        configured, signed_in, asked = True, False, []

        def sign_in(self, cancel) -> None:
            self.signed_in = True

        def download_shared(self, file_id, target) -> str:
            self.asked.append(file_id)
            shutil.copy(archive, target)
            return "2027-01-02T00:00:00Z"

    drive = Drive()
    dialog = ContentSetupDialog(installer, drive=drive)
    qtbot.addWidget(dialog)
    dialog.link_input.setText("https://example.com/file/d/1234567890abc/view")
    assert not dialog.fetch_button.isEnabled()
    dialog.link_input.setText("https://drive.google.com/file/d/1234567890abc/view?usp=sharing")
    with qtbot.waitSignal(dialog.accepted, timeout=10000):
        dialog.fetch()
    assert drive.asked == ["1234567890abc"] and drive.signed_in
    assert installer.has_bible()
    assert installer.source() == ("1234567890abc", "2027-01-02T00:00:00Z")


def test_개역개정_opens_first_until_another_is_chosen(qtbot, tmp_path: Path) -> None:
    database, _ = _new_computer(tmp_path)
    bible = SQLiteBibleRepository(database)
    for translation_id, name in (("a-first", "바른성경"), ("kor-krv-user", "개역개정")):
        bible.upsert_translation(BibleTranslation(translation_id, name, "ko", name, "test-only", "none"))
    window = MainWindow(BibleReaderService(bible))
    qtbot.addWidget(window)
    assert window.reader.translation_combo.currentData() == "kor-krv-user"


def test_data_that_did_not_come_through_the_link_still_follows_the_fixed_file(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    installer = ContentInstaller(database, tmp_path / "backups", default_source="fixed-file-id")
    assert installer.source() == ("fixed-file-id", "")
    installer.remember_source("another-file-id", "2027-01-02T00:00:00Z")
    assert installer.source() == ("another-file-id", "2027-01-02T00:00:00Z")


def test_the_empty_screen_offers_both_ways_and_other_checks_still_run(qtbot, monkeypatch, tmp_path: Path) -> None:
    from mybible.application.bible_reader import BibleReaderService
    from mybible.storage.bible_repository import SQLiteBibleRepository
    from mybible.ui.screens.main_window import MainWindow

    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    installer = ContentInstaller(database, tmp_path / "backups")
    window = MainWindow(BibleReaderService(SQLiteBibleRepository(database)), content=installer)
    qtbot.addWidget(window)
    assert not window.reader.content_actions.isHidden()
    assert window.reader.login_content_button.isHidden()  # no Google client here
    assert not window.reader.file_content_button.isHidden()

    asked, checked = [], []
    monkeypatch.setattr(window, "import_content", lambda **kwargs: asked.append(kwargs))
    window.reader.file_content_button.click()
    assert asked == [{"first_run": True, "choose_file": True}]

    class Updates:
        def on_start(self, then):
            checked.append("app")
            then()

    class Drive:
        def on_start(self, content, update):
            checked.append(content)

    window.updates, window.drive = Updates(), Drive()
    window.start()  # the first-run dialog is put off
    assert checked == ["app", None]
    window.updates = window.drive = None  # the stand-ins cannot be closed


def test_a_known_link_is_not_asked_for_unless_it_fails(qtbot, tmp_path: Path) -> None:
    class Drive:
        configured = True

    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    dialog = ContentSetupDialog(ContentInstaller(database, tmp_path / "backups"), drive=Drive())
    qtbot.addWidget(dialog)
    dialog.use_link("https://drive.google.com/file/d/a-known-file-id/view")
    assert dialog.link_input.isHidden() and dialog.fetch_button.isEnabled()
    dialog._fetch_done(DriveError("파일을 찾을 수 없습니다."))
    assert not dialog.link_input.isHidden()
