from pathlib import Path
import zipfile
import hashlib
import json

from mybible.storage import database as database_module
from mybible.storage.backup import BackupService
from mybible.storage.database import SQLiteDatabase
from mybible.storage.hymn_repository import Hymn, HymnRepository, HymnVideo
from mybible.storage.legacy import adopt_legacy_database
from mybible.storage.video_repository import VideoRepository


def _single_file(path: Path, monkeypatch) -> None:
    """A database as written before content and user data were split."""
    with monkeypatch.context() as patch:
        patch.setattr(database_module.SQLiteDatabase, "_split", lambda self: None)
        patch.setattr(database_module, "_CONTENT_SCHEMA", ())
        database = SQLiteDatabase(path)
        database.migrate()
    with database.connection() as connection:
        connection.execute("INSERT INTO chapter_videos VALUES ('ko', 'GEN', 1, 'abcdefghijk', 7)")
        connection.execute("INSERT INTO hymns VALUES (1, '곡')")
        connection.execute("INSERT INTO hymn_videos VALUES (1, 'aaaaaaaaaaa', '찬양', 1)")


def _tables(path: Path) -> set[str]:
    database = SQLiteDatabase(path)
    with database.connection() as connection:
        return {row[0] for row in connection.execute("SELECT name FROM main.sqlite_master WHERE type = 'table'")}


def test_old_database_is_split_and_kept(tmp_path: Path, monkeypatch) -> None:
    _single_file(tmp_path / "mybible.sqlite3", monkeypatch)
    database = SQLiteDatabase(tmp_path / "user.db")

    copy = adopt_legacy_database(database, tmp_path / "backups")
    database.migrate()

    assert copy.is_file() and not (tmp_path / "mybible.sqlite3").exists()
    assert not {"bible_verses", "chapter_videos", "hymns"} & _tables(database.path)
    assert VideoRepository(database).get("GEN", 1).start_seconds == 7
    assert HymnRepository(database).videos(1)[0].video_id == "aaaaaaaaaaa"
    assert adopt_legacy_database(database, tmp_path / "backups") is None


def test_hymn_changes_stay_with_the_user(tmp_path: Path, monkeypatch) -> None:
    _single_file(tmp_path / "user.db", monkeypatch)
    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    hymns = HymnRepository(database)

    hymns.add(Hymn(1, "무시"), HymnVideo(1, "bbbbbbbbbbb", "반주"))
    assert [v.video_id for v in hymns.videos(1)] == ["aaaaaaaaaaa", "bbbbbbbbbbb"]
    hymns.delete(1, "bbbbbbbbbbb")  # back to what the content has
    with database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM user_hymns").fetchone()[0] == 0
    hymns.delete(1, "aaaaaaaaaaa")
    assert hymns.search() == [] and hymns.videos(1) == []


def test_restoring_an_old_backup_keeps_the_content(tmp_path: Path, monkeypatch) -> None:
    _single_file(tmp_path / "old.sqlite3", monkeypatch)
    data = (tmp_path / "old.sqlite3").read_bytes()
    archive = tmp_path / "old.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("mybible.sqlite3", data)
        zipped.writestr("manifest.json", json.dumps(
            {"app": "MyBible", "files": {"mybible.sqlite3": hashlib.sha256(data).hexdigest()}}))
    database = SQLiteDatabase(tmp_path / "home" / "user.db")
    database.migrate()
    videos = VideoRepository(database)
    with database.connection() as connection:
        connection.execute("INSERT INTO chapter_videos VALUES ('ko', 'GEN', 1, 'zzzzzzzzzzz', 0)")

    BackupService(database, tmp_path / "home" / "qt", tmp_path / "home" / "backups").restore(archive)

    assert videos.defaults()[("ko", "GEN", 1)].video_id == "zzzzzzzzzzz"
    assert videos.get("GEN", 1).video_id == "abcdefghijk"  # the old link comes back as the user's


def test_video_tables_limited_to_two_editions_are_rebuilt(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    limited = "(edition TEXT NOT NULL CHECK (edition IN ('ko', 'en')), book_id TEXT NOT NULL, chapter INTEGER NOT NULL, video_id TEXT, start_seconds INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (edition, book_id, chapter))"
    with database.connection() as connection:
        for name in ("content.chapter_videos", "main.user_videos"):
            connection.execute(f"DROP TABLE {name}")
            connection.execute(f"CREATE TABLE {name} {limited}")
            connection.execute(f"INSERT INTO {name} VALUES ('en', 'GEN', 1, 'abcdefghijk', 5)")

    database.migrate()

    with database.connection() as connection:
        for name in ("chapter_videos", "user_videos"):
            connection.execute(f"INSERT INTO {name} VALUES ('niv', 'GEN', 1, 'abcdefghijk', 0)")
            assert connection.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == 2
