"""The exchange rate at which tax is deducted from a sum payable in a foreign currency (POST-A-859, migration 913; an advance, POST-B-136, 954).

THE LAW, READ
    Rule 26 of the Income-tax Rules 1962 (docs/compliance/sources/income-tax/income-tax-rules-1962-part-4.txt): "For the purpose of deduction of tax at source
    on any income payable in foreign currency, the rate of exchange for the calculation of the value in rupees of such income payable (i) to an assessee
    outside India ... shall be the telegraphic transfer buying rate of such currency as on the date on which the tax is required to be deducted at source".
    Rule 207 of the Income-tax Rules 2026 (income-tax-rules-2026-pages-201-300.txt) says the same for the new Act and adds "but where the telegraphic transfer
    buying rate is not published on such date, the last such published rate". The rate is the State Bank of India's.

WHAT THIS DOES
    A bill carries one rate, chosen for its books. This lets it carry a second, with the day it was published for, used for the tax and for nothing else.
    Blank keeps the bill's own rate, and the answer says that is what was used.

    The supplier is then owed the bill less the tax at THIS rate: tax of Rs 16,600 worked at 83 is 200 dollars, whatever the books say a dollar is. The
    rupees left on the bill are its total less the tax in rupees, so where the two rates differ a small exchange difference stays inside the open bill and
    comes out as realised on its payment, or at the year-end revaluation. It is not posted on the day of the bill.

    A payment made before its bill carries the same two facts: the payment is then the earlier event, so its own day is the day the tax is deducted.

WHAT IT DOES NOT DO
    * Look the rate up. Nobody publishes it to software here: the CA types it from the bank's card.
    * Know the day the tax was REQUIRED to be deducted. It is the earlier of the credit and the payment; a bill's own date is taken as the credit, so a rate
      for a later day is refused and one for an earlier day is accepted and named.
    * The other two limbs of the rule, which concern a unit in an International Financial Services Centre: nothing here records that a client or a supplier
      is one.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

from domain.tds.residency import is_non_resident
from domain.tds.vocabulary import COMMENCEMENT

RATE_NAME = "State Bank of India telegraphic transfer buying rate"


def rule_on(day: date) -> str:
    return "rule 207 of the Income-tax Rules 2026" if day >= COMMENCEMENT else "Rule 26 of the Income-tax Rules 1962"


def day_words(day: str) -> str:
    return date.fromisoformat(day[:10]).strftime("%d %B %Y").lstrip("0")


def _rate(value) -> Optional[Decimal]:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None     # not a number: `problem` says so in a sentence, and it asks this first


def problem(*, rate, rate_date: Optional[str], bill_date: str, is_foreign: bool, vendor: dict, noun: str = "bill") -> Optional[str]:
    """Why a bill, or a payment made before its bill (`noun`), cannot carry this rate for its tax, in a sentence; None where it can, or carries none.
    `bill_date` is the document's own day."""
    if rate in (None, "") and not rate_date:
        return None
    if not is_foreign:
        return f"An exchange rate for the TDS is recorded only on a {noun} in a foreign currency. This one is in rupees, so leave it out."
    if not vendor.get("tds_applicable"):
        return "TDS does not apply to this supplier, so leave the exchange rate for the TDS out."
    if not is_non_resident(vendor.get("residential_status")):
        return (f"The {RATE_NAME} is the law's rate for income payable outside India ({rule_on(date.fromisoformat(bill_date[:10]))}). This supplier is "
                f"recorded as resident in India, so its TDS is worked at the {noun}'s own rate: leave the second rate out.")
    value = _rate(rate)
    if value is None or value <= 0:
        return f"Give the {RATE_NAME} as a number more than nil, or leave both boxes blank."
    if not rate_date:
        return f"Say the day the {RATE_NAME} is for."
    if rate_date[:10] > bill_date[:10]:
        return (f"The exchange rate for the TDS is for {day_words(rate_date)} and the {noun} is dated {day_words(bill_date)}. The tax is deducted when the sum is "
                f"credited or paid, whichever is earlier, so the rate cannot be of a day after the {noun}.")
    return None


def said(*, rate, rate_date: Optional[str], bill_date: str, is_foreign: bool, vendor: dict, bill_rate, noun: str = "bill") -> Optional[str]:
    """What the screen says about the rate the tax was worked at. None on a rupee document, and where the supplier is not outside India."""
    if not is_foreign or not vendor.get("tds_applicable") or not is_non_resident(vendor.get("residential_status")):
        return None
    rule = rule_on(date.fromisoformat(bill_date[:10]))
    if rate in (None, ""):
        return (f"The tax is worked at this {noun}'s own exchange rate, {_plain(bill_rate)}. For income payable outside India the law names the {RATE_NAME} on the "
                f"day the tax is required to be deducted ({rule}). Record that rate if it is not the {noun}'s.")
    of = str(rate_date or bill_date)[:10]
    out = f"The tax is worked at {_plain(rate)}, the {RATE_NAME} recorded for {day_words(of)} ({rule})."
    if of == bill_date[:10]:
        return out
    if rule.startswith("rule 207"):
        return out + " Where none is published on the day the tax is deducted, the rule takes the last one published: check that this is it."
    return out + " Rule 26 names the rate of the very day the tax is required to be deducted: check that this is that day."


def _plain(rate) -> str:
    text = format(_rate(rate) or Decimal(0), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text
