"""Turn an NIV (1984) PDF with a text layer into one verse per line.

    python tools/niv_pdf_to_text.py "NIV - Bible.pdf" niv.txt

Needs PyMuPDF (``pip install pymupdf``), which the app itself does not use.
Verses are told apart by type size: chapter numbers are large, verse numbers
small. The result is what ‘데이터 → NIV 본문 설치’ reads. The text is under
copyright: keep it out of the repository.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import fitz

BOOKS = (
    "Genesis,Exodus,Leviticus,Numbers,Deuteronomy,Joshua,Judges,Ruth,1 Samuel,2 Samuel,1 Kings,2 Kings,"
    "1 Chronicles,2 Chronicles,Ezra,Nehemiah,Esther,Job,Psalm,Proverbs,Ecclesiastes,Song of Solomon,Isaiah,"
    "Jeremiah,Lamentations,Ezekiel,Daniel,Hosea,Joel,Amos,Obadiah,Jonah,Micah,Nahum,Habakkuk,Zephaniah,"
    "Haggai,Zechariah,Malachi,Matthew,Mark,Luke,John,Acts,Romans,1 Corinthians,2 Corinthians,Galatians,"
    "Ephesians,Philippians,Colossians,1 Thessalonians,2 Thessalonians,1 Timothy,2 Timothy,Titus,Philemon,"
    "Hebrews,James,1 Peter,2 Peter,1 John,2 John,3 John,Jude,Revelation"
).split(",")


def _title_key(title: str) -> str:
    key = re.sub(r"(?<=\d)(st|nd|rd)\b", "", title).replace(" ", "").lower()
    return "psalm" if key == "psalms" else key


def read(pdf: Path) -> list[tuple[str, int, int, str]]:
    titles = {_title_key(name): name for name in BOOKS}
    verses: list[list] = []
    book, chapter, verse = None, 0, 0
    for page in fitz.open(pdf):
        if page.number < 2:  # title page and contents
            continue
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    text, size = span["text"], round(span["size"], 1)
                    if not text.strip():
                        continue
                    if size == 24.0 and "Times" in span["font"]:
                        name = titles.get(_title_key(text))
                        if name:
                            book, chapter, verse = name, 0, 0
                        elif text.strip() != "New Testament":
                            raise ValueError(f"page {page.number + 1}: unknown title {text!r}")
                    elif size == 24.0:
                        chapter, verse = int(text), 1
                        verses.append([book, chapter, verse, ""])
                    elif psalm := re.fullmatch(r"PSALM (\d+)\s*", text):
                        chapter, verse = int(psalm[1]), 0
                    elif size == 6.5:
                        number = int(text)
                        if chapter == 0:  # a one-chapter book has no chapter number
                            chapter = 1
                        verse = number
                        verses.append([book, chapter, verse, ""])
                    else:
                        if not verses or verses[-1][:3] != [book, chapter, verse]:
                            raise ValueError(f"page {page.number + 1}: text outside a verse: {text!r}")
                        before = verses[-1][3]
                        joint = "" if not before or before.endswith((" ", "-")) or text.startswith(" ") else " "
                        verses[-1][3] = before + joint + text
    return [(b, c, v, _tidy(t)) for b, c, v, t in verses]


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r" (?=[,.;:!?])", "", text)  # small capitals leave a space: "Lord ,"
    text = re.sub(r"(?<=Lord) (?='s\b|-|[\"'](?:[\s\"'-]|$))", "", text)
    # Leftovers of the web page the PDF was made from (Psalm 73:1).
    text = re.sub(r"p header (.+?) /header ", r"<\1> ", text)
    text = re.sub(r" pp>$| p (?=to those)", lambda m: "" if "pp" in m[0] else " ", text)
    text = re.sub(r"(?<=[a-z])([.:])(?=[A-Z])", r"\1 ", text)  # "death.On", "seal:HOLY"
    return re.sub(r"(?<=day)(?=HOLY)", " ", text)


def main() -> None:
    pdf, target = map(Path, sys.argv[1:3])
    rows = read(pdf)
    target.write_text("".join(f"{b} {c}:{v}\t{t}\n" for b, c, v, t in rows), encoding="utf-8")
    print(f"{len(rows)} verses, {len({r[0] for r in rows})} books -> {target}")


if __name__ == "__main__":
    main()
