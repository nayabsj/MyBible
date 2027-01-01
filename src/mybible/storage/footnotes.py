"""Separate the footnotes of a 표준새번역 text file from its verses.

A verse there reads ``a태초에 … (a. 또는 …)``: a lowercase letter marks the
place, and parentheses at the end explain each letter.  The file is not
consistent, so a missing dot or a comma after the letter is accepted, a note
may sit in the neighbouring verse, and a letter that nothing explains is
dropped.
"""

from __future__ import annotations

import re

from mybible.domain.bible import VerseNote

_OPENING = re.compile(r"\(\s*(?=([a-z])([.,]?))")
# Where the next note starts inside one pair of parentheses.
_ITEM = re.compile(
    r"(?:^|(?<=[\s.)\]\"]))([a-z])[.,](?=\s|[^a-z])|(?:^|(?<=\.\s))([a-z])(?=[^a-z.,\s)])"
)
_MARK = re.compile(r"(?<![A-Za-z])([a-z]{1,2})(?![a-z])\)?")


def _blocks(line: str) -> tuple[str, list[tuple[str, str]]]:
    """Return the line without its note parentheses, and the (letter, note) pairs in them."""
    body, notes, done, search = "", [], 0, 0
    while opening := _OPENING.search(line, search):
        letter, punctuation = opening[1], opening[2]
        # "(a또는 …)" explains a letter already used; otherwise it is ordinary text that happens to be marked.
        if not punctuation and letter not in _MARK.findall(line[:opening.start()]):
            search = opening.end()
            continue
        depth, end = 1, opening.end()
        while end < len(line) and depth:
            depth += {"(": 1, ")": -1}.get(line[end], 0)
            end += 1
        inside = line[opening.end():end - 1 if not depth else end]  # the source leaves some unclosed
        items = list(_ITEM.finditer(inside))
        for item, following in zip(items, [*items[1:], None]):
            text = inside[item.end():following.start() if following else len(inside)].strip()
            notes.append((item[1] or item[2], text))
        body += line[done:opening.start()]
        done = search = end
    return body + line[done:], notes


def separate_notes(lines: list[str]) -> list[tuple[str, tuple[VerseNote, ...]]]:
    """Split consecutive verses into clean text and its notes, positioned in that text."""
    parsed = [_blocks(line) for line in lines]
    unused = [list(notes) for _, notes in parsed]

    def take(index: int, letter: str) -> str | None:
        for near in (index, index + 1, index - 1):
            if 0 <= near < len(unused):
                for number, (name, text) in enumerate(unused[near]):
                    if name == letter:
                        del unused[near][number]
                        return text
        return None

    # Every verse claims its own notes before any borrows a neighbour's.
    own: list[list[str | None]] = []
    for index, (body, _) in enumerate(parsed):
        claimed = []
        for mark in _MARK.finditer(body):
            for letter in mark[1]:
                found = next((i for i, (name, _) in enumerate(unused[index]) if name == letter), None)
                claimed.append(None if found is None else unused[index].pop(found)[1])
        own.append(claimed)
    for index, (body, _) in enumerate(parsed):
        letters = [letter for mark in _MARK.finditer(body) for letter in mark[1]]
        own[index] = [text if text is not None else take(index, letter) for letter, text in zip(letters, own[index])]

    verses = []
    for index, (body, _) in enumerate(parsed):
        body = re.sub(r"\s{2,}", " ", body).strip()
        text, notes, done, claimed = "", [], 0, iter(own[index])
        for mark in _MARK.finditer(body):
            text += body[done:mark.start()]
            done = mark.end()
            for letter in mark[1]:
                if (note := next(claimed)) is not None:
                    notes.append(VerseNote(len(text), letter, note))
        text = (text + body[done:]).rstrip()
        # A note whose mark is missing hangs at the end of the verse.
        notes += [VerseNote(len(text), letter, note) for letter, note in unused[index]]
        verses.append((text, tuple(VerseNote(min(n.position, len(text)), n.marker, n.text) for n in notes)))
    return verses


def separate_starred(line: str) -> tuple[str, tuple[VerseNote, ...]]:
    """Split a 바른성경 verse, ``… *단어 … / *설명``, into clean text and its notes."""
    body, *explained = line.split(" / ")
    explained = [part.strip().removeprefix("*").strip() for part in explained]
    first, *rest = body.strip().split("*")
    text, places = first, []
    for piece in rest:
        places.append(len(text))
        text += piece
    text = text.rstrip()
    # A note whose mark is missing, as on "(없음)", hangs at the end of the verse.
    places += [len(text)] * (len(explained) - len(places))
    return text, tuple(VerseNote(min(place, len(text)), "*", note) for place, note in zip(places, explained))
