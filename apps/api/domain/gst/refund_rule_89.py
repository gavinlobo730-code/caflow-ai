"""CGST Rule 89(4) and 89(5): the most credit that can come back to an exporter, or to a client whose inputs are taxed above its outputs (POST-C-039, POST-A-918).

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
  * from 1 April 2027 a sixtieth a month of the credit on capital goods availed from that day joins Net ITC, for sixty months (sub-rule (4)(G)).

WHICH RULE A CLAIM FOR EARLIER MONTHS IS UNDER (POST-A-918). The new sub-rule (5) says that services count where their credit "has been availed on or
after the 1st day of November, 2026". Those words have work to do only in a claim that takes in earlier months, so a claim applied for from that day is
worked under the new sub-rule whatever months it covers: the credit on earlier services stays out, and the whole tax comes off. The notification does not
say it in so many words, so the older formula's figure (`inverted_before_the_change`) is given beside it for the CA.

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
#: Sub-rule (4)(G): "1/60 * eligible ITC availed on capital goods * number of months", out of sixty from the month it was availed in.
MONTHS_OF_A_CAPITAL_GOOD = 60
#: Notification 14/2022-Central Tax: the day the older inverted formula took the shape `inverted_before_the_change` works.
OLDER_FORMULA_FROM = date(2022, 7, 5)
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


def net_itc(credit_after_reversals: Mapping[str, int], on_capital_goods: Mapping[str, int], on_services: Optional[Mapping[str, int]] = None) -> dict[str, int]:
    """The credit of a period on inputs and input services, by head: Table 4(C) of its returns less the credit on capital goods, and less the credit on
    the services an inverted claim leaves out (`on_services`: those availed before 1 November 2026)."""
    out = {}
    for head in HEADS:
        left = max(int(credit_after_reversals.get(head) or 0), 0)
        for amount, words in ((int(on_capital_goods.get(head) or 0), "capital goods"), (int((on_services or {}).get(head) or 0), "services")):
            if amount < 0:
                raise RefundRefused(f"The credit on {words} cannot be less than nothing.")
            if amount > left:
                raise RefundRefused(f"The {head.upper()} on {words} is more than the {head.upper()} credit of the period's returns, so one of the two is not right.")
            left -= amount
        out[head] = left
    return out


def _month_number(month: str) -> int:
    return int(month[:4]) * 12 + int(month[5:7]) - 1


def first_month_of_capital_goods(last_month: str) -> Optional[str]:
    """The earliest month ("YYYY-MM") whose credit on capital goods can count in a claim that ends in `last_month`: not earlier than fifty-nine months
    before it, and not before April 2027. None where the claim ends before that."""
    from_change = CAPITAL_GOODS_JOIN_ON.year * 12 + CAPITAL_GOODS_JOIN_ON.month - 1
    last = _month_number(last_month)
    first = max(from_change, last - (MONTHS_OF_A_CAPITAL_GOOD - 1))
    return f"{first // 12:04d}-{first % 12 + 1:02d}" if first <= last else None


def capital_goods_share(availed: Mapping[str, Mapping[str, int]], first_month: str, last_month: str) -> dict[str, int]:
    """Sub-rule (4)(G): a sixtieth of the credit availed on capital goods for each month of the claim that falls in the sixty months from the one it was
    availed in. `availed` is the credit by month of availing. Statement 10 of FORM GST RFD-01 has no column for cess, so none is counted.

    The clause also takes off the credit reversed on those goods. It is not taken off here: a reversal is already in Table 4(B), so 4(C) is less by it."""
    out, first, last = dict.fromkeys(HEADS, 0), _month_number(first_month), _month_number(last_month)
    earliest = first_month_of_capital_goods(last_month)
    for month, credit in availed.items():
        if earliest is None or not earliest <= month <= last_month:
            continue
        begun = _month_number(month)
        months = min(last, begun + MONTHS_OF_A_CAPITAL_GOOD - 1) - max(first, begun) + 1
        for head in ("igst", "cgst", "sgst"):
            out[head] += int(credit.get(head) or 0) * max(months, 0)
    return {head: total // MONTHS_OF_A_CAPITAL_GOOD for head, total in out.items()}


def with_capital_goods(credit: Mapping[str, int], share: Mapping[str, int], ceiling: Optional[Mapping[str, int]] = None) -> tuple[dict[str, int], bool]:
    """(Net ITC with the capital goods' share in it, whether the ceiling cut it). The form's annexure keeps the net credit of a zero-rated claim within Table
    4(C) of the returns (`ceiling`); it says nothing of the kind for an inverted one."""
    out = {h: int(credit.get(h) or 0) + int(share.get(h) or 0) for h in HEADS}
    if ceiling is None:
        return out, False
    held = {h: min(v, max(int(ceiling.get(h) or 0), 0)) for h, v in out.items()}
    return held, held != out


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


def inverted_before_the_change(turnover: Turnover, on_inputs_paise: int, on_inputs_and_services_paise: int, tax_payable_paise: int) -> int:
    """Rule 89(5) as it stood from 5 July 2022 to 31 October 2026 (Notification 14/2022-Central Tax): the share of the credit on inputs alone, less the tax
    payable taken only in the proportion that credit bears to the credit on inputs and services together. What comes off is rounded up."""
    _check(turnover)
    if on_inputs_and_services_paise <= 0:
        return 0
    off = -(-tax_payable_paise * on_inputs_paise // on_inputs_and_services_paise)
    return max(0, _share(turnover, on_inputs_paise) - off)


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
