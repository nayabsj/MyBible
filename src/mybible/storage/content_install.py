"""Install the shared base data (``content.db``) from a ZIP the user received.

The file is checked before it replaces anything, the old content is kept in the
backup folder, and the user database is never touched.  The ZIP may also carry
``google-client.json``, so that a new computer can sign in to Google.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import zipfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from mybible.errors import ContentInstallError, MyBibleError
from mybible.storage.database import SQLiteDatabase

_CONTENT = "content.db"
_CLIENT = "google-client.json"
_MAX_BYTES = 1024 * 1024 * 1024
_NEEDED = {
    "bible_translations": {"translation_id", "name", "language_code", "abbreviation", "license_status", "source_info"},
    "bible_books": {"book_id", "canonical_order", "name_ko", "testament"},
    "bible_verses": {"translation_id", "book_id", "chapter", "verse", "text"},
}


@dataclass(frozen=True, slots=True)
class ContentSummary:
    translations: tuple[str, ...]  # names
    hymns: int


class ContentInstaller:
    def __init__(
        self, database: SQLiteDatabase, backup_dir: Path, client_file: Path | None = None,
        default_source: str | None = None,
    ) -> None:
        self._default_source = default_source  # the fixed base data file
        self._database = database
        self._backup_dir = Path(backup_dir)
        self._client_file = Path(client_file) if client_file else None

    # -- where it came from -------------------------------------------------
    def remember_source(self, file_id: str, modified: str) -> None:
        """Keep which shared file was installed, to notice a newer version of it."""
        self._source_file.write_text(json.dumps({"file_id": file_id, "modified": modified}), "utf-8")

    def source(self) -> tuple[str, str] | None:
        try:
            data = json.loads(self._source_file.read_text("utf-8"))
            return str(data["file_id"]), str(data["modified"])
        except (OSError, ValueError, KeyError, TypeError):
            # Data that did not come through the link: which version it is, is unknown.
            return (self._default_source, "") if self._default_source else None

    @property
    def _source_file(self) -> Path:
        return self._database.content_path.with_name("content-source.json")

    def has_bible(self) -> bool:
        with self._database.connection() as connection:
            return connection.execute("SELECT 1 FROM content.bible_verses LIMIT 1").fetchone() is not None

    def inspect(self, archive: Path) -> ContentSummary:
        """Say what is inside, or why it cannot be used; nothing is changed."""
        with TemporaryDirectory() as work:
            return self._check(self._extract(Path(archive), Path(work)))

    def install(self, archive: Path) -> ContentSummary:
        target = self._database.content_path
        previous: Path | None = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=target.parent) as work:
                source = self._extract(Path(archive), Path(work))
                summary = self._check(source)
                if target.is_file():
                    self._backup_dir.mkdir(parents=True, exist_ok=True)
                    previous = self._backup_dir / f"content-before-import-{datetime.now():%Y%m%d-%H%M%S-%f}.db"
                    shutil.copy2(target, previous)
                source.replace(target)
                try:
                    self._database.migrate()
                except (sqlite3.Error, MyBibleError):
                    if previous:
                        shutil.copy2(previous, target)
                    raise
                self._install_client(Path(archive))
        except (OSError, sqlite3.Error) as error:
            raise ContentInstallError(f"기본 데이터를 가져오지 못했습니다: {error}") from error
        return summary

    @staticmethod
    def _member(archive: zipfile.ZipFile, name: str) -> zipfile.ZipInfo | None:
        found = [item for item in archive.infolist() if item.filename.rsplit("/", 1)[-1] == name and not item.is_dir()]
        return found[0] if len(found) == 1 else None

    def _extract(self, path: Path, work: Path) -> Path:
        try:
            with zipfile.ZipFile(path) as archive:
                item = self._member(archive, _CONTENT)
                if item is None:
                    raise ContentInstallError("ZIP 안에 content.db가 하나 있어야 합니다.")
                if item.file_size > _MAX_BYTES:
                    raise ContentInstallError("content.db가 너무 큽니다.")
                target = work / _CONTENT  # our own name, never the one in the ZIP
                with archive.open(item) as source, target.open("wb") as out:
                    shutil.copyfileobj(source, out)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as error:
            raise ContentInstallError(f"ZIP 파일을 열 수 없습니다: {error}") from error
        return target

    @staticmethod
    def _check(path: Path) -> ContentSummary:
        try:
            with closing(sqlite3.connect(path)) as connection:
                if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ContentInstallError("content.db가 손상되었습니다.")
                if connection.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger', 'view')").fetchone():
                    raise ContentInstallError("MyBible의 기본 데이터가 아닙니다.")
                for table, needed in _NEEDED.items():
                    columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
                    if not needed <= columns:
                        raise ContentInstallError("MyBible의 기본 데이터가 아닙니다.")
                if not connection.execute("SELECT 1 FROM bible_verses LIMIT 1").fetchone():
                    raise ContentInstallError("성경 본문이 들어 있지 않습니다.")
                names = tuple(row[0] for row in connection.execute("SELECT name FROM bible_translations ORDER BY name"))
                has_hymns = connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'hymns'").fetchone()
                hymns = connection.execute("SELECT COUNT(*) FROM hymns").fetchone()[0] if has_hymns else 0
        except sqlite3.Error as error:
            raise ContentInstallError(f"content.db를 읽을 수 없습니다: {error}") from error
        return ContentSummary(names, hymns)

    def _install_client(self, path: Path) -> None:
        """Take the Google client file only where there is none."""
        if self._client_file is None or self._client_file.exists():
            return
        with zipfile.ZipFile(path) as archive:
            item = self._member(archive, _CLIENT)
            if item is None or item.file_size > 65536:
                return
            data = archive.read(item)
        try:
            if not json.loads(data)["installed"]["client_id"]:
                return
        except (ValueError, KeyError, TypeError):
            return
        self._client_file.parent.mkdir(parents=True, exist_ok=True)
        self._client_file.write_bytes(data)
