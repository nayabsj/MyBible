"""The installed app keeps its data beside itself; old data is copied, not moved."""

from __future__ import annotations

from pathlib import Path

from mybible.application.qt import QTService
from mybible.config import AppPaths
import mybible.storage.data_location as data_location
from mybible.storage.data_location import locate
from mybible.storage.database import SQLiteDatabase
from mybible.storage.qt_repository import QTRepository


def _notes(paths: AppPaths) -> QTRepository:
    return QTRepository(SQLiteDatabase(paths.database), paths.qt_markdown)


def test_old_data_is_copied_into_the_install_folder_once(tmp_path: Path) -> None:
    old = AppPaths.for_root(tmp_path / "appdata")
    old.ensure_directories()
    SQLiteDatabase(old.database).migrate()
    saved = QTService(_notes(old)).save(markdown="본문", title="옛 노트")
    old.google_client.write_text("{}", "utf-8")
    installed = tmp_path / "app"
    installed.mkdir()

    found = locate(installed, old)
    assert found.paths.root == installed and found.copied_from == old.root
    (old.qt_markdown / f"{saved.qt_id}.md").write_text("옛 곳에서 고침", "utf-8")
    assert _notes(found.paths).get(saved.qt_id).markdown == "본문"  # reads its own copy
    assert found.paths.google_client.is_file()
    assert old.database.is_file()

    again = locate(installed, old)
    assert again.paths.root == installed and again.copied_from is None


def test_a_new_computer_starts_in_the_install_folder(tmp_path: Path) -> None:
    installed = tmp_path / "app"
    installed.mkdir()
    found = locate(installed, AppPaths.for_root(tmp_path / "appdata"))
    assert found.paths.root == installed and found.copied_from is None and not found.problem


def test_the_old_place_stays_in_use_when_copying_fails(tmp_path: Path) -> None:
    old = AppPaths.for_root(tmp_path / "appdata")
    old.ensure_directories()
    old.database.write_bytes(b"not a database" * 100)
    installed = tmp_path / "app"
    installed.mkdir()
    found = locate(installed, old)
    assert found.paths == old and found.problem
    assert not (installed / "data").exists()


def test_data_that_cannot_be_written_stops_the_start(monkeypatch, tmp_path: Path) -> None:
    installed = AppPaths.for_root(tmp_path / "app")
    installed.ensure_directories()
    installed.database.write_bytes(b"")
    monkeypatch.setattr(data_location, "_writable", lambda folder: False)
    found = locate(installed.root, AppPaths.for_root(tmp_path / "appdata"))
    assert found.blocked and found.paths.root == installed.root
