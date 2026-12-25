from pathlib import Path

import pytest

from mybible.errors import DatabaseMigrationError
from mybible.storage.database import SCHEMA_VERSION, SQLiteDatabase


def test_migrate_creates_versioned_database_and_enables_foreign_keys(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "data" / "mybible.sqlite3")

    database.migrate()

    with database.connection() as connection:
        version = connection.execute("SELECT MAX(version) AS version FROM schema_version").fetchone()
        foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]

    assert version["version"] == SCHEMA_VERSION
    assert foreign_keys == 1


def test_migrate_rejects_database_from_a_newer_application(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "mybible.sqlite3")
    database.migrate()

    with database.connection() as connection:
        connection.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION + 1,))

    with pytest.raises(DatabaseMigrationError, match="newer"):
        database.migrate()
