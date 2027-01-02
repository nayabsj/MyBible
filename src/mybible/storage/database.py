"""SQLite connection and schema migration support.

Data is kept in two files.  ``content.db`` holds what the app serves (Bible
text, narration links, hymns) and can be replaced as a whole.  The user
database holds only what the user made, including changes laid over the
content, and is what gets backed up.  Every connection has both attached, so
table names, which never repeat between the two, need no prefix.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mybible.errors import DatabaseMigrationError


CONTENT_FILE = "content.db"
_SPLIT_VERSION = 10  # content moved out of the user database
_EDITION_CHECK = " CHECK (edition IN ('ko', 'en'))"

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
    8: (
        "CREATE TABLE hymns (number INTEGER PRIMARY KEY CHECK (number > 0), title TEXT NOT NULL)",
        """CREATE TABLE hymn_videos (
            number INTEGER NOT NULL,
            video_id TEXT NOT NULL,
            label TEXT NOT NULL,
            is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
            PRIMARY KEY (number, video_id),
            FOREIGN KEY (number) REFERENCES hymns(number) ON DELETE CASCADE
        )""",
    ),
    # Narration videos per edition; links made before this belong to the Korean one.
    9: (
        """CREATE TABLE edition_videos (
            edition TEXT NOT NULL CHECK (edition IN ('ko', 'en')),
            book_id TEXT NOT NULL,
            chapter INTEGER NOT NULL CHECK (chapter > 0),
            video_id TEXT NOT NULL,
            start_seconds INTEGER NOT NULL DEFAULT 0 CHECK (start_seconds >= 0),
            PRIMARY KEY (edition, book_id, chapter)
        )""",
        "INSERT INTO edition_videos SELECT 'ko', book_id, chapter, video_id, start_seconds FROM chapter_videos",
        "DROP TABLE chapter_videos",
        "ALTER TABLE edition_videos RENAME TO chapter_videos",
    ),
}

SCHEMA_VERSION = _SPLIT_VERSION

_CONTENT_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS content.bible_translations (
        translation_id TEXT PRIMARY KEY, name TEXT NOT NULL, language_code TEXT NOT NULL,
        abbreviation TEXT NOT NULL UNIQUE, license_status TEXT NOT NULL, source_info TEXT NOT NULL,
        source_hash TEXT, is_complete INTEGER NOT NULL DEFAULT 1 CHECK (is_complete IN (0, 1)))""",
    """CREATE TABLE IF NOT EXISTS content.bible_books (
        book_id TEXT PRIMARY KEY, canonical_order INTEGER NOT NULL UNIQUE CHECK (canonical_order BETWEEN 1 AND 66),
        name_ko TEXT NOT NULL, testament TEXT NOT NULL CHECK (testament IN ('old', 'new')))""",
    """CREATE TABLE IF NOT EXISTS content.bible_verses (
        translation_id TEXT NOT NULL, book_id TEXT NOT NULL, chapter INTEGER NOT NULL CHECK (chapter > 0),
        verse INTEGER NOT NULL CHECK (verse > 0), text TEXT NOT NULL, verse_end INTEGER CHECK (verse_end > verse),
        PRIMARY KEY (translation_id, book_id, chapter, verse),
        FOREIGN KEY (translation_id) REFERENCES bible_translations(translation_id),
        FOREIGN KEY (book_id) REFERENCES bible_books(book_id))""",
    """CREATE TABLE IF NOT EXISTS content.verse_notes (
        translation_id TEXT NOT NULL, book_id TEXT NOT NULL, chapter INTEGER NOT NULL, verse INTEGER NOT NULL,
        number INTEGER NOT NULL, position INTEGER NOT NULL CHECK (position >= 0), marker TEXT NOT NULL, note TEXT NOT NULL,
        PRIMARY KEY (translation_id, book_id, chapter, verse, number))""",
    """CREATE TABLE IF NOT EXISTS content.chapter_videos (
        edition TEXT NOT NULL, book_id TEXT NOT NULL,
        chapter INTEGER NOT NULL CHECK (chapter > 0), video_id TEXT NOT NULL,
        start_seconds INTEGER NOT NULL DEFAULT 0 CHECK (start_seconds >= 0),
        PRIMARY KEY (edition, book_id, chapter))""",
    "CREATE TABLE IF NOT EXISTS content.hymns (number INTEGER PRIMARY KEY CHECK (number > 0), title TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS content.hymn_videos (
        number INTEGER NOT NULL, video_id TEXT NOT NULL, label TEXT NOT NULL,
        is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
        PRIMARY KEY (number, video_id), FOREIGN KEY (number) REFERENCES hymns(number) ON DELETE CASCADE)""",
    "CREATE TABLE IF NOT EXISTS content.content_info (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    # Shown on tabs and menus; text installed earlier was labelled "KRV".
    "UPDATE OR IGNORE content.bible_translations SET abbreviation = '개역개정' "
    "WHERE translation_id = 'kor-krv-user' AND abbreviation = 'KRV'",
)

# The user's changes. A video row without an id hides the link; a hymn row
# replaces that hymn's whole video list, and hides the hymn if the list is empty.
_USER_OVERRIDES = (
    """CREATE TABLE user_videos (
        edition TEXT NOT NULL, book_id TEXT NOT NULL,
        chapter INTEGER NOT NULL CHECK (chapter > 0), video_id TEXT,
        start_seconds INTEGER NOT NULL DEFAULT 0 CHECK (start_seconds >= 0),
        PRIMARY KEY (edition, book_id, chapter))""",
    "CREATE TABLE user_hymns (number INTEGER PRIMARY KEY CHECK (number > 0), title TEXT NOT NULL)",
    """CREATE TABLE user_hymn_videos (
        number INTEGER NOT NULL, video_id TEXT NOT NULL, label TEXT NOT NULL,
        is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
        PRIMARY KEY (number, video_id), FOREIGN KEY (number) REFERENCES user_hymns(number) ON DELETE CASCADE)""",
)

# The reader's own marks; added when missing, so no version step is needed.
_USER_TABLES = (
    """CREATE TABLE IF NOT EXISTS main.reading_plans (
        plan_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, year INTEGER NOT NULL, created_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS main.reading_rows (
        plan_id INTEGER NOT NULL, seq INTEGER NOT NULL, line TEXT NOT NULL, PRIMARY KEY (plan_id, seq))""",
    """CREATE TABLE IF NOT EXISTS main.reading_marks (
        plan_id INTEGER NOT NULL, seq INTEGER NOT NULL, cell INTEGER NOT NULL, idx INTEGER NOT NULL,
        count INTEGER NOT NULL CHECK (count BETWEEN 1 AND 9), PRIMARY KEY (plan_id, seq, cell, idx))""",
    """CREATE TABLE IF NOT EXISTS main.reading_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, batch TEXT NOT NULL, plan_id INTEGER, seq INTEGER, cell INTEGER,
        idx INTEGER, book_id TEXT NOT NULL, chapter INTEGER NOT NULL, part TEXT NOT NULL, read_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS main.reading_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS main.highlights (
        book_id TEXT NOT NULL, chapter INTEGER NOT NULL, verse INTEGER NOT NULL, translation_id TEXT NOT NULL,
        start_pos INTEGER NOT NULL DEFAULT 0, end_pos INTEGER NOT NULL DEFAULT 0, color TEXT NOT NULL,
        text TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY (book_id, chapter, verse, translation_id, start_pos, end_pos))""",
    """CREATE TABLE IF NOT EXISTS main.bookmarks (
        book_id TEXT NOT NULL, chapter INTEGER NOT NULL, verse INTEGER NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY (book_id, chapter, verse))""",
    """CREATE TABLE IF NOT EXISTS main.history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, book_id TEXT NOT NULL, chapter INTEGER NOT NULL, visited_at TEXT NOT NULL)""",
)

_BIBLE_COLUMNS = {
    "bible_translations": "translation_id, name, language_code, abbreviation, license_status, source_info, source_hash, is_complete",
    "bible_books": "book_id, canonical_order, name_ko, testament",
    "bible_verses": "translation_id, book_id, chapter, verse, text, verse_end",
}
_VIDEO_COLUMNS = "edition, book_id, chapter, video_id, start_seconds"
_HYMN_VIDEO_COLUMNS = "number, video_id, label, is_default"


def _empty(connection: sqlite3.Connection, table: str) -> bool:
    return connection.execute(f"SELECT 1 FROM content.{table} LIMIT 1").fetchone() is None


def _move_content(connection: sqlite3.Connection) -> None:
    """Move service data of a single-file database into the attached content.

    Content that is already there is left alone; what differs from it in the
    old file (as when an old backup is restored) becomes the user's changes.
    """
    if _empty(connection, "bible_verses"):
        for table, columns in _BIBLE_COLUMNS.items():
            connection.execute(f"INSERT OR IGNORE INTO content.{table} ({columns}) SELECT {columns} FROM main.{table}")

    if _empty(connection, "chapter_videos"):
        connection.execute(f"INSERT INTO content.chapter_videos ({_VIDEO_COLUMNS}) SELECT {_VIDEO_COLUMNS} FROM main.chapter_videos")
    else:
        connection.execute(
            f"INSERT INTO main.user_videos ({_VIDEO_COLUMNS}) "
            f"SELECT {_VIDEO_COLUMNS} FROM main.chapter_videos EXCEPT SELECT {_VIDEO_COLUMNS} FROM content.chapter_videos"
        )

    if _empty(connection, "hymns"):
        connection.execute("INSERT INTO content.hymns (number, title) SELECT number, title FROM main.hymns")
        connection.execute(
            f"INSERT INTO content.hymn_videos ({_HYMN_VIDEO_COLUMNS}) "
            f"SELECT {_HYMN_VIDEO_COLUMNS} FROM main.hymn_videos ORDER BY rowid"
        )
    else:
        changed = [row[0] for row in connection.execute(
            f"SELECT DISTINCT number FROM (SELECT {_HYMN_VIDEO_COLUMNS} FROM main.hymn_videos "
            f"EXCEPT SELECT {_HYMN_VIDEO_COLUMNS} FROM content.hymn_videos)"
        )]
        for number in changed:
            connection.execute("INSERT INTO main.user_hymns SELECT number, title FROM main.hymns WHERE number = ?", (number,))
            connection.execute(
                f"INSERT INTO main.user_hymn_videos ({_HYMN_VIDEO_COLUMNS}) "
                f"SELECT {_HYMN_VIDEO_COLUMNS} FROM main.hymn_videos WHERE number = ? ORDER BY rowid", (number,)
            )

    for table in ("hymn_videos", "hymns", "bible_verses", "bible_books", "bible_translations", "chapter_videos"):
        connection.execute(f"DROP TABLE main.{table}")


class SQLiteDatabase:
    """Own the application's SQLite connection settings and schema version.

    ``path`` is the user database; the content database sits beside it unless
    ``content_path`` says otherwise.
    """

    def __init__(self, path: Path, content_path: Path | None = None) -> None:
        self._path = Path(path)
        self._content_path = Path(content_path) if content_path else self._path.with_name(CONTENT_FILE)

    @property
    def path(self) -> Path:
        return self._path

    @property
    def content_path(self) -> Path:
        return self._content_path

    def connect(self) -> sqlite3.Connection:
        """Open a connection configured for safe relational storage."""
        connection = self._open()
        try:
            self._attach(connection)
        except Exception:
            connection.close()
            raise
        return connection

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._transaction(self.connect()) as connection:
            yield connection

    def migrate(self) -> None:
        """Bring a database created by MyBible to the current schema version."""
        # Without the content attached, the old single-file steps see only their own tables.
        with self._transaction(self._open()) as connection:
            version = self._migrate_single_file(connection)
        if version < _SPLIT_VERSION:
            self._split()
        with self.connection() as connection:
            for statement in (*_CONTENT_SCHEMA, *_USER_TABLES):
                connection.execute(statement)
            # Notes written before there were categories become general notes.
            if all(row["name"] != "category" for row in connection.execute("PRAGMA main.table_info(qts)")):
                connection.execute("ALTER TABLE main.qts ADD COLUMN category TEXT NOT NULL DEFAULT 'note'")
        self._allow_any_edition()

    def _allow_any_edition(self) -> None:
        """Rebuild video tables that only accept the first two editions.

        Looked at on every start, since a content file may come from elsewhere.
        """
        connection = self.connect()
        try:
            connection.isolation_level = None  # the transaction is written out below
            for schema, table in (("content", "chapter_videos"), ("main", "user_videos")):
                row = connection.execute(
                    f"SELECT sql FROM {schema}.sqlite_master WHERE type = 'table' AND name = ?", (table,)
                ).fetchone()
                sql = row["sql"] if row else ""
                if _EDITION_CHECK not in sql:
                    continue
                columns = sql[sql.index("("):].replace(_EDITION_CHECK, "")
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(f"CREATE TABLE {schema}.rebuilt {columns}")
                connection.execute(f"INSERT INTO {schema}.rebuilt SELECT * FROM {schema}.{table}")
                connection.execute(f"DROP TABLE {schema}.{table}")
                connection.execute(f"ALTER TABLE {schema}.rebuilt RENAME TO {table}")
                connection.execute("COMMIT")
        finally:
            connection.close()  # an unfinished transaction is rolled back

    def _open(self) -> sqlite3.Connection:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self._path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _attach(self, connection: sqlite3.Connection) -> None:
        self._content_path.parent.mkdir(parents=True, exist_ok=True)
        connection.execute("ATTACH DATABASE ? AS content", (str(self._content_path),))

    @staticmethod
    @contextmanager
    def _transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _migrate_single_file(self, connection: sqlite3.Connection) -> int:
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
            raise DatabaseMigrationError(f"Database schema version {version} is newer than this application.")
        for target_version in range(version + 1, _SPLIT_VERSION):
            statements = _MIGRATIONS.get(target_version)
            if statements is None:
                raise DatabaseMigrationError(
                    f"No migration path is registered from schema version {target_version - 1}."
                )
            for statement in statements:
                connection.execute(statement)
            connection.execute("INSERT INTO schema_version (version) VALUES (?)", (target_version,))
            version = target_version
        return version

    def _split(self) -> None:
        """Separate content from user data, in one transaction over both files."""
        connection = self._open()
        try:
            connection.isolation_level = None  # the transaction is written out below
            self._attach(connection)
            connection.execute("BEGIN IMMEDIATE")
            for statement in (*_CONTENT_SCHEMA, *_USER_OVERRIDES):
                connection.execute(statement)
            _move_content(connection)
            connection.execute("INSERT INTO main.schema_version (version) VALUES (?)", (_SPLIT_VERSION,))
            connection.execute("COMMIT")
            connection.execute("VACUUM main")  # give back the space the content took
        finally:
            connection.close()  # an unfinished transaction is rolled back
