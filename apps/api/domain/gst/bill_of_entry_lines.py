"""THE ITEMS OF A BILL OF ENTRY (POST-B-197): each with its own value, duty and tax, as Customs assessed it.

Customs' own format of the Bill of Entry gives every item its invoice's serial number and its own, a quantity, a unit code, the eight-digit tariff item and a
description (`docs/compliance/sources/customs/icegate-bill-of-entry-message-format-2.27-extract.txt`, Part 6). The header this product has always kept is the sum
of them, so once items are recorded they must add up to it, head by head, and a difference is named and stops the posting: whichever is wrong, the journal and
the return would carry it.

NO RATE OF DUTY IS HELD OR WORKED OUT HERE. Every figure is typed off the assessed document.

WHAT THE ITEMS ARE FOR. AS-2 paragraph 6 puts a duty nobody can recover in the cost of the goods. Without items one duty figure was spread over the supplier's
bill by value or by quantity; an item that names its own line of that bill carries its own duty to its own stock, which is what Customs charged on it. The duty
of an item that names no line is still spread the client's usual way.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional

from domain.gst import uqc
from domain.money_sentence import rupee_text
from domain.quantity import quantity_violation

#: The figures a line and the header both carry, with the words a person reads.
HEADS: tuple[tuple[str, str], ...] = (
    ("assessable_value_paise", "assessable value"),
    ("basic_customs_duty_paise", "basic customs duty"),
    ("social_welfare_surcharge_paise", "social welfare surcharge"),
    ("other_duty_paise", "other levies"),
    ("igst_paise", "IGST"),
    ("cess_paise", "compensation cess"),
    ("ineligible_igst_paise", "blocked IGST"),
    ("ineligible_cess_paise", "blocked cess"),
)

#: The most items one document may hold here. Customs' own serial numbers run to four digits; this is what one screen can carry.
MOST_LINES = 200

TARIFF_ITEM = "The tariff item is the eight digits Customs assessed the goods under."


@dataclass(frozen=True)
class Difference:
    """One head on which the items and the header do not agree."""
    head: str
    label: str
    header_paise: int
    lines_paise: int

    def sentence(self) -> str:
        gap = self.lines_paise - self.header_paise
        return (f"The items' {self.label} adds up to {rupee_text(self.lines_paise)} and the Bill of Entry says {rupee_text(self.header_paise)}: "
                f"{rupee_text(abs(gap))} {'too much' if gap > 0 else 'short'} on the items.")


def _paise(row: dict, key: str) -> int:
    return int(row.get(key) or 0)


def duty_of(line: dict[str, Any]) -> int:
    """The part of a line nobody can recover: the duties, and the tax CGST Act s.17(5) blocks. The header's own rule (`bill_of_entry.Assessment`), a line at a time."""
    return sum(_paise(line, k) for k in ("basic_customs_duty_paise", "social_welfare_surcharge_paise", "other_duty_paise", "ineligible_igst_paise", "ineligible_cess_paise"))


def problems(lines: Iterable[dict[str, Any]]) -> list[str]:
    """What stops these items being kept, each said by its number on the screen."""
    rows = list(lines)
    out: list[str] = []
    if len(rows) > MOST_LINES:
        return [f"A Bill of Entry holds up to {MOST_LINES} items here, and {len(rows)} were sent."]
    for n, line in enumerate(rows, start=1):
        code = str(line.get("hsn_code") or "").strip()
        if code and not (len(code) == 8 and code.isdigit()):
            out.append(f"Item {n}: {TARIFF_ITEM}")
        said = quantity_violation(line.get("quantity"))
        if said:
            out.append(f"Item {n}: {said}")
        elif line.get("quantity") is not None and float(line["quantity"]) <= 0:
            out.append(f"Item {n}: the quantity must be more than nothing.")
        if _paise(line, "ineligible_igst_paise") > _paise(line, "igst_paise") or _paise(line, "ineligible_cess_paise") > _paise(line, "cess_paise"):
            out.append(f"Item {n}: the blocked part of a tax cannot be more than the tax (CGST Act s.17(5) bars part of a credit).")
        if not any(_paise(line, k) for k, _label in HEADS):
            out.append(f"Item {n} has no figure on it.")
    return out


def differences(header: dict[str, Any], lines: Iterable[dict[str, Any]]) -> list[Difference]:
    """The heads on which the items do not add up to the header. A document with no items recorded has nothing to compare."""
    rows = list(lines)
    if not rows:
        return []
    out = []
    for key, label in HEADS:
        total = sum(_paise(r, key) for r in rows)
        if total != _paise(header, key):
            out.append(Difference(key, label, _paise(header, key), total))
    return out


def caveats(lines: Iterable[dict[str, Any]]) -> list[str]:
    """What the items do not say, or say in a code GST does not know. None of it stops a posting."""
    rows = list(lines)
    out = []
    unnamed = [n for n, r in enumerate(rows, start=1) if duty_of(r) and not r.get("purchase_bill_line_id")]
    if unnamed and len(unnamed) < len(rows):
        out.append(f"{_items(unnamed)} not tied to a line of the supplier's bill, so {'its' if len(unnamed) == 1 else 'their'} duty is spread over that bill's goods "
                   "the client's usual way.")
    no_unit = [n for n, r in enumerate(rows, start=1) if not uqc.recorded(r.get("uqc"))]
    if no_unit:
        out.append(f"{_items(no_unit)} without a unit code.")
    foreign = [n for n, r in enumerate(rows, start=1) if uqc.recorded(r.get("uqc")) and not uqc.is_valid(r.get("uqc"))]
    if foreign:
        out.append(f"{_items(foreign)} in a unit that is on Customs' list and not on GST's, so a GST return cannot carry it as it stands.")
    return out


def _items(numbers: list[int]) -> str:
    shown = ", ".join(str(n) for n in numbers[:6]) + (f" and {len(numbers) - 6} more" if len(numbers) > 6 else "")
    return f"Item {shown} is" if len(numbers) == 1 else f"Items {shown} are"


def unit_code(value: Optional[str]) -> Optional[str]:
    """The code as Customs prints it: capitals, no spaces round it."""
    return (value or "").strip().upper() or None
