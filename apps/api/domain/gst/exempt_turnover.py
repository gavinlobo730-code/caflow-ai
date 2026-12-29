"""What comes out of the exempt turnover (E) and the total turnover (F) before CGST Rules 42 and 43 divide one by the other (POST-B-111).

THE TEXTS (`docs/compliance/sources/gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt`, with 14/2022 and 38/2023-Central Tax)
    Explanation to 42(1)(i) and 43(1)(g)   "the aggregate value of exempt supplies and the total turnover shall exclude the amount of any duty or tax levied under entry 84
                                           and entry 92A of List I of the Seventh Schedule to the Constitution and entry 51 and 54 of List II of the said Schedule".
    Explanation 1 to rule 43 (both rules)  "the aggregate value of exempt supplies shall exclude" (b) interest or discount on deposits, loans and advances, except for a banking
                                           company or a financial institution; (c) carriage of goods by vessel from a customs station in India to a place outside it, omitted by
                                           38/2023; and (d) duty credit scrips, inserted by 14/2022.
    The first comes out of both figures, the others out of E alone: the words of Explanation 1 do not reach the total turnover.

WHAT THE ENTRIES LEVY (`docs/compliance/sources/gst-acts/constitution-seventh-schedule-entries-84-92A-51-54.txt`): excise duty on petroleum products and tobacco, tax on an
    inter-State sale, excise duty on liquor and narcotics, and tax on the sale of petroleum products and liquor.

WHY THE CA STATES THEM. An invoice in this product does not say that its value carries a State's sales tax or an excise duty, nor that a supply is interest, so nothing here can
    be worked out from the books. A figure nobody stated is left at nil and said.

Pure: no clock, no store.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Mapping, Optional

from domain.money_sentence import rupee_text

DUTY_OR_TAX = "duty_or_tax"


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    #: Whether it comes out of the total turnover as well as the exempt supplies.
    from_total: bool
    #: The tax periods it is offered for, by their first day. 38/2023 came into force on 4 August 2023 and 14/2022 on 5 July 2022, so each of those months is offered.
    first: date = date.min
    last: date = date.max


KINDS: tuple[Kind, ...] = (
    Kind(DUTY_OR_TAX, "Excise duty and sales tax in the value of petroleum, tobacco and liquor, and central sales tax", True),
    Kind("interest_or_discount", "Interest or discount on deposits, loans and advances (not for a bank or a finance company)", False),
    Kind("ocean_freight", "Carriage of goods by ship from India to a place outside India (until 3 August 2023)", False, last=date(2023, 8, 1)),
    Kind("duty_credit_scrips", "Duty credit scrips sold (from 5 July 2022)", False, first=date(2022, 7, 1)),
)


class ExclusionProblem(ValueError):
    """Why the amounts cannot be taken out, in words."""


def kinds_for(period_start: date) -> list[Kind]:
    return [k for k in KINDS if k.first <= period_start <= k.last]


@dataclass(frozen=True)
class Fractions:
    exempt_paise: int
    total_paise: int
    caveats: tuple[str, ...]


def problem_with(amounts: Mapping[str, int], period_start: date, *, exempt_paise: int, total_paise: int) -> Optional[str]:
    offered = {k.key for k in kinds_for(period_start)}
    for key in amounts:
        if key not in offered:
            return "One of these amounts does not apply to this period."
    out_of_e = sum(amounts.values())
    if out_of_e > exempt_paise:
        return (f"These come to {rupee_text(out_of_e)}, more than the period's exempt supplies of {rupee_text(exempt_paise)}. Each is an amount already inside them.")
    if amounts.get(DUTY_OR_TAX, 0) > total_paise:
        return f"The duty and tax come to more than the period's total turnover of {rupee_text(total_paise)}."
    return None


def exclude(*, exempt_paise: int, total_paise: int, amounts: Mapping[str, int], period_start: date) -> Fractions:
    """E and F with what the Explanations take out, and what is said of it."""
    if not amounts:
        if exempt_paise <= 0:
            return Fractions(exempt_paise, total_paise, ())
        names = "; ".join(k.label for k in kinds_for(period_start))
        return Fractions(exempt_paise, total_paise, (
            f"Nothing is recorded as left out of the exempt supplies for this period. If they include any of these, record the amount below: {names}.",))
    problem = problem_with(amounts, period_start, exempt_paise=exempt_paise, total_paise=total_paise)
    if problem:
        raise ExclusionProblem(problem)
    out_of_f = sum(v for k in KINDS if k.from_total for v in [amounts.get(k.key, 0)])
    said = "; ".join(f"{k.label}: {rupee_text(amounts[k.key])}{' (out of the total turnover too)' if k.from_total else ''}" for k in KINDS if amounts.get(k.key))
    return Fractions(exempt_paise - sum(amounts.values()), total_paise - out_of_f, (f"Left out of the exempt supplies, as recorded: {said}.",) if said else ())
