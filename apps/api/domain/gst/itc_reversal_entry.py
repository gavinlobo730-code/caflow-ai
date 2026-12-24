"""A reversal of input tax credit, prepared as one journal for the CA to check and post (POST-B-101, the owner's decision of 30-11-2026).

THE FOUR GROUNDS are the ones this product works a figure out for: CGST Rule 37 (the supplier unpaid for 180 days), Rule 37A (the supplier
did not file GSTR-3B), Rule 42 (common credit on inputs and input services) and Rule 43 (common credit on capital goods). Every other
ground stays what it was: a journal the CA writes and registers.

WHAT IS DECIDED HERE
  * the credit side is never chosen: it is the client's own input-tax ledgers, one head at a time, and the compensation cess's own;
  * THE DEBIT IS THE CA'S. No text read here says which ledger carries a credit that is out of the return. A Rule 37 or 37A reversal comes
    back when the supplier is paid or files, so many keep it in an asset ledger; a Rule 42 or 43 reversal does not come back, so it is a
    cost. The screen says so and the CA picks;
  * INTEREST IS NOT IN IT. Section 50 interest is paid in cash and is no part of the credit given back;
  * the entry is dated inside the month of the return that declares it, so the books and the return carry it in the same period.

Pure: no clock, no database.
"""
from __future__ import annotations

import calendar
from datetime import date
from typing import Mapping, Optional

from domain.day_text import day_text
from domain.money_sentence import rupee_text

HEADS = ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise")

RULE_37, RULE_37A, RULE_42, RULE_43 = "rule_37", "rule_37a", "rule_42", "rule_43"

GROUNDS: Mapping[str, str] = {
    RULE_37: "CGST Rule 37: the supplier was not paid within 180 days of the invoice",
    RULE_37A: "CGST Rule 37A: the supplier did not file GSTR-3B",
    RULE_42: "CGST Rule 42: common credit on inputs and input services",
    RULE_43: "CGST Rule 43: common credit on capital goods",
}

#: Which of them come back (migration 362's own split, `itc_register_service.RECLAIMABLE_REASONS`).
COMES_BACK = frozenset({RULE_37, RULE_37A})

DEBIT_HINT_COMES_BACK = (
    "This credit can be taken again later, so many keep it in an asset ledger until it is (for example \"ITC reversed, to be reclaimed\"). "
    "No rule read here fixes the ledger: the choice is yours.")
DEBIT_HINT_PERMANENT = (
    "This credit does not come back, so it becomes a cost: usually the ledger that carries the purchase, or the asset it relates to. "
    "No rule read here fixes the ledger: the choice is yours.")
INTEREST_IS_SEPARATE = (
    "Interest under section 50, where it is due, is not in this entry. It is paid in cash and is recorded when it is paid.")


class ReversalEntryProblem(ValueError):
    """Why a reversal cannot be posted as asked, in words for the person who asked."""


def month_of(period: str) -> tuple[date, date]:
    """The first and last day of an MMYYYY return period."""
    month, year = int(period[:2]), int(period[2:])
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def default_date(period: str, today: date) -> date:
    """The period's last day, or today while the month is still running; the first of the month where it has not begun."""
    first, last = month_of(period)
    return max(first, min(last, today))


def date_problem(entry_date: date, period: str) -> Optional[str]:
    first, last = month_of(period)
    if first <= entry_date <= last:
        return None
    return (f"The entry is declared in the return for {period[:2]}/{period[2:]}, so it is dated in that month: from "
            f"{day_text(first)} to {day_text(last)}.")


def amounts_of(source: Mapping) -> dict[str, int]:
    return {h: int(source.get(h) or 0) for h in HEADS}


def over_the_limit(asked: Mapping[str, int], limit: Mapping[str, int], *, what: str) -> Optional[str]:
    """Which heads ask for more than there is, or None."""
    over = [f"{h.removesuffix('_paise').upper()} {rupee_text(asked[h])} against {rupee_text(max(0, limit[h]))}" for h in HEADS
            if asked[h] > max(0, limit[h])]
    return f"This gives back more than {what}: " + ", ".join(over) + "." if over else None


def narration(ground: str, period: str, label: str = "") -> str:
    about = f", {label}" if label else ""
    return f"Input tax credit reversed under {GROUNDS[ground].split(':')[0]}{about}, declared in GSTR-3B for {period[:2]}/{period[2:]}"


def debit_hint(ground: str) -> str:
    return DEBIT_HINT_COMES_BACK if ground in COMES_BACK else DEBIT_HINT_PERMANENT


def table_of(ground: str) -> str:
    return "4(B)(2)" if ground in COMES_BACK else "4(B)(1)"
