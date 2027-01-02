from pathlib import Path

import pytest

from mybible.application.qt import QTService
from mybible.domain.bible import BibleReference
from mybible.errors import QTSourceChangedError
from mybible.storage.database import SQLiteDatabase
from mybible.storage.qt_repository import QTRepository


def test_explicit_qt_save_keeps_markdown_as_source_and_metadata_separate(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "mybible.sqlite3")
    repository = QTRepository(database, tmp_path / "qt")
    service = QTService(repository)

    saved = service.save(markdown="# 묵상\n\n**원문**", title="", references=(BibleReference("krv", "GEN", 1, 1),))
    source = tmp_path / "qt" / f"{saved.qt_id}.md"

    assert source.read_text(encoding="utf-8") == "# 묵상\n\n**원문**"
    loaded = repository.get(saved.qt_id)
    assert loaded is not None
    assert loaded.title == "제목 없는 노트"
    assert loaded.references == (BibleReference("krv", "GEN", 1, 1),)
    with database.connection() as connection:
        indexed = connection.execute("SELECT plain_text_index FROM qts WHERE qt_id = ?", (saved.qt_id,)).fetchone()[0]
    assert indexed == "묵상 원문"


def test_qt_search_uses_metadata_index(tmp_path: Path) -> None:
    repository = QTRepository(SQLiteDatabase(tmp_path / "db.sqlite3"), tmp_path / "qt")
    service = QTService(repository)
    service.save(markdown="은혜의 기록", title="첫 QT")
    service.save(markdown="다른 기록", title="기도")
    assert [item.title for item in repository.list_summaries("은혜")] == ["첫 QT"]


def test_qt_tags_are_separate_from_markdown(tmp_path: Path) -> None:
    repository = QTRepository(SQLiteDatabase(tmp_path / "db.sqlite3"), tmp_path / "qt")
    saved = QTService(repository).save(markdown="원문", title="QT", tags=("은혜", "기도", "은혜"))
    assert repository.get(saved.qt_id).tags == ("기도", "은혜")


def _service(tmp_path: Path) -> tuple[QTService, QTRepository]:
    repository = QTRepository(SQLiteDatabase(tmp_path / "db.sqlite3"), tmp_path / "qt")
    return QTService(repository), repository


def test_externally_edited_source_is_never_overwritten(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    saved = service.save(markdown="처음", title="QT")
    source = tmp_path / "qt" / f"{saved.qt_id}.md"
    source.write_text("밖에서 수정", encoding="utf-8")

    with pytest.raises(QTSourceChangedError):
        service.save(markdown="앱에서 수정", title="QT", qt_id=saved.qt_id, expected_source="처음")

    assert source.read_text(encoding="utf-8") == "밖에서 수정"
    assert not list((tmp_path / "qt").glob("*.tmp"))


def test_import_copies_line_endings_and_leaves_the_original(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    original = tmp_path / "옛 묵상.md"
    original.write_bytes("첫 줄\r\n둘째 줄".encode("cp949"))

    document = service.import_markdown(original)

    assert document.title == "옛 묵상"
    assert (tmp_path / "qt" / f"{document.qt_id}.md").read_bytes() == "첫 줄\r\n둘째 줄".encode("utf-8")
    assert original.read_bytes() == "첫 줄\r\n둘째 줄".encode("cp949")


def test_search_by_tag_and_chapter_with_verse_ranges(tmp_path: Path) -> None:
    service, repository = _service(tmp_path)
    reference = BibleReference("krv", "2PE", 1, 6, 8)
    saved = service.save(markdown="본문", title="인내", references=(reference,), tags=("경건",))
    service.save(markdown="본문", title="다른 글")

    assert [item.qt_id for item in repository.list_summaries("경건")] == [saved.qt_id]
    assert [item.qt_id for item in repository.list_summaries("", "2PE", 1)] == [saved.qt_id]
    assert repository.linked_verses("2PE", 1) == {6, 7, 8}
    assert repository.get(saved.qt_id).references == (reference,)


def test_notes_from_before_categories_become_general_notes(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "mybible.sqlite3")
    database.migrate()
    repository = QTRepository(database, tmp_path / "qt")
    saved = QTService(repository).save(markdown="원문", title="옛 노트")
    with database.connection() as connection:
        connection.execute("ALTER TABLE main.qts DROP COLUMN category")
    database.migrate()
    assert repository.get(saved.qt_id).category == "note"
