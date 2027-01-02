"""New versions: published into one shared file, checked before they are run."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import tomllib
import urllib.error
from pathlib import Path

import pytest

import mybible
from mybible.application.app_update import AppUpdater
from mybible.errors import DriveError
from mybible.storage.database import SQLiteDatabase
from mybible.storage.google_drive import GoogleDrive


class FakeDrive:
    signed_in = True

    def __init__(self, folder: Path) -> None:
        folder.mkdir()
        self.file, self.properties, self.folder = folder / "installer", None, folder

    def own_installer(self):
        return {"id": "installer-file-id", "appProperties": self.properties} if self.properties else None

    def publish(self, path, name, properties, file_id, progress=None):
        shutil.copy(path, self.file)
        self.properties = properties
        return "installer-file-id"

    def file_info(self, file_id):
        data = self.file.read_bytes()
        return {"size": str(len(data)), "sha256Checksum": hashlib.sha256(data).hexdigest(),
                "appProperties": self.properties}

    def download_to(self, file_id, target, progress=None):
        shutil.copy(self.file, target)


def _updater(root: Path, drive, current: str) -> AppUpdater:
    database = SQLiteDatabase(root / "user.db")
    database.migrate()
    return AppUpdater(drive, database, root / "updates", current)


def test_the_version_is_written_the_same_in_both_places() -> None:
    project = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text("utf-8"))
    assert project["project"]["version"] == mybible.__version__


def test_a_published_installer_reaches_older_computers(tmp_path: Path) -> None:
    drive = FakeDrive(tmp_path / "drive")
    admin = _updater(tmp_path / "admin", drive, "0.2.0")
    installer = tmp_path / "MyBible-Setup-0.3.0.exe"
    installer.write_bytes(b"new program")
    assert admin.publish(installer) == ("installer-file-id", "0.3.0")
    assert admin.source() == "installer-file-id"
    with pytest.raises(DriveError):
        admin.publish(installer)  # not higher than what is there

    family = _updater(tmp_path / "family", drive, "0.2.0")
    assert family.check() is None  # no link yet
    assert family.set_source("https://drive.google.com/file/d/installer-file-id/view")
    release = family.check()
    assert release.version == "0.3.0"
    assert family.download(release).read_bytes() == b"new program"
    assert _updater(tmp_path / "newer", drive, "0.3.0").check() is None

    drive.file.write_bytes(b"NEW PROGRAM")  # changed after the check
    with pytest.raises(DriveError):
        family.download(release)
    assert not list((tmp_path / "family" / "updates").iterdir())


def test_a_version_uploaded_by_hand_is_read_from_its_name(tmp_path: Path) -> None:
    drive = FakeDrive(tmp_path / "drive")
    drive.file.write_bytes(b"new program")
    family = _updater(tmp_path / "family", drive, "0.2.0")
    family.set_source("https://drive.google.com/file/d/installer-file-id/view")
    plain = drive.file_info("installer-file-id")
    info = dict(plain, name="MyBible-Setup-0.3.0 (1).exe", appProperties={})
    drive.file_info = lambda file_id: info
    assert family.check().version == "0.3.0"

    # "Manage versions" keeps the id and the old note; the new file's name counts.
    info = dict(plain, name="MyBible-Setup.exe", originalFilename="MyBible-Setup-0.4.0.exe",
                appProperties={"version": "0.3.0"})
    assert family.check().version == "0.4.0"

    info = dict(plain, name="notes.zip", appProperties={})
    with pytest.raises(DriveError):
        family.check()
    family.forget_source()
    assert family.source() is None


def test_large_files_go_up_in_chunks(monkeypatch, tmp_path: Path) -> None:
    import mybible.storage.google_drive as module

    monkeypatch.setattr(module, "_CHUNK", 4)
    ranges = []

    class Reply(io.BytesIO):
        def __init__(self, body=b"", headers=None):
            super().__init__(body)
            self.headers = headers or {}

    def opener(request, timeout):
        if request.get_method() == "PATCH":
            return Reply(headers={"Location": "https://upload.example/session"})
        ranges.append(request.get_header("Content-range"))
        if len(ranges) < 3:
            raise urllib.error.HTTPError(request.full_url, 308, "Resume Incomplete", {}, io.BytesIO())
        return Reply(json.dumps({"id": "done"}).encode())

    drive = GoogleDrive(tmp_path / "client.json", opener=opener)
    drive._access = ("token", float("inf"))
    path = tmp_path / "file"
    path.write_bytes(b"0123456789")
    assert drive.publish(path, "name", {}, "existing") == "done"
    assert ranges == ["bytes 0-3/10", "bytes 4-7/10", "bytes 8-9/10"]


def test_an_accepted_update_closes_the_app_and_starts_the_installer(qtbot, monkeypatch, tmp_path: Path) -> None:
    from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QWidget

    from mybible.ui.screens.drive_panel import DriveController
    from mybible.ui.screens.update_panel import UpdateController

    drive = FakeDrive(tmp_path / "drive")
    installer = tmp_path / "MyBible-Setup-0.3.0.exe"
    installer.write_bytes(b"new program")
    _updater(tmp_path / "admin", drive, "0.2.0").publish(installer)
    family = _updater(tmp_path / "family", drive, "0.2.0")
    family.set_source("https://drive.google.com/file/d/installer-file-id/view")

    class Sync:
        pass

    Sync.drive = drive
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QApplication, "quit", lambda: None)
    window, launched, carried_on = QWidget(), [], []
    qtbot.addWidget(window)
    controller = DriveController(window, Sync(), QMenu(window), None, lambda path: True, lambda text: None)
    updates = UpdateController(window, family, controller, installed=True, launch=launched.append)
    updates.on_start(lambda: carried_on.append(True))
    qtbot.waitUntil(lambda: bool(launched), timeout=10000)
    assert launched[0].name == "MyBible-Setup-0.3.0.exe" and not carried_on


def test_about_shows_the_version_and_offers_a_check_only_when_signed_in(qtbot, tmp_path: Path) -> None:
    from mybible.application.bible_reader import BibleReaderService
    from mybible.storage.bible_repository import SQLiteBibleRepository
    from mybible.ui.screens.main_window import MainWindow

    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    window = MainWindow(BibleReaderService(SQLiteBibleRepository(database)))
    qtbot.addWidget(window)
    assert window.settings_menu.actions()[-1].text() == "About"
    box, check = window.about_box()
    assert box.text() == f"MyBible {mybible.__version__}" and check is None

    class Updates:
        class updater:
            class drive:
                signed_in = True

    window.updates = Updates()
    assert window.about_box()[1].text() == "업데이트 확인"
    Updates.updater.drive.signed_in = False
    assert window.about_box()[1] is None


def test_the_link_the_installer_brought_is_used_until_one_is_entered(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    bundled = tmp_path / "installed-update-source.json"  # beside the program, not in data
    bundled.write_text(json.dumps({"file_id": "from-the-installer"}), "utf-8")
    updater = AppUpdater(FakeDrive(tmp_path / "drive"), database, tmp_path / "updates", "0.2.0", bundled=bundled)
    assert updater.source() == "from-the-installer"
    assert updater.set_source("https://drive.google.com/file/d/typed-by-hand-id/view")
    assert updater.source() == "typed-by-hand-id"
    updater.forget_source()
    assert updater.source() == "from-the-installer"
