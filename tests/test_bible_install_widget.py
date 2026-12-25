from pathlib import Path
from zipfile import ZipFile

from mybible.storage.bible_import import BibleArchiveInstaller
from mybible.storage.database import SQLiteDatabase
from mybible.ui.screens.bible_install import BibleInstallWidget


def _archive(path: Path) -> Path:
    with ZipFile(path, "w") as archive:
        archive.writestr("1-01창세기.txt", "창1:1 검증 본문".encode("cp949"))
    return path


def test_install_widget_requires_inspection_and_rights_confirmation(qtbot, tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "mybible.sqlite3")
    widget = BibleInstallWidget(BibleArchiveInstaller(database))
    qtbot.addWidget(widget)
    widget.set_archive_path(_archive(tmp_path / "bible.zip"))

    widget.inspect_selected_archive()
    assert not widget.install_button.isEnabled()
    widget.rights_checkbox.setChecked(True)
    assert widget.install_button.isEnabled()
    with qtbot.waitSignal(widget.installed):
        widget.install_selected_archive()
    assert "설치 완료" in widget.status_label.text()
