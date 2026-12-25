"""What a firm may deduct of the salary and interest it pays its own partners: section 40(b) of the Income-tax Act 1961 and section 35(e)
of the 2025 Act (POST-A-863).

Both texts are stored under docs/compliance/sources/income-tax/. They say the same four things:

  * remuneration to a partner who is not a WORKING partner is not deductible at all (s.40(b)(i));
  * neither remuneration nor interest is, unless the partnership deed in force for the period authorises it ((ii) and (iii));
  * interest above 12 per cent simple interest a year is not (iv);
  * remuneration to all the working partners together is not, above a limit worked on the book profit (v).

THE BOOK PROFIT IS ASKED FOR AND NEVER WORKED OUT HERE. It is the net profit in the profit and loss account, computed under Chapter IV-D,
with the partners' remuneration added back (Explanation 3; s.35(e)(v)(A)). What that is for a firm whose income is a presumptive figure
is not said by either Act, so the CA states it. Whether the deed authorises the payment is the CA's to confirm too: no deed is held.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from domain.money_sentence import rupee_text
from domain.money_text import percent_text

LAKH_PAISE = 1_00_000_00

#: Simple interest a year, s.40(b)(iv) and s.35(e)(iv).
INTEREST_CEILING_BPS = 1200

#: s.40(b)(v)(a): the first slab of book profit, and the least the limit can be on it (which is also the limit in case of a loss). The
#: Finance (No. 2) Act 2024, s.14 substituted both with effect from 1-4-2025, the assessment year of FY 2024-25; s.35(e)(iii) keeps them.
FIRST_SLAB_FROM_FY_2024_25 = (6 * LAKH_PAISE, 3 * LAKH_PAISE)
FIRST_SLAB_BEFORE = (3 * LAKH_PAISE, LAKH_PAISE * 3 // 2)
FIRST_SLAB_PERCENT, BALANCE_PERCENT = 90, 60


@dataclass(frozen=True)
class PartnerPayment:
    """One partner's year, as the deed authorises it."""
    remuneration_paise: int = 0
    is_working_partner: bool = True
    interest_paise: int = 0
    #: The simple rate a year the deed pays, in basis points. None = not said, and then no interest is deducted.
    interest_rate_bps: Optional[int] = None


@dataclass(frozen=True)
class PartnerDeduction:
    remuneration_paise: int
    interest_paise: int
    workings: tuple[str, ...]
    #: What was left out and why, or what is still to be confirmed.
    notes: tuple[str, ...]

    @property
    def total_paise(self) -> int:
        return self.remuneration_paise + self.interest_paise


def _first_slab(fy: str) -> tuple[int, int]:
    return FIRST_SLAB_FROM_FY_2024_25 if fy >= "2024-25" else FIRST_SLAB_BEFORE


def remuneration_limit_paise(book_profit_paise: int, fy: str) -> int:
    """The most a firm may deduct as remuneration to all its working partners together. Rounded down to the paisa, never up."""
    slab, least = _first_slab(fy)
    if book_profit_paise <= 0:
        return least
    on_first = max(least, min(book_profit_paise, slab) * FIRST_SLAB_PERCENT // 100)
    return on_first + max(0, book_profit_paise - slab) * BALANCE_PERCENT // 100


def deductible(partners: Sequence[PartnerPayment], *, book_profit_paise: Optional[int], fy: str) -> PartnerDeduction:
    """What comes off the firm's income for its partners, with the working and what was not taken."""
    under_2025 = fy >= "2026-27"
    section = "section 35(e) of the Income-tax Act 2025" if under_2025 else "section 40(b)"
    workings: list[str] = []
    notes: list[str] = []

    interest = 0
    for i, p in enumerate(partners, start=1):
        if p.interest_paise <= 0:
            continue
        if p.interest_rate_bps is None:
            notes.append(f"Partner {i}: the rate of interest was not entered, so {rupee_text(p.interest_paise)} of interest is not "
                         f"taken off. {section[0].upper()}{section[1:]} allows simple interest up to 12% a year.")
            continue
        allowed = (p.interest_paise if p.interest_rate_bps <= INTEREST_CEILING_BPS
                   else p.interest_paise * INTEREST_CEILING_BPS // p.interest_rate_bps)
        interest += allowed
        if allowed < p.interest_paise:
            workings.append(f"Partner {i}: interest of {rupee_text(p.interest_paise)} at {percent_text(p.interest_rate_bps)} is limited to "
                            f"12% simple interest a year, {rupee_text(allowed)}.")
        else:
            workings.append(f"Partner {i}: interest of {rupee_text(allowed)} at {percent_text(p.interest_rate_bps)}.")

    paid = sum(p.remuneration_paise for p in partners if p.is_working_partner)
    not_working = sum(p.remuneration_paise for p in partners if not p.is_working_partner)
    if not_working:
        notes.append(f"{rupee_text(not_working)} paid to a partner who is not a working partner is not taken off: {section} does not "
                     "allow it.")
    remuneration = 0
    if paid and book_profit_paise is None:
        notes.append(f"{rupee_text(paid)} paid to the working partners is not taken off, because its limit is worked on the book profit "
                     "and none was entered.")
    elif paid:
        assert book_profit_paise is not None
        limit = remuneration_limit_paise(book_profit_paise, fy)
        remuneration = min(paid, limit)
        workings.append(f"Remuneration to the working partners: {rupee_text(paid)} paid, and the limit on a book profit of "
                        f"{rupee_text(book_profit_paise)} is {rupee_text(limit)}, so {rupee_text(remuneration)}.")
    if remuneration or interest:
        notes.append("Confirm that the partnership deed in force for the period authorises each of these payments: without that "
                     f"{section} allows none of them.")
    return PartnerDeduction(remuneration_paise=remuneration, interest_paise=interest, workings=tuple(workings), notes=tuple(notes))
