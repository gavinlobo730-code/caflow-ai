"""CGST Rule 89(4) and 89(5): the most credit that can come back to an exporter, or to a client whose inputs are taxed above its outputs (POST-C-039).

WHAT THE LAW GIVES (CGST Act s.54(3)). Unused input tax credit is refunded in two cases only: zero-rated supplies made without paying tax, and credit
that has built up because the inputs bear a higher rate than the outputs. How much is a formula:

  * Rule 89(4), zero-rated:  (turnover of zero-rated goods + of zero-rated services) x Net ITC / Adjusted Total Turnover.
  * Rule 89(5), inverted:    (turnover of the inverted supplies x Net ITC / Adjusted Total Turnover) less the tax payable on those supplies.

THE TEXT READ. Rule 89 as consolidated on 31-07-2026 (the Maharashtra twin, word for word the central rule, with every amendment's date in its notes),
the central rule as consolidated to 26-12-2022, and Notification 05/2026-Central Tax, paragraph 19, with the statements and instructions it put into
FORM GST RFD-01. That notification changes the arithmetic on three days, and each is held here:

  * from 1 November 2026 a zero-rated supply of GOODS is no longer limited to 1.5 times the domestic value of like goods (sub-rule (4)(C));
  * from 1 November 2026 the inverted formula takes off the WHOLE tax payable, and its Net ITC takes in input services whose credit was availed from
    that day (sub-rule (5)); before, services were outside it and the tax was taken off in the proportion of goods to all credit;
  * from 1 April 2027 a part of the credit on capital goods joins Net ITC. It is not worked out here: a period that reaches it is refused in words.

WHAT IS NOT DECIDED HERE. Which supplies are zero-rated, which are inverted, and what the credit was for, come from the caller. Money is integer paise; the
refund is the MOST that is admissible (89(4)(A)), so every division is rounded down.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Mapping, Optional

HEADS = ("igst", "cgst", "sgst", "cess")
#: Notification 05/2026-Central Tax, rule 1(2) and paragraphs 19(v)(b) and 19(vi).
CHANGED_ON = date(2026, 11, 1)
#: The same notification, paragraphs 19(v)(a), (c), (d) and (e), and 19(vi)'s first Explanation read with them.
CAPITAL_GOODS_JOIN_ON = date(2027, 4, 1)
#: s.54(14): no refund is paid of less than this.
LEAST_PAID_PAISE = 1_000_00


class RefundRefused(Exception):
    """The working cannot be made, and why, in words for the CA."""


@dataclass(frozen=True)
class Turnover:
    """One relevant period's turnover, as Statement 1 and Statement 3A of FORM GST RFD-01 lay it out."""
    #: The supplies the claim is for, goods and services apart.
    claimed_goods_paise: int
    claimed_services_paise: int
    #: Column 3a: taxable supplies of goods and services that are not zero-rated. Exempt supplies are outside it (89(4)(E)).
    other_supplies_paise: int
    #: Column 3b: every zero-rated supply of goods, with or without payment of tax.
    zero_rated_goods_paise: int
    #: Column 3c: zero-rated services as sub-rule (4)(D) measures them.
    zero_rated_services_paise: int

    @property
    def adjusted_total_paise(self) -> int:
        return self.other_supplies_paise + self.zero_rated_goods_paise + self.zero_rated_services_paise


@dataclass(frozen=True)
class Refund:
    #: By head for a zero-rated claim; empty for an inverted one, whose tax payable comes off the total.
    by_head: Mapping[str, int]
    total_paise: int
    net_itc: Mapping[str, int]
    net_itc_total_paise: int
    tax_payable_paise: Optional[int] = None
    #: What the formula gives before the tax payable comes off, for an inverted claim.
    before_tax_payable_paise: Optional[int] = None


def refuse_a_period(start: date, end: date, *, inverted: bool) -> Optional[str]:
    """Why this period cannot be worked out here, in words, or None."""
    if end >= CAPITAL_GOODS_JOIN_ON:
        return ("From 1 April 2027 a part of the credit on capital goods also counts (Notification 05/2026-Central Tax). That part is not worked out here "
                "yet, so a period that runs past 31 March 2027 is not either.")
    if inverted and start < CHANGED_ON:
        return ("Before 1 November 2026 an inverted-duty claim leaves out the credit on services, and the books do not keep the credit on goods and on "
                "services apart. Choose months from November 2026, or work an earlier claim by hand.")
    return None


def net_itc(credit_after_reversals: Mapping[str, int], on_capital_goods: Mapping[str, int]) -> dict[str, int]:
    """Net ITC of a period, by head: the credit on inputs and input services. Table 4(C) of the period's returns is its ceiling (the form's own
    instruction to Statement 3A), so the credit on capital goods comes off 4(C) and nothing is added to it."""
    out = {}
    for head in HEADS:
        credit, capital = int(credit_after_reversals.get(head) or 0), int(on_capital_goods.get(head) or 0)
        if capital < 0:
            raise RefundRefused("The credit on capital goods cannot be less than nothing.")
        if capital > max(credit, 0):
            raise RefundRefused(f"The {head.upper()} on capital goods is more than the {head.upper()} credit of the period's returns, so one of the two is not right.")
        out[head] = max(credit, 0) - capital
    return out


def _share(turnover: Turnover, credit: int) -> int:
    return (turnover.claimed_goods_paise + turnover.claimed_services_paise) * credit // turnover.adjusted_total_paise


def _check(turnover: Turnover) -> None:
    if turnover.adjusted_total_paise <= 0:
        raise RefundRefused("The period has no turnover to divide by, so there is no refund to work out.")
    if min(turnover.claimed_goods_paise, turnover.claimed_services_paise) < 0:
        raise RefundRefused("The supplies claimed for come to less than nothing in this period: its credit notes are more than its invoices.")
    if turnover.claimed_goods_paise + turnover.claimed_services_paise == 0:
        raise RefundRefused("The books hold no supply of the kind this claim is for in these months.")


def zero_rated(turnover: Turnover, credit: Mapping[str, int]) -> Refund:
    """Rule 89(4), head by head as Statement 3A asks for it."""
    _check(turnover)
    by_head = {h: _share(turnover, int(credit.get(h) or 0)) for h in HEADS}
    return Refund(by_head=by_head, total_paise=sum(by_head.values()), net_itc=dict(credit), net_itc_total_paise=sum(int(credit.get(h) or 0) for h in HEADS))


def inverted(turnover: Turnover, credit: Mapping[str, int], tax_payable_paise: int) -> Refund:
    """Rule 89(5) as substituted from 1 November 2026: the share of all the credit, less the whole tax payable on the inverted supplies. A claim that comes to
    less than nothing is nil: the tax on the supplies already uses the credit up. Compensation cess is the caller's to leave out: its credit pays cess and
    nothing else, so adding it in would let it cover the other taxes."""
    _check(turnover)
    total = sum(int(credit.get(h) or 0) for h in HEADS)
    share = _share(turnover, total)
    return Refund(by_head={}, total_paise=max(0, share - tax_payable_paise), net_itc=dict(credit), net_itc_total_paise=total,
                  tax_payable_paise=tax_payable_paise, before_tax_payable_paise=share)


def services_turnover(payments: "list[tuple[str, str, int]]", start: str, end: str) -> int:
    """Rule 89(4)(D): zero-rated services count when they are BOTH done and paid for.

    The clause adds the payments received in the period and those received earlier for services completed in it, and takes off what was received in the period for
    services not yet completed. For one payment against one invoice that is a single question: is the later of the two days inside the period? `payments` is
    (day received, day of the invoice, paise); the invoice's day stands for the day the service was completed, which the working says."""
    return sum(paise for received, invoiced, paise in payments if start <= max(received, invoiced) <= end)


def two_years_after(day: date) -> date:
    """s.54(1): an application is made before the expiry of two years from the relevant date."""
    try:
        return day.replace(year=day.year + 2)
    except ValueError:          # 29 February
        return date(day.year + 2, 2, 28)
