"""The no-deduction declarations a payer receives: Forms 15G and 15H, and Form No. 121 (POST-A-724; POST-A-726 point (1)).

WHAT THE LAW SAYS (read 18-12-2026 IST in the stored texts)
    * Up to tax year 2025-26, the 1961 Act s.197A with rule 29C of the 1962 Rules: Form 15G for a declaration under s.197A(1)
      or (1A), Form 15H for one under s.197A(1C) by a resident individual of sixty or more (29C(1)). The payer allots each
      declaration received in a quarter a unique identification number (29C(3)), reports it with that number in the quarter's
      TDS statement whether or not tax was deducted (29C(4) and (5)), and keeps it for seven years (29C(6)); it delivers a copy
      to the Commissioner "on or before the seventh day of the month next following the month in which the declaration is
      furnished to him" (s.197A(2)). Sub-section (1B) says the section does not apply where the income of that nature "or the
      aggregate of the amounts of such incomes" in the year "exceeds the maximum amount which is not chargeable to income-tax"; it reaches sub-sections (1) and (1A), not (1C).
    * From tax year 2026-27, the 2025 Act s.393(6) with rule 211 of the 2026 Rules: one form, Form No. 121 (211(1)), the same
      number each quarter (211(3)), the same reporting regardless of deduction (211(4)), the same seven years (211(5)). The
      declaration goes to "the prescribed income-tax authority, on or before the seventh day of the month immediately following
      the end of each quarter in which declaration is furnished to him" (s.393(7), as the Finance Act 2026 s.84(d) substituted
      it from 1 April 2026). The Act as first printed said the month after the month of receipt, and this module dated the copy
      by that print until 24-12-2026: a month or two early for a declaration received in the first two months of a quarter.
      The Note to s.393(6) excludes the declaration where "the aggregate of amounts of any income or sum" of the Table's kinds
      "exceeds the maximum amount not chargeable to tax", for everyone except a resident individual of sixty or more.
    * The number's format is the Director General of Income-tax (Systems)'s (29C(7); 211(3)). For a Form No. 121 it is
      Notification 01/CPC(TDS)/2026 of 28-03-2026 (stored; read 26-12-2026, POST-A-903): 26 characters, the letter D and nine
      digits (the sequence), the six digits of the tax year (202627), and the payer's TAN; one running series for the TAN,
      paper and electronic declarations alike, that starts again at 1 each tax year. The e-filing portal's manual calls the nine
      digits "random", which is not what the notification says, and the notification is what is followed. For a Form 15G or
      15H the format is not held, so that number is recorded as allotted.

POINT (1) OF POST-A-726: WHICH LIMIT
    The Kerala High Court (South Indian Bank v. ITO, 25-11-2025) reads "the maximum amount not chargeable" as the basic
    exemption limit. No source says which regime's, so the CA records the regime the declarant follows and nothing is assumed:
    with no regime recorded the register says the test cannot be applied; with one recorded it compares ALL the income the person has
    declared for in the year (POST-A-936: the statute's own "aggregate", and row 12 of Form No. 121) with that regime's limit for the
    year, from the verified rate registry, and says so for a year it does not hold.
    The limit compared is the one for an individual under sixty (the slab with no tax); an individual of sixty or more is
    outside the test in both Acts.

Every amount is integer paise.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Optional

from domain.income_tax import statutory_rates
from domain.money_sentence import rupee_whole_text

#: The first tax year the 2025 Act's Form No. 121 governs.
FORM_121_FROM_FY = "2026-27"

#: A transporter's declaration (POST-A-940): s.194C(6) of the 1961 Act, s.393(4) Table Sl. No. 8 of the 2025 Act. No form is prescribed for it, so it has
#: no number, no copy to deliver and no limit to be measured against. Kept in the same register because it does the same thing: no tax is deducted.
FORM_TRANSPORTER = "TRANSPORTER"

FORMS = ("15G", "15H", "121", FORM_TRANSPORTER)
MANNERS = ("paper", "electronic")
REGIMES = ("old", "new")

NUMBER_FORMAT_NOT_HELD = (
    "The identification number is the one the payer allots under rule 29C(3), in the format the Director General of Income-tax "
    "(Systems) specifies. That format is not held here for Forms 15G and 15H, so the number is recorded as allotted and is not "
    "made up.")
_FORM_121_NUMBER = re.compile(r"^(D[0-9]{9})([0-9]{6})([A-Z]{4}[0-9]{5}[A-Z])$")
_LARGEST_SEQUENCE = 999_999_999
REPORTING = (
    "Each declaration received in a quarter is reported, with its number, in that quarter's TDS statement whether or not tax "
    "was deducted (rule 29C(4) and (5); rule 211(4) from tax year 2026-27), and is kept for seven years from the end of the "
    "year it was received in (rule 29C(6); rule 211(5)). The statement itself is prepared on the Returns tab and filed on the "
    "portal. The payments nothing was deducted from go on it with their reason. They are found by the PAN, so the supplier's record must "
    "carry the same PAN: turn TDS off there while the declaration holds, and leave the section, which the statement asks for.")


def _fy_start_year(fy: str) -> int:
    return int(str(fy)[:4])


def is_2025_act_year(fy: str) -> bool:
    return str(fy) >= FORM_121_FROM_FY


def forms_for_year(fy: str) -> tuple[str, ...]:
    """The kinds of declaration a payer may receive for this tax year."""
    return ("121", FORM_TRANSPORTER) if is_2025_act_year(fy) else ("15G", "15H", FORM_TRANSPORTER)


def transporter_law(fy: str) -> str:
    return ("section 393(4), Table Sl. No. 8, of the Income-tax Act 2025" if is_2025_act_year(fy)
            else "section 194C(6) of the Income-tax Act 1961")


def transporter_sentence(fy: str) -> str:
    """What a transporter's declaration does, beside it on the register."""
    return (f"Not measured against an exemption limit. The supplier says it owns ten or fewer goods carriages, so no tax is deducted from what it is paid "
            f"for plying, hiring or leasing them ({transporter_law(fy)}).")


def form_problem(form: str, fy: str, aged_sixty_or_more: Optional[bool]) -> Optional[str]:
    """Why this form cannot be right for this year and declarant, or None."""
    if form not in FORMS:
        return "The form is 15G, 15H, 121 or a transporter's declaration."
    if form == FORM_TRANSPORTER:
        return None
    if is_2025_act_year(fy) and form != "121":
        return (f"From tax year 2026-27 the declaration is made in Form No. 121 (rule 211(1) of the 2026 Rules); Form {form} "
                "is the 1962 Rules' form for a year before it.")
    if not is_2025_act_year(fy) and form == "121":
        return ("Form No. 121 is the 2026 Rules' form, from tax year 2026-27. For an earlier year the declaration is Form 15G, "
                "or Form 15H for a resident individual of sixty or more (rule 29C(1)).")
    if form == "15H" and aged_sixty_or_more is False:
        return "Form 15H is for a resident individual of sixty or more (s.197A(1C)); this declarant is recorded as under sixty."
    if form == "15G" and aged_sixty_or_more is True:
        return ("A resident individual of sixty or more declares in Form 15H (s.197A(1C) with rule 29C(1)); Form 15G is the "
                "declaration under s.197A(1) or (1A).")
    return None


def _year_digits(fy: str) -> str:
    """The tax year as the number carries it: 202627 for 2026-27."""
    return f"{fy[:4]}{fy[-2:]}"


def clean_number(number: Optional[str]) -> str:
    """The number as it is compared and stored: no spaces, and capitals for a Form No. 121's, whose letters are capitals."""
    return re.sub(r"\s+", "", number or "").upper()


def number_problem(number: Optional[str], fy: str, tan: Optional[str]) -> Optional[str]:
    """Why this cannot be the number of a Form No. 121 for this tax year and payer, or None (Notification 01/CPC(TDS)/2026, para
    2.1). A blank is a number not recorded yet. A year before 2026-27 has no format held, so nothing is said about its number. With
    no TAN recorded for the payer the last ten characters are checked for a TAN's shape alone."""
    typed = clean_number(number)
    if not typed or not is_2025_act_year(fy):
        return None
    example = form_121_number(1, fy, tan or "MUMN12345A")
    found = _FORM_121_NUMBER.match(typed)
    if not found:
        return (f"{typed} is not the number of a Form No. 121. It is 26 characters: the letter D and nine digits, the tax year in "
                f"six digits, and the payer's TAN, for example {example} (Notification 01/CPC(TDS)/2026).")
    if found[2] != _year_digits(fy):
        return (f"The number says tax year {found[2][:4]}-{found[2][4:]} and the declaration is for {fy}: the six digits after the "
                f"sequence are the declaration's own tax year, {_year_digits(fy)}.")
    if int(found[1][1:]) == 0:
        return "The sequence starts at 1 each tax year, so the first declaration's number begins D000000001."
    if tan and found[3] != tan:
        return f"The number ends with the TAN {found[3]} and this client's TAN is {tan}: the payer's own TAN is the last ten characters."
    return None


def form_121_number(sequence: int, fy: str, tan: str) -> str:
    return f"D{sequence:09d}{_year_digits(fy)}{tan}"


def next_number(numbers: Iterable[Optional[str]], fy: str, tan: Optional[str]) -> Optional[str]:
    """The number after the highest of this payer's series recorded for the year, or None where none can be offered: a year whose
    format is not held, a payer with no TAN recorded, or a series at its end. A withdrawn declaration's number was allotted, so it
    counts; a number that is not in the format cannot be placed in the series and does not."""
    if not is_2025_act_year(fy) or not tan:
        return None
    used = [int(m[1][1:]) for m in (_FORM_121_NUMBER.match(clean_number(n)) for n in numbers)
            if m and m[2] == _year_digits(fy) and m[3] == tan]
    after = max(used, default=0) + 1
    return form_121_number(after, fy, tan) if after <= _LARGEST_SEQUENCE else None


def number_note(fy: str, tan: Optional[str], tan_unread: bool = False) -> str:
    """What the screen says about the number, by the year's own form."""
    if not is_2025_act_year(fy):
        return NUMBER_FORMAT_NOT_HELD
    said = ("The number is 26 characters: the letter D and nine digits that run in one series for the payer, paper and electronic "
            "declarations together, starting again at 1 each tax year; the tax year in six digits; and the payer's TAN (rule 211(3); "
            "Notification 01/CPC(TDS)/2026). ")
    if tan_unread:
        return said + "This client's TAN could not be read just now, so the next number is not offered."
    if not tan:
        return said + "No TAN is recorded for this client, so the next number cannot be offered: record it with its statutory details."
    return said + ("The next number offered follows the highest one recorded here. If declarations were numbered outside this "
                   "register, type the number that follows those.")


def quarter_of(received_on: date) -> str:
    """The financial-year quarter a declaration was received in, whose statement reports it."""
    return {4: "Q1", 5: "Q1", 6: "Q1", 7: "Q2", 8: "Q2", 9: "Q2", 10: "Q3", 11: "Q3", 12: "Q3", 1: "Q4", 2: "Q4",
            3: "Q4"}[received_on.month]


def fy_of(on: date) -> str:
    start = on.year if on.month >= 4 else on.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def copy_due_on(received_on: date, fy: str) -> date:
    """The day the copy of a declaration for tax year `fy` is due with the Department: the seventh of the month after the month it
    was furnished in (s.197A(2)), or, from tax year 2026-27, of the month after the QUARTER it was furnished in ends (s.393(7) of
    the 2025 Act, as substituted by the Finance Act 2026 s.84(d))."""
    last = 3 * ((received_on.month - 1) // 3) + 3 if is_2025_act_year(fy) else received_on.month
    return date(received_on.year + 1, 1, 7) if last == 12 else date(received_on.year, last + 1, 7)


def copy_rule(fy: str) -> str:
    """That rule in words, for the screen."""
    if is_2025_act_year(fy):
        return ("The declaration goes to the prescribed income-tax authority by the seventh of the month after the quarter it was "
                "received in ends (s.393(7) of the 2025 Act, as substituted by the Finance Act 2026).")
    return "A copy goes to the Commissioner by the seventh of the month after the one it was received in (s.197A(2) of the 1961 Act)."


@dataclass(frozen=True)
class ExemptionReading:
    applies: Optional[bool]
    limit_paise: Optional[int]
    sentence: str


def _limit_for(fy: str, regime: str) -> Optional[int]:
    rates = statutory_rates.RATES_BY_FY.get(fy)
    if rates is None:
        return None
    slabs = rates.new_regime_slabs if regime == "new" else rates.old_regime_slabs_general
    first = slabs[0]
    return first.upto_paise if first.rate_percent == 0 else None


@dataclass(frozen=True)
class DeclaredIncome:
    """What is known of the incomes a declarant has declared for in a year, as the limit test needs it: all of them together.

    `aggregate_paise` is what this declaration itself says the total is (row 12 of Form No. 121: this one and every other filed in the
    year), or None where it is not recorded. `others_aggregate_paise` is the highest total on another declaration the same person gave this
    payer for the year, which a later form raises. `held_paise` is the payer's own sum of row 10 over `held_count` declarations, this one
    among them. The last two can only ever show that the limit is passed; that it is NOT passed is known from the total alone."""
    declared_paise: Optional[int]
    aggregate_paise: Optional[int]
    others_aggregate_paise: Optional[int] = None
    held_paise: int = 0
    held_count: int = 1


def aggregate_problem(declared_paise: Optional[int], aggregate_paise: Optional[int]) -> Optional[str]:
    """Why this cannot be the year's total, or None."""
    if declared_paise is not None and aggregate_paise is not None and aggregate_paise < declared_paise:
        return ("The total of all the income declared for in the year includes this declaration's own, so it is not less than "
                f"{rupee_whole_text(declared_paise)}.")
    return None


def _largest_known(income: DeclaredIncome, form_row: str) -> tuple[int, str]:
    """(the highest figure known to fall within the year's total, what it is in words)."""
    known = [(income.aggregate_paise, f"all the income this person has declared for in the year{form_row}"),
             (income.others_aggregate_paise, "all the income this person has declared for in the year, on another of their declarations here"),
             (income.held_paise if income.held_count > 1 else None,
              f"the income in the {income.held_count} declarations this person has given this client for the year"),
             (income.declared_paise, "the income in this declaration alone")]
    return max(((paise, words) for paise, words in known if paise is not None), key=lambda k: k[0], default=(0, ""))


def exemption_reading(*, fy: str, regime: Optional[str], aged_sixty_or_more: Optional[bool], income: DeclaredIncome) -> ExemptionReading:
    """Whether the declaration's limit test is met, on the regime the CA recorded, or why it cannot be said.

    WHAT IS MEASURED (POST-A-936). The Note to s.393(6) sets "the aggregate of amounts of any income or sum of the nature referred to" in the
    Table against the limit, s.197A(1B) "the aggregate of the amounts of such incomes", and Form No. 121's own declaration (iv) and Note 11
    say the same of row 12. Until 27-12-2026 one declaration's own income was compared, so a person with Rs 2,00,000 of interest and
    Rs 2,00,000 of rent was told each was within Rs 2,50,000 when the two together are not, and the payer who relied on it owed the tax."""
    new_act = is_2025_act_year(fy)
    law = "the Note to s.393(6)" if new_act else "s.197A(1B)"
    form_row = " (row 12 of the form)" if new_act else ""
    if aged_sixty_or_more is True:
        return ExemptionReading(None, None, (
            f"A resident individual of sixty or more is outside the limit test in {law}, so the declaration is not measured "
            "against an exemption limit."))
    if regime not in REGIMES:
        return ExemptionReading(None, None, (
            f"{law[0].upper() + law[1:]} excludes a declaration where all the incomes of these kinds in the year, added together, exceed "
            "the maximum amount not chargeable to tax. The Kerala High Court (South Indian Bank v. ITO, 25-11-2025) reads that as the "
            "basic exemption limit, and no source says which regime's: record the regime this declarant follows to have the test applied."))
    limit = _limit_for(fy, regime)
    if limit is None:
        return ExemptionReading(None, None, (
            f"No {regime}-regime exemption limit is held for tax year {fy}, so the test in {law} is not applied here; check the "
            "total declared for against that year's limit."))
    known, what = _largest_known(income, form_row)
    gap = statutory_rates.fy_rate_gap(fy)
    tail = f" {gap}" if gap else ""
    limit_words = f"the {regime}-regime basic exemption limit for tax year {fy}, {rupee_whole_text(limit)}"
    if known > limit:
        return ExemptionReading(False, limit, (
            f"{rupee_whole_text(known)}, {what}, is above {limit_words}, so under {law} the declaration does not apply and "
            "tax is deducted as usual." + tail))
    if income.aggregate_paise is None:
        return ExemptionReading(None, limit, (
            f"Not tested. {law[0].upper() + law[1:]} measures all the income this person has declared for in the year{form_row}, with "
            f"every payer, against {limit_words}. Record that total to have the test applied." + tail))
    return ExemptionReading(True, limit, (
        f"{rupee_whole_text(known)}, {what}, is within {limit_words} (the regime as recorded by the CA)." + tail))
