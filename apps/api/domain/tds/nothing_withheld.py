"""A supplier the books show nearing, or past, a TDS limit with nothing withheld (POST-A-090, the last part).

WHAT IT CATCHES. A supplier marked TDS-applicable is dealt with on every bill. One that is not marked is never asked about, so rent, a
    professional's fees or a contractor's bills can pass the limit with no tax taken. The payer is then in default (s.201), and 30% of the
    sum is not deductible: s.40(a)(ia) of the 1961 Act, s.35(b)(i) of the 2025 Act (both stored, read 27-12-2026).

HOW A SUM'S SECTION IS READ, and it is a READING and not a classification. The section the CA recorded on the supplier, where there is one.
    Otherwise the NAME of the expense ledger the bill was booked to, because that name is what the client already says the payment is:
    rent (s.194-I), professional, legal, consultancy, audit or technical fees (s.194J), commission or brokerage (s.194H), interest (s.194A),
    and the kinds of "work" s.194C's Explanation names (advertising, broadcasting, carriage of goods or passengers, catering) with
    contract, labour and job-work charges. A name that says two of them, or none, is not tested.

NOTHING HERE HOLDS A LIMIT. Every one comes from `section_rates` for the year the sum was billed in. What this module chooses is only HOW
    NEAR is near (`NEAR_PERCENT`), a heuristic and not law.

WHAT IT DOES NOT DO. It never says tax is due. Whether the payer must deduct at all (an individual or a Hindu undivided family below the
    turnover limits need not), and whether the payment is what its ledger is called, are the CA's to answer, and each finding says so.

Pure: no database and no clock beyond the date passed in.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Optional

from core.brand import PRODUCT_NAME
from domain.money_sentence import rupee_whole_text
from domain.tds import section_rates as sr
from domain.tds.provisions import section_words

KIND = "expense_near_a_tds_limit_with_nothing_withheld"

#: A year's total this share of the limit, or more, is near it. A heuristic, so a CA hears before the next bill and not after.
NEAR_PERCENT = 80

_WORDS: tuple[tuple[str, str], ...] = (
    ("194I", r"\brent(?:s|al|als)?\b"),
    ("194J", r"\b(?:professional|legal|consultan(?:t|ts|cy)|consulting|audit|auditors?|technical|architects?)\b"),
    ("194H", r"\b(?:commission|brokerage)\b"),
    ("194A", r"\binterest\b"),
    ("194C", r"\b(?:contract(?:or|ors)?|labour|labor|job ?-?work|advertis(?:ing|ement|ements)|broadcast(?:ing)?|freight|transport(?:ation)?|"
             r"carriage|cartage|catering)\b"),
)
#: A levy, a provision or a bank's own charge is not a payment to a supplier for what the other word names: "Professional Tax", "Interest
#: on GST", "Bank Commission", "Interest on Bank Loan" (interest paid to a bank bears no deduction, `interest_payee`).
_NOT_A_PAYMENT_OF_THE_KIND = re.compile(r"\b(?:tax|taxes|gst|tds|tcs|bank|provision)\b", re.IGNORECASE)

NOT_CHECKED = (
    "TDS on an expense that names no supplier: a bank entry or a journal booked straight to rent or fees says who was paid only in its "
    "narration, so no one person's year can be added up.",
    "TDS on a bill booked to a ledger whose name does not say what the payment is, such as Office Expenses or Repairs, unless the "
    "supplier's own record names a TDS section.",
)


def section_for_ledger(name: Optional[str]) -> Optional[str]:
    """The section whose payments a ledger's name says it holds, or None where it says none or more than one."""
    text = str(name or "")
    if not text or _NOT_A_PAYMENT_OF_THE_KIND.search(text):
        return None
    said = [section for section, words in _WORDS if re.search(words, text, re.IGNORECASE)]
    return said[0] if len(said) == 1 else None


@dataclass
class PayeeYear:
    """One person's year under one section: what was billed with nothing withheld."""
    payee: str
    vendor_id: str
    section: str
    fy: str
    total_paise: int = 0
    largest_paise: int = 0
    by_month: dict = field(default_factory=dict)
    ledgers: set = field(default_factory=set)
    #: The supplier's own record names the section, so the ledger's name was not needed.
    from_the_record: bool = False
    threshold_class: Optional[str] = None
    #: One purchase for cash from a seller nobody named. It is measured alone, because the year's limit is that person's.
    one_bill: bool = False

    def add(self, paise: int, months: Iterable[tuple[str, int]], ledgers: Iterable[str] = ()) -> None:
        self.total_paise += paise
        self.largest_paise = max(self.largest_paise, paise)
        for key, share in months:
            self.by_month[key] = self.by_month.get(key, 0) + share
        self.ledgers |= set(ledgers)


@dataclass(frozen=True)
class Found:
    section: str
    fy: str
    level: str                       # "over" or "near"
    amount_paise: int
    summary: str
    also_could_be: str


def _limits(section: str, fy: str, threshold_class: Optional[str]) -> tuple[int, Optional[int]]:
    """(the limit for one payment, the limit for the period) this payee is measured against."""
    rule = sr.tds_rates_for(fy).sections[section]
    single, aggregate = rule.single_threshold_paise, rule.aggregate_threshold_paise
    own = (rule.class_thresholds_paise or {}).get(threshold_class or "")
    if own is not None and sr.class_thresholds_in_force(fy):
        return own, (own if aggregate is not None else None)
    return single, aggregate


def _month_words(key: str) -> str:
    return date(int(key[:4]), int(key[5:7]), 1).strftime("%B %Y")


def assess(year: PayeeYear, *, payer_may_be_excused: bool) -> Optional[Found]:
    """The finding for one person's year under one section, or None where it is not near the limit."""
    single, aggregate = _limits(year.section, year.fy, year.threshold_class)
    law = section_words(year.section, event_date=date(int(year.fy[:4]), 4, 1))
    level, amount, measured = "", 0, ""
    if sr.is_monthly(year.section, year.fy):
        key, amount = max(year.by_month.items(), key=lambda kv: (kv[1], kv[0]), default=("", 0))
        if amount > single:
            level, measured = "over", f"{rupee_whole_text(amount)} for {_month_words(key)}, above the limit of {rupee_whole_text(single)} a month"
    elif aggregate is not None and year.total_paise > aggregate:
        level, amount = "over", year.total_paise
        measured = f"{rupee_whole_text(amount)} in FY {year.fy}, above the year's limit of {rupee_whole_text(aggregate)}"
    elif year.largest_paise > single:
        level, amount = "over", year.largest_paise
        measured = (f"one bill of {rupee_whole_text(amount)}, above the limit of {rupee_whole_text(single)} for a single payment" if single
                    else f"{rupee_whole_text(amount)}, which has no limit below which TDS is not due")
    elif aggregate is not None and year.total_paise * 100 >= aggregate * NEAR_PERCENT:
        level, amount = "near", year.total_paise
        measured = f"{rupee_whole_text(amount)} in FY {year.fy}, close to the year's limit of {rupee_whole_text(aggregate)}"
    if not level:
        return None
    where = "the supplier's record names" if year.from_the_record else f"booked to {' and '.join(sorted(year.ledgers))}, which reads as"
    then = ("If TDS applies it is overdue, and 30% of the expense may not be deductible for income tax."
            if level == "over" else "If TDS applies, it is due on the whole amount once the limit is passed.")
    summary = (f"{year.payee}: {measured}, with no TDS deducted ({where} {law}). {then}")
    other = f"It may also be that the payment is not of that kind, or that the tax was deducted and recorded outside {PRODUCT_NAME}."
    if payer_may_be_excused:
        other += (" The client may not have to deduct at all: an individual or a Hindu undivided family whose turnover in the year before was within "
                  "₹1 crore (business) or ₹50 lakh (profession) need not.")
    return Found(year.section, year.fy, level, amount, summary, other)


def years_to_check(as_of: date) -> list[str]:
    """This financial year, and in April the one just ended too: March's tax may still be deposited until 30 April (Rule 30(2)(a); rule
    218(2)(a) of the 2026 Rules), so the answer is still useful."""
    from core.ist_clock import ist_fy_label
    this = ist_fy_label(as_of)
    if as_of.month != 4:
        return [this]
    start = int(this[:4]) - 1
    return [f"{start}-{str(start + 1)[2:]}", this]
