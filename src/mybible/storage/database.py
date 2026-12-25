"""SQLite connection and schema migration support."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mybible.errors import DatabaseMigrationError


SCHEMA_VERSION = 1

_INITIAL_SCHEMA = """
CREATE TABLE schema_version (
    version INTEGER NOT NULL CHECK (version >= 1),
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO schema_version (version) VALUES (1);
"""

_MIGRATIONS: dict[int, tuple[str, ...]] = {
    2: (
        """
        CREATE TABLE bible_translations (
            translation_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            language_code TEXT NOT NULL,
            abbreviation TEXT NOT NULL UNIQUE,
            license_status TEXT NOT NULL,
            source_info TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE bible_books (
            book_id TEXT PRIMARY KEY,
            canonical_order INTEGER NOT NULL UNIQUE CHECK (canonical_order BETWEEN 1 AND 66),
            name_ko TEXT NOT NULL,
            testament TEXT NOT NULL CHECK (testament IN ('old', 'new'))
        )
        """,
        """
        CREATE TABLE bible_verses (
            translation_id TEXT NOT NULL,
            book_id TEXT NOT NULL,
            chapter INTEGER NOT NULL CHECK (chapter > 0),
            verse INTEGER NOT NULL CHECK (verse > 0),
            text TEXT NOT NULL,
            PRIMARY KEY (translation_id, book_id, chapter, verse),
            FOREIGN KEY (translation_id) REFERENCES bible_translations(translation_id),
            FOREIGN KEY (book_id) REFERENCES bible_books(book_id)
        )
        """,
    ),
    3: (
        "ALTER TABLE bible_translations ADD COLUMN source_hash TEXT",
        "ALTER TABLE bible_translations ADD COLUMN is_complete INTEGER NOT NULL DEFAULT 1 CHECK (is_complete IN (0, 1))",
    ),
    4: (
        """CREATE TABLE qts (
            qt_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            markdown_path TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            visibility TEXT NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'shared')),
            status TEXT NOT NULL DEFAULT 'draft',
            plain_text_index TEXT NOT NULL,
            source_hash TEXT NOT NULL
        )""",
        """CREATE TABLE qt_references (
            qt_id TEXT NOT NULL,
            translation_id TEXT NOT NULL,
            book_id TEXT NOT NULL,
            chapter_start INTEGER NOT NULL,
            verse_start INTEGER NOT NULL,
            chapter_end INTEGER NOT NULL,
            verse_end INTEGER NOT NULL,
            PRIMARY KEY (qt_id, translation_id, book_id, chapter_start, verse_start, chapter_end, verse_end),
            FOREIGN KEY (qt_id) REFERENCES qts(qt_id) ON DELETE CASCADE
        )""",
    ),
    5: (
        "CREATE TABLE tags (name TEXT PRIMARY KEY)",
        "CREATE TABLE qt_tags (qt_id TEXT NOT NULL, tag_name TEXT NOT NULL, PRIMARY KEY (qt_id, tag_name), FOREIGN KEY (qt_id) REFERENCES qts(qt_id) ON DELETE CASCADE, FOREIGN KEY (tag_name) REFERENCES tags(name))",
    ),
    # Some translations print several verses as one unit, e.g. 18-19.
    6: ("ALTER TABLE bible_verses ADD COLUMN verse_end INTEGER CHECK (verse_end > verse)",),
    7: (
        """CREATE TABLE chapter_videos (
            book_id TEXT NOT NULL,
            chapter INTEGER NOT NULL CHECK (chapter > 0),
            video_id TEXT NOT NULL,
            start_seconds INTEGER NOT NULL DEFAULT 0 CHECK (start_seconds >= 0),
            PRIMARY KEY (book_id, chapter)
        )""",
    ),
}

SCHEMA_VERSION = max(_MIGRATIONS, default=1)


class SQLiteDatabase:
    """Own the application's SQLite connection settings and schema version."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    @property
    def path(self) -> Path:
        return self._path

    def connect(self) -> sqlite3.Connection:
        """Open a connection configured for safe relational storage."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self._path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def migrate(self) -> None:
        """Bring a database created by MyBible to the current schema version."""
        with self.connection() as connection:
            has_version_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
            ).fetchone()
            if not has_version_table:
                connection.executescript(_INITIAL_SCHEMA)
                version = 1
            else:
                row = connection.execute("SELECT MAX(version) AS version FROM schema_version").fetchone()
                version = row["version"]
            if version is None:
                raise DatabaseMigrationError("Database schema version is missing.")
            if version > SCHEMA_VERSION:
                raise DatabaseMigrationError(
                    f"Database schema version {version} is newer than this application."
                )
            for target_version in range(version + 1, SCHEMA_VERSION + 1):
                statements = _MIGRATIONS.get(target_version)
                if statements is None:
                    raise DatabaseMigrationError(
                        f"No migration path is registered from schema version {target_version - 1}."
                    )
                for statement in statements:
                    connection.execute(statement)
                connection.execute("INSERT INTO schema_version (version) VALUES (?)", (target_version,))
