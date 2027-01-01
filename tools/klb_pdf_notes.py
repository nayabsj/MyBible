"""Take the footnotes of a 현대인의 성경 New Testament PDF and place them in the installed text.

    python tools/klb_pdf_notes.py "현대인의 성경 신약.pdf" klb-notes.tsv

Needs PyMuPDF (``pip install pymupdf``) and an installed KLB text, which stays
as it is: each footnote mark is found again by the words around it. The result
is what ‘데이터 → 현대인의 성경 각주 설치’ reads. The notes are under copyright:
keep them out of the repository.

In the PDF the text is set in two columns, marks are small superscript numbers
and the notes sit at the foot of the page, numbered anew on every page.
"""

from __future__ import annotations

import bisect
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mybible.config import AppPaths  # noqa: E402
from mybible.storage.database import SQLiteDatabase  # noqa: E402

_HANGUL = re.compile("[가-힣]")


def _note_text(spans) -> list[tuple[int | None, str]]:
    """(number, text) pieces of one footnote line; text before a number continues the last note."""
    pieces: list[list] = [[None, ""]]
    end = None
    chars = [c for span in spans for c in span["chars"]]
    gaps = [b["bbox"][0] - a["bbox"][2] for a, b in zip(chars, chars[1:])]
    usual = median(gaps) if gaps else 0.0  # letters overlap by an amount that varies from line to line
    for span in spans:
        text = "".join(c["c"] for c in span["chars"])
        if span["size"] < 5.8 and text.strip().isdigit():
            pieces.append([int(text), ""])
            end = None
            continue
        for char in span["chars"]:
            # The file has few space characters; a wider gap than usual stands for one.
            if end is not None and char["bbox"][0] - end - usual > 0.12 * span["size"]:
                pieces[-1][1] += " "
            pieces[-1][1] += char["c"]
            end = char["bbox"][2]
    return [(number, text) for number, text in pieces]


def read(pdf: Path) -> tuple[str, list[tuple[int, int, str]]]:
    """The running Hangul of the body and (offset in it, page, note) for every mark."""
    body: list[str] = []
    length = 0
    found: list[tuple[int, int, str]] = []
    for page in fitz.open(pdf):
        lines = [line for block in page.get_text("rawdict")["blocks"] for line in block.get("lines", [])]
        text_lines, foot_lines = [], []
        for line in lines:
            x0, y0, x1, _ = line["bbox"]
            spans = line["spans"]
            if y0 > 250 and all(s["size"] <= 6.5 for s in spans):
                foot_lines.append(line)
            elif any(s["size"] > 10 and s["font"].startswith("YMjO") for s in spans):
                alone = sum(len(s["chars"]) for s in spans) <= 2 and (x0 < 20 or x1 > 340)  # the thumb index
                if not alone:
                    text_lines.append(line)
        if not text_lines:
            continue
        left = min(line["bbox"][0] for line in text_lines)
        right = max(line["bbox"][2] for line in text_lines)
        # Right-column lines with a verse number start a little left of the halfway point.
        middle = (left + right) / 2 - 20
        text_lines.sort(key=lambda line: (line["bbox"][0] >= middle, round(line["bbox"][1]), line["bbox"][0]))

        notes: dict[int, str] = {}
        last = None
        for line in sorted(foot_lines, key=lambda line: (round(line["bbox"][1]), line["bbox"][0])):
            for number, text in _note_text(line["spans"]):
                if number is not None:
                    last = number
                    notes[number] = text
                elif text.strip() and last is not None:
                    notes[last] += text
                elif text.strip() and found:  # carried over from the page before
                    offset, number_page, note = found[-1]
                    found[-1] = (offset, number_page, note + text)

        for line in text_lines:
            for span in line["spans"]:
                text = "".join(c["c"] for c in span["chars"])
                if 6.5 <= span["size"] <= 7 and text.strip().isdigit():
                    number = int(text)
                    if number in notes:
                        found.append((length, page.number + 1, re.sub(r"\s+", " ", notes[number]).strip()))
                    else:
                        print(f"page {page.number + 1}: no note for mark {number}", file=sys.stderr)
                elif span["size"] > 10:
                    hangul = "".join(_HANGUL.findall(text))
                    body.append(hangul)
                    length += len(hangul)
    return "".join(body), found


def place(body: str, found: list[tuple[int, int, str]]) -> tuple[list[tuple[str, int, int, int, str]], list]:
    """Find every mark in the installed KLB: (book, chapter, verse, position in the verse, note)."""
    database = SQLiteDatabase(AppPaths.default().database)
    with database.connection() as connection:
        verses = connection.execute(
            "SELECT v.book_id, v.chapter, v.verse, v.text FROM bible_verses v JOIN bible_books b USING (book_id) "
            "WHERE v.translation_id = 'KLB' AND b.testament = 'new' ORDER BY b.canonical_order, v.chapter, v.verse"
        ).fetchall()
    stream, starts, places = [], [], []
    length = 0
    for book, chapter, verse, text in verses:
        positions = [m.start() for m in _HANGUL.finditer(text)]
        starts.append(length)
        places.append((book, chapter, verse, text, positions))
        stream.append("".join(text[i] for i in positions))
        length += len(positions)
    stream = "".join(stream)

    def likeness(at: int, head: str, tail: str) -> float:
        """How well the words around a place agree; what follows the mark counts for more."""
        def ratio(one: str, other: str) -> float:
            return SequenceMatcher(None, one, other, autojunk=False).ratio()

        return ratio(head, stream[max(0, at - len(head)):at]) + 1.5 * ratio(tail, stream[at:at + len(tail)])

    placed, lost, doubtful, previous = [], [], [], 0
    for offset, page, note in found:
        head, tail = body[max(0, offset - 14):offset], body[offset:offset + 14]
        exact = stream.find(body[max(0, offset - 10):offset + 10], max(0, previous - 300))
        if 0 <= exact < previous + 4000:
            target, score = exact + min(offset, 10), 2.5
        else:  # the two texts differ here: weigh every place nearby
            score, target = max(
                (likeness(at, head, tail), at) for at in range(max(0, previous - 300), min(len(stream), previous + 3000))
            )
        # Where only what follows the mark differs, the words before it are the better guide.
        before = stream.find(head, max(0, previous - 300))
        differs = stream[target:target + 6] != tail[:6]
        if score < 1.7 and differs and len(head) >= 12 and 0 <= before < previous + 3000:
            target, score = before + len(head), 1.7
        if score < 1.2:
            lost.append((page, head + "|" + tail, note))
            continue
        if score < 1.7:
            doubtful.append((page, round(score, 2), head + "|" + tail, stream[max(0, target - 14):target] + "|" + stream[target:target + 14], note))
        previous = target
        index = bisect.bisect_right(starts, target) - 1
        book, chapter, verse, text, positions = places[index]
        position = positions[target - starts[index]]
        while position and text[position - 1] in "‘“\"'(":
            position -= 1
        placed.append((book, chapter, verse, position, note))
    return placed, lost, doubtful


def main(pdf: str, target: str) -> None:
    body, found = read(Path(pdf))
    placed, lost, doubtful = place(body, found)
    rows = [f"{book}\t{chapter}\t{verse}\t{position}\t{note}" for book, chapter, verse, position, note in placed]
    Path(target).write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"{len(found)} marks, {len(placed)} placed, {len(lost)} not found")
    for item in lost:
        print("not found", item)
    for item in doubtful:
        print("check", item)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(*sys.argv[1:3])
