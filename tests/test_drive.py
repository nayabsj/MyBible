"""Drive backup: what is sent, what is received, and when nothing is replaced."""

from __future__ import annotations

import io
import json
import shutil
import threading
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from mybible.application.drive_sync import CONFLICT, DOWNLOAD, NOTHING, PREFIX, UPLOAD, DriveSync
from mybible.application.qt import QTService
from mybible.errors import DriveLoginRequired
from mybible.storage.backup import BackupService
from mybible.storage.database import SQLiteDatabase
from mybible.storage.google_drive import READ_SCOPE, SCOPE, DriveFile, GoogleDrive
from mybible.storage.qt_repository import QTRepository
from mybible.storage.study_repository import StudyRepository


class FakeDrive:
    """The folder on Drive, shared by every computer in a test."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.files = folder, []
        folder.mkdir()

    def list_files(self, prefix):
        return [item for item in reversed(self.files) if item.name.startswith(prefix)]

    def upload(self, path, name, properties):
        item = DriveFile(str(len(self.files)), name, "2027-01-02T00:00:00Z", dict(properties))
        shutil.copy(path, self.folder / item.file_id)
        self.files.append(item)
        return item

    def download(self, file_id, target):
        shutil.copy(self.folder / file_id, target)

    def trash(self, file_id):
        self.files = [item for item in self.files if item.file_id != file_id]


class Computer:
    def __init__(self, root: Path, drive: FakeDrive) -> None:
        database = SQLiteDatabase(root / "user.db")
        database.migrate()
        self.repository = QTRepository(database, root / "qt")
        self.notes = QTService(self.repository)
        self.study = StudyRepository(database)
        self.backup = BackupService(database, root / "qt", root / "backups", root / "documents")
        self.sync = DriveSync(drive, database, self.backup, root / "qt", root / "documents", root / "state.json")

    def receive(self, check) -> None:
        self.backup.restore(self.sync.download(check.remote))
        self.sync.restored(check.remote)

    def titles(self):
        return sorted(item.title for item in self.repository.list_summaries())


def test_changes_travel_one_way_and_two_sided_edits_are_not_overwritten(tmp_path: Path) -> None:
    drive = FakeDrive(tmp_path / "drive")
    home, office = Computer(tmp_path / "home", drive), Computer(tmp_path / "office", drive)
    home.notes.save(markdown="본문", title="집에서 쓴 노트")
    assert home.sync.check().action == UPLOAD
    home.sync.upload()
    assert home.sync.check().action == NOTHING

    first = office.sync.check()
    assert first.action == DOWNLOAD  # a new computer has nothing to lose
    office.receive(first)
    assert office.titles() == ["집에서 쓴 노트"]
    assert office.sync.check().action == NOTHING

    office.notes.save(markdown="본문", title="밖에서 쓴 노트")
    assert office.sync.check().action == UPLOAD
    office.sync.upload()
    assert home.sync.check().action == DOWNLOAD

    home.notes.save(markdown="다른 글", title="받기 전에 쓴 노트")
    assert home.sync.check().action == CONFLICT
    assert home.titles() == ["받기 전에 쓴 노트", "집에서 쓴 노트"]  # checking changes nothing


def test_a_first_exchange_with_data_on_both_sides_is_a_conflict(tmp_path: Path) -> None:
    drive = FakeDrive(tmp_path / "drive")
    home, office = Computer(tmp_path / "home", drive), Computer(tmp_path / "office", drive)
    home.notes.save(markdown="본문", title="집")
    home.sync.upload()
    office.notes.save(markdown="본문", title="밖")
    assert office.sync.check().action == CONFLICT


def test_only_the_newest_backups_are_kept_and_marks_count_as_changes(tmp_path: Path) -> None:
    drive = FakeDrive(tmp_path / "drive")
    home = Computer(tmp_path / "home", drive)
    home.notes.save(markdown="본문", title="노트")
    home.sync.upload()
    home.study.toggle_bookmark("GEN", 1, 1)
    assert home.sync.check().action == UPLOAD
    for _ in range(12):
        home.sync.upload()
    assert len(drive.list_files(PREFIX)) == 10


class MemoryStore:
    def __init__(self):
        self.token = None

    def load(self):
        return self.token

    def save(self, token):
        self.token = token

    def clear(self):
        self.token = None


class Reply(io.BytesIO):
    headers: dict = {}


def client_file(tmp_path: Path) -> Path:
    path = tmp_path / "google-client.json"
    path.write_text(json.dumps({"installed": {"client_id": "id", "client_secret": "secret"}}), "utf-8")
    return path


def test_sign_in_uses_pkce_and_keeps_only_the_refresh_token(tmp_path: Path) -> None:
    sent, store = [], MemoryStore()

    def opener(request, timeout):
        sent.append(dict(urllib.parse.parse_qsl(request.data.decode())))
        return Reply(json.dumps({"access_token": "a", "refresh_token": "r", "scope": SCOPE}).encode())

    def browser(url):
        asked = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        assert asked["scope"].split() == [SCOPE, READ_SCOPE] and asked["code_challenge_method"] == "S256"
        back = f"{asked['redirect_uri']}/?state={asked['state']}&code=c"
        threading.Thread(target=lambda: urllib.request.urlopen(back).read(), daemon=True).start()

    drive = GoogleDrive(client_file(tmp_path), store, opener=opener, browser=browser)
    drive.sign_in()
    assert store.token == "r" and drive.signed_in
    assert sent[0]["code"] == "c" and sent[0]["code_verifier"]


def test_an_expired_login_is_forgotten(tmp_path: Path) -> None:
    store = MemoryStore()
    store.token = "old"

    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 400, "bad", {}, io.BytesIO(b'{"error": "invalid_grant"}'))

    drive = GoogleDrive(client_file(tmp_path), store, opener=opener)
    with pytest.raises(DriveLoginRequired):
        drive.list_files(PREFIX)
    assert store.token is None


def test_window_offers_the_drive_menu_and_sends_changes_on_exit(qtbot, tmp_path: Path) -> None:
    from mybible.application.bible_reader import BibleReaderService
    from mybible.storage.bible_repository import SQLiteBibleRepository
    from mybible.ui.screens.main_window import MainWindow

    class Signed(FakeDrive):
        configured = signed_in = True

    drive = Signed(tmp_path / "drive")
    computer = Computer(tmp_path / "pc", drive)
    database = SQLiteDatabase(tmp_path / "pc" / "user.db")
    window = MainWindow(BibleReaderService(SQLiteBibleRepository(database)), backup=computer.backup, drive=computer.sync)
    qtbot.addWidget(window)
    window.drive.refresh_menu()
    assert window.drive.upload_action.isEnabled()
    computer.notes.save(markdown="본문", title="노트")
    from mybible.ui.screens import drive_panel

    notices: list[str] = []
    real = drive_panel._ExitNotice.show
    drive_panel._ExitNotice.show = lambda notice: (notices.append(notice.windowTitle()), real(notice))
    try:
        window.close()
        assert len(drive.list_files(PREFIX)) == 1 and len(notices) == 1
        Signed.signed_in = False  # logged out: close without a word
        window.drive.on_exit()
        assert len(notices) == 1
    finally:
        drive_panel._ExitNotice.show = real


@pytest.mark.parametrize("modified, fetched", [("new", ["file"]), ("old", [])])
def test_newer_base_data_is_offered_at_start(qtbot, monkeypatch, tmp_path: Path, modified, fetched) -> None:
    from PySide6.QtWidgets import QMenu, QMessageBox, QWidget

    from mybible.ui.screens.drive_panel import DriveController

    class Signed(FakeDrive):
        configured = signed_in = True

        def shared_modified(self, file_id):
            return modified

    class Content:
        def source(self):
            return "file", "old"

    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window, asked = QWidget(), []
    qtbot.addWidget(window)
    sync = Computer(tmp_path / "pc", Signed(tmp_path / "drive")).sync
    controller = DriveController(window, sync, QMenu(window), None, lambda path: True, lambda text: None)
    controller.on_start(Content(), asked.append)
    qtbot.waitUntil(lambda: bool(sync.drive.files) and not controller.busy, timeout=10000)  # own data follows
    assert asked == fetched
