from mybible.domain.bible import VerseNote
from mybible.storage.bible_import import BibleArchiveInstaller
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase
from mybible.storage.footnotes import separate_notes


def test_footnotes_are_set_aside_with_their_places() -> None:
    (text, notes), = separate_notes(['<창조> a태초에 b)빛이 (어둠도) 있었다. (a. 또는 "처음" (히)) (b, 히, 오르)'])
    assert text == "<창조> 태초에 빛이 (어둠도) 있었다."
    assert notes == (VerseNote(5, "a", '또는 "처음" (히)'), VerseNote(9, "b", "히, 오르"))


def test_loose_marks_and_notes_are_handled() -> None:
    verses = separate_notes(["a처음 d없는 것", "다음 (a. 옆 절의 설명. b히, 표시 없음)"])
    assert verses[0] == ("처음 없는 것", (VerseNote(0, "a", "옆 절의 설명."),))
    assert verses[1] == ("다음", (VerseNote(2, "b", "히, 표시 없음"),))


def test_nksv_installs_verses_and_notes(tmp_path) -> None:
    path = tmp_path / "n.txt"
    path.write_text("\n".join(["a태초에 (a. 또는 처음)"] + ["본문"] * 31101), encoding="cp949")
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    database.migrate()
    assert BibleArchiveInstaller(database).install_nksv(path).verses == 31102
    bible = SQLiteBibleRepository(database)
    first = bible.list_verses("NKSV", "GEN", 1)[0]
    assert (first.text, first.notes) == ("태초에", (VerseNote(0, "a", "또는 처음"),))
    assert bible.has_notes("NKSV") and not bible.has_notes("KLB")
