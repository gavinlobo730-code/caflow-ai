"""What a document's own paper says the tax and the total are, where that is not to the paisa what its lines work out to (POST-A-948).

WHY THE TWO DIFFER. The product works the tax out line by line and drops the part of a paisa on each. A supplier, and Tally, work it out once on the
whole bill and round it, and section 170 of the CGST Act rounds tax to the rupee. All are the same tax within a rupee, and only one of them is on the
paper. GSTR-2B carries the paper's: a bill recorded a paisa away from it is an amount that does not agree, every month, for a supplier who did nothing
wrong. So the paper's figure is the one recorded.

UNDER A RUPEE IS ROUNDING, AND A RUPEE OR MORE IS NOT. A bigger difference is another rate, another value or tax charged under the other head, and it is
refused with both figures, because putting it down as rounding would hide the mistake the CA typed the figure to catch.

WHERE IT GOES. A tax's difference goes on the line of the highest value that bears that tax, so the lines still add up to the bill. What is left between
the total on the paper and the lines with their tax is the round-off, which is no part of the value of supply (section 15) and has its own ledger.

Pure: no database.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.money_sentence import rupee_text

#: One paisa short of a rupee: the most that is rounding.
MOST_PAISE = 99
HEADS = (("cgst_paise", "CGST"), ("sgst_paise", "SGST"), ("igst_paise", "IGST"), ("cess_paise", "Compensation cess"))


class NotRounding(ValueError):
    """The paper and the lines differ by a rupee or more. The text is the sentence for the person."""


@dataclass(frozen=True)
class Printed:
    """The figures as the paper has them. One that is None was not given, and ours stands."""
    cgst_paise: Optional[int] = None
    sgst_paise: Optional[int] = None
    igst_paise: Optional[int] = None
    cess_paise: Optional[int] = None
    total_paise: Optional[int] = None

    @property
    def says_tax(self) -> bool:
        return any(getattr(self, column) is not None for column, _name in HEADS)


def _heads_in_words(totals: dict[str, int]) -> str:
    said = [f"{name} {rupee_text(totals[column])}" for column, name in HEADS if totals[column]]
    return " and ".join([", ".join(said[:-1]), said[-1]] if len(said) > 1 else said) or "no tax"


def added_up(lines: list[dict]) -> tuple[int, int, int, int, int]:
    """(value, CGST, SGST, IGST, cess) over these lines."""
    value, cgst, sgst, igst, cess = (sum(int(ln[c]) for ln in lines) for c in ("taxable_amount_paise", *(column for column, _name in HEADS)))
    return value, cgst, sgst, igst, cess


def line_total(line: dict) -> int:
    return int(line["taxable_amount_paise"]) + sum(int(line[column]) for column, _name in HEADS)


def on_an_invoice(lines: list[dict], printed: Optional[dict], *, may_differ: bool = False) -> bool:
    """Put the tax an invoice was issued with on its lines, in place: whether it was. For one issued outside this product, and for a draft of one that is
    edited (`may_differ`): lines that no longer come within a rupee of it are other lines, and are left at our own working."""
    said = Printed(**{column: int(value) for column, _name in HEADS if (value := (printed or {}).get(column)) is not None})
    if not said.says_tax:
        return False
    try:
        tax_as_printed(lines, said, paper="the invoice")
    except NotRounding:
        if may_differ:
            return False
        raise
    for line in lines:
        line["line_total_paise"] = line_total(line)
    return True


def tax_as_printed(lines: list[dict], printed: Printed, *, paper: str = "the supplier's bill") -> None:
    """Put the paper's tax on the lines, in place. Each head the paper gives differs from the lines' by less than a rupee, or `NotRounding`."""
    ours = {column: sum(int(ln.get(column) or 0) for ln in lines) for column, _name in HEADS}
    theirs = {column: ours[column] if getattr(printed, column) is None else int(getattr(printed, column)) for column, _name in HEADS}
    if any(abs(theirs[c] - ours[c]) > MOST_PAISE for c in ours):
        raise NotRounding(f"The lines work out to {_heads_in_words(ours)}, and {paper} says {_heads_in_words(theirs)}. A difference of a rupee or more is not "
                          f"rounding: check each line's value and rate, and the State the supply is in.")
    for column, name in HEADS:
        apart = theirs[column] - ours[column]
        if not apart:
            continue
        bearing = [ln for ln in lines if int(ln.get(column) or 0) + min(apart, 0) >= 0 and int(ln.get(column) or 0)]
        if not bearing:
            raise NotRounding(f"No line bears {name}, and {paper} says {rupee_text(theirs[column])} of it. Check each line's rate.")
        line = max(bearing, key=lambda ln: int(ln.get("taxable_amount_paise") or 0))
        line[column] = int(line[column]) + apart


def round_off(before_paise: int, printed: Printed, *, paper: str = "the supplier's bill") -> int:
    """What the paper's total adds to (or takes off) the value and the tax to reach it. Nil where the paper gives no total."""
    if printed.total_paise is None:
        return 0
    apart = int(printed.total_paise) - before_paise
    if abs(apart) > MOST_PAISE:
        raise NotRounding(f"The lines and their tax come to {rupee_text(before_paise)}, and the total on {paper} is {rupee_text(int(printed.total_paise))}. A "
                          f"difference of a rupee or more is not a round-off: check each line's quantity, rate and tax, and that no line is missing.")
    return apart
