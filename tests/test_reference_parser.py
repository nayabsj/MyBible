import pytest

from mybible.application.reference_parser import ParsedReference, parse_reference
from mybible.domain.bible import BibleBook, split_headings

BOOKS = [BibleBook("GEN", 1, "창세기", "old"), BibleBook("2PE", 61, "베드로후서", "new")]


@pytest.mark.parametrize(("text", "expected"), [
    ("베드로후서 1:7", ParsedReference("2PE", 1, 7)),
    ("벧후1:6-8", ParsedReference("2PE", 1, 6, 8)),
    ("창 3장", ParsedReference("GEN", 3)),
    ("창세기 12", ParsedReference("GEN", 12)),
    ("창세기 3장 6절", ParsedReference("GEN", 3, 6)),
    ("은혜", None),
    ("없는책 1:1", None),
])
def test_parse_reference(text, expected):
    assert parse_reference(text, BOOKS) == expected


def test_split_headings():
    assert split_headings("<천지 창조> 태초에") == [("천지 창조", "태초에")]
    assert split_headings("태초에") == [("", "태초에")]
    assert split_headings("앞 <제목> 뒤") == [("", "앞"), ("제목", "뒤")]
