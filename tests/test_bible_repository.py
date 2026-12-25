from pathlib import Path

from mybible.domain.bible import BibleBook, BibleReference, BibleTranslation, BibleVerse
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase


def test_repository_returns_ordered_reader_data(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "mybible.sqlite3")
    database.migrate()
    repository = SQLiteBibleRepository(database)
    repository.upsert_translation(BibleTranslation("sample", "검증용 번역", "ko", "TEST", "test-only", "No distributable text"))
    repository.upsert_book(BibleBook("GEN", 1, "창세기", "old"))
    repository.upsert_verse(BibleVerse(BibleReference("sample", "GEN", 1, 2), "두 번째 검증용 본문"))
    repository.upsert_verse(BibleVerse(BibleReference("sample", "GEN", 1, 1), "첫 번째 검증용 본문"))

    assert [item.abbreviation for item in repository.list_translations()] == ["TEST"]
    assert repository.list_chapters("sample", "GEN") == [1]
    assert [item.reference.verse for item in repository.list_verses("sample", "GEN", 1)] == [1, 2]
