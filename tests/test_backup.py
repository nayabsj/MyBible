import zipfile
from pathlib import Path

import pytest

from mybible.application.bible_reader import BibleReaderService
from mybible.application.qt import QTService
from mybible.errors import BackupError
from mybible.storage.backup import AUTO_BACKUPS_KEPT, BackupService
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase
from mybible.storage.qt_repository import QTRepository
from mybible.ui.screens.main_window import MainWindow


class Home:
    """One computer's data folder."""

    def __init__(self, root: Path) -> None:
        self.database = SQLiteDatabase(root / "db.sqlite3")
        self.database.migrate()
        self.repository = QTRepository(self.database, root / "qt")
        self.service = QTService(self.repository)
        self.backup = BackupService(self.database, root / "qt", root / "backups")
        self.qt = root / "qt"

    def titles(self) -> list[str]:
        return sorted(item.title for item in self.repository.list_summaries())


def test_restore_on_another_folder_keeps_sources_and_current_data(tmp_path: Path) -> None:
    old, new = Home(tmp_path / "old"), Home(tmp_path / "new")
    saved = old.service.save(markdown="첫 줄\r\n둘째 줄", title="옮길 QT", tags=("은혜",))
    mine = new.service.save(markdown="새 컴퓨터의 글", title="기존 QT")

    report = new.backup.restore(old.backup.create().path)

    assert report.qts == 1
    assert new.titles() == ["옮길 QT"]
    assert new.repository.get(saved.qt_id).markdown == "첫 줄\r\n둘째 줄"
    assert (new.qt / f"{mine.qt_id}.md").is_file()
    new.backup.restore(report.previous)
    assert new.titles() == ["기존 QT"]


def _rewrite(source: Path, target: Path, change) -> Path:
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(target, "w") as after:
        for name in before.namelist():
            after.writestr(name, change(name, before.read(name)))
    return target


@pytest.mark.parametrize("change", [
    lambda name, data: b"tampered" if name.startswith("qt/") else data,
    lambda name, data: data.replace(b'"qt/', b'"../') if name == "manifest.json" else data,
    lambda name, data: b"[]" if name == "manifest.json" else data,
])
def test_bad_archive_changes_nothing(tmp_path: Path, change) -> None:
    home = Home(tmp_path / "home")
    home.service.save(markdown="원문", title="QT")
    bad = _rewrite(home.backup.create().path, tmp_path / "bad.zip", change)

    with pytest.raises(BackupError):
        home.backup.restore(bad)

    assert home.titles() == ["QT"]
    assert not list(home.backup.backup_dir.glob("before-restore-*"))


def test_restore_recovers_from_a_damaged_database(tmp_path: Path) -> None:
    home = Home(tmp_path / "home")
    home.service.save(markdown="원문", title="QT")
    archive = home.backup.create().path
    home.database.path.write_bytes(b"not a database" * 100)

    report = home.backup.restore(archive)

    assert home.titles() == ["QT"]
    assert (report.previous / "mybible.sqlite3").read_bytes().startswith(b"not a database")


def test_auto_backup_rotates_and_skips_a_damaged_state(tmp_path: Path) -> None:
    home = Home(tmp_path / "home")
    assert home.backup.auto_backup() is None
    saved = home.service.save(markdown="원문", title="QT")
    home.backup.backup_dir.mkdir(exist_ok=True)
    for day in range(1, 21):
        (home.backup.backup_dir / f"auto-2000-01-{day:02}.zip").write_bytes(b"old")

    good = home.backup.auto_backup().path
    assert len(list(home.backup.backup_dir.glob("auto-*.zip"))) == AUTO_BACKUPS_KEPT

    before = good.read_bytes()
    (home.qt / f"{saved.qt_id}.md").unlink()
    with pytest.raises(BackupError):
        home.backup.auto_backup()
    assert good.read_bytes() == before


def test_closing_the_app_backs_up_and_restore_refreshes_the_list(qtbot, tmp_path: Path) -> None:
    home = Home(tmp_path / "home")
    window = MainWindow(
        BibleReaderService(SQLiteBibleRepository(home.database)),
        qt_service=home.service, qt_repository=home.repository, backup=home.backup,
    )
    qtbot.addWidget(window)
    editor = window.qt_panel.editor
    editor.title_input.setText("백업될 글")
    editor.markdown_input.setPlainText("본문")
    assert editor.save()
    assert window.close()
    [archive] = home.backup.backup_dir.glob("auto-*.zip")

    window.qt_panel.new_qt()
    editor.markdown_input.setPlainText("나중 글")
    assert editor.save()
    assert window.restore_backup(archive)

    assert window.qt_panel.list.list_widget.count() == 1
    assert editor.qt_id is None
