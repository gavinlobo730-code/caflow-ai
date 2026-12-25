"""Salary from another employer in the same year, and the tax that employer deducted from it (POST-A-084).

WHAT THE LAW ASKS (each text read 25-12-2026, docs/compliance/sources/income-tax/)
  * Income-tax Act 1961 s.192(2): an assessee employed "simultaneously under more than one employer" or who "has held successively
    employment under more than one employer" may furnish to one of them "such details of the income under the head 'Salaries' due or
    received by him from the other employer or employers, the tax deducted at source therefrom and such other particulars, in such
    form and verified in such manner as may be prescribed, and thereupon the person responsible for making the payment ... shall
    take into account the details so furnished for the purposes of making the deduction under sub-section (1)".
  * Rule 26A(1) of the Income-tax Rules 1962: the form is Form No. 12B.
  * Income-tax Act 2025 s.392(4)(a): the employer "shall take into account the following particulars furnished by the assessee, at
    his option ... (i) any income under the head 'Salaries' due or received by the assessee, from any other employer or employers
    during the tax year; ... (v) any tax deducted or collected at source under this Chapter for the same tax year".
  * Rule 204(1) of the Income-tax Rules 2026: the form is Form No. 122.
  * The 24Q statement's own arithmetic (Protean's file format for the Q4 salary detail record, version 7.5, stored under
    docs/compliance/sources/protean/): "Total amount of salary (338 + 339)" where 338 is the "Taxable Amount on which tax is deducted
    by the current employer" and 339 the "Reported Taxable Amount on which tax is deducted by previous employer(s)"; the income
    chargeable under the head Salaries is that total less the section 16 deductions and the section 10 exemptions; and the "Total
    amount of tax deducted ... for the whole year" adds the "Reported amount of tax deducted at source by other employer(s) (income
    in respect of which included in computing total taxable income ...)" to the current employer's.

WHAT A RECORD IS
  One row per other employer per financial year, as the employee furnished it: the reported salary (column 339's figure: after any
  exemption that employer allowed, BEFORE the standard deduction, which is given once on the year's total), the tax that employer
  deducted (column 388's), and any professional tax it deducted (s.16(iii) is "any sum paid by the assessee on account of a tax on
  employment", whoever deducted it). It is a fact about somebody else's payroll: nothing is posted, no slip is made, and this
  employer remits none of it.

WHAT IT IS NOT
  The opening position (`opening_position.py`, POST-A-082) is THIS employer's own pay before the product ran. A previous
  employer's salary is not this employer's month: it adds to the year's estimated salary and to the tax already deducted, and
  never to the months this employer has paid, which is what the s.192(3) spread counts.

FROM WHEN IT COUNTS
  "Thereupon": from the month the employee furnished it. A run for an earlier month does not take it, because the employer could
  not have.

ONE READING IS NOT SETTLED, AND NOTHING IS ASSUMED ON IT (`floor_applies`)
  s.392(4)(b) of the 2025 Act: "the tax deductible from income under the head 'Salaries' shall not be reduced in any case, except
  on account of (i) loss under the head 'Income from house property'; and (ii) the tax deducted and collected as per other
  provisions of this Chapter." The 1961 Act carried that bar in the proviso to s.192(2B), about OTHER income only. Whether the 2025
  Act's wording stops the other employer's particulars from lowering this employer's deduction below what its own salary bears
  (which happens when the other employer deducted more than the top-slice tax on its salary) is not answered by any text held.
  So from tax year 2026-27, where the particulars would lower a month's tax below this employer's stand-alone figure, the month is
  withheld on the stand-alone figure, the slip keeps both figures, and the run names it. For a year under the 1961 Act the
  particulars are taken as furnished.

Pure and side-effect free.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping, Optional

from domain.tds import vocabulary
from domain.tds.deductor import TAN_RE

AMOUNT_FIELDS = ("salary_paise", "tds_paise", "professional_tax_paise")
MAX_NAME_LENGTH = 200
MAX_NOTE_LENGTH = 500


def _under_the_2025_act(fy: Optional[str]) -> bool:
    """Whether the year is one the Income-tax Act 2025 governs (a tax year beginning on or after 1 April 2026, its s.1(3)). Which
    Act governs a year is `domain/tds/vocabulary`'s to say and nobody else's; a missing year is not such a year."""
    return bool(fy) and vocabulary.act_for_fy(str(fy)) == vocabulary.ACT_2025


def form_for(fy: Optional[str]) -> tuple[str, str, str]:
    """(the form's name, the rule that prescribes it, the section that makes the employer take it into account) for the YEAR the
    salary belongs to, never today's date: a FY 2025-26 record stays Form 12B."""
    if _under_the_2025_act(fy):
        return vocabulary.other_employer_particulars(fy_label=str(fy))
    return vocabulary.other_employer_particulars(event_date=date(2026, 3, 31))


def floor_applies(fy: Optional[str]) -> bool:
    """Whether the year is one where the open reading of s.392(4)(b) is in play (module docstring)."""
    return _under_the_2025_act(fy)


def _a_date(value: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        # Not a date: None, and the caller names the field to the person. Nothing is substituted.
        return None


def _amount_problems(body: Mapping[str, Any]) -> list[str]:
    words = {"salary_paise": "The salary reported", "tds_paise": "The tax deducted",
             "professional_tax_paise": "The professional tax deducted"}
    return [f"{words[f]} must be a whole number of paise, zero or more." for f in AMOUNT_FIELDS if not _is_paise(body.get(f))]


def _is_paise(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _period_problems(body: Mapping[str, Any], fy: str) -> list[str]:
    start_year = int(fy[:4])
    fy_start, fy_end = date(start_year, 4, 1), date(start_year + 1, 3, 31)
    begun, ended = _a_date(body.get("period_from")), _a_date(body.get("period_to"))
    if begun is None or ended is None:
        return ["The period of the other employment needs a first day and a last day (YYYY-MM-DD)."]
    problems = []
    if ended < begun:
        problems.append("The other employment's last day is before its first day.")
    if not (fy_start <= begun <= fy_end and fy_start <= ended <= fy_end):
        problems.append(f"The period must lie inside the financial year {fy} (1 April {start_year} to 31 March {start_year + 1}): "
                        f"only that year's salary from the other employer is taken into this year's tax.")
    return problems


def validate(body: Mapping[str, Any], *, fy: str, today: date) -> list[str]:
    """Every problem with one record, in a CA's words. Empty means acceptable. `today` is the Indian day."""
    problems: list[str] = []
    name = str(body.get("employer_name") or "").strip()
    if not name:
        problems.append("Name the other employer.")
    elif len(name) > MAX_NAME_LENGTH:
        problems.append(f"The other employer's name is longer than {MAX_NAME_LENGTH} characters.")
    tan = str(body.get("employer_tan") or "").strip().upper()
    if tan and not TAN_RE.match(tan):
        problems.append("The other employer's TAN is four letters, five digits and a letter (leave it blank if it is not known).")
    problems.extend(_period_problems(body, fy))
    amounts = _amount_problems(body)
    problems.extend(amounts)
    if not amounts:
        if body["salary_paise"] == 0:
            problems.append("The salary reported is nil, so there is nothing to take into account: leave the record out.")
        if body["tds_paise"] > body["salary_paise"]:
            problems.append("The tax deducted by the other employer is more than the salary reported from it.")
        if body["professional_tax_paise"] + body["tds_paise"] > body["salary_paise"]:
            problems.append("The tax and professional tax deducted add up to more than the salary reported.")
    furnished = _a_date(body.get("furnished_on"))
    start_year = int(fy[:4])
    if furnished is None:
        problems.append("Say the day the employee furnished these particulars (YYYY-MM-DD): they count from that month.")
    elif furnished > today:
        problems.append("The day the employee furnished the particulars is in the future.")
    elif not (date(start_year, 4, 1) <= furnished <= date(start_year + 1, 3, 31)):
        problems.append(f"The particulars are taken into the deductions made in {fy}, so the day they were furnished must be in "
                        f"that year (1 April {start_year} to 31 March {start_year + 1}).")
    note = body.get("source_note")
    if note is not None and len(str(note)) > MAX_NOTE_LENGTH:
        problems.append(f"The note is longer than {MAX_NOTE_LENGTH} characters.")
    return problems


@dataclass(frozen=True)
class Reported:
    """What an employee's other employers reported for one year, added up over the records that count for a run month."""
    salary_paise: int = 0
    tds_paise: int = 0
    professional_tax_paise: int = 0
    employers: int = 0


def applies(record: Mapping[str, Any], month: str) -> bool:
    """A record counts for a run month on or after the month it was furnished in ("thereupon", s.192(2))."""
    return str(record.get("furnished_on"))[:7] <= month[:7]


def reported_for(records: Iterable[Mapping[str, Any]], month: str) -> dict[str, Reported]:
    """{employee id: Reported} over the records of one financial year that count for the run month."""
    out: dict[str, Reported] = {}
    for r in records:
        if not applies(r, month):
            continue
        emp = str(r.get("employee_id"))
        was = out.get(emp, Reported())
        out[emp] = Reported(was.salary_paise + int(r.get("salary_paise") or 0),
                            was.tds_paise + int(r.get("tds_paise") or 0),
                            was.professional_tax_paise + int(r.get("professional_tax_paise") or 0),
                            was.employers + 1)
    return out


@dataclass(frozen=True)
class MonthTax:
    """One month's tax where another employer's particulars were furnished.

    `tds_paise` is what is withheld. `with_particulars_paise` is the month's figure with the particulars taken as furnished, and
    `stand_alone_paise` the figure on this employer's salary alone; `held_at_stand_alone` says the first was the lower one in a
    year where s.392(4)(b)'s reading is open, so the second was withheld."""
    tds_paise: int
    with_particulars_paise: int
    stand_alone_paise: int
    held_at_stand_alone: bool


def month_tax(*, with_particulars_paise: int, stand_alone_paise: int, fy: Optional[str]) -> MonthTax:
    """Which of the two figures a month withholds (module docstring, "ONE READING IS NOT SETTLED")."""
    held = floor_applies(fy) and with_particulars_paise < stand_alone_paise
    return MonthTax(stand_alone_paise if held else with_particulars_paise, with_particulars_paise, stand_alone_paise, held)


def held_sentence(name: str, month: str, with_particulars_paise: int, stand_alone_paise: int) -> str:
    """Said on the run for an employee whose month was held at the stand-alone figure."""
    from domain.money_sentence import rupee_whole_text
    return (f"{name}: the salary and tax another employer reported would lower the {month} deduction to "
            f"{rupee_whole_text(with_particulars_paise)}, below the {rupee_whole_text(stand_alone_paise)} this employer's own "
            f"salary bears. Section 392(4)(b) of the Income-tax Act 2025 says the tax deductible from salary \"shall not be reduced "
            f"in any case\" except for a house-property loss and tax deducted under other provisions, and whether that reaches "
            f"another employer's particulars is not confirmed, so nothing is reduced: {rupee_whole_text(stand_alone_paise)} is "
            f"withheld. Any excess is refunded on the employee's own return.")
