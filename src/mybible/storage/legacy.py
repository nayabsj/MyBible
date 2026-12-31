"""Take over the single database file used before content and user data were split."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from mybible.storage.database import SQLiteDatabase

LEGACY_FILE = "mybible.sqlite3"


def adopt_legacy_database(database: SQLiteDatabase, backup_dir: Path) -> Path | None:
    """Rename the old file to the user database, keeping a full copy first.

    ``migrate`` then moves the content out of it. Returns the copy, if one was made.
    """
    legacy = database.path.with_name(LEGACY_FILE)
    if database.path.exists() or not legacy.is_file():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    copy = backup_dir / f"before-split-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
    with closing(sqlite3.connect(legacy)) as source, closing(sqlite3.connect(copy)) as target:
        source.backup(target)
    legacy.rename(database.path)
    return copy
