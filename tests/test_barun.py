from mybible.domain.bible import VerseNote
from mybible.storage.bible_import import BibleArchiveInstaller
from mybible.storage.bible_repository import SQLiteBibleRepository
from mybible.storage.database import SQLiteDatabase
from mybible.storage.footnotes import separate_starred


def test_starred_notes_are_set_aside() -> None:
    assert separate_starred("사람이 *생명체가 되었다. / *생령") == ("사람이 생명체가 되었다.", (VerseNote(4, "*", "생령"),))
    assert separate_starred("(없음) / 다른 사본에는 있음.") == ("(없음)", (VerseNote(4, "*", "다른 사본에는 있음."),))


def test_barun_and_easy_install(tmp_path) -> None:
    path = tmp_path / "b.txt"
    path.write_text("\n".join(["[본문] *말 / *뜻"] * 31102), encoding="cp949")
    database = SQLiteDatabase(tmp_path / "db.sqlite3")
    database.migrate()
    installer = BibleArchiveInstaller(database)
    assert installer.install_barun(path).verses == installer.install_easy(path).verses == 31102
    bible = SQLiteBibleRepository(database)
    assert bible.list_verses("BARUN", "GEN", 1)[0].text == "[본문] 말"
    assert bible.list_verses("BARUN", "PSA", 3)[0].text == "<본문> 말"
    assert bible.list_verses("EASY", "GEN", 1)[0].text.startswith("<본문>")
