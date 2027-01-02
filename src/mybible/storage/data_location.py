"""Where the data lives, and the one-time copy from the place it used to be.

The installed app keeps everything beside itself, so choosing a drive for the
program chooses it for the data too.  Data found in %LOCALAPPDATA% is copied,
never moved: the original stays until the user removes it.  Run from source, the
app keeps using %LOCALAPPDATA%.
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryFile

from mybible.config import AppPaths


@dataclass(frozen=True, slots=True)
class Location:
    paths: AppPaths
    copied_from: Path | None = None  # set on the run that brought the old data over
    problem: str = ""  # why the old place is still in use
    blocked: str = ""  # the data is there but cannot be written: do not start


def _writable(folder: Path) -> bool:
    try:
        with TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def locate(installed_in: Path | None = None, old: AppPaths | None = None) -> Location:
    old = old or AppPaths.default()
    if installed_in is None:
        if not getattr(sys, "frozen", False):
            return Location(old)
        installed_in = Path(sys.executable).parent
    new = AppPaths.for_root(installed_in)
    if new.database.exists():
        if _writable(new.database.parent):
            return Location(new)
        # Falling back to the old place would silently show out-of-date data.
        return Location(new, blocked=(
            f"데이터 폴더에 쓸 수 없습니다.\n{new.database.parent}\n\n"
            "Program Files 아래에는 설치할 수 없습니다. MyBible을 제거하고 D:\\MyBible 같은 폴더에 다시 설치해 주세요. "
            "이 폴더의 데이터는 지워지지 않습니다."
        ))
    if not _writable(new.root):
        return Location(old, problem="설치 폴더에 쓸 수 없습니다.")
    if not old.database.exists():
        return Location(new)
    try:
        _copy(old, new)
    except (OSError, sqlite3.Error) as error:
        return Location(old, problem=f"데이터를 복사하지 못했습니다: {error}")
    return Location(new, copied_from=old.root)


def _copy(old: AppPaths, new: AppPaths) -> None:
    """All or nothing: the data folder gets its name only when the copy is whole."""
    target = new.database.parent
    partial = new.root / "data.partial"
    shutil.rmtree(partial, ignore_errors=True)
    shutil.copytree(old.database.parent, partial)
    with closing(sqlite3.connect(partial / new.database.name)) as connection, connection:
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'qts'").fetchone():
            # Notes are recorded with their full path.
            for (qt_id,) in connection.execute("SELECT qt_id FROM qts").fetchall():
                connection.execute(
                    "UPDATE qts SET markdown_path = ? WHERE qt_id = ?", (str(new.qt_markdown / f"{qt_id}.md"), qt_id)
                )
    if old.google_client.is_file() and not new.google_client.exists():
        shutil.copy2(old.google_client, new.google_client)
    if target.exists():
        target.rmdir()  # only an empty folder may be in the way
    partial.replace(target)
