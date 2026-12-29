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
    as stored in docs/compliance/sources/income-tax/, on 26-12-2026. For the salary side (POST-A-899), the same day: sections 15 to 19,
    22, 123, 124, 126, 153, 157, 202, 263(1) and 392, Schedule III (Table, Sl. Nos. 8 and 11), and section 536(2)(j), which keeps a circular or a
    notification issued under the 1961 Act in force so far as it is consistent.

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
    # What a year-end provision runs into: a credit to any account of the payer's is a credit to the payee.
    "credit_to_any_account": ("sections 194C(2), 194J and 194Q(2)", "section 393(11)" + _ACT),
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
    # ── Salary (POST-A-899). The 2025 Act's numbers are of the same rules, except where a comment says so. ──
    "salary_estimate": ("§192(1)", "s.392(1)" + _ACT),
    # 192(2B) as substituted from 1-10-2024 and s.392(4): other income, a house property loss, and tax already deducted or collected.
    "reported_to_employer": ("§192(2B)", "s.392(4)" + _ACT),
    "salary_catch_up": ("§192(3)", "s.392(5)(c)" + _ACT),
    "salary": ("IT Act s.17(1)", "s.16" + _ACT),
    "salary_commission": ("IT Act s.17(1)(iv)", "s.16(d)" + _ACT),
    # s.17(1)(iv) lists fees, commissions, perquisites and profits in addition to salary in one clause; s.16 gives each its own.
    "salary_addition": ("IT Act s.17(1)(iv)", "s.16" + _ACT),
    "leave_as_salary": ("IT Act §17(1)(va)", "s.16(h)" + _ACT),
    "perquisites": ("§17(2)", "s.17(1)" + _ACT),
    "profits_in_lieu": ("§17(3)", "s.18(1)" + _ACT),
    "in_lieu_termination": ("§17(3)(i)", "s.18(1)(a)(i)" + _ACT),
    "in_lieu_terms_changed": ("§17(3)(i)", "s.18(1)(a)(ii)" + _ACT),
    "in_lieu_before_joining": ("§17(3)(iii)(A)", "s.18(1)(b)(i)" + _ACT),
    "in_lieu_after_leaving": ("§17(3)(iii)(B)", "s.18(1)(b)(ii)" + _ACT),
    "in_lieu_keyman": ("§17(3)(ii)", "s.18(1)(c)(iii)" + _ACT),
    "standard_deduction": ("§16(ia)", "s.19(1), Table Sl. No. 2," + _ACT),
    # A salary relief was an exemption in section 10; the 2025 Act keeps rent and leave travel in Schedule III and makes gratuity and leave
    # encashment deductions from salary in section 19(1).
    "salary_exemptions": ("§10", "Schedule III" + _ACT),
    "rent_allowance": ("§10(13A)", "Schedule III, Table Sl. No. 11," + _ACT),
    "leave_travel": ("§10(5)", "Schedule III, Table Sl. No. 8," + _ACT),
    "gratuity_relief": ("§10(10)", "s.19(1)" + _ACT),
    "retrenchment_relief": ("§10(10B)", "s.19(1), Table Sl. Nos. 10 and 11," + _ACT),
    "voluntary_retirement_relief": ("§10(10C)", "s.19(1), Table Sl. No. 12," + _ACT),
    "leave_encashment": ("§10(10AA)", "s.19(1), Table Sl. No. 14," + _ACT),
    "leave_encashment_government": ("§10(10AA)(i)", "s.19(1), Table Sl. No. 13," + _ACT),
    "leave_encashment_others": ("§10(10AA)(ii)", "s.19(1), Table Sl. No. 14," + _ACT),
    "declared_deductions": ("Chapter VI-A", "Chapter VIII" + _ACT),
    "home_loan_interest": ("§24(b)", "s.22(1)(b)" + _ACT),
    "default_regime": ("§115BAC(1A)", "s.202(1)" + _ACT),
    "new_regime_leaves_out": ("§115BAC(2)", "s.202(2)" + _ACT),
    "new_regime_house_loss": ("§115BAC(2)(ii)(b)", "s.202(2)(b)(ii)" + _ACT),
    "old_regime_option": ("§115BAC(6)", "s.202(4)" + _ACT),
    "employer_contributions_perquisite": ("§17(2)(vii)", "s.17(1)(h)" + _ACT),
    "employers_nps": ("§80CCD(2)", "s.124(1)" + _ACT),
    "arrears_relief": ("s.89", "s.157" + _ACT),
    # The heads a declaration's lines are kept under (`payroll_it_declaration_items.section`, a stored key).
    "claim_80C": ("§80C", "s.123" + _ACT),
    "claim_80CCD(1B)": ("§80CCD(1B)", "s.124(3)" + _ACT),
    "claim_80CCD(2)": ("§80CCD(2)", "s.124(1)" + _ACT),
    "claim_80D-self": ("§80D", "s.126(2)(a)" + _ACT),
    "claim_80D-parents": ("§80D", "s.126(2)(b)" + _ACT),
    "claim_80TTA": ("§80TTA", "s.153" + _ACT),
}


def _shortened(words: str) -> str:
    """The provision without the Act's name, for a sentence that has already named the Act."""
    for tail in ("," + _ACT, _ACT, _RULES):
        if words.endswith(tail):
            return words[: -len(tail)]
    return words


def provision(name: str, *, fy_label: Optional[str] = None, event_date: Optional[date] = None, short: bool = False) -> str:
    """The provision as a sentence about this year, or about an event on this day, should name it. `short` leaves the Act's name out, for the
    second provision of one sentence."""
    old, new = PROVISIONS[name]
    if (fy_label is None) == (event_date is None):
        raise ValueError("Give exactly one of fy_label or event_date: a provision has no name without the year it is about.")
    act = act_for_fy(fy_label) if fy_label is not None else act_for_date(event_date)    # type: ignore[arg-type]
    words = old if act == ACT_1961 else new
    return _shortened(words) if short else words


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
