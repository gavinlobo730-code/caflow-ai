"""The GST rate list: what a notification says a code of goods is taxed at, as a hint and a question (POST-B-107).

WHY IT EXISTS
    Notification 9/2025-Central Tax (Rate) replaced the goods rate schedules from 22 September 2025. Every firm's catalogue and library
    still held the rates of the day before, and nothing told a CA which items had moved. The owner decided on 1 December 2026 (IST):
    a list, narrow; every row names its notification and the day it began; a person checks each row; it is a pre-fill hint and an
    out-of-date-rate warning and is NEVER IN TAX ARITHMETIC. Nothing here returns a figure any calculation reads.

ONLY A CHECKED ROW SPEAKS
    A row nobody has checked gives no hint and no warning, and it also silences every code it could reach: with one entry of a code
    unread, the list cannot say that a rate is NOT in it. So the list says nothing at all until its residual entry ("goods which are not
    specified in Schedule I, III, IV, V, VI or VII", Schedule II S. No. 639) is checked, because that entry reaches every code.

A CODE DOES NOT DECIDE A RATE
    An entry is a code AND a description: hair oil of heading 3305 is at one rate and hair dye of the same heading at another. So the list
    offers every rate the code can carry, each with the notification's own words, and the CA chooses. It WARNS only where the rate used is
    none of them, and NOTES where the rate used is right only for goods the code's own entries do not describe.
      * An entry REACHES a code that begins with one of its codes and with none of the codes it leaves out.
      * A code typed shorter than the entry (3305 against 3305 10 90) MAY be the entry's, so its rate is offered as possible.
      * An entry for "any Chapter" reaches every code, and names goods of its own (an artificial kidney, prayer beads).
      * The residual entry takes what no other entry describes: it is the rate of a code no other entry names, and of the rest of one that is.

WHAT IT DOES NOT HOLD, SAID WHERE IT IS SHOWN
    The exempt goods (Notification 10/2025-Central Tax (Rate)), so a line at nil is never questioned; the rates on services, so a code of
    Chapter 99 is never asked about; and a concessional rate another notification gives one kind of supply (an exporter's 0.1 per cent.).

THE DAY
    The rate is the one at the time of supply, which for goods sent out before a change and invoiced after it is the old rate (CGST Act
    sections 12 and 14). The product does not hold that day, so it asks and does not refuse. A credit or debit note is not asked: section 34
    adjusts the tax of the original supply.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from domain.money_text import percent_text

#: The lookup key of an entry that reaches every code.
ANY = "any"
_SERVICES_CHAPTER = "99"


@dataclass(frozen=True)
class Codes:
    """An entry's column of codes, read: what it takes, what it leaves out, and whether it is for any Chapter."""
    prefixes: tuple[str, ...] = ()
    exceptions: tuple[str, ...] = ()
    any_chapter: bool = False


@dataclass(frozen=True)
class Entry:
    notification_no: str
    notification_date: date
    schedule: str
    serial_no: str
    codes: Codes
    description: str
    rate_bps: int
    effective_from: date
    effective_to: Optional[date] = None
    checked_on: Optional[date] = None

    def in_force(self, on: date) -> bool:
        return self.effective_from <= on and (self.effective_to is None or on <= self.effective_to)


@dataclass(frozen=True)
class Answer:
    """What the list says of one code on one day. ``rates``: each rate it can carry with the entries that give it, the surest first.
    ``warning``: the rate used is none of them. ``note``: it is one, but only for goods the code's own entries do not describe."""
    rates: list[dict] = field(default_factory=list)
    warning: Optional[str] = None
    note: Optional[str] = None


#: A code as printed: a tariff item, sub-heading, heading or chapter, with or without its spaces. Two may stand side by side with no comma.
_CODE = re.compile(r"\d{4} ?\d{2} ?\d{2}|\d{4} ?\d{2}|\d{4}|\d{2}")
_RESIDUAL = "Goods which are not specified in Schedule"


def _digits(text: Any) -> str:
    return "".join(ch for ch in str(text or "") if ch.isdigit())


def _codes_in(text: str) -> list[str]:
    """Every code of a piece of the column, a range of headings ("5004 to 5006") written out."""
    out: list[str] = []
    for part in text.split(","):
        found = [_digits(c) for c in _CODE.findall(part)]
        if re.search(r"\d\s+to\s+\d", part) and len(found) == 2:
            out += [str(n).zfill(len(found[0])) for n in range(int(found[0]), int(found[1]) + 1)]
        else:
            out += found
    return list(dict.fromkeys(out))


def codes_read(column: str) -> Codes:
    """The column of codes as the notification prints it, read. What stands in brackets after "except" or "other than" is left out."""
    left_out: list[str] = []
    rest = column
    for bracket in re.findall(r"[\[(][^\])]*[\])]", column):
        if re.search(r"except|other than", bracket, re.I):
            left_out += _codes_in(bracket)
            rest = rest.replace(bracket, " ")
    return Codes(tuple(_codes_in(rest)), tuple(left_out), bool(re.search(r"\bany\b", rest, re.I)))


def keys_of(codes: Codes) -> list[str]:
    """The keys an entry is looked up by: the chapter of each code, and ``ANY``."""
    return list(dict.fromkeys([c[:2] for c in codes.prefixes] + ([ANY] if codes.any_chapter else [])))


def keys_for(code: Any) -> list[str]:
    """The keys to look a typed code up by; none for a service, a code too short to name a chapter, or no code."""
    digits = _digits(code)
    if len(digits) < 2 or digits.startswith(_SERVICES_CHAPTER):
        return []
    return [digits[:2], ANY]


def reach(codes: Codes, code: Any) -> Optional[str]:
    """How an entry's codes stand to a typed code: ``"is"``, ``"may be"`` (typed shorter than the entry's code), ``"any"`` or None."""
    digits = _digits(code)
    if any(digits.startswith(x) for x in codes.exceptions):
        return None
    if any(digits.startswith(p) for p in codes.prefixes):
        return "is"
    if any(p.startswith(digits) for p in codes.prefixes):
        return "may be"
    return "any" if codes.any_chapter else None


def day_words(d: date) -> str:
    return f"{d.day} {d.strftime('%B %Y')}"


#: How sure an entry's reach is: the code is the entry's; it may be, typed short; the goods no other entry describes; an entry for any Chapter.
_ORDER = {"is": 0, "may be": 1, "rest": 2, "any": 3}
_OWN = ("is", "may be")


def _joined(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " or " + words[-1]


def _reached(entries: Iterable[Entry], code: Any, on: date) -> list[tuple[str, Entry]]:
    """Every entry in force that reaches the code, with how, the surest first."""
    found = [(how, e) for e in entries if e.in_force(on) and (how := reach(e.codes, code))]
    own = any(how in _OWN for how, _ in found)
    placed = [(("rest" if own else "is") if e.description.startswith(_RESIDUAL) else how, e) for how, e in found]
    return sorted(placed, key=lambda x: (_ORDER[x[0]], x[1].rate_bps))


def _shown(how: str, e: Entry) -> dict:
    return {"notification_no": e.notification_no, "schedule": e.schedule, "serial_no": e.serial_no, "description": e.description, "reach": how,
            "effective_from": e.effective_from.isoformat(), "checked_on": e.checked_on.isoformat() if e.checked_on else None}


def _words_of(rows: list[tuple[str, Entry]]) -> str:
    """The first entry's own words for a rate, cut where they are long, and how many more there are."""
    text = rows[0][1].description
    said = text if len(text) <= 120 else text[:117].rsplit(" ", 1)[0] + "..."
    return f'"{said}"' + (f" and {len(rows) - 1} more" if len(rows) > 1 else "")


def asked(entries: Iterable[Entry], code: Any, on: date, rate_bps: Optional[int] = None) -> Answer:
    """What the list says of ``code`` on ``on``; with ``rate_bps``, whether that rate is one of them."""
    reached = _reached(entries, code, on) if keys_for(code) else []
    if not reached or any(e.checked_on is None for _, e in reached):
        return Answer()
    by_rate: dict[int, list[tuple[str, Entry]]] = {}
    for how, e in reached:
        by_rate.setdefault(e.rate_bps, []).append((how, e))
    rates = [{"rate_bps": bps, "reach": rows[0][0], "entries": [_shown(how, e) for how, e in rows]} for bps, rows in by_rate.items()]
    if not rate_bps:
        return Answer(rates)
    own = {bps: [r for r in rows if r[0] in _OWN] for bps, rows in by_rate.items() if rows[0][0] in _OWN}
    if rate_bps in own:
        return Answer(rates)
    sources = _joined(sorted({e.notification_no for _, e in reached}))
    checked = f"our list, checked on {day_words(min(e.checked_on for _, e in reached if e.checked_on))}"
    gives = "; ".join(f"{percent_text(bps)} for {_words_of(rows)}" for bps, rows in sorted(own.items()))
    if rate_bps in by_rate:
        return Answer(rates, note=(
            f"HSN {_digits(code)}: Notification {sources} gives {gives} ({checked}). {percent_text(rate_bps)} is right only for goods that are none of these."))
    began = day_words(max(e.effective_from for _, e in reached))
    return Answer(rates, warning=(
        f"HSN {_digits(code)}: {percent_text(rate_bps)} is not among the rates of Notification {sources}, in force from {began}. It gives {gives} ({checked}). The old "
        "rate stays only where the supply itself was made before that day (CGST Act sections 12 and 14), and another notification may give this "
        "supply a rate of its own."))
