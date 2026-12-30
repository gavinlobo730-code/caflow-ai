"""What the year-end note says of fixed assets revalued or impaired (POST-B-222).

Schedule III, Division I, note I: a revaluation's change is a figure of the reconciliation, impairments are "disclosed separately" (iii), and the amount of a revaluation "together with the
date thereof" stays in the notes "for the first five years subsequent" (iv); the additional regulatory information asks whether a registered valuer valued it. AS 10 paragraph 85
asks for the date, the valuer, the methods and how far the values were market prices, and what the surplus did in the year. AS 28 paragraph 121 asks for the event, the amount,
the asset or the group, and how what could be recovered was found.

The sentences are printed on a PDF page as well as shown, so money is written "Rs". Nothing here reads a database.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping, Optional, Sequence

from domain.day_text import day_text
from domain.fixed_assets import value
from domain.money_sentence import rupee_text

#: "the first five years subsequent to the date of such reduction or increase"
YEARS_SHOWN = 5


def _rs(paise: int) -> str:
    return rupee_text(paise, "Rs ")


@dataclass(frozen=True)
class Entry:
    """One entry as the note reads it: its header, what it was based on, and what it did to each of its assets."""
    header: Mapping[str, Any]
    lines: Sequence[Mapping[str, Any]]
    names: Mapping[str, str]

    @property
    def on(self) -> str:
        return str(self.header["valued_on"])[:10]

    @property
    def said(self) -> Mapping[str, Any]:
        return self.header.get("particulars") or {}

    def total(self, key: str) -> int:
        return sum(int(ln.get(key) or 0) for ln in self.lines)

    @property
    def change(self) -> int:
        return self.total("stands_at_paise") - self.total("stood_at_paise")


def measured_at(revalued_classes: Sequence[str], impaired: bool) -> str:
    """What the accounting policy says fixed assets are carried at (AS 10 paragraph 81(a)): "stated at cost less accumulated depreciation" for nearly every client."""
    classes = sorted(set(revalued_classes))
    listed = " and ".join(filter(None, [", ".join(classes[:-1]), classes[-1]])) if classes else ""
    return ("stated at cost" + (f", and {listed} at a revalued amount," if listed else "") + " less accumulated depreciation" + (" and impairment losses" if impaired else ""))


def years_on(day: str, years: int) -> str:
    d = date.fromisoformat(day)
    try:
        return d.replace(year=d.year + years).isoformat()
    except ValueError:                                                   # 29 February
        return d.replace(year=d.year + years, day=28).isoformat()


def _of_a_revaluation(e: Entry, this_year: bool) -> list[str]:
    change = e.change
    much = f"{_rs(abs(change))} {'more' if change > 0 else 'less'} than it stood at" if change else "at what it stood at"
    said = [f"{e.header.get('asset_category')} was revalued as on {day_text(e.on)}, {much} ({_rs(e.total('stood_at_paise'))} to {_rs(e.total('stands_at_paise'))})."]
    if not this_year:
        return said
    p = e.said
    stood = e.total("stood_at_paise")
    if stood > 0 and abs(change) * 10 >= stood:
        said[0] = said[0][:-1] + ", which is 10% or more of that."
    who = p.get("valuer_name")
    said.append(f"{who} valued it, {'an independent valuer' if p.get('independent_valuer') else 'who is not independent of the entity'}"
                f"{' and' if p.get('registered_valuer') == p.get('independent_valuer') else ' but'} {'a' if p.get('registered_valuer') else 'not a'} registered valuer under rule 2 of the "
                "Companies (Registered Valuers and Valuation) Rules, 2017.")
    said.append(("The fair values were taken directly from prices in an active market or recent sales at arm's length. " if p.get("from_market_prices") else
                 "The fair values were estimated by other ways than market prices or recent sales. ") + f"How they were found: {_ended(p.get('method'))}")
    if p.get("rest_by"):
        said.append(f"Only part of the class was revalued, on a rolling basis; the rest is to be revalued by {day_text(p['rest_by'])}.")
    return said


def _ended(text: Any) -> str:
    said = str(text or "").strip()
    return said if said.endswith((".", "!", "?")) else f"{said}."


def _whose(e: Entry) -> str:
    if e.said.get("together"):
        return f"{e.said.get('unit_name')} ({len(e.lines)} assets that earn together)"
    names = [e.names.get(str(ln["asset_id"])) or "an asset" for ln in e.lines]
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def _found_by(e: Entry) -> str:
    p = e.said
    how = [p] if p.get("together") else list((p.get("by_asset") or {}).values())
    price = any(h.get("selling_price_paise") is not None and int(h["selling_price_paise"]) >= int(h.get("value_in_use_paise") or 0) for h in how)
    use = any(h.get("value_in_use_paise") is not None and int(h["value_in_use_paise"]) > int(h.get("selling_price_paise") or -1) for h in how)
    out = []
    if price:
        out.append(f"What can be recovered is the net selling price: {_ended(p.get('selling_price_basis'))}")
    if use and p.get("value_in_use_estimated"):
        out.append("What can be recovered is a reasonable estimate of the value in use, which a small or medium-sized company may give.")
    elif use:
        before = p.get("earlier_discount_rate_percent")
        out.append(f"What can be recovered is the value in use, at a discount rate of {p.get('discount_rate_percent')}%{f' ({before}% in the earlier estimate)' if before else ''}.")
    return " ".join(out)


def _of_an_impairment(e: Entry) -> list[str]:
    down = e.header["kind"] == value.IMPAIRMENT
    said = [f"{_whose(e)}: as on {day_text(e.on)} {'written down' if down else 'an earlier impairment was reversed'} by {_rs(abs(e.change))} to {_rs(e.total('stands_at_paise'))}. "
            f"Why: {_ended(e.said.get('reason'))}"]
    if e.said.get("exceptional_event"):
        said.append(f"The event that caused it and what has undone it: {_ended(e.said['exceptional_event'])}")
    parts = [f"{_rs(e.total(k))} {words}" for k, words in (("loss_paise", "was charged to profit and loss"), ("gain_paise", "was credited to profit and loss")) if e.total(k)]
    if e.total("surplus_paise"):
        parts.append(f"{_rs(abs(e.total('surplus_paise')))} was {'taken from' if down else 'put back in'} the revaluation surplus")
    said.append(" and ".join(parts) + ".")
    said.append(_found_by(e))
    return [s for s in said if s]


def of_one(e: Entry) -> list[str]:
    """One entry in the words its year's note will print."""
    if e.header["kind"] == value.TRANSFER:
        return [f"{_rs(e.total('earnings_paise'))} of revaluation surplus was moved to retained earnings as on {day_text(e.on)}, through no profit and loss account."]
    return _of_a_revaluation(e, this_year=True) if e.header["kind"] == value.REVALUATION else _of_an_impairment(e)


def _of_the_surplus(entries: Sequence[Entry], start: str, end: str) -> Optional[str]:
    if not any(e.total("surplus_paise") for e in entries if e.on <= end):
        return None
    opened = sum(e.total("surplus_paise") for e in entries if e.on < start)
    year = [e for e in entries if start <= e.on <= end]
    moved = sum(e.total("earnings_paise") for e in year)
    changes = [int(ln.get("surplus_paise") or 0) for e in year if e.header["kind"] != value.TRANSFER for ln in e.lines]
    added, taken = sum(c for c in changes if c > 0), -sum(c for c in changes if c < 0)
    parts = [f"{_rs(opened)} at the start of the year"] + [f"{_rs(n)} {words}" for n, words in ((added, "added"), (taken, "taken by later falls"), (moved, "moved to retained earnings")) if n]
    return ("The revaluation surplus of the revaluations recorded here: " + ", ".join(parts) + f", {_rs(opened + added - taken - moved)} at the end. For a company it is no part of its free "
            "reserves (section 2(43) of the Companies Act, 2013).")


def sentences(entries: Iterable[Entry], start: str, end: str) -> list[str]:
    """What the note of the year from `start` to `end` says, the year's own entries first and then the revaluations of the five years before it."""
    held = sorted((e for e in entries if e.on <= end), key=lambda e: (e.on, str(e.header.get("valuation_no") or "")))
    out: list[str] = []
    for e in held:
        if e.on < start:
            continue
        if e.header["kind"] != value.TRANSFER:                          # the surplus's own sentence tells of it
            out += of_one(e)
    surplus = _of_the_surplus(held, start, end)
    out += [surplus] if surplus else []
    for e in held:
        if e.on < start and e.header["kind"] == value.REVALUATION and end <= years_on(e.on, YEARS_SHOWN):
            out += _of_a_revaluation(e, this_year=False)
    return out
