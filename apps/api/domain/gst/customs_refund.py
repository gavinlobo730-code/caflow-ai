"""A REFUND OF CUSTOMS DUTY (POST-B-198): section 27 of the Customs Act 1962, claimed, decided and received.

TIME. The claim is made before the expiry of one year from the day the duty or interest was paid (s.27(1)). Three starting days differ (s.27(1B)): a special
exemption order under s.25(2), a judgment or order that makes the duty refundable, and a provisional assessment made final. There is no limit where the duty was
paid under protest. An entry revised under s.18A, or a document amended under s.149, is counted from the payment (Explanation 2, Finance Act 2025 s.94).

WHO GETS THE MONEY. A person who paid duty is taken to have passed it on to the buyer unless the contrary is proved (s.28D), and a refund of duty that was
passed on goes to the Consumer Welfare Fund and not to the importer (s.27(2)). A claim of less than a hundred rupees is not paid.

WHAT CANNOT BE CLAIMED HERE. The integrated tax and cess taken as credit: the client already has that money in its electronic credit ledger. What is
claimed is the duty that became cost, and interest paid on it.

INTEREST. If the refund is not made within three months of the application, interest runs from the day after those three months (s.27A). Notification
75/2003-Customs (N.T.) fixed six per cent. a year; no later change has been looked for, so the rate is named and the sum is typed.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Any, Optional

from core.ist_clock import ist_today
from domain.day_text import day_text
from domain.money_sentence import rupee_text

SMALLEST_PAISE = 100_00


class Basis:
    """Why the duty is refundable, as far as it moves the day the year is counted from."""

    def __init__(self, key: str, label: str, day_label: Optional[str], law: str):
        self.key, self.label, self.day_label, self.law = key, label, day_label, law


#: `day_label` is the day the person states; None means the year runs from the payment, which is on the record already.
BASES: dict[str, Basis] = {b.key: b for b in (
    Basis("payment", "Duty paid in excess, or a revised or amended entry", None, "s.27(1) with its Explanation 2"),
    Basis("under_protest", "Paid under protest", None, "the second proviso to s.27(1)"),
    Basis("exemption_order", "A special exemption order under s.25(2)", "Date of the order", "s.27(1B)(a)"),
    Basis("appeal", "An appeal, judgment or order", "Date of the judgment or order", "s.27(1B)(b)"),
    Basis("provisional", "A provisional assessment made final", "Date the duty was adjusted", "s.27(1B)(c)"),
)}

INTEREST_AFTER = (
    "Interest runs from the day after three months from the date the application was received (Customs Act s.27A). Notification 75/2003-Customs (N.T.) fixed it at "
    "six per cent. a year; check that rate is still the one in force, and enter what Customs paid."
)
PASSED_ON = (
    "Whoever paid the duty is taken to have passed it on to the buyer unless the contrary is proved (Customs Act s.28D). A refund of duty that was passed on is "
    "credited to the Fund and not paid to the importer (s.27(2))."
)
STOCK_NOTE = (
    "If this duty was put into the cost of goods still in stock, the refund lowers what they cost (AS-2 paragraph 6). The stock itself is not changed here: adjust "
    "it for the goods still held."
)


def _plus_months(day: date, months: int) -> date:
    at = day.year * 12 + day.month - 1 + months
    year, month = at // 12, at % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def counted_from(basis: str, *, paid_on: Optional[date], stated: Optional[date]) -> Optional[date]:
    b = BASES[basis]
    return stated if b.day_label else paid_on


def apply_before(basis: str, *, paid_on: Optional[date], stated: Optional[date]) -> Optional[date]:
    """The day the year has run out: the application is made BEFORE it. None where there is no limit, or the day it runs from is not known."""
    start = counted_from(basis, paid_on=paid_on, stated=stated)
    return None if basis == "under_protest" or start is None else _plus_months(start, 12)


def interest_from(applied_on: date) -> date:
    """s.27A: the date immediately after the expiry of three months from the receipt of the application."""
    return _plus_months(applied_on, 3) + timedelta(days=1)


def refundable_paise(*, duty_paise: int, interest_paid_paise: int, already_claimed_paise: int) -> int:
    return max(0, duty_paise + interest_paid_paise - already_claimed_paise)


def claim_problems(*, amount_paise: int, applied_on: date, basis: str, stated: Optional[date], paid_on: Optional[date], refundable: int,
                   today: Optional[date] = None) -> list[str]:
    """What stops a claim being recorded. A claim made after its year is NOT refused: it was made, and the note says the year had run."""
    if basis not in BASES:
        return ["Say why the duty is refundable."]
    out: list[str] = []
    if paid_on is None:
        out.append("The duty on this Bill of Entry is not recorded as paid, so there is nothing to refund yet.")
    elif applied_on < paid_on:
        out.append("A refund cannot have been applied for before the duty was paid.")
    if applied_on > (today or ist_today()):
        out.append("The day of the application cannot be in the future.")
    if amount_paise < SMALLEST_PAISE:
        out.append("A refund of less than ₹100 is not paid (third proviso to Customs Act s.27(1)).")
    elif amount_paise > refundable:
        out.append(f"The claim is {rupee_text(amount_paise)} and at most {rupee_text(refundable)} of duty and interest is left to claim. The tax taken as credit is not claimed here.")
    label = BASES[basis].day_label
    if label and stated is None:
        out.append(f"Enter the {label[0].lower()}{label[1:]}. The year runs from it ({BASES[basis].law}).")
    return out


def notes(*, basis: str, applied_on: date, paid_on: Optional[date], stated: Optional[date], passed_on: Optional[bool]) -> list[str]:
    """What the CA should know about a claim that was kept."""
    out: list[str] = []
    before = apply_before(basis, paid_on=paid_on, stated=stated)
    if basis == "under_protest":
        out.append("There is no time limit: the duty was paid under protest (second proviso to Customs Act s.27(1)).")
    elif before and applied_on >= before:
        out.append(f"The year for this claim ran out before {day_text(before)}, and it was made on {day_text(applied_on)} (Customs Act s.27(1)).")
    if passed_on is None:
        out.append(f"It is not recorded whether the duty was passed on to buyers. {PASSED_ON}")
    elif passed_on:
        out.append(PASSED_ON)
    return out


def outcome_problems(claim: dict[str, Any], *, decided_on: date, received_on: Optional[date], received_paise: int, to_the_fund_paise: int, interest_paise: int,
                     received_in_account_id: Optional[str], credit_account_id: Optional[str], interest_account_id: Optional[str], today: Optional[date] = None) -> list[str]:
    """What stops the end of a claim being recorded: money received, sent to the Fund, or refused in full (all three nil)."""
    if claim.get("decided_on"):
        return [f"The outcome of this claim is already recorded, on {day_text(claim['decided_on'])}."]
    out: list[str] = []
    applied, now = date.fromisoformat(str(claim.get("applied_on"))[:10]), today or ist_today()
    if not applied <= decided_on <= now:
        out.append("The day Customs decided is on or after the day of the claim, and not in the future.")
    if received_paise + to_the_fund_paise > int(claim.get("amount_paise") or 0):
        out.append("More has been entered as refunded than was claimed.")
    if (received_paise or interest_paise) and received_on is None:
        out.append("Enter the day the money was received.")
    if interest_paise and not received_paise:
        out.append("Interest is paid on a refund that was paid. Enter the refund as well.")
    if received_on and received_on < applied:
        out.append("The refund cannot have been received before it was applied for.")
    if received_on and received_on > now:
        out.append("The day the money was received cannot be in the future.")
    if received_paise and not (received_in_account_id and credit_account_id):
        out.append("Say which account the money came into, and which account the duty is taken back out of.")
    if interest_paise and not interest_account_id:
        out.append("Say which income account the interest belongs to.")
    return out
