"""The month a question is about, read from its words (POST-B-082). None where it names no month, or more than one: a question about two months is not
answered with one of them.

"May" is a month only where it is used as one ("in May", "May 2026"); a month with no year is the latest one that has begun. Pure: no clock but `today`.
"""
from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Optional

_NAMES = {name.lower(): n for n, name in enumerate(calendar.month_name) if name} | {name.lower(): n for n, name in enumerate(calendar.month_abbr) if name} | {"sept": 9}
_WORD = "|".join(sorted(_NAMES, key=len, reverse=True))
_NAMED = re.compile(rf"\b(?P<before>in|for|of|during|since|the)?\s*\b(?P<name>{_WORD})\b\.?(?:[\s,'’-]*(?P<year>20\d\d|\d\d)\b)?", re.IGNORECASE)
_FIGURES = re.compile(r"\b(?P<m>0?[1-9]|1[0-2])\s*[/-]\s*(?P<y>20\d\d)\b")
#: Words that are also ordinary English, and are a month only after a preposition or with a year.
_ORDINARY = frozenset({"may", "mar", "sept", "sep", "dec", "march"})


def _before(today: date) -> tuple[int, int]:
    return (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)


def month_named(question: str, today: date) -> Optional[tuple[int, int]]:
    text = question or ""
    said: set[tuple[int, int]] = set()
    if re.search(r"\b(?:this|current) month\b", text, re.IGNORECASE):
        said.add((today.year, today.month))
    if re.search(r"\b(?:last|previous) month\b", text, re.IGNORECASE):
        said.add(_before(today))
    said |= {(int(m["y"]), int(m["m"])) for m in _FIGURES.finditer(text)}
    for m in _NAMED.finditer(text):
        name, year = m["name"].lower(), m["year"]
        if name in _ORDINARY and not year and not m["before"]:
            continue
        month = _NAMES[name]
        if year:
            said.add((int(year) if len(year) == 4 else 2000 + int(year), month))
        else:
            said.add((today.year if month <= today.month else today.year - 1, month))
    return said.pop() if len(said) == 1 else None
