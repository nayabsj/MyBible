from pathlib import Path

import pytest

from mybible.domain.reading import BOOK_IDS, Chapter, generate, parse_cell, parse_plan, format_row
from mybible.storage.backup import BackupService
from mybible.storage.database import SQLiteDatabase
from mybible.storage.reading_repository import ReadingRepository
from mybible.storage.versification import VERSES_PER_CHAPTER


def _repository(tmp_path: Path) -> ReadingRepository:
    database = SQLiteDatabase(tmp_path / "user.db")
    database.migrate()
    return ReadingRepository(database)


def test_plan_lines_are_parsed_and_checked() -> None:
    assert parse_cell("창 1-3").chapters == tuple(Chapter("GEN", n) for n in (1, 2, 3))
    assert parse_cell("옵 1, 욘 1").chapters == (Chapter("OBA", 1), Chapter("JON", 1))
    assert parse_cell("시 18(상)").chapters == (Chapter("PSA", 18, "상"),)
    assert len(parse_cell("룻").chapters) == 4
    first, second = parse_plan("# 설명\nDay 1 | 창 4-5 | 마 2\n마 3, 창 6 | 시 1-2")
    assert [cell.text for cell in second] == ["마 3, 창 6", "시 1-2"]
    assert format_row(first, 1) == "Day 1 | 창 4-5 | 마 2"
    for wrong in ("Day 1 | 창 51", "Day 1 | 없는 1", "Day 1", "주일 | 창 1", ""):
        with pytest.raises(ValueError):
            parse_plan(wrong)


def test_automatic_division_covers_every_chapter_once() -> None:
    rows = parse_plan(generate("성경 전체", 365))
    read = [c for row in rows for cell in row for c in cell.chapters]
    assert len(rows) == 365
    assert read == [Chapter(book, n) for book in BOOK_IDS for n in range(1, len(VERSES_PER_CHAPTER[book]) + 1)]


def test_examples_are_added_once_and_the_full_year_covers_the_bible(tmp_path: Path) -> None:
    reading = _repository(tmp_path)
    reading.seed_examples()
    reading.seed_examples()
    plans = reading.plans()
    assert [plan.name for plan in plans] == ["365일 1독 성경읽기표", "신약 90일", "시편,잠언 31일", "어? 성경이 읽어지네! 17주"]
    rows = reading.rows(plans[0].plan_id)
    assert len(rows) == 365
    assert [cell.text for cell in rows[2][1]] == ["마 3, 창 6", "시 1, 시 2"]  # a Sunday joined
    read = {(c.book_id, c.chapter) for _, row in rows for cell in row for c in cell.chapters}
    missing = [(b, n) for b in BOOK_IDS for n in range(1, len(VERSES_PER_CHAPTER[b]) + 1) if (b, n) not in read]
    assert missing == [("PSA", 8)]  # the printed sheet leaves it out
    for plan in plans:
        reading.delete(plan.plan_id)
    reading.seed_examples()
    assert reading.plans() == []


def test_a_reading_reaches_other_plans_and_can_be_undone(tmp_path: Path) -> None:
    reading = _repository(tmp_path)
    first = reading.save("하나", "Day 1 | 창 1-2 | 시 1")
    second = reading.save("둘", "창 1\n창 1")
    reading.read_cell(first, 0, 0)
    assert reading.counts(first) == {(0, 0, 0): 1, (0, 0, 1): 1}
    assert reading.counts(second) == {(0, 0, 0): 1}  # one occurrence, the earlier
    assert reading.read_chapter("GEN", 1) == 2
    assert reading.counts(second) == {(0, 0, 0): 1, (1, 0, 0): 1}  # then the other
    assert reading.counts(first)[(0, 0, 0)] == 2
    stat = reading.day_stats()[0]
    assert (stat.times, stat.chapters) == (2, 2 + 1)
    assert reading.undo()
    assert reading.counts(first)[(0, 0, 0)] == 1 and reading.counts(second) == {(0, 0, 0): 1}
    reading.read_cell(first, 0, 1, sync=False)
    assert reading.read_chapter("EXO", 1) == 0  # in no plan, still counted as read today
    assert reading.day_stats()[0].times == 3


def test_counts_stop_at_nine_and_can_be_corrected_or_reset(tmp_path: Path) -> None:
    reading = _repository(tmp_path)
    plan = reading.save("계획", "창 1")
    for _ in range(11):
        reading.read_cell(plan, 0, 0)
    assert reading.counts(plan) == {(0, 0, 0): 9}
    assert reading.day_stats()[0].times == 9
    reading.set_cell(plan, 0, 0, 2)
    assert reading.counts(plan) == {(0, 0, 0): 2} and reading.day_stats()[0].times == 2
    assert reading.progress(plan).rounds == 2
    reading.reset(plan)
    assert reading.counts(plan) == {} and reading.day_stats() == []


def test_halves_make_a_whole_chapter_elsewhere(tmp_path: Path) -> None:
    reading = _repository(tmp_path)
    halves = reading.save("나눔", "Day 1 | 시 18(상) | 시 18(하)")
    whole = reading.save("통째", "시 18")
    reading.read_cell(halves, 0, 0)
    assert reading.counts(whole) == {}
    reading.read_cell(halves, 0, 1)
    assert reading.counts(whole) == {(0, 0, 0): 1}
    reading.read_chapter("PSA", 18)  # reading all of it covers both halves
    assert reading.counts(halves) == {(0, 0, 0): 2, (0, 1, 0): 2}


def test_editing_keeps_records_that_stay(tmp_path: Path) -> None:
    reading = _repository(tmp_path)
    plan = reading.save("계획", "Day 1 | 창 1 | 마 1\nDay 2 | 창 2")
    reading.read_cell(plan, 0, 1)
    reading.read_cell(plan, 1, 0)
    reading.save("새 이름", "Day 1 | 시 1\nDay 2 | 마 1 | 막 1", plan_id=plan)
    assert reading.counts(plan) == {(1, 0, 0): 1}
    assert reading.day_stats()[0].times == 2  # what was read stays read
    assert reading.undo() and reading.undo()
    assert reading.counts(plan) == {}


def test_reading_records_are_backed_up(tmp_path: Path) -> None:
    reading = _repository(tmp_path)
    plan = reading.save("계획", "창 1")
    reading.read_cell(plan, 0, 0)
    service = BackupService(reading._database, tmp_path / "qt", tmp_path / "backups")
    info = service.auto_backup()
    assert info is not None
    reading.reset(plan)
    service.restore(info.path)
    assert reading.counts(plan) == {(0, 0, 0): 1}


def test_dated_plans_become_day_plans_and_keep_their_records(tmp_path: Path) -> None:
    reading = _repository(tmp_path)
    plan = reading.save("임시", "창 1")
    with reading._database.connection() as connection:
        connection.execute("UPDATE reading_plans SET name = '온누리 공동체 성경읽기표 1독'")
        connection.execute("DELETE FROM reading_rows")
        for seq, line in enumerate(("1/2 | 창 4-5 | 마 2", "주일공동체 | 마 3 | 시 1", "1/3 | 창 6 | 시 2")):
            connection.execute("INSERT INTO reading_rows VALUES (?, ?, ?)", (plan, seq, line))
        connection.execute("INSERT INTO reading_marks VALUES (?, 1, 0, 0, 3)", (plan,))  # 마 3
        connection.execute("INSERT INTO reading_marks VALUES (?, 2, 0, 0, 2)", (plan,))  # 창 6
    reading.seed_examples()
    reading.seed_examples()
    assert reading.plans()[0].name == "365일 1독 성경읽기표"
    assert reading.text(plan) == "Day 1 | 창 4-5 | 마 2\nDay 2 | 마 3, 창 6 | 시 1, 시 2"
    assert reading.counts(plan) == {(1, 0, 0): 3, (1, 0, 1): 2}


def test_the_page_marks_cells_and_the_reader_records_a_chapter(qtbot, tmp_path: Path) -> None:
    from test_workspace import _window

    window = _window(qtbot, tmp_path)
    reading = ReadingRepository(window._study._database)
    plan = reading.save("계획", "Day 1 | 창 1 | 창 2")
    window.deleteLater()

    from mybible.application.bible_reader import BibleReaderService
    from mybible.storage.bible_repository import SQLiteBibleRepository
    from mybible.ui.screens.main_window import MainWindow

    window = MainWindow(BibleReaderService(SQLiteBibleRepository(reading._database)), reading=reading)
    qtbot.addWidget(window)
    window.choose_menu("plan")
    page = window.pages["plan"]
    assert page.table.item(0, 1).text() == "창 1"
    page._clicked(0, 1)
    assert page.table.item(0, 1).text() == "창 1  [1]"
    window.open_place("GEN", 2, 1)
    window.mark_read()
    assert reading.counts(plan) == {(0, 0, 0): 1, (0, 1, 0): 1}
    window.choose_menu("plan")
    page.tabs.setCurrentIndex(1)
    assert page.day_table.item(0, 1).text() == "2번"
    page.undo()
    assert reading.counts(plan) == {(0, 0, 0): 1}


def test_staying_on_a_chapter_marks_it_once(qtbot, tmp_path: Path) -> None:
    from test_workspace import _window

    first = _window(qtbot, tmp_path)
    reading = ReadingRepository(first._study._database)
    plan = reading.save("계획", "Day 1 | 창 1-2")

    from mybible.application.bible_reader import BibleReaderService
    from mybible.storage.bible_repository import SQLiteBibleRepository
    from mybible.ui.screens.main_window import MainWindow

    window = MainWindow(BibleReaderService(SQLiteBibleRepository(reading._database)), reading=reading)
    qtbot.addWidget(window)
    window.stay_timer.stop()
    window._is_reading = lambda: True
    window.open_place("GEN", 1, 1)

    def wait(seconds: int) -> None:
        for _ in range(seconds):
            window._count_stay()

    wait(29)
    assert reading.counts(plan) == {}
    wait(40)
    window.mark_read()  # the button adds nothing to what was just recorded
    assert reading.counts(plan) == {(0, 0, 0): 1}
    window.choose_menu("plan")
    page = window.pages["plan"]
    assert page.table.item(0, 1).text() == "창 1-2  (1/2장)"
    assert "2장: 아직" in page.table.item(0, 1).toolTip()
    page.auto_check.setChecked(False)
    window.open_place("GEN", 2, 1)
    wait(60)
    assert reading.counts(plan) == {(0, 0, 0): 1}
    page.auto_check.setChecked(True)
    wait(30)
    assert reading.counts(plan) == {(0, 0, 0): 1, (0, 0, 1): 1}


def test_verse_ranges_and_the_seventeen_week_plan(tmp_path: Path) -> None:
    assert parse_cell("민 9:15-23, 10").chapters == (Chapter("NUM", 9, "15-23"), Chapter("NUM", 10))
    assert parse_cell("행 20:1").chapters == (Chapter("ACT", 20, "1"),)
    for wrong in ("민 9:1-24", "민 99:1", "창 1:5-2"):
        with pytest.raises(ValueError):
            parse_cell(wrong)
    reading = _repository(tmp_path)
    reading.seed_examples()
    plan = reading.plans()[-1]
    rows = reading.rows(plan.plan_id)
    assert len(rows) == 119
    read = {(c.book_id, c.chapter) for _, cells in rows for cell in cells for c in cell.chapters}
    missing = [(b, n) for b in BOOK_IDS for n in range(1, len(VERSES_PER_CHAPTER[b]) + 1) if (b, n) not in read]
    assert missing == []


def test_the_pieces_of_a_chapter_complete_it_elsewhere(tmp_path: Path) -> None:
    reading = _repository(tmp_path)
    pieces = reading.save("나눔", "행 18:1-11\n행 18:12-28")
    whole = reading.save("통째", "행 18")
    reading.read_cell(pieces, 0, 0)
    assert reading.counts(whole) == {}
    reading.read_cell(pieces, 1, 0)
    assert reading.counts(whole) == {(0, 0, 0): 1}
    reading.read_chapter("ACT", 18)
    assert reading.counts(pieces) == {(0, 0, 0): 2, (1, 0, 0): 2}
