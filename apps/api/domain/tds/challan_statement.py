"""Tax a payer deducts and pays with a statement of its own: property, rent, a large contract and a virtual digital asset (POST-A-592).

FOUR FORMS OF THE 1961 ACT, ONE OF THE 2025 ACT. A buyer of land or a building (section 194-IA, Form 26QB), an individual or a HUF paying rent (194-IB, Form 26QC) or a
contractor, broker or professional (194M, Form 26QD), and one paying for a virtual digital asset (194S, Form 26QE) deducts with no TAN and files a challan-cum-statement, not the
quarterly statement. From 1 April 2026 the four are Schedules A to D of Form No. 141, and from 1 October 2026 Schedule E takes an individual's or a HUF's purchase of property
from a non-resident (rules 218(3) and 219(5)). WHICH ACT: "where the event of credit or payment occurred on or before 31st March, 2026, these Forms under the old Act continue
to apply" (the Department's questions on TDS compliance, Q9), so the day of the event is asked and not the day of filing.

THE TEXTS, read 29-12-2026 in docs/compliance/sources/income-tax: sections 194-IA, 194-IB, 194M, 194S and 206AA (ita-1961-pages-0701-0800.txt), the Finance Act 2022
ss.57, 58, 60 and 62; sections 393(1) [Table: Sl. Nos. 2(i), 3(i), 6(ii), 8(vi)], 393(2) [Sl. No. 17], 393(4) [Sl. No. 12], 397 and 402(37) of the 2025 Act; Form No. 141.
THE PRINTED FORMS 26QB TO 26QE HAVE NOT BEEN READ, so for an event before 1 April 2026 the figures and the days are given and no box is named.

PAYMENTS FROM 1 APRIL 2022 ONLY. The stamp duty value entered section 194-IA that day and section 206AB left 194-IA, 194-IB and 194M that day; an older one is refused in words.

WHAT THE TEXT LEAVES OPEN IS ASKED. Section 194-IA takes one per cent. "of such sum or the stamp duty value of such property, whichever is higher" at the time of EACH
credit or payment, and does not say how a stamp value higher than the price falls across instalments. Both ways are worked and the CA picks one.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here files or pays: the payer does both on the income-tax portal.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping, Optional, Sequence

from core.ist_clock import ist_fy_label
from domain import compliance_engine as ce
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.money_text import percent_text
from domain.tds import interest as late
from domain.tds.lower_deduction import reaches
from domain.tds.property_from_non_resident import IN_FORCE_FROM as NON_RESIDENT_FROM
from domain.tds.property_from_non_resident import is_payer as is_a_person_or_huf
from domain.tds.vocabulary import ACT_2025, act_for_date

PROPERTY, RENT, CONTRACT, ASSET, PROPERTY_NON_RESIDENT = "property", "rent", "contract", "virtual_asset", "property_non_resident"

BEGINS = date(2022, 4, 1)
#: Section 194S was inserted "with effect from the 1st day of July, 2022" (Finance Act 2022 s.60).
ASSET_BEGINS = date(2022, 7, 1)
#: "Sub. for "five" by Act No. 15 of 2024, w.e.f. 1-10-2024": sections 194-IB(1) and 194M(1).
TWO_PER_CENT_FROM = date(2024, 10, 1)
#: The proviso to section 194-IA(2), "where there is more than one transferor or transferee", inserted by the same Act from the same day.
JOINT_PROPERTY_FROM = date(2024, 10, 1)

PROPERTY_LIMIT_PAISE = 50_00_000_00     # "both, less than fifty lakh rupees" : tax from fifty lakh itself
RENT_MONTH_LIMIT_PAISE = 50_000_00      # "exceeding fifty thousand rupees for a month or part of a month"
CONTRACT_LIMIT_PAISE = 50_00_000_00     # "does not exceed fifty lakh rupees"
ASSET_LIMIT_PAISE = 50_000_00           # section 194S(3)(a); section 393(4) [Table: Sl. No. 12.C(a)]
NO_PAN_BPS = 2000                       # section 206AA(1)(iii); section 397(2)(b)(i)(C)
WHOLE_BPS = 10_000

PAN_VALID, PAN_MISSING, PAN_INOPERATIVE = "valid", "missing", "inoperative"


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    section_1961: Optional[str]
    row_2025: str
    form_1961: Optional[str]
    certificate_1961: Optional[str]
    schedule: str


KINDS: dict[str, Kind] = {k.key: k for k in (
    Kind(PROPERTY, "Land or a building bought", "194-IA", "section 393(1) [Table: Sl. No. 3(i)]", "Form 26QB", "Form 16B", "Schedule B"),
    Kind(RENT, "Rent paid by an individual or a HUF", "194-IB", "section 393(1) [Table: Sl. No. 2(i)]", "Form 26QC", "Form 16C", "Schedule A"),
    Kind(CONTRACT, "Contractor, broker or professional paid by an individual or a HUF", "194M", "section 393(1) [Table: Sl. No. 6(ii)]", "Form 26QD", "Form 16D", "Schedule C"),
    Kind(ASSET, "Virtual digital asset bought", "194S", "section 393(1) [Table: Sl. No. 8(vi)]", "Form 26QE", "Form 16E", "Schedule D"),
    Kind(PROPERTY_NON_RESIDENT, "Land or a building bought from a non-resident", None, "section 393(2) [Table: Sl. No. 17]", None, None, "Schedule E"),
)}


@dataclass
class PayeeTax:
    """What is deducted from one person. `tax_paise` is None while something it depends on has not been said."""
    name: str
    base_paise: Optional[int] = None
    rate_bps: Optional[int] = None
    tax_paise: Optional[int] = None
    why: str = ""
    asks: list[str] = field(default_factory=list)
    #: The two ways a higher stamp value can fall across instalments: (key, words, base, tax).
    ways: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"name": self.name, "base_paise": self.base_paise, "rate_bps": self.rate_bps, "tax_paise": self.tax_paise, "why": self.why, "asks": self.asks, "ways": self.ways}


def is_of_2025(on: date) -> bool:
    return act_for_date(on) == ACT_2025


def section_words(kind: str, on: date) -> str:
    k = KINDS[kind]
    return f"{k.row_2025} of the Income-tax Act 2025" if is_of_2025(on) or not k.section_1961 else f"section {k.section_1961}"


def form_words(kind: str, on: date) -> str:
    k = KINDS[kind]
    return "Form 141" if is_of_2025(on) or not k.form_1961 else k.form_1961


def certificate_words(kind: str, on: date) -> str:
    k = KINDS[kind]
    return "Form 132" if is_of_2025(on) or not k.certificate_1961 else k.certificate_1961


def _amount(value: Any) -> int:
    return int(value or 0)


def share_of(paise: int, *shares_bps: int) -> int:
    """A share of a share, to the nearest paisa."""
    whole = 1
    for s in shares_bps:
        paise, whole = paise * int(s), whole * WHOLE_BPS
    return (2 * paise + whole) // (2 * whole)


# ── who this is for ───────────────────────────────────────────────

_TOO_EARLY = ("This works out payments made from 1 April 2022. The rules before that day were different (the stamp duty value was not counted, and people who had not filed their "
              "returns were charged more), and they are not held here.")


def refusal(kind: str, on: date, *, entity_type: Optional[str], facts: Mapping[str, Any]) -> Optional[str]:
    """Why this payment is not one of these statements, or None."""
    if on < BEGINS:
        return _TOO_EARLY
    if kind == ASSET and on < ASSET_BEGINS:
        return "Tax on buying a virtual digital asset began on 1 July 2022, so nothing was to be deducted on this day."
    if kind == PROPERTY:
        return None
    if kind == PROPERTY_NON_RESIDENT and on < NON_RESIDENT_FROM:
        return ("Before 1 October 2026 a purchase from a non-resident was not paid with a statement of its own. Its tax is deducted under the rule for non-residents, paid with the "
                "monthly challan and reported on the quarterly statement for non-residents, which needs a TAN.")
    if not is_a_person_or_huf(entity_type):
        return _NOT_A_PERSON[kind]
    if kind == RENT and facts.get("over_the_limit"):
        return ("The client's business or profession was over the limit in the year before, so this rent is deducted under the ordinary rule for rent, paid with the monthly challan "
                "and reported on the quarterly statement. Record it on the Deductions tab.")
    if kind == CONTRACT and facts.get("must_deduct_otherwise"):
        return ("The client has to deduct on this payment under the ordinary rules for contractors, brokers and professionals, so it is paid with the monthly challan and reported "
                "on the quarterly statement. Record it on the Deductions tab.")
    if kind == ASSET and facts.get("over_the_limit"):
        return _ASSET_OTHERWISE
    return None


_ASSET_OTHERWISE = ("This statement's part for virtual digital assets is headed for an individual or a HUF whose business or profession was not over the limit in the year before. For anyone "
                    "else the tax is paid with the monthly challan. From 1 April 2026 rule 218(3)(d) names the payment and does not say who makes it, so check on the portal which one it takes.")
_NOT_A_PERSON = {
    RENT: ("Only an individual or a HUF pays the tax on rent this way. Everyone else deducts under the ordinary rule for rent, pays it with the monthly challan and reports it on the "
           "quarterly statement. Record it on the Deductions tab."),
    CONTRACT: ("Only an individual or a HUF pays the tax on a contract, commission or professional fee this way. Everyone else deducts under the ordinary rules, pays it with the monthly "
               "challan and reports it on the quarterly statement. Record it on the Deductions tab."),
    ASSET: _ASSET_OTHERWISE,
    PROPERTY_NON_RESIDENT: ("Only an individual or a HUF who is resident in India pays the tax on a non-resident's property this way. Everyone else pays it with the monthly challan and "
                            "reports it on the quarterly statement for non-residents."),
}

_ASK_WHO = {
    RENT: ("over_the_limit", "Say whether the client's business receipts were over ₹1 crore, or professional receipts over ₹50 lakh, in the year before. If they were, this is not the form."),
    ASSET: ("over_the_limit", "Say whether the client's business receipts were over ₹1 crore, or professional receipts over ₹50 lakh, in the year before. If they were, this is not the form."),
    CONTRACT: ("must_deduct_otherwise", "Say whether the client has to deduct on this payment under the ordinary rules for contractors, brokers and professionals. If so, this is not the form."),
}


# ── the rate ─────────────────────────────────────────────────

def own_rate_bps(kind: str, on: date) -> int:
    if kind in (RENT, CONTRACT):
        return 200 if on >= TWO_PER_CENT_FROM else 500
    return 100


def _rate(kind: str, on: date, payee: Mapping[str, Any], out: PayeeTax) -> tuple[Optional[int], str]:
    """(rate, why). No PAN outranks a certificate: none can be granted without one (section 206AA(4); section 397(2)(f)(ii))."""
    own = own_rate_bps(kind, on)
    state = payee.get("pan_state")
    if state in (PAN_MISSING, PAN_INOPERATIVE):
        no_pan = "section 397(2)(b) of the Income-tax Act 2025" if is_of_2025(on) else "section 206AA"
        return NO_PAN_BPS, (f"20%, because no PAN was given ({no_pan})" if state == PAN_MISSING else f"20%, because the PAN does not work, which counts as none given ({no_pan})")
    certified = payee.get("certificate_rate_bps")
    if certified is None:
        return own, f"{percent_text(own)} under {section_words(kind, on)}"
    if not reaches(KINDS[kind].section_1961 or "195", ist_fy_label(on)):
        out.asks.append(f"A certificate for a lower rate does not reach {section_words(kind, on)}: section 197 does not name it. The ordinary rate is used.")
        return own, f"{percent_text(own)} under {section_words(kind, on)}"
    if not payee.get("certificate_no"):
        out.asks.append(f"Type the number of {out.name}'s certificate for the lower rate.")
    return int(certified), f"{percent_text(int(certified))}, the rate on the certificate"


def _taxed(out: PayeeTax, base: int, rate: int, why: str) -> PayeeTax:
    out.base_paise, out.rate_bps, out.why = base, rate, why
    out.tax_paise = base * rate // WHOLE_BPS
    return out


def _nothing(out: PayeeTax, why: str) -> PayeeTax:
    out.base_paise, out.rate_bps, out.tax_paise, out.why = 0, None, 0, why
    return out


# ── each payment ─────────────────────────────────────────────────

AT_THE_LAST, IN_PROPORTION = "at_the_last", "in_proportion"


def _property_base(facts: Mapping[str, Any], payee: Mapping[str, Any], rate: int, out: PayeeTax) -> Optional[int]:
    """The amount the one per cent. is taken on for this buyer and this seller, or None while the CA has not said how a higher stamp value is spread."""
    mine, theirs = int(facts.get("client_share_bps") or WHOLE_BPS), int(payee.get("share_bps") or 0)
    price, stamp = share_of(_amount(facts.get("consideration_paise")), mine, theirs), share_of(_amount(facts.get("stamp_value_paise")), mine, theirs)
    paid, before = _amount(payee.get("paid_paise")), _amount(payee.get("previous_paise"))
    if facts.get("mode") == "lumpsum":
        return max(paid, stamp)
    chosen, higher = facts.get("stamp_method"), stamp > price > 0
    if facts.get("mode") == "last":
        already = payee.get("previous_base_paise")
        if already is None:
            already = (2 * before * stamp + price) // (2 * price) if higher and chosen == IN_PROPORTION else before
        return max(before + paid, stamp) - int(already)
    if not higher:
        return paid
    spread = (2 * paid * stamp + price) // (2 * price)
    ways = [(AT_THE_LAST, "Tax this instalment on what is paid now, and the difference up to the stamp duty value at the last one", paid),
            (IN_PROPORTION, "Tax each instalment on its share of the stamp duty value", spread)]
    out.ways = [{"key": k, "words": w, "base_paise": b, "tax_paise": b * rate // WHOLE_BPS, "chosen": k == chosen} for k, w, b in ways]
    return next((b for k, _, b in ways if k == chosen), None)


def _property(on: date, facts: Mapping[str, Any], payee: Mapping[str, Any]) -> PayeeTax:
    out = PayeeTax(str(payee.get("name") or ""))
    if facts.get("property_type") == "agricultural":
        return _nothing(out, "Nothing is deducted: the section leaves out agricultural land in India that is not in or near a town as section 2(14) measures it.")
    price, stamp = facts.get("consideration_paise"), facts.get("stamp_value_paise")
    if price is None or stamp is None:
        out.asks.append("Type the whole price and the whole stamp duty value of the property. The limit and the tax both depend on them.")
        return out
    if price < PROPERTY_LIMIT_PAISE and stamp < PROPERTY_LIMIT_PAISE:
        return _nothing(out, f"Nothing is deducted: the price and the stamp duty value are both less than {rupee_text(PROPERTY_LIMIT_PAISE)}.")
    rate, why = _rate(PROPERTY, on, payee, out)
    base = _property_base(facts, payee, rate or 0, out)
    if base is None:
        out.rate_bps, out.why = rate, why
        out.asks.append(f"The stamp duty value is more than the price and {out.name} is paid in instalments. The section takes the higher of the two and does not say how it falls across "
                        "instalments. Choose one of the two ways shown.")
        return out
    if base > _amount(payee.get("paid_paise")):
        why += ". It is taken on the stamp duty value, which is more than the price" if stamp > price else ". It makes up what was paid earlier with nothing deducted"
    return _taxed(out, base, rate or 0, why)


def _rent(on: date, facts: Mapping[str, Any], payee: Mapping[str, Any]) -> PayeeTax:
    out = PayeeTax(str(payee.get("name") or ""))
    mine, theirs = int(facts.get("client_share_bps") or WHOLE_BPS), int(payee.get("share_bps") or 0)
    year, month, last = facts.get("year_rent_paise"), facts.get("highest_month_rent_paise"), facts.get("last_month_rent_paise")
    if year is None or month is None or last is None:
        out.asks.append("Type the rent of the year, of the dearest month and of the last month.")
        return out
    each = share_of(int(month), mine, theirs)
    if each <= RENT_MONTH_LIMIT_PAISE:
        return _nothing(out, f"Nothing is deducted: the client's rent to {out.name} is {rupee_text(each)} in the dearest month, which is not over {rupee_text(RENT_MONTH_LIMIT_PAISE)}.")
    over = facts.get("rent_of_months_over_paise")
    base = share_of(int(year if over is None else over), mine, theirs)
    rate, why = _rate(RENT, on, payee, out)
    _taxed(out, base, rate or 0, why)
    ceiling = share_of(int(last), mine, theirs)
    if payee.get("pan_state") in (PAN_MISSING, PAN_INOPERATIVE) and (out.tax_paise or 0) > ceiling:
        where = "section 397(2)(e) of the Income-tax Act 2025" if is_of_2025(on) else "section 194-IB(4)"
        out.tax_paise = ceiling
        out.why += f", and no more than the last month's rent of {rupee_text(ceiling)} ({where})"
    return out


def _over_the_year(kind: str, on: date, payee: Mapping[str, Any], *, limit: int, now: int, of_what: str) -> PayeeTax:
    """A limit on the year's sums to one person: nothing until it is passed, and then the whole, less what was already taxed."""
    out = PayeeTax(str(payee.get("name") or ""))
    earlier, taxed = _amount(payee.get("earlier_paise")), _amount(payee.get("earlier_taxed_paise"))
    if earlier + now <= limit:
        return _nothing(out, f"Nothing is deducted: {of_what} {out.name} comes to {rupee_text(earlier + now)} since 1 April, which is not over {rupee_text(limit)}.")
    rate, why = _rate(kind, on, payee, out)
    if earlier > taxed:
        why += f", on this payment and on {rupee_text(earlier - taxed)} paid earlier in the year with nothing deducted"
    return _taxed(out, now + earlier - taxed, rate or 0, why)


def _contract(on: date, _facts: Mapping[str, Any], payee: Mapping[str, Any]) -> PayeeTax:
    return _over_the_year(CONTRACT, on, payee, limit=CONTRACT_LIMIT_PAISE, now=_amount(payee.get("paid_paise")), of_what="what was paid or credited to")


def _asset(on: date, _facts: Mapping[str, Any], payee: Mapping[str, Any]) -> PayeeTax:
    now = sum(_amount(payee.get(k)) for k in ("cash_paise", "in_kind_paise", "exchange_paise"))
    return _over_the_year(ASSET, on, payee, limit=ASSET_LIMIT_PAISE, now=now, of_what="the price of the assets bought from")


def _from_a_non_resident(on: date, _facts: Mapping[str, Any], payee: Mapping[str, Any]) -> PayeeTax:
    """The rate is the CA's: it is the rate in force for the kind of gain, with surcharge and cess (Form 141, note 10), or a certificate's."""
    out = PayeeTax(str(payee.get("name") or ""))
    rate, taxable = payee.get("rate_bps"), payee.get("taxable_paise")
    if rate is None:
        out.asks.append(f"Type the rate for {out.name}, with surcharge and cess in it. It is the rate in force for the kind of gain, or the one on the certificate.")
        return out
    base = _amount(payee.get("paid_paise")) if taxable is None else int(taxable)
    return _taxed(out, base, int(rate), f"{percent_text(int(rate))}, as typed, surcharge and cess included")


_WORKED = {PROPERTY: _property, RENT: _rent, CONTRACT: _contract, ASSET: _asset, PROPERTY_NON_RESIDENT: _from_a_non_resident}


# ── what being late costs ─────────────────────────────────────────

def lateness(*, tax_paise: int, event_on: date, deducted_on: Optional[date], paid_on: Optional[date], filed_on: Optional[date], today: date) -> dict:
    """The interest and the fee, to the days given or to today. The figures are `domain/tds/interest`'s; the due date is this statement's own."""
    taken = deducted_on or today
    due = ce.tds_challan_statement_due_date(deducted_on or event_on)
    for_deducting_late = late.interest_on_late_deduction(tax_paise=tax_paise, deductible_on=event_on, deducted_on=taken) if taken > event_on else None
    for_paying_late = late.interest_on_late_deposit(tax_paise=tax_paise, deducted_on=deducted_on, due_date=due, deposited_on=paid_on or today) if deducted_on else None
    fee = late.fee_234e(due_date=due, filed_on=filed_on or today, tax_deductible_paise=tax_paise, financial_year=ist_fy_label(event_on))
    new = is_of_2025(event_on)
    parts, interest = [], 0
    if for_deducting_late and for_deducting_late.interest_paise:
        interest += for_deducting_late.interest_paise
        parts.append({"what": "Deducted late", "paise": for_deducting_late.interest_paise,
                      "words": f"1% a month from {day_text(event_on)}, when it should have been deducted, to {day_text(taken)}: {for_deducting_late.months} month(s) "
                               f"({'section 398(3)' if new else 'section 201(1A)'})."})
    if for_paying_late and for_paying_late.applies:
        interest += for_paying_late.interest_paise
        parts.append({"what": "Paid late", "paise": for_paying_late.interest_paise,
                      "words": f"1.5% a month from {day_text(taken)}, when it was deducted, to {day_text(paid_on or today)}: {for_paying_late.months} month(s) "
                               f"({'section 398(3)' if new else 'section 201(1A)'})."})
    if fee.applies and fee.fee_paise:
        parts.append({"what": "Statement filed late", "paise": fee.fee_paise,
                      "words": f"₹200 a day for {fee.days_late} day(s), never more than the tax ({'section 427' if new else 'section 234E'})."})
    return {"parts": parts, "interest_paise": interest,
            "fee_paise": fee.fee_paise if fee.applies else 0, "to": (filed_on or paid_on or today).isoformat(), "running": not (paid_on and filed_on)}


# ── the statement ──────────────────────────────────────────────

def _companies_and_others(on: date, payees: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """Form 141, note 4: "where deductees are of different status, separate Forms are to be filed for corporate deductee(s) and non-corporate deductee(s)". The fourth character of a
    company's PAN is C; somebody whose PAN is not given is not guessed at."""
    companies = [str(p.get("name") or "") for p in payees if str(p.get("pan") or "")[3:4].upper() == "C"]
    others = [p for p in payees if p.get("pan") and str(p["pan"])[3:4].upper() != "C"]
    if not is_of_2025(on) or not companies or not others:
        return None
    return f"Form 141 takes companies and others on separate forms (its note 4). Record {' and '.join(companies)} in a statement of {'their' if len(companies) > 1 else 'its'} own."


def _notes(kind: str, on: date, facts: Mapping[str, Any], payees: Sequence[Mapping[str, Any]]) -> list[str]:
    out = []
    joint = len(payees) > 1 or int(facts.get("client_share_bps") or WHOLE_BPS) < WHOLE_BPS
    if kind == PROPERTY and joint and on < JOINT_PROPERTY_FROM:
        out.append("The limit is tested on the whole price and the whole stamp duty value. Since 1 October 2024 the section says so in words; before that day it did not say how a property with "
                   "more than one buyer or seller was to be measured.")
    if joint:
        out.append("Each buyer, tenant or payer files a statement of their own for their share. This one is the client's.")
    if kind == RENT and facts.get("rent_of_months_over_paise") is not None:
        out.append("The tax is on the months whose rent was over ₹50,000. The section taxes 'income by way of rent exceeding fifty thousand rupees for a month or part of a month' and does not say "
                   "whether the other months are left out. Leave that box empty to tax the whole year's rent.")
    if kind == ASSET and facts.get("transaction") == "in_kind":
        out.append("Where the price is not paid in money, or the money is not enough to cover the tax, the tax must have been paid before the asset is released.")
    if kind == PROPERTY_NON_RESIDENT:
        out.append("This is for a client who is resident in India.")
    if not is_of_2025(on):
        out.append(f"{form_words(kind, on)} itself has not been read here, so its boxes are not named. The figures below are what it needs.")
    return out


def prepare(*, kind: str, event_on: date, deducted_on: Optional[date], facts: Mapping[str, Any], payees: Sequence[Mapping[str, Any]], entity_type: Optional[str], today: date,
            paid_on: Optional[date] = None, filed_on: Optional[date] = None) -> dict:
    """The whole statement worked out: the tax on each person, the day it is due, the certificate, what being late costs, and what is still to be said."""
    refused = refusal(kind, event_on, entity_type=entity_type, facts=facts)
    head = {"kind": kind, "label": KINDS[kind].label, "section": section_words(kind, event_on), "form": form_words(kind, event_on),
            "schedule": KINDS[kind].schedule if is_of_2025(event_on) else None, "year": ist_fy_label(event_on), "refused": refused}
    if refused:
        return {**head, "payees": [], "tax_paise": None, "asks": [], "notes": [], "due_date": None, "certificate": None, "late": None}
    worked = [_WORKED[kind](event_on, facts, p) for p in payees]
    asks = []
    question = _ASK_WHO.get(kind)
    if question and facts.get(question[0]) is None:
        asks.append(question[1])
    apart = _companies_and_others(event_on, payees)
    if apart:
        asks.append(apart)
    asks += [a for w in worked for a in w.asks]
    tax = None if any(w.tax_paise is None for w in worked) else sum(int(w.tax_paise or 0) for w in worked)
    if tax and deducted_on is None:
        asks.append("Type the day the tax was deducted. Until then the due date is counted from the day of the payment.")
    due = ce.tds_challan_statement_due_date(deducted_on or event_on) if tax else None
    return {**head, "payees": [w.as_dict() for w in worked], "tax_paise": tax, "asks": asks, "notes": _notes(kind, event_on, facts, payees),
            "due_date": due.isoformat() if due else None,
            "certificate": {"form": certificate_words(kind, event_on), "due_date": ce.tds_challan_statement_certificate_due_date(due).isoformat()} if due else None,
            "late": lateness(tax_paise=tax, event_on=event_on, deducted_on=deducted_on, paid_on=paid_on, filed_on=filed_on, today=today) if tax else None}
