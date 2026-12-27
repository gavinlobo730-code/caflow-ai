"""The annual return's outward side: which row of GSTR-9 each thing a GSTR-1 declared belongs on (POST-A-853, POST-A-897).

WHERE THE ROWS COME FROM
    FORM GSTR-9 and its instructions as notified by 74/2018-Central Tax, with the paragraphs 79/2020, 12/2024, 13/2025 and 05/2026-Central Tax added
    (all stored under docs/compliance/sources/gst-notifications). Read row by row on 26-12-2026:

      4A          supplies to consumers and unregistered persons, "net of credit notes or debit notes issued in this regard", with "respective
                  amendments in Table 9 and Table 10 of FORM GSTR-1". A note or an amendment on such a supply is IN 4A and on no other row.
      4B          supplies to registered persons, "but shall not include supplies on which tax is to be paid by the recipient on reverse charge basis".
      4I and 4J   credit and debit notes on 4B, 4C, 4D and 4E.
      4K and 4L   amendments to 4B, 4C, 4D, 4E and to the notes of 4I and 4J (GSTR-1 Tables 9A and 9C), declared and reduced.
      5A, 5B      exports and SEZ supplies without payment of tax.
      5C          "supplies made to registered persons on which tax is payable by the recipient on reverse charge basis".
      5H and 5I   notes on 5A to 5F; 5J and 5K, amendments of them.
      4G1         "supplies on which e-commerce operator is required to pay tax as per section 9(5)", reported by the operator: GSTR-1 Table 15.
      5C1         the same supplies reported by the supplier: Table 14(b), a value and no tax (12/2024-Central Tax, for both).
      10 and 11   the year's supplies declared, or reduced, in the NEXT year's April to October GSTR-1s filed up to 30 November.

    And paragraph 2A (79/2020-Central Tax): "against serial numbers 4, 5, 6 and 7, the taxpayers shall report the values pertaining to the financial year
    only. The value pertaining to the preceding financial year shall not be reported here."

AN AMENDMENT COUNTS BY ITS DIFFERENCE
    An amendment re-declares the whole entry (CGST Act s.37(3)), and the entry it replaces is already on its own row. Adding the new entry in full would
    count the supply twice, and Table 5N is "the sum of all the supplies (with additional supplies and amendments)". So what goes to 4K or 4L is the new
    figure less the one it replaces, head by head: what rose on K, what fell on L. An amendment that moves a supply from one Table to the other (a supply
    that turns out to be on reverse charge) takes the old figure off the first and puts the new one on the second.

    The entry replaced is found by its number among what this year's returns declared. One that cannot be found is NAMED and not counted: its difference
    is not known, and nil would be a declaration that nothing changed.

WHOSE YEAR A DOCUMENT IS
    An invoice belongs to the year of its own date. A note belongs to the year of the supply it corrects, which GSTR-1 no longer carries and the books do
    (`NoteLinks`). A note whose invoice is not recorded is counted in the year it was declared, and said.

Nothing is filed. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
import re
from typing import Any, Iterable, Iterator, Mapping, Optional

from domain.gst import gstr1_operator_tables as operator_tables
from domain.gst import operator_amendments
from domain.gst.gstr1_items import item_detail

HEADS = ("txval", "iamt", "camt", "samt", "csamt")

#: What a GSTN money field looks like. Everything in a stored payload is JSON, so a figure is a number or the string form of one.
_NUMERIC = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")

#: The `inv_typ` values the GSTR-1 builder writes, and which GSTR-9 row each belongs on. Read off `gstr1_builder._INV_TYP` by a test, so a value added
#: there without a home here fails rather than falling into 4B.
INV_TYP_ROW = {
    "R": "4B",     # ordinary registered supply
    "SEWP": "4D",  # SEZ with payment of tax
    "SEWOP": "5B",  # SEZ without payment — Table 5, no tax payable
    "DE": "4E",    # deemed export
}

#: From FY 2023-24 (12/2024-Central Tax) the form has 4G1 and 5C1 for supplies an e-commerce operator pays the tax on (s.9(5)).
OPERATOR_ROWS_FROM_FY = "2023-24"
#: From FY 2021-22 Part V reads the next year's April to OCTOBER returns filed up to 30 November (14/2022, 38/2023, 12/2024 and 13/2025-Central Tax);
#: 30/2021-Central Tax, for FY 2020-21, and the form before it stop at September.
PART_V_TO_OCTOBER_FROM_FY = "2021-22"


def paise_of(value: Any) -> int:
    """A 2-decimal rupee figure out of a stored GSTN payload, as integer paise.

    Through `Decimal(str(v))`, never `int(v * 100)`. `str()` of a float is the shortest representation that round-trips, so a figure the GSTR-1 builder
    wrote with `paise_to_rupees_2dp` converts back exactly; the multiplication does not, and twelve months of that error is a return that does not foot.
    """
    if value is None or isinstance(value, bool):
        # A bool is an int in Python, and `True` would become one rupee.
        return 0
    text = str(value).strip()
    # VALIDATED, not caught. A bare `except` here would be a silent swallow on a figure that belongs on a statutory return — and the shape of a GSTN
    # money field is known, so there is nothing to guess: anything that is not a number is not one, and the caller's own gaps already say which months
    # this product could not read.
    if not _NUMERIC.match(text):
        return 0
    return int((Decimal(text) * 100).to_integral_value())


def blank() -> dict[str, int]:
    return {h: 0 for h in HEADS}


def add(into: dict[str, int], other: Mapping[str, int], sign: int = 1) -> None:
    for k, v in other.items():
        into[k] = into.get(k, 0) + sign * v


def figures_of(row: Mapping[str, Any]) -> dict[str, int]:
    """One flat row's five heads, in paise."""
    return {h: paise_of(row.get(h)) for h in HEADS}


def items_total(items: Optional[Iterable[dict]]) -> dict[str, int]:
    """Sum one document's `itms` array into the five heads."""
    out = blank()
    for it in items or []:
        add(out, figures_of(item_detail(it)))
    return out


# ── What one GSTR-1 declared ────────────────────────────────────────────────

@dataclass
class Declared:
    """One document as a return declares it. `effect` is what it does to the supplier's turnover and tax: a credit note's is negative."""
    kind: str                       # "invoice" | "note"
    number: str
    dated: Optional[date]
    row: str                        # the row the SUPPLY belongs on: 4A, 4B, 4C, 4D, 4E, 5A, 5B or 5C
    effect: dict[str, int]
    is_credit: bool = False
    #: The entry a later return amended this one to, so a second amendment is measured against how it last stood.
    amended_to: Optional["Declared"] = None


@dataclass
class Amended:
    """One entry of Tables 9A or 9C: the document it replaces, and the document as it now stands."""
    original_number: str
    original_dated: Optional[date]
    now: Declared


@dataclass
class AmendedConsumers:
    """One entry of Table 10: a month's supplies to consumers in one place of supply, as they now stand. `rate` is set only on an entry kept before
    26-12-2026, which held one rate and no `itms`."""
    month: str
    place: str
    figures: dict[str, int]
    rate: Optional[str] = None


def _date(value: Any) -> Optional[date]:
    for shape in ("%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value or "")[:10], shape).date()
        except ValueError:  # the other shape is tried next; a date in neither is None, "not read", which `fy_of` places in no year
            continue
    return None


def _supply_row(node: Mapping[str, Any]) -> str:
    """The row of a supply to a registered person. A supply on which the RECIPIENT pays the tax is 5C whatever else it is, except one to an SEZ without
    payment, on which nobody does."""
    row = INV_TYP_ROW.get(str(node.get("inv_typ") or "R"), "4B")
    if row != "5B" and str(node.get("rchrg") or "N").upper() == "Y":
        return "5C"
    return row


def _export_row(exp_typ: Any) -> str:
    """IGST Act s.16(3): with payment and claim the tax back, or under LUT/bond and claim the unutilised credit."""
    return "4C" if str(exp_typ or "").upper() == "WPAY" else "5A"


_UNREGISTERED_NOTE_ROW = {"B2CL": "4A", "EXPWP": "4C", "EXPWOP": "5A"}


def _invoice(node: Mapping[str, Any], row: str) -> Declared:
    return Declared("invoice", str(node.get("inum") or ""), _date(node.get("idt")), row, items_total(node.get("itms")))


def _note(node: Mapping[str, Any], row: str) -> Declared:
    credit = str(node.get("ntty") or "").upper() == "C"
    effect = blank()
    add(effect, items_total(node.get("itms")), -1 if credit else 1)
    return Declared("note", str(node.get("nt_num") or ""), _date(node.get("nt_dt")), row, effect, is_credit=credit)


def _sections(payload: Mapping[str, Any], suffix: str) -> Iterator[tuple[Mapping[str, Any], Declared]]:
    """Every invoice and note of the five document sections, or of the five that amend them (`suffix` "a")."""
    for group in payload.get("b2b" + suffix) or []:
        for node in group.get("inv") or []:
            yield node, _invoice(node, _supply_row(node))
    for group in payload.get("b2cl" + suffix) or []:
        for node in group.get("inv") or []:
            yield node, _invoice(node, "4A")
    for group in payload.get("exp" + suffix) or []:
        for node in group.get("inv") or []:
            yield node, _invoice(node, _export_row(group.get("exp_typ")))
    for group in payload.get("cdnr" + suffix) or []:
        for node in group.get("nt") or []:
            yield node, _note(node, _supply_row(node))
    for node in payload.get("cdnur" + suffix) or []:
        yield node, _note(node, _UNREGISTERED_NOTE_ROW.get(str(node.get("typ") or "").upper(), "4A"))


def documents(payload: Optional[Mapping[str, Any]]) -> list[Declared]:
    """GSTR-1 Tables 4, 5, 6 and 9B, one entry for each document."""
    return [d for _node, d in _sections(payload or {}, "")]


def amendments(payload: Optional[Mapping[str, Any]]) -> list[Amended]:
    """GSTR-1 Tables 9A and 9C."""
    return [Amended(str(node.get("ont_num" if d.kind == "note" else "oinum") or ""),
                    _date(node.get("ont_dt" if d.kind == "note" else "oidt")), d)
            for node, d in _sections(payload or {}, "a")]


def consumer_amendments(payload: Optional[Mapping[str, Any]]) -> list[AmendedConsumers]:
    """GSTR-1 Table 10."""
    out = []
    for e in (payload or {}).get("b2csa") or []:
        rows = e.get("itms")
        out.append(AmendedConsumers(month=str(e.get("omon") or ""), place=str(e.get("pos") or ""),
                                    figures=items_total(rows) if rows else figures_of(e),
                                    rate=None if rows else str(e.get("rt"))))
    return out


# ── The year ────────────────────────────────────────────────────────────────

def fy_of(on: Optional[date]) -> Optional[str]:
    """The financial year a date falls in, or None for no date."""
    if on is None:
        return None
    start = on.year if on.month >= 4 else on.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def part_v_periods(financial_year: str) -> list[str]:
    """The next year's months Tables 10 to 13 read: April to October (September for a year before FY 2021-22)."""
    following = int(str(financial_year)[:4]) + 1
    last = 10 if financial_year >= PART_V_TO_OCTOBER_FROM_FY else 9
    return [f"{mm:02d}{following}" for mm in range(4, last + 1)]


#: A note as the books and the return both know it: "C" or "D", its number, and its own date (ISO). A series that restarts each year repeats a number.
NoteKey = tuple[str, str, str]


def note_key(is_credit: bool, number: Any, dated: Any) -> NoteKey:
    return ("C" if is_credit else "D", str(number or ""), str(dated or "")[:10])


@dataclass(frozen=True)
class NoteLinks:
    """What the books know of a note's own invoice and the return does not."""
    #: The financial year of the invoice, for each note that corrects an invoice of a year other than its own.
    supply_year: Mapping[NoteKey, str] = field(default_factory=dict)
    #: Notes that name no invoice.
    unlinked: frozenset[NoteKey] = frozenset()


@dataclass
class Outward:
    """Everything Part II's document rows and Tables 10 and 11 hold, in paise."""
    rows: dict[str, dict[str, int]] = field(default_factory=dict)
    #: Of Tables 10 and 11, the part that carries no tax for the supplier (exports and SEZ supplies without payment, and reverse charge).
    later_without_tax: dict[str, int] = field(default_factory=lambda: {"10": 0, "11": 0})
    #: Declared this year for the supplies of an earlier one, which paragraph 2A keeps out of Tables 4 and 5.
    earlier_year: list[str] = field(default_factory=list)
    #: Amendments whose original is not in the returns this product holds, so their difference is not known.
    unmatched: list[str] = field(default_factory=list)
    #: The same, among the next year's returns.
    unmatched_later: list[str] = field(default_factory=list)
    #: Notes whose own invoice is not recorded, so the year of the supply is not known.
    unlinked: list[str] = field(default_factory=list)
    unlinked_later: list[str] = field(default_factory=list)
    #: Notes kept before 26-12-2026, when a note did not say what kind of supply it was on, and which carry no tax.
    kind_not_said: list[str] = field(default_factory=list)

    def of(self, row: str) -> dict[str, int]:
        return self.rows.setdefault(row, blank())


def _by_direction(out: Outward, rows: tuple[str, str], change: Mapping[str, int]) -> None:
    up, down = rows
    for head, paise in change.items():
        if paise:
            out.of(up if paise > 0 else down)[head] += abs(paise)


def _side(row: str) -> str:
    return row[:1]


def _negated(figures: Mapping[str, int]) -> dict[str, int]:
    return {k: -v for k, v in figures.items()}


def _difference(new: Mapping[str, int], old: Mapping[str, int]) -> dict[str, int]:
    return {h: new.get(h, 0) - old.get(h, 0) for h in HEADS}


class _Year:
    """The one pass over the year's returns and then the next year's, in the order they were declared, so an entry amended twice is measured each time
    against how it last stood."""

    def __init__(self, financial_year: str, links: Optional[NoteLinks]):
        self.fy = financial_year
        self.links = links or NoteLinks()
        self.out = Outward()
        self.standing: dict[tuple[str, str], list[Declared]] = {}
        #: What each row of Tables 14(b) and 15 last stood at, by what an amendment finds it by (`operator_amendments.identities`).
        self.operators: dict[tuple, dict[str, int]] = {}
        self.consumers: dict[tuple[str, str], dict[str, dict[str, int]]] = {}
        self.held: set[str] = set()

    # Whose year.
    def _year_of(self, d: Declared) -> Optional[str]:
        return self._year(d, d.number, d.dated)

    def _year_amended(self, a: Amended) -> Optional[str]:
        return self._year(a.now, a.original_number, a.original_dated)

    def _year(self, d: Declared, number: str, dated: Optional[date]) -> Optional[str]:
        linked = self.links.supply_year.get(note_key(d.is_credit, number, dated)) if d.kind == "note" else None
        return linked or fy_of(dated)

    def _is_unlinked(self, d: Declared) -> bool:
        return d.kind == "note" and note_key(d.is_credit, d.number, d.dated) in self.links.unlinked

    # What an amendment replaces.
    def _original(self, a: Amended) -> Optional[Declared]:
        found = self.standing.get((a.now.kind, a.original_number)) or []
        same_day = [d for d in found if a.original_dated is None or d.dated is None or d.dated == a.original_dated]
        candidates = same_day or found
        entry: Optional[Declared] = candidates[-1] if candidates else None
        while entry is not None and entry.amended_to is not None:
            entry = entry.amended_to
        return entry

    def _replace(self, a: Amended, old: Optional[Declared]) -> None:
        if old is not None:
            old.amended_to = a.now
        if old is None or a.now.number != a.original_number:
            self._keep(a.now)

    def _keep(self, d: Declared) -> None:
        self.standing.setdefault((d.kind, d.number), []).append(d)

    # This year's own returns.
    def take(self, period: str, payload: Optional[Mapping[str, Any]]) -> None:
        if payload:
            self.held.add(period)
        self._keep_consumers(period, payload)
        for group in (payload or {}).get("b2cs") or []:
            add(self.out.of("4A"), figures_of(group))
        self._operators(payload)
        self._keep_operators(period, payload)
        self._amended_operators(payload, later=False)
        for d in documents(payload):
            self._keep(d)
            year = self._year_of(d)
            if year is not None and year < self.fy:
                self.out.earlier_year.append(d.number)
                continue
            if self._is_unlinked(d):
                self.out.unlinked.append(d.number)
            self._place(d)
        for a in amendments(payload):
            old = self._original(a)
            year = self._year_amended(a)
            if year is not None and year < self.fy:
                self.out.earlier_year.append(a.original_number)
            elif old is None:
                self.out.unmatched.append(a.original_number)
            else:
                self._move(old, a.now)
            self._replace(a, old)
        for c in consumer_amendments(payload):
            change, known = self._consumer_change(c)
            year = fy_of(_first_day(c.month))
            if year is not None and year < self.fy:
                self.out.earlier_year.append(f"supplies to consumers of {c.month}")
            elif not known:
                self.out.unmatched.append(f"supplies to consumers of {c.month}")
            else:
                add(self.out.of("4A"), change)

    def _operators(self, payload: Optional[Mapping[str, Any]]) -> None:
        """GSTR-1 Tables 15 and 14(b). A document of Table 15 has a date and belongs to its year; the other rows are the month's totals."""
        for _supplier, row, doc in operator_tables.table_15_rows(payload):
            year = fy_of(_date(doc.get("idt"))) if doc else None
            if doc and year is not None and year < self.fy:
                if str(doc.get("inum") or "") not in self.out.earlier_year:
                    self.out.earlier_year.append(str(doc.get("inum") or ""))
                continue
            add(self.out.of("4G1"), figures_of(row))
        for row in ((payload or {}).get("supeco") or {}).get("paytx") or []:
            self.out.of("5C1")["txval"] += paise_of(row.get("suppval"))

    def _keep_operators(self, period: str, payload: Optional[Mapping[str, Any]]) -> None:
        for who, figures in operator_amendments.declared(payload, period):
            add(self.operators.setdefault(who, blank()), figures)

    def _amended_operators(self, payload: Optional[Mapping[str, Any]], *, later: bool) -> None:
        """Tables 14A(b) and 15A. Rows 4G1 and 5C1 are "net of amendments" (Notification 12/2024-Central Tax, the instructions to both), so one made in the
        year moves the row itself; one made in the next year is Table 10's or 11's, as every other amendment is."""
        for a in operator_amendments.amended(payload):
            year = fy_of(_first_day(a.month) if a.month else _date(a.dated))
            old, held = self.operators.get(a.was), a.was in self.operators or (a.month in self.held and a.month != "")
            self.operators.pop(a.was, None)
            self.operators[a.now] = dict(a.figures)
            if year != self.fy:
                if year is not None and year < self.fy and not later:
                    self.out.earlier_year.append(a.about)
                continue
            if not held:
                (self.out.unmatched_later if later else self.out.unmatched).append(a.about)
                continue
            change, row = _difference(a.figures, old or blank()), "5C1" if a.is_through_an_operator else "4G1"
            if a.is_through_an_operator:
                change = {**blank(), "txval": change["txval"]}      # the operator's tax is not this supplier's
            if later:
                self._later(change, row)
            else:
                add(self.out.of(row), change)

    def _place(self, d: Declared) -> None:
        if d.kind == "invoice" or d.row == "4A":
            add(self.out.of(d.row), d.effect)
        else:
            row = {"4": ("4I", "4J"), "5": ("5H", "5I")}[_side(d.row)][0 if d.is_credit else 1]
            add(self.out.of(row), d.effect, -1 if d.is_credit else 1)

    def _move(self, old: Declared, new: Declared) -> None:
        if old.row == "4A" and new.row == "4A":
            add(self.out.of("4A"), _difference(new.effect, old.effect))
        elif _side(old.row) == _side(new.row):
            _by_direction(self.out, _AMENDED[_side(new.row)], _difference(new.effect, old.effect))
        else:
            _by_direction(self.out, _AMENDED[_side(old.row)], _negated(old.effect))
            _by_direction(self.out, _AMENDED[_side(new.row)], new.effect)

    # The next year's returns: Tables 10 and 11.
    def take_later(self, period: str, payload: Optional[Mapping[str, Any]]) -> None:
        if payload:
            self.held.add(period)
        self._keep_consumers(period, payload)
        for d in documents(payload):
            self._keep(d)
            if self._year_of(d) == self.fy:
                self._later(d.effect, d.row)
            elif self._is_unlinked(d):
                self.out.unlinked_later.append(d.number)
        for _supplier, row, doc in operator_tables.table_15_rows(payload):
            if doc and fy_of(_date(doc.get("idt"))) == self.fy:
                self._later(figures_of(row), "4G1")
        self._keep_operators(period, payload)
        self._amended_operators(payload, later=True)
        for a in amendments(payload):
            old = self._original(a)
            if self._year_amended(a) == self.fy:
                if old is None:
                    self.out.unmatched_later.append(a.original_number)
                elif _side(old.row) == _side(a.now.row):
                    self._later(_difference(a.now.effect, old.effect), a.now.row)
                else:
                    self._later(_negated(old.effect), old.row)
                    self._later(a.now.effect, a.now.row)
            self._replace(a, old)
        for c in consumer_amendments(payload):
            change, known = self._consumer_change(c)
            if fy_of(_first_day(c.month)) == self.fy:
                if known:
                    self._later(change, "4A")
                else:
                    self.out.unmatched_later.append(f"supplies to consumers of {c.month}")

    def _later(self, change: Mapping[str, int], row: str) -> None:
        if _side(row) == "5":
            # The recipient pays a reverse-charge supply's tax, and none is paid on the others: only the value is this supplier's.
            change = {**blank(), "txval": change.get("txval", 0)}
            self.out.later_without_tax["10" if change["txval"] > 0 else "11"] += abs(change["txval"])
        _by_direction(self.out, ("10", "11"), change)

    # Supplies to consumers, which carry no document number.
    def _keep_consumers(self, period: str, payload: Optional[Mapping[str, Any]]) -> None:
        for g in (payload or {}).get("b2cs") or []:
            by_rate = self.consumers.setdefault((period, str(g.get("pos") or "")), {})
            add(by_rate.setdefault(str(g.get("rt")), blank()), figures_of(g))

    def _consumer_change(self, c: AmendedConsumers) -> tuple[dict[str, int], bool]:
        """(What Table 10's entry changes, whether the month it corrects is held). A place with nothing filed for it is a nil original."""
        by_rate = self.consumers.setdefault((c.month, c.place), {})
        old = blank()
        for rate, figures in by_rate.items():
            if c.rate is None or rate == c.rate:
                add(old, figures)
        if c.rate is None:
            by_rate.clear()
        by_rate[c.rate or "every rate"] = dict(c.figures)
        return _difference(c.figures, old), c.month in self.held


#: The rows an amendment of a Table 4 or a Table 5 supply is declared on: what rose, and what fell.
_AMENDED = {"4": ("4K", "4L"), "5": ("5J", "5K")}


def _first_day(period: str) -> Optional[date]:
    try:
        return date(int(period[2:]), int(period[:2]), 1)
    except ValueError:  # not a month: `fy_of(None)` places it in no year, so the amendment is matched by its own figures or named as unmatched
        return None


def classify(financial_year: str, months: Iterable[tuple[str, Optional[Mapping[str, Any]]]],
             later: Iterable[tuple[str, Optional[Mapping[str, Any]]]] = (), links: Optional[NoteLinks] = None) -> Outward:
    """The rows of Part II that come from documents, and Tables 10 and 11.

    `months` and `later` are (period, GSTR-1 payload) in calendar order. With no `links` every note counts by its own date.
    """
    year = _Year(financial_year, links)
    for period, payload in months:
        _name_untold_notes(year.out, payload)
        year.take(period, payload)
    for period, payload in later:
        year.take_later(period, payload)
    # Table 5 has a value column and no tax: nobody pays any on it, or the recipient does.
    for row in ("5A", "5B", "5C", "5H", "5I", "5J", "5K"):
        if row in year.out.rows:
            year.out.rows[row] = {**blank(), "txval": year.out.rows[row]["txval"]}
    return year.out


def _name_untold_notes(out: Outward, payload: Optional[Mapping[str, Any]]) -> None:
    """A registered note kept before 26-12-2026 has no `inv_typ`. One that carries tax is on a taxed supply; one that carries none could be on a supply to
    an SEZ without payment, which is 5H or 5I and not 4I or 4J, and the return does not say."""
    for group in (payload or {}).get("cdnr") or []:
        for node in group.get("nt") or []:
            if "inv_typ" not in node and str(node.get("rchrg") or "N").upper() != "Y":
                total = items_total(node.get("itms"))
                if total["txval"] and not any(total[h] for h in HEADS[1:]):
                    out.kind_not_said.append(str(node.get("nt_num") or ""))
