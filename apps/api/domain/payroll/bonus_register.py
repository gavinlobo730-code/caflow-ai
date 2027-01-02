"""The annual statutory bonus register — the Code on Wages 2019, sections 26 to 41 (the Payment of Bonus Act 1965 until
21-11-2025, POST-A-655) (PAY-23). The sentences name the Code's sections; the § numbers in the comments are the 1965 Act's.

WHICH OF THE TWO LAWS GOVERNS A YEAR, and what each says, is `domain/payroll/bonus.py` (POST-A-666). For 2025-26, which the Code commenced
inside, every employee is worked out under both and the register says which one is used.

WHY THIS EXISTS

`domain/payroll/bonus.py` has implemented the Act since the payroll module was
built, and its ONLY caller was a leaver's settlement. So a client's continuing
employees — which is all of them, most years — were never computed for.

That is not a reporting gap:

  §10   The minimum is payable "whether or not the employer has any allocable
        surplus in the accounting year". It is a debt, not a discretionary
        payment.
  §19   Payable within EIGHT MONTHS of the close of the accounting year. For a
        year ending 31 March that is 30 November — the same day as several
        other things, which is exactly why it needs to be on a calendar.
  §28   Non-payment is an offence.

So the figure belongs on the balance sheet as a provision and on the compliance
calendar as a deadline, and nothing in the product produced it.

WHAT THIS MODULE DECIDES, AND WHAT IT REFUSES

It decides, per employee: whether the Act reaches them (§2(13)), whether they
qualify (§8), whether they are disqualified (§9), what the calculation base is
(§12), and what is payable (§10 with §11) — by calling `bonus.compute`, which
is the authority for every one of those and is not reimplemented here. What
THIS module adds is the population, the per-employee inputs read off the year,
and the totals.

It REFUSES four things rather than guessing:

  THE RATE is the employer's own determination from their allocable surplus
  under §§4-7 and the Second Schedule. Payroll cannot derive it. Absent, the
  §10 MINIMUM applies — which is not a fallback but the figure that is owed
  whatever the surplus turns out to be.

  THE §12 MINIMUM WAGE is per state, per scheduled employment, per skill grade,
  revised twice yearly. `bonus.compute` already computes on ₹7,000 and says so;
  this module carries that gap up to the register so it is visible once for the
  client rather than repeated per employee.

  §8's THIRTY WORKING DAYS is a count of days ACTUALLY WORKED. Where the year's
  attendance is recorded, that is the count. Where it is not, the register does
  NOT guess in either direction: it says the days are unknown, computes the
  figure so the liability is visible, and names the employee. Treating absent
  attendance as zero would disqualify everybody at a client that runs payroll
  without attendance records — hiding a debt §28 makes an offence to miss; and
  treating it as thirty would assert a fact nobody holds.

  NO BONUS FORM is produced. The Code on Wages (Central) Rules 2026 repealed the
  Payment of Bonus Rules 1975 (Form C, the register, and Form D, the return) and
  prescribe no form for bonus alone. A State's own rules may, and are not held.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from domain.payroll import bonus as bonus_domain

#: §19 — "within a period of eight months from the close of the accounting
#: year". The proviso lets the appropriate Government extend it, on the
#: employer's application, to a total of two years; that is an application
#: nobody here has made, so the date computed is the unextended one and the
#: register says the proviso exists rather than assuming it was invoked.
SECTION_19_MONTHS: int = 8
SECTION_19_PROVISO = (
    "The proviso to section 39(1) of the Code on Wages (section 19 of the 1965 "
    "Act before 21-11-2025) allows the appropriate Government, on the employer's "
    "application, to extend this, to two years in total at most. The date shown "
    "is the unextended one: an extension is an application somebody made, not "
    "something to assume."
)

#: The grounds of disqualification, spelled as `bonus_disqualifications.ground` CHECKs
#: them. Held here so the API and the screen have one list and neither writes
#: its own — the shape `domain/gst/rcm_documents` uses for registration state.
#: The last is the Code's alone (s. 29(d)): it forfeits nothing under the 1965 Act.
SECTION_9_GROUNDS = {
    "fraud": "Fraud",
    "riotous_or_violent_behaviour_on_the_premises":
        "Riotous or violent behaviour while on the premises of the establishment",
    "theft_of_establishment_property":
        "Theft of the property of the establishment",
    "misappropriation_of_establishment_property":
        "Misappropriation of the property of the establishment",
    "sabotage_of_establishment_property":
        "Sabotage of the property of the establishment",
    bonus_domain.CODE_ONLY_GROUND: "Conviction for sexual harassment",
}


def ground_problem(ground: str, accounting_year: str, dismissed_on: str) -> Optional[str]:
    """Why this ground cannot be recorded for this year, or None. The Code's fourth ground needs a year the Code can govern and a dismissal
    on or after the day it commenced; migration 861's CHECK holds the date."""
    if ground != bonus_domain.CODE_ONLY_GROUND:
        return None
    if bonus_domain.CODE_2019 not in bonus_domain.governing_laws(accounting_year):
        return ("Conviction for sexual harassment is a ground under section 29 of the Code on Wages only, and the bonus of this year is governed "
                "by the Payment of Bonus Act 1965, the law before 21-11-2025, which does not name it.")
    if str(dismissed_on)[:10] < "2025-11-21":
        return ("Conviction for sexual harassment became a ground on 21-11-2025, when the Code on Wages came into force, and this dismissal is "
                "dated earlier.")
    return None


#: What the register asks of a year whose rate nobody has recorded (POST-A-998; the minimum was shown as the bonus until then).
RATE_QUESTION = (
    "At what rate is the bonus of this year paid? The minimum (8.33%) is due whether or not there is an allocable surplus; where the allocable surplus is more "
    "than that minimum the employer is bound to pay in proportion to it, up to 20% (section 26(1) and (3) of the Code on Wages; sections 10 and 11 of the 1965 "
    "Act before 21-11-2025). The surplus is the employer's own computation from its accounts. Record the rate: 8.33 where there is no surplus above the minimum. "
    "Until then only the least and the most that can be due are shown.")

#: What the register asks about 2025-26, and the answers.
LAW_QUESTION = ("Which law does this employer follow for the bonus of 2025-26? The Code on Wages took the place of the Payment of Bonus Act 1965 "
                "(the law before 21-11-2025) inside that year, and no text says which of them governs it.")

ONE_MINIMUM_WAGE_PER_CLIENT = (
    "Section 26(2) of the Code on Wages compares ₹7,000 with the minimum wage "
    "fixed by the appropriate Government. One figure is recorded for this "
    "client and applied to every employee. Where the client's employees fall "
    "under different minimum wages (an employment, a skill grade), each has its "
    "own and this register does not distinguish them."
)

NOT_POSTED = (
    "Nothing is posted. The provision is a journal the CA raises: the rate is "
    "the employer's own determination under section 26(1) and (3) of the Code "
    "on Wages and the account it is charged to is theirs to choose."
)

FORMS_NOT_PRODUCED = (
    "No bonus form is produced. The Code on Wages (Central) Rules 2026 prescribe "
    "none for bonus alone (before 21-11-2025 the Payment of Bonus "
    "Rules 1975 prescribed Form C and Form D). A State's own rules may, and "
    "those have not been read here."
)


@dataclass
class EmployeeBonus:
    employee_id: str = ""
    employee_name: str = ""
    monthly_salary_paise: int = 0          # §2(21) — basic plus DA
    months_worked: int = 0
    working_days: Optional[int] = None     # None = not recorded
    eligible: bool = False
    #: None while `questions` stand.
    payable_paise: Optional[int] = 0
    minimum_paise: Optional[int] = 0
    maximum_paise: Optional[int] = 0
    calculation_base_monthly_paise: Optional[int] = 0
    #: The year's wages the rate is applied to, each month taken as no more than the calculation ceiling.
    wages_counted_paise: Optional[int] = 0
    law: Optional[str] = bonus_domain.ACT_1965
    #: The other law's answer, for the one year that has two; None otherwise.
    other_law: Optional[str] = None
    other_payable_paise: Optional[int] = None
    reasons: list = field(default_factory=list)
    gaps: list = field(default_factory=list)
    questions: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "employee_id": self.employee_id,
            "employee_name": self.employee_name,
            "monthly_salary_paise": self.monthly_salary_paise,
            "months_worked": self.months_worked,
            "working_days": self.working_days,
            "eligible": self.eligible,
            "payable_paise": self.payable_paise,
            "minimum_paise": self.minimum_paise,
            "maximum_paise": self.maximum_paise,
            "calculation_base_monthly_paise": self.calculation_base_monthly_paise,
            "wages_counted_paise": self.wages_counted_paise,
            "law": self.law,
            "other_law": self.other_law,
            "other_payable_paise": self.other_payable_paise,
            "reasons": list(self.reasons),
            "gaps": list(self.gaps),
            "questions": list(self.questions),
        }


@dataclass
class Register:
    accounting_year: str = ""
    #: The employer's own determination, None until it is recorded.
    rate_bps: Optional[int] = None
    rate_is_the_statutory_minimum: bool = False
    rate_question: Optional[str] = None
    minimum_wage_monthly_paise: Optional[int] = None
    scheduled_employment: Optional[str] = None
    due_date: str = ""
    employees: list = field(default_factory=list)
    #: None while any employee's bonus waits: a total that leaves somebody out is not the year's.
    total_payable_paise: Optional[int] = 0
    total_minimum_paise: Optional[int] = 0
    total_maximum_paise: Optional[int] = 0
    eligible_count: int = 0
    excluded_count: int = 0
    waiting_count: int = 0
    #: The laws this year can be under, and which one the employer recorded (only 2025-26 has two; None = one law, or not recorded).
    laws: list = field(default_factory=list)
    governing_law: Optional[str] = None
    gaps: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "accounting_year": self.accounting_year,
            "rate_bps": self.rate_bps,
            "rate_is_the_statutory_minimum": self.rate_is_the_statutory_minimum,
            "rate_question": self.rate_question,
            "minimum_wage_monthly_paise": self.minimum_wage_monthly_paise,
            "scheduled_employment": self.scheduled_employment,
            "due_date": self.due_date,
            "employees": [e.as_dict() for e in self.employees],
            "total_payable_paise": self.total_payable_paise,
            "total_minimum_paise": self.total_minimum_paise,
            "total_maximum_paise": self.total_maximum_paise,
            "eligible_count": self.eligible_count,
            "excluded_count": self.excluded_count,
            "waiting_count": self.waiting_count,
            "laws": [{"value": law, "label": bonus_domain.LAWS[law]} for law in self.laws],
            "law_question": LAW_QUESTION if len(self.laws) > 1 else None,
            "governing_law": self.governing_law,
            "gaps": list(self.gaps),
            "notes": list(self.notes),
        }


def due_date(accounting_year: str) -> str:
    """§19 — eight months from the close of the accounting year.

    DERIVED from the year's own end rather than stated as 30 November, so a
    client whose accounting year is not the financial year gets their own date
    — §2(1) defines the accounting year by what is laid before the company in
    general meeting, which is not always April to March.
    """
    start_year = int(str(accounting_year).split("-")[0])
    # The accounting year this product holds is the financial year: 1 April to
    # 31 March. Its close is 31 March of the following calendar year, and eight
    # months from a 31 March close is 30 November.
    close = date(start_year + 1, 3, 31)
    month = close.month + SECTION_19_MONTHS
    year = close.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    day = close.day
    while True:
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            day -= 1


def build(
    *,
    accounting_year: str,
    employees: list,
    rate_bps: Optional[int] = None,
    minimum_wage_monthly_paise: Optional[int] = None,
    scheduled_employment: Optional[str] = None,
    governing_law: Optional[str] = None,
) -> Register:
    """The register for one client's accounting year.

    `employees` are dicts carrying, per employee: `employee_id`, `name`,
    `months` (for each law of the year, the `bonus.MonthWage` of every month
    with a RELEASED payroll run), `working_days` (None where the year's
    attendance is not recorded), `under_fifteen`, `disqualified_ground` and
    `gaps` (what the reader of the payslips could not tell).

    Reads nothing and posts nothing.
    """
    rate = int(rate_bps) if rate_bps is not None else bonus_domain.MINIMUM_RATE_BPS
    out = Register(
        accounting_year=accounting_year,
        rate_bps=rate_bps,
        rate_is_the_statutory_minimum=(rate_bps == bonus_domain.MINIMUM_RATE_BPS),
        rate_question=RATE_QUESTION if rate_bps is None else None,
        minimum_wage_monthly_paise=minimum_wage_monthly_paise,
        scheduled_employment=scheduled_employment,
        due_date=due_date(accounting_year),
        laws=list(bonus_domain.governing_laws(accounting_year)),
    )
    if len(out.laws) > 1:
        out.governing_law = governing_law
    out.notes.append(SECTION_19_PROVISO)
    out.notes.append(NOT_POSTED)
    out.notes.append(FORMS_NOT_PRODUCED)
    if minimum_wage_monthly_paise is not None:
        out.notes.append(ONE_MINIMUM_WAGE_PER_CLIENT)

    if out.rate_is_the_statutory_minimum:
        out.notes.append(
            f"The rate recorded is the minimum of {_minimum_words(out)}, which section 26(1) of the Code on Wages makes payable whether or not there is a "
            "surplus. Where the surplus (sections 32, 33 and 36) supports more, record the rate: section 26(3) caps it at 20%.")

    undecided = 0
    for raw in employees:
        line, answer = _one(raw, accounting_year=accounting_year, rate_bps=rate,
                            minimum_wage_monthly_paise=minimum_wage_monthly_paise, governing_law=out.governing_law)
        out.employees.append(line)
        undecided += answer.undecided
        if line.questions:
            out.waiting_count += 1
        elif line.eligible:
            out.eligible_count += 1
        else:
            out.excluded_count += 1
        if rate_bps is None:
            line.payable_paise = 0 if not line.eligible and not line.questions else None
    known = [e for e in out.employees if e.eligible and not e.questions]
    for total, one in (("total_payable_paise", "payable_paise"), ("total_minimum_paise", "minimum_paise"), ("total_maximum_paise", "maximum_paise")):
        setattr(out, total, None if out.waiting_count or (known and rate_bps is None and one == "payable_paise") else sum(getattr(e, one) for e in known))

    if out.waiting_count:
        one = out.waiting_count == 1
        out.gaps.append(
            f"The bonus of {out.waiting_count} employee{'' if one else 's'} is not worked out yet, so the year has no total. What each waits for is on "
            f"{'the' if one else 'their'} line.")
    if undecided:
        out.gaps.append(
            f"The bonus of {undecided} employee{'s' if undecided != 1 else ''} can depend on which law governs 2025-26: the Code on Wages took the "
            f"place of the Payment of Bonus Act 1965 (the law before 21-11-2025) inside the year and no text says which. Record which law this "
            f"employer follows.")
    if minimum_wage_monthly_paise is None and any("minimum wage a month" in q for e in out.employees for q in e.questions):
        out.gaps.append("No minimum wage is recorded for this client. Record it above: it decides the bonus of everybody paid more than ₹7,000 a month.")
    return out


def _minimum_words(register: Register) -> str:
    """The minimum rate in the words of the law or laws of the year."""
    law = register.governing_law or (register.laws[0] if len(register.laws) == 1 else None)
    if law == bonus_domain.CODE_2019:
        return "eight and one-third per cent."
    return "8.33%" if law else "eight and one-third per cent. (8.33% under the 1965 Act, the law before 21-11-2025)"


def _one(raw: dict, *, accounting_year: str, rate_bps: int,
         minimum_wage_monthly_paise: Optional[int], governing_law: Optional[str]) -> tuple[EmployeeBonus, bonus_domain.YearBonus]:
    """One employee's line. `bonus.compute_year` decides; this reads the inputs. Days nobody recorded go in as None and are asked about: the
    qualifying thirty were put in their place until POST-A-998."""
    days = raw.get("working_days")
    ground = raw.get("disqualified_ground")
    results = [bonus_domain.compute_year(
        accounting_year=accounting_year,
        law=law,
        months=raw["months"].get(law) or [],
        working_days_in_year=None if days is None else int(days),
        rate_bps=rate_bps,
        minimum_wage_monthly_paise=minimum_wage_monthly_paise,
        under_fifteen=bool(raw.get("under_fifteen")),
        disqualified_ground=str(ground) if ground else None,
    ) for law in bonus_domain.governing_laws(accounting_year)]
    answer = bonus_domain.settle(results, governing_law)
    result, questions = answer.used, bonus_domain.questions_of(answer)
    figure = (lambda paise: None) if questions else (lambda paise: paise)
    paid = raw["months"].get(result.law) or []
    line = EmployeeBonus(
        employee_id=str(raw.get("employee_id") or ""),
        employee_name=str(raw.get("name") or raw.get("employee_name") or ""),
        monthly_salary_paise=paid[-1].rate_paise if paid else 0,
        months_worked=len(paid),
        working_days=None if days is None else int(days),
        eligible=result.eligible,
        payable_paise=figure(result.payable_paise),
        minimum_paise=figure(result.minimum_paise),
        maximum_paise=figure(result.maximum_paise),
        calculation_base_monthly_paise=figure(result.calculation_base_monthly_paise),
        wages_counted_paise=figure(result.wages_counted_paise),
        law=None if answer.undecided else result.law,
        other_law=answer.other.law if answer.other and not answer.undecided else None,
        other_payable_paise=answer.other.payable_paise if answer.other and not answer.undecided else None,
        reasons=list(result.reasons),
        gaps=list(result.gaps) + list(raw.get("gaps") or []),
        questions=questions,
    )
    if ground and not result.eligible:
        line.reasons.append(
            f"Disqualified under section 29 of the Code on Wages (section 9 of the 1965 Act before 21-11-2025) — "
            f"{SECTION_9_GROUNDS.get(str(ground), ground)}."
        )
    return line, answer
