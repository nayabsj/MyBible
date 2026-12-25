from pathlib import Path

from mybible.config import AppPaths


def test_paths_keep_private_data_outside_source_tree(tmp_path: Path) -> None:
    paths = AppPaths.for_root(tmp_path / "MyBible")

    assert paths.database == tmp_path / "MyBible" / "data" / "mybible.sqlite3"
    assert paths.qt_markdown == tmp_path / "MyBible" / "data" / "qt"

    paths.ensure_directories()

    assert paths.database.parent.is_dir()
    assert paths.qt_markdown.is_dir()
    assert paths.backups.is_dir()
    assert paths.logs.is_dir()
