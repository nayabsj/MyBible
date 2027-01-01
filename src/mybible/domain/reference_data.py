"""Small fixed tables behind the psalm explorer and the unit converter."""

from __future__ import annotations

# The five books of the Psalter.
PSALM_BOOKS = (("1권", 1, 41), ("2권", 42, 72), ("3권", 73, 89), ("4권", 90, 106), ("5권", 107, 150))


def _numbers(*parts: int | tuple[int, int]) -> frozenset[int]:
    found: set[int] = set()
    for part in parts:
        found.update(range(part[0], part[1] + 1) if isinstance(part, tuple) else (part,))
    return frozenset(found)


# By the Hebrew superscriptions; 88 names both the sons of Korah and Heman.
PSALM_AUTHORS = {
    "다윗": _numbers((3, 9), (11, 32), (34, 41), (51, 65), (68, 70), 86, 101, 103, (108, 110), 122, 124, 131, 133, (138, 145)),
    "아삽": _numbers(50, (73, 83)),
    "고라 자손": _numbers(42, (44, 49), 84, 85, 87, 88),
    "솔로몬": _numbers(72, 127),
    "모세": _numbers(90),
    "헤만": _numbers(88),
    "에단": _numbers(89),
}

# Traditional groupings; a psalm may belong to none.
PSALM_GROUPS = {
    "참회시": _numbers(6, 32, 38, 51, 102, 130, 143),
    "성전에 올라가는 노래": _numbers((120, 134)),
    "할렐루야 시": _numbers((111, 113), 117, 135, (146, 150)),
    "메시아 시": _numbers(2, 22, 45, 72, 110),
}


def psalm_author(number: int) -> str:
    names = [name for name, numbers in PSALM_AUTHORS.items() if number in numbers]
    return ", ".join(names) or "저자 표시 없음"


# Approximate values of biblical units in today's measures.
UNITS: dict[str, tuple[str, tuple[tuple[str, float], ...]]] = {
    "길이": ("cm", (("손가락 너비", 1.9), ("손바닥 너비", 7.6), ("뼘", 22.8), ("규빗", 45.6), ("길(두 팔 벌린 길이)", 182),
                  ("스타디온", 18500), ("밀리온(로마 마일)", 148000))),
    "무게": ("g", (("게라", 0.57), ("베가(반 세겔)", 5.7), ("세겔", 11.4), ("리트라", 327), ("므나", 570), ("달란트", 34000))),
    "곡식 부피": ("L", (("갑", 1.2), ("오멜", 2.2), ("스아", 7.3), ("에바", 22), ("호멜(고르)", 220))),
    "액체 부피": ("L", (("록", 0.3), ("힌", 3.7), ("밧", 22), ("메트레테스", 39), ("고르", 220))),
}

# Everyday units to convert to and from, in the same base units as above.
MODERN_UNITS: dict[str, tuple[tuple[str, float], ...]] = {
    "길이": (("mm (밀리미터)", 0.1), ("cm (센티미터)", 1), ("m (미터)", 100), ("km (킬로미터)", 100_000),
           ("in (인치)", 2.54), ("ft (피트)", 30.48), ("mi (마일)", 160934.4)),
    "무게": (("g (그램)", 1), ("kg (킬로그램)", 1000), ("t (톤)", 1_000_000), ("돈", 3.75), ("근", 600),
           ("oz (온스)", 28.349523), ("lb (파운드)", 453.59237)),
    "곡식 부피": (("mL (밀리리터)", 0.001), ("L (리터)", 1), ("되", 1.8039), ("말", 18.039), ("gal (갤런)", 3.785411784)),
    "액체 부피": (("mL (밀리리터)", 0.001), ("L (리터)", 1), ("되", 1.8039), ("말", 18.039), ("gal (갤런)", 3.785411784)),
}
# What each kind shows first: a common biblical unit and the measure to read it in.
DEFAULT_UNITS = {"길이": ("규빗", "m (미터)"), "무게": ("세겔", "g (그램)"),
                 "곡식 부피": ("에바", "L (리터)"), "액체 부피": ("밧", "L (리터)")}
