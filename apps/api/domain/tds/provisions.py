"""Where a TDS rule is written, in the words of the Act that governs the year being spoken about (POST-A-855, 26-12-2026).

WHY THIS EXISTS
    `vocabulary.py` answers which FORM and which SECTION a deduction is reported under, by period. The duties around a deduction (the
    TAN, the day it is paid over, the certificate that lowers it, the interest and the fee for being late) were carried from the 1961
    Act into the 2025 Act with new numbers and, except where a comment here says so, the same content. A sentence about tax year
    2026-27 that cites "§201(1A)(ii)" sends the reader to an Act that does not govern that year; a sentence about FY 2025-26 that
    cites section 398 does the same the other way round, and a belated or revised statement for that year is written for years yet.

WHICH ACT
    The event's date, or the financial year of the statement: `vocabulary.act_for_date` and `act_for_fy`, the one rule. Tax deducted in
    March 2026 and paid over in June 2026 is late under s.201(1A) of the 1961 Act, so the DEDUCTION's date is asked, not the deposit's.

WHAT WAS READ
    Income-tax Act 2025, sections 390(5), 392, 393, 395, 397, 398 and 427, and the Income-tax Rules 2026, rules 218, 219 and 221,
    as stored in docs/compliance/sources/income-tax/, on 26-12-2026.

WHAT IT DOES NOT CHANGE
    A stored key. `tds_deductions.section`, a limb code and a statement's routing key stay in the 1961 Act's words for ever
    (`vocabulary.py`, "translate at the boundary"). This is what a person reads.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from domain.tds.vocabulary import ACT_1961, VocabularyError, act_for_date, act_for_fy, section_code

_ACT = " of the Income-tax Act 2025"
_RULES = " of the Income-tax Rules 2026"

#: name -> (the 1961 Act's words as this product has always written them, the 2025 Act's).
PROVISIONS: dict[str, tuple[str, str]] = {
    "tan": ("IT Act s.203A", "s.397(1)" + _ACT),
    "salary_tax": ("IT Act §192", "s.392" + _ACT),
    "lower_certificate": ("section 197", "section 395(1)" + _ACT),
    "non_resident_payment": ("section 195", "section 393(2)" + _ACT),
    "no_pan": ("§206AA", "s.397(2)(b)(i)" + _ACT),
    "pan_not_valid": ("section 206AA(6)", "section 397(2)" + _ACT),
    # 30(2)(a) and 218(2)(a) both give March its 30 April; (b) of each gives every other month its seventh.
    "deposit_date": ("Rule 30(2)", "rule 218(2)" + _RULES),
    "deposit_date_march": ("Rule 30(2)(a)", "rule 218(2)(a)" + _RULES),
    "statement_date": ("Rule 31A", "rule 219(4)" + _RULES),
    "duty_to_deposit": ("section 200", "section 397(3)(a)" + _ACT),
    "credit_to_payee": ("section 199", "section 390(5)" + _ACT),
    "in_default": ("§201(1)", "s.398(1)" + _ACT),
    "not_in_default": ("the first proviso to §201(1)", "s.398(2)" + _ACT),
    # A new number for the accountant's form too: Form 26A is Form No. 149 (rule 221(1)(a)).
    "accountants_form": ("Form 26A", "Form No. 149"),
    "late_interest": ("§201(1A)", "s.398(3)" + _ACT),
    "interest_to_the_payees_return": ("the proviso to §201(1A)", "s.398(3)(c)"),
    "late_deduction": ("§201(1A)(i)", "s.398(3)(a)(i)" + _ACT),
    "late_deposit": ("§201(1A)(ii)", "s.398(3)(a)(ii)" + _ACT),
    "late_statement_fee": ("§234E", "s.427" + _ACT),
    "late_statement_fee_first": ("§234E(3)", "s.427(2)(b)"),
}


def provision(name: str, *, fy_label: Optional[str] = None, event_date: Optional[date] = None) -> str:
    """The provision as a sentence about this year, or about an event on this day, should name it."""
    old, new = PROVISIONS[name]
    if (fy_label is None) == (event_date is None):
        raise ValueError("Give exactly one of fy_label or event_date: a provision has no name without the year it is about.")
    act = act_for_fy(fy_label) if fy_label is not None else act_for_date(event_date)    # type: ignore[arg-type]
    return old if act == ACT_1961 else new


def both(name: str) -> str:
    """The provision for a sentence that is about no particular year: the 1961 Act's, and the 2025 Act's from the year it governs."""
    old, new = PROVISIONS[name]
    return f"{old} ({new} from FY 2026-27)"


def certificate(number, *, fy_label: Optional[str] = None, event_date: Optional[date] = None) -> str:
    """An Assessing Officer's certificate named with the section it was issued under: "section 197 certificate LDC-1" for a year of the
    1961 Act, "certificate LDC-1 under section 395(1) of the Income-tax Act 2025" for a later one."""
    words = provision("lower_certificate", fy_label=fy_label, event_date=event_date)
    return f"{words} certificate {number}" if words == PROVISIONS["lower_certificate"][0] else f"certificate {number} under {words}"


def section_words(section_1961: str, *, event_date: Optional[date] = None) -> str:
    """A payment's section on a ledger entry: "IT Act §194C", and "s.393(1) of the Income-tax Act 2025 (§194C)" from 1 April 2026.

    The 2025 Act puts nearly every payment to a resident in one section, so its number alone would say less than the old one did; the
    key the register, the rates and the suppliers are kept by stays beside it. A section `vocabulary` holds no 2025 number for keeps its
    key and says nothing about the new Act."""
    code = str(section_1961 or "").strip()
    if event_date is None or act_for_date(event_date) == ACT_1961:
        return f"IT Act §{code}"
    try:
        return f"s.{section_code(code, event_date=event_date)}{_ACT} (§{code})"
    except VocabularyError:
        return f"IT Act §{code}"


def salary_words(when) -> str:
    """The section salary tax is deducted under, for a wage month ("2026-05") or a day ("2026-05-31"): s.192, then s.392."""
    text = str(when or "")
    try:
        day = date(int(text[:4]), int(text[5:7]), 1)
    except ValueError:                       # no month recorded: name both rather than pick a year
        return both("salary_tax")
    return provision("salary_tax", event_date=day)
