"""
Gratuity — section 53 of the Code on Social Security, 2020, and its tax under the Income-tax Act of the year.

THE DATE THE EMPLOYEE LEAVES DECIDES THE WAGE IT IS WORKED ON (POST-C-132, 25-12-2026; POST-A-526 before it)

    The Code repealed the Payment of Gratuity Act, 1972 from 21-11-2025 (section 164(1)) and the Social Security (Central) Rules, 2026
    (G.S.R. 344(E), rules 31 to 34) took the place of the Act's Central Rules. The formula is the same in section 53 (fifteen days'
    wages for every completed year of service or part of a year over six months, a daily wage of the monthly wage over twenty-six, five
    years' continuous service). The WAGE is not:

      * leaving before 21-11-2025: basic pay plus dearness allowance, the repealed Act's "wages" (its section 2(s));
      * leaving on or after 21-11-2025: the Code's wages, defined once in section 2(88): everything paid except the listed exclusions
        (house rent allowance and travelling concession are the two a salary here carries), and the part of those exclusions above
        one-half of all pay counts as wages too. `domain/payroll/wage_base` is that arithmetic and the caller passes its answer in. It
        is worked on the RATE of pay in force ("based on the rate of wages last drawn", 53(2)), never on a month cut by loss of pay.

    That the new wage governs the whole service of anyone leaving from that day is the Ministry of Labour's published answer
    (compilation of FAQs of 25-10-2026, questions 102, 106, 107 and 128, stored). It is the Ministry's view and not law, so every
    settlement with a gratuity says so and gives the figure on basic pay and dearness allowance beside it.

    THE CEILING of Rs 20,00,000 is S.O. 1420(E) of 29-03-2018 under the repealed Act. Section 53(3) leaves the amount to a notification;
    section 164(2)(a) of the Code keeps the old Act's notifications in force, and question 129 answers "Yes" to whether the cap remains.
    THE NUMBER OF DAYS stays fifteen: section 53(2)'s own figure, which question 71 repeats; no notification of another has been read.

    A FIXED-TERM EMPLOYEE'S FIVE YEARS ARE WAIVED ON THE EXPIRY OF THE TERM, AND WHAT LEAVING EARLY DOES HAS TWO READINGS

        Section 53(1)(d) makes gratuity payable "on termination of his contract period under fixed term employment", and its second
        proviso says "the completion of continuous service of five years shall not be necessary where the termination of the employment
        of any employee is due to death or disablement or expiration of fixed term employment". Rule 33(1)(a) of the Social Security
        (Central) Rules, 2026 adds, in its own second proviso: "an employee on fixed term employment shall be eligible for gratuity, if
        he renders service under the contract for a period of at least one year and for subsequent period in excess of six months and
        more, but less than one year, shall be rounded off to one additional year". The third proviso to section 53(2) makes the
        gratuity pro rata, which is the same formula over the service rendered. So an employee RECORDED AS ON FIXED-TERM EMPLOYMENT
        whose employment ENDS BY THE EXPIRY OF THE TERM needs ONE completed year, not five (`fixed_term=True, fixed_term_expired=True`).

        One who resigns or is dismissed BEFORE the term ends is where the texts part. The section's words waive the five years only on
        the expiry. The Ministry, asked "Is gratuity payable where a fixed-term employee exits before completion of the contracted
        tenure?" (question 76), answers that such an employee is eligible after one year under the contract. This module does not pick:
        it applies the section's words and names the amount on the other reading in the reason, and `one_year_before_expiry=True` is the
        CA's own recorded choice to pay on the Ministry's reading (section 53(5) lets an employer give better terms than the section).
        Every input is a fact somebody states and none is inferred: `fixed_term` is recorded on the employee, and `fixed_term_expired`
        is stated by whoever records the settlement or read from the contract's recorded end date having been reached
        (`fixed_term_has_expired`). Service is counted from the joining date, so it is taken as service under the one contract.

    Everything below that quotes "§4" or "§2(s)" quotes the repealed Act, where the formula came from.

TWO DIFFERENT QUESTIONS, AND THEY HAVE DIFFERENT ANSWERS

    What is PAYABLE — section 53 of the Code (the repealed Act's §4). A statutory entitlement:
    fifteen days' wages for every completed year of service, on the wages last
    drawn, subject to the ceiling (the repealed Act's §4(3), section 53(3) now).

    What is TAXABLE — IT Act 1961 §10(10), and section 19(1) of the Income-tax Act,
    2025 from FY 2026-27. A relief computed separately, with its own limit.

They are routinely conflated, and the conflation is invisible because both
numbers look like "the gratuity". An employer who pays more than the Act
requires — many do — owes tax on the excess above the §10(10) exemption, and a
payroll system that exempts whatever it paid understates the employee's income.

WHAT THE REPEALED ACT'S §4 SAID, WHICH SECTION 53 REPEATS (the ceiling and the wages excepted, above)

  §4(1)  Gratuity is payable on termination after FIVE YEARS of continuous
         service — on superannuation, retirement or resignation, or on death or
         disablement. The five-year condition "shall not be necessary where the
         termination is due to death or disablement", which is the exception
         this module models rather than a rounding case: refusing gratuity to a
         family because the employee died in year four is the failure mode.

  §4(2)  "fifteen days' wages based on the rate of wages last drawn ... for
         every completed year of service or part thereof in excess of six
         months". The daily rate is the monthly wage divided by TWENTY-SIX, not
         thirty — the Act's explanation says so for monthly-rated employees, and
         26 rather than 30 is worth about 15% of the answer.

  §4(3)  The ceiling. ₹20,00,000 since Notification S.O. 1420(E) of 29-03-2018.

  §2(s)  "Wages" means all emoluments earned in accordance with the terms of
         employment — basic and dearness allowance — and expressly EXCLUDES
         bonus, commission, house rent allowance, overtime and any other
         allowance. So a gratuity under the repealed Act is on Basic + DA. This
         is the part section 53 does NOT repeat (top of this file).

WHAT §10(10) SAYS

  §10(10)(ii)  Employees COVERED by the Act: exempt to the least of the actual
               gratuity, the §4 formula amount, and ₹20,00,000.
  §10(10)(iii) Employees NOT covered: half a month's average salary of the last
               ten months for each completed year (part years ignored), the
               actual gratuity, or ₹20,00,000 — least of the three. Note both
               the different divisor and that part years are DROPPED, not
               rounded up.

  THE LIFETIME LIMIT REACHES A COVERED EMPLOYEE UNDER ONE ACT AND NOT THE OTHER

  Under the 1961 Act the second proviso takes what an earlier employer's gratuity
  used off the limit for "any such gratuity" of the clause, so both limbs. From FY
  2026-27 the relief is section 19(1) of the 2025 Act: Sl. No. 5 (a gratuity under
  the Payment of Gratuity Act) is "restricted to the amount calculated as per the
  provisions of section 4(2) and (3) of the said Act" and nothing else, and the
  aggregation, section 19(2)(a), is "in respect of the entries against serial
  number 6", any OTHER gratuity. So what an earlier employer's gratuity used
  reduces nothing for a covered employee leaving from 01-04-2026. Where it does
  matter this module takes it as an input and says so when it is not supplied:
  assuming the full limit is available is the direction that under-taxes.

  WHICH WAGE THE RELIEF IS WORKED ON after 21-11-2025: the same one. Both Acts
  still point at section 4(2) and (3) of the repealed Act. Section 8(1) of the
  General Clauses Act, 1897 (stored, central-acts/) construes a reference to a
  provision repealed and re-enacted "with or without modification" as a reference
  to the provision re-enacted, "unless a different intention appears", which is
  section 53(2) and (3) of the Code. No circular of the tax department on it has
  been read, and the settlement says that where the two figures differ.

WHY COVERAGE IS AN INPUT

The Act applies to establishments with ten or more employees (§1(3)), and once
it has applied it continues to apply even if the number later falls (§1(3A)).
Neither fact is derivable from a payroll run: today's headcount is not the
headcount on the qualifying date, and §1(3A) means a small establishment may
still be covered because it was once bigger. So `covered_by_the_act` is a field.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from domain.money_sentence import rupee_text
from domain.payroll.wage_base import WAGE_RULE_EFFECTIVE_FROM
from domain.tds.vocabulary import COMMENCEMENT as INCOME_TAX_ACT_2025_FROM

# The repealed Payment of Gratuity Act's §4(3), as raised by S.O. 1420(E) of 29-03-2018; section 164(2)(a) of the Code keeps the repealed
# Act's notifications in force and the Ministry's answer to question 129 says the cap remains (top of this file).
GRATUITY_CEILING_PAISE: int = 20_00_000 * 100

#: A leaving date from this day takes the Code's wages (section 2(88)); an earlier one, basic pay plus dearness allowance.
CODE_WAGES_FROM: date = WAGE_RULE_EFFECTIVE_FROM

#: Which wage a gratuity was worked on: the answer to "why is this figure not on basic and DA", for a screen and for a test.
BASIS_CODE = "code_wages"                       # section 2(88), a leaving date from 21-11-2025
BASIS_REPEALED_ACT = "basic_and_da"             # the repealed Act's section 2(s), an earlier leaving date
BASIS_NOT_COVERED = "not_covered"               # recorded as not covered by gratuity: no Act fixes the wage, so basic and DA stand

#: Where the ceiling comes from, said once on a settlement whose gratuity reached it.
CEILING_SOURCE = (
    "The gratuity is held at the ceiling of Rs 20,00,000. Section 53(3) of the Code leaves the amount to a notification; the figure is "
    "the one notified on 29-03-2018 under the repealed Payment of Gratuity Act, 1972, which section 164(2)(a) of the Code keeps in "
    "force, and the Ministry of Labour's answers of 25-10-2026 (question 129) say it remains."
)

# §4(1) — five years of continuous service, except on death or disablement.
QUALIFYING_YEARS: int = 5

# A fixed-term employee: one year of service under the contract (the second proviso to section 53(1); rule 33(1)(a) of the Social Security
# (Central) Rules, 2026). The part of a year over six months counts as a year by the same rounding as for anybody else.
FIXED_TERM_QUALIFYING_YEARS: int = 1

#: Said on a settlement whose gratuity is payable only because the fixed term has expired (fewer than five years).
FIXED_TERM_BASIS = (
    "Fixed-term employment that has expired: gratuity is payable on at least one year of service under the contract, not five, pro rata "
    "to the service rendered, and a part of a year over six months counts as a year (the second proviso to section 53(1) and the third "
    "proviso to section 53(2) of the Code on Social Security, 2020, and rule 33(1)(a) of the Social Security (Central) Rules, 2026). "
    "Service is counted from the joining date and taken as service under the one contract. The amount is the same formula over the "
    "years of the contract; whether the contract gives more is not considered."
)

#: Said on a settlement that pays a fixed-term employee who left before the term ended, by the CA's recorded choice (POST-C-132).
FIXED_TERM_EARLY_BASIS = (
    "This fixed-term employee left before the term ended, and gratuity is paid on one year of service under the contract because the "
    "employer follows the Ministry of Labour's reading (its answers of 25-10-2026, questions 76 and 99). Section 53(1) of the Code, in "
    "its own words, waives the five years only where the fixed term expires; section 53(5) lets an employer give better terms than the "
    "section."
)

# §4(2)'s explanation: for a monthly-rated employee the daily wage is the
# monthly rate divided by twenty-six. Not thirty — the difference is ~15%.
DAYS_IN_MONTH_FOR_GRATUITY: int = 26
DAYS_PER_YEAR_OF_SERVICE: int = 15

# §10(10)(iii) — the uncovered formula is half a month per completed year.
UNCOVERED_DAYS_PER_YEAR: int = 15
UNCOVERED_DIVISOR: int = 30


@dataclass
class GratuityResult:
    payable_paise: int = 0
    exempt_paise: int = 0
    taxable_paise: int = 0

    completed_years: int = 0
    service_years_counted: int = 0     # after §4(2)'s "part thereof" rounding
    daily_wage_paise: int = 0

    eligible: bool = False
    #: The monthly wage the figure was worked on, and which of the three it is (BASIS_*); nil and "" where the inputs were missing.
    wages_paise: int = 0
    basis: str = ""
    #: The provisions the entitlement and its tax relief rest on, for the settlement's line.
    statute: str = ""
    #: What the same service would give on basic pay plus dearness allowance, so the two can be read side by side.
    payable_on_basic_and_da_paise: int = 0
    #: The employee is recorded as being on fixed-term employment (POST-A-526). Whether it changed the service the entitlement needs
    #: depends on `fixed_term_expired`: only the expiry of the term waives the five years.
    fixed_term: bool = False
    fixed_term_expired: bool = False
    #: A fixed-term employee who left before the term ended, paid on one year of service by the CA's recorded choice (POST-C-132).
    one_year_before_expiry: bool = False
    reasons: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    #: What the tax relief turns on and nobody has said (POST-A-998). While one stands `exempt_paise` and `taxable_paise` are nil and are NOT the
    #: answer: a caller that taxes the sum refuses with these. What is payable does not turn on them.
    questions: list[str] = field(default_factory=list)
    #: Whether the law reaches the employer is not recorded and what is PAYABLE turns on it: `payable_paise` is then not the answer either (POST-A-998).
    payable_is_asked: bool = False


def _add_months(d: date, months: int) -> date:
    """d shifted by whole months, clamped to the end of a shorter month.

    31 August plus six months is 28 (or 29) February, not an error. Written out
    rather than pulled from dateutil, which is not a dependency here.
    """
    total = d.month - 1 + months
    year = d.year + total // 12
    month = total % 12 + 1
    day = d.day
    while True:
        try:
            return date(year, month, day)
        except ValueError:
            day -= 1        # 31st of a 30-day month, 29 Feb in a common year


def completed_service(joining: date, leaving: date) -> tuple[int, int]:
    """(whole years served, years counted for §4(2)).

    §4(2) counts "every completed year of service or part thereof IN EXCESS OF
    six months". Compared by date rather than by whole months, because the
    difference is a real one: six months and one day IS in excess of six months
    and rounds the count up, while six months exactly is not and does not. A
    whole-month comparison gets the boundary day wrong and costs the employee a
    year's gratuity.
    """
    if leaving < joining:
        return 0, 0
    years = leaving.year - joining.year
    if (leaving.month, leaving.day) < (joining.month, joining.day):
        years -= 1
    years = max(0, years)

    last_anniversary = _add_months(joining, years * 12)
    counted = years + (1 if leaving > _add_months(last_anniversary, 6) else 0)
    return years, counted


def fixed_term_has_expired(end_date: date | None, on: date | None) -> bool:
    """The contract's RECORDED end date has been reached on `on`.

    No recorded end date, or no date to compare with, is "not known to have expired", never "expired": the CA states the expiry when
    the settlement is recorded, and a short service or a leaving date never decides it (POST-A-526).
    """
    return bool(end_date and on and on >= end_date)


def _formula(wage_paise: int, years: int) -> int:
    """Fifteen days' wages a year on a twenty-six day month, as ONE division (section 53(2) and Explanation 3; the old §4(2)).

    Flooring the daily wage first and then multiplying by 15 x years loses up to 15 x years paise, always downwards: an under-payment of a
    statutory entitlement that grows with length of service. The section speaks of "fifteen days' wages ... based on the rate of wages last
    drawn", which is one computation, not fifteen rounded ones.
    """
    return wage_paise * DAYS_PER_YEAR_OF_SERVICE * years // DAYS_IN_MONTH_FOR_GRATUITY


def _entitlement(wage_paise: int, years: int) -> int:
    """The formula, held at the ceiling."""
    return min(_formula(wage_paise, years), GRATUITY_CEILING_PAISE)


def amount_under_the_law(wage_paise: int, years_counted: int) -> int:
    """What the gratuity law gives on a monthly wage and the years it counts, held at its ceiling: the limit of §10(10)(ii) for a person's own return."""
    return _entitlement(wage_paise, years_counted)


def _years_text(years: int) -> str:
    return f"{years} completed year{'' if years == 1 else 's'} of service"


def _basis_note(out: GratuityResult, basic_plus_da_paise: int, on_the_other_reading_paise: int | None) -> str:
    """Which wage the figure is on and what rests on whose word, for the CA who approves it."""
    if out.basis == BASIS_REPEALED_ACT:
        return ("Gratuity is worked on basic pay and dearness allowance, the wages of the Payment of Gratuity Act, 1972, which governed "
                "an employment that ended before 21-11-2025.")
    note = (f"Gratuity is worked on the Code's wages, {rupee_text(out.wages_paise)} a month, because the employment ended on or after "
            f"21-11-2025. Of the monthly pay recorded here they are everything except house rent allowance and travel concession, and whatever part of those two is "
            f"above one-half of all pay counts as well (Code on Social Security, 2020, section 2(88)). That this covers the whole of the "
            f"service is the Ministry of Labour's published answer of 25-10-2026 (questions 106 and 107), not the law's own words.")
    if out.wages_paise != basic_plus_da_paise:
        note += (f" On basic pay and dearness allowance alone, {rupee_text(basic_plus_da_paise)} a month, it would be "
                 f"{rupee_text(out.payable_on_basic_and_da_paise)}. The tax relief is worked on the Code's wages too: the income-tax law "
                 f"still names the repealed Gratuity Act's section, and section 8(1) of the General Clauses Act, 1897 reads that as the "
                 f"Code's. No circular of the tax department on it has been read.")
    if on_the_other_reading_paise is not None:
        note += (f" It would be {rupee_text(on_the_other_reading_paise)} if the employer's own PF contribution counts toward that one-half, "
                 f"which is the Ministry's answer of 16-03-2026. Which of the two this employer follows is not recorded: record it under Setup.")
    return note


def _wage_basis(covered: bool, under_the_code: bool, basic_plus_da_paise: int, code_wages_paise: int | None) -> tuple[str, int]:
    """Which wage the leaving date takes, and how much it is. Raises where a covered employee's Code wage was not passed."""
    if not covered:
        return BASIS_NOT_COVERED, basic_plus_da_paise
    if not under_the_code:
        return BASIS_REPEALED_ACT, basic_plus_da_paise
    if code_wages_paise is None:
        raise ValueError("gratuity for an employment that ends on or after 21-11-2025 is worked on section 2(88)'s wages, and the caller "
                         "passed none: basic pay plus dearness allowance is not a substitute for them")
    return BASIS_CODE, code_wages_paise


def _not_eligible_reason(out: GratuityResult, *, under_the_code: bool, waived: bool) -> str:
    """Why nothing is payable to somebody short of the qualifying service."""
    served = _years_text(out.completed_years)
    if out.fixed_term and not under_the_code:
        return (f"{served}. The rule that lets a fixed-term employee qualify on one year is the Code on Social Security, "
                f"2020's, in force from 21-11-2025; an employment that ended before that day needed five years.")
    if waived:
        return (f"{served} under the contract. "
                + ("The fixed term has expired, and a" if out.fixed_term_expired else "A")
                + " fixed-term employee is eligible once service under the contract is at least one year (the second proviso to section "
                  "53(1) of the Code on Social Security, 2020; rule 33(1)(a) of the Social Security (Central) Rules, 2026), which this is "
                  "not.")
    if out.fixed_term and not out.fixed_term_expired:
        on_that_reading = (
            "One year has not been served either." if out.completed_years < FIXED_TERM_QUALIFYING_YEARS else
            f"On that reading the gratuity would be {rupee_text(_entitlement(out.wages_paise, out.service_years_counted))}. If the employer "
            f"follows it, say so when the settlement is recorded.")
        return (f"{served}. This employee is recorded as on fixed-term employment, and nothing here says the term has expired. "
                f"Section 53(1) of the Code on Social Security, 2020 waives the five years only where the employment ends by the expiry of "
                f"the fixed term (its second proviso), so nothing is shown as payable. If the term has expired, say so when the settlement "
                f"is recorded. The Ministry of Labour reads it differently: its answers of 25-10-2026 (questions 76 and 99) say one year "
                f"under the contract is enough, though the employee leaves before the term ends. {on_that_reading}")
    return (f"{served}. Section 53(1) of the Code on Social Security, 2020 requires five, and the "
            f"exception for death or disablement does not apply here.")


def _limit_left(out: GratuityResult, act_2025: bool, covered: bool, already_used_paise: int | None) -> int:
    """What is left of the ₹20 lakh after earlier employers, saying on `out` where that question does not arise or was not answered."""
    if covered and act_2025:
        # Sl. No. 5: the amount the Gratuity Act's own formula and ceiling give. Section 19(2)(a) aggregates across employers for Sl. No. 6
        # alone, so an earlier employer's gratuity takes nothing off this one.
        if already_used_paise:
            out.gaps.append(
                "The relief used on an earlier employer's gratuity is not taken off here. From 1 April 2026 section 19(2)(a) of the "
                "Income-tax Act, 2025 adds employers together only for a gratuity paid outside the gratuity law (Table Sl. No. 6); this one "
                "is under it (Sl. No. 5)."
            )
        return GRATUITY_CEILING_PAISE
    if already_used_paise is not None:
        return max(0, GRATUITY_CEILING_PAISE - max(0, already_used_paise))
    out.questions.append(
        f"How much gratuity was exempted at an earlier employer? The ₹20,00,000 under "
        f"{'section 19(2)(a) of the Income-tax Act, 2025' if act_2025 else '§10(10)'} is one limit for a lifetime, across employers. Enter 0 if none was."
    )
    return GRATUITY_CEILING_PAISE


def _uncovered_formula(out: GratuityResult, act_2025: bool, average_paise: int | None) -> int:
    """§10(10)(iii), or Sl. No. 6: half a month's AVERAGE salary of the last ten months, per COMPLETED year. Part years are dropped here,
    not rounded up."""
    if average_paise is None:
        clause = "section 19(1), Table Sl. No. 6 of the Income-tax Act, 2025" if act_2025 else "IT Act §10(10)(iii)"
        out.questions.append(
            f"What was the average monthly basic and DA of the last ten months? This employee is recorded as not covered by gratuity, so {clause} exempts half a "
            "month's AVERAGE salary of those months for each completed year."
        )
        return 0
    return (max(0, average_paise) * UNCOVERED_DAYS_PER_YEAR // UNCOVERED_DIVISOR) * out.completed_years


def for_an_employer(reached: bool | None, **facts: Any) -> GratuityResult:
    """`compute`, where nobody may have said whether the gratuity law reaches the employer (POST-A-998).

    The gratuity is worked both ways. Where the two agree, as they do for everybody short of the qualifying service, that is the answer and nothing is asked. Where they do
    not, the question stands, saying what each gives, and no tax relief is worked on either."""
    if reached is not None:
        return compute(covered_by_the_act=reached, **facts)
    out, outside = compute(covered_by_the_act=True, **facts), compute(covered_by_the_act=False, **facts)
    same_pay = (out.eligible, out.payable_paise) == (outside.eligible, outside.payable_paise)
    if same_pay and (not out.payable_paise or (out.exempt_paise == outside.exempt_paise and not out.questions and not outside.questions)):
        return out
    what_it_decides = ("How much of it is free of tax turns on this" if same_pay else
                f"{rupee_text(out.payable_paise)} is payable if it does, and {rupee_text(outside.payable_paise)}, on basic pay and dearness allowance, if it does not")
    out.questions = [f"Does the gratuity law (section 53 of the Code on Social Security, 2020) reach this employer? {what_it_decides}. Record it on the employee."]
    out.exempt_paise = out.taxable_paise = 0
    out.payable_is_asked = not same_pay
    return out


def compute(
    *,
    basic_plus_da_paise: int,
    joining: date | None,
    leaving: date | None,
    covered_by_the_act: bool = True,
    on_death_or_disablement: bool = False,
    amount_actually_paid_paise: int | None = None,
    exemption_already_used_paise: int | None = None,
    average_last_ten_months_paise: int | None = None,
    fixed_term: bool = False,
    fixed_term_expired: bool = False,
    code_wages_paise: int | None = None,
    code_wages_other_reading_paise: int | None = None,
    one_year_before_expiry: bool = False,
) -> GratuityResult:
    """What is payable under section 53 (the repealed Act's §4 before 21-11-2025), and how much of it the Income-tax Act relieves.

    `code_wages_paise` is section 2(88)'s monthly wage at the rate of pay in force. It is REQUIRED for a covered employee who leaves on or
    after 21-11-2025: a caller that forgot it would be answered on basic and DA, which is the wrong figure this module was changed for, so
    it raises. `code_wages_other_reading_paise` is the wage on the reading of the one-half test nobody has recorded for the client, given
    only where it differs (POST-A-768). `one_year_before_expiry` is the CA's recorded choice for a fixed-term employee who left early.

    `amount_actually_paid_paise` of None means the employer is paying exactly
    the statutory amount, which is the common case. Where an employer pays more
    — an ex gratia top-up, a better contractual scheme — passing the real figure
    is what makes the taxable half correct: §10(10) exempts the FORMULA amount,
    not whatever was paid.
    """
    out = GratuityResult()

    if not joining or not leaving:
        out.reasons.append(
            "Gratuity needs a joining date and a leaving date. Without both, "
            "length of service cannot be established and §4(2) has nothing to "
            "count."
        )
        return out

    years, counted = completed_service(joining, leaving)
    out.completed_years = years
    out.service_years_counted = counted

    under_the_code = leaving >= CODE_WAGES_FROM
    out.basis, out.wages_paise = _wage_basis(covered_by_the_act, under_the_code, basic_plus_da_paise, code_wages_paise)
    wages = out.wages_paise

    if wages <= 0:
        out.reasons.append(
            "Gratuity is worked on the rate of wages last drawn, and no pay is recorded for this employee."
            if out.basis == BASIS_CODE else
            "Gratuity is worked here on basic pay and dearness allowance, excluding bonus, commission, house rent allowance and overtime. "
            "No basic or DA is recorded for this employee."
        )
        return out

    # Section 53(1): five years, unless death or disablement; where a fixed term EXPIRES, one year under the contract (POST-A-526). The
    # waiver is the Code's, so an employment that ended before the Code commenced does not have it.
    out.fixed_term = bool(fixed_term)
    out.fixed_term_expired = bool(fixed_term and fixed_term_expired)
    left_early = out.fixed_term and not out.fixed_term_expired
    waived = under_the_code and (out.fixed_term_expired or (left_early and one_year_before_expiry))
    needed = FIXED_TERM_QUALIFYING_YEARS if waived else QUALIFYING_YEARS
    if years < needed and not on_death_or_disablement:
        out.reasons.append(_not_eligible_reason(out, under_the_code=under_the_code, waived=waived))
        return out

    out.eligible = True
    if years < QUALIFYING_YEARS and not on_death_or_disablement:
        # payable only by the fixed-term provisions: say so, because a CA reading five years in the module would otherwise refuse it
        out.one_year_before_expiry = left_early
        out.gaps.append(FIXED_TERM_EARLY_BASIS if left_early else FIXED_TERM_BASIS)

    out.daily_wage_paise = wages // DAYS_IN_MONTH_FOR_GRATUITY
    formula = _formula(wages, counted)
    statutory = _entitlement(wages, counted)
    out.payable_on_basic_and_da_paise = _entitlement(basic_plus_da_paise, counted)
    if out.basis != BASIS_NOT_COVERED:
        other = None if code_wages_other_reading_paise is None else _entitlement(code_wages_other_reading_paise, counted)
        out.gaps.append(_basis_note(out, basic_plus_da_paise, None if other == statutory else other))
        if formula > GRATUITY_CEILING_PAISE:
            out.gaps.append(CEILING_SOURCE)

    paid = statutory if amount_actually_paid_paise is None else max(0, amount_actually_paid_paise)
    out.payable_paise = paid

    # ── The tax relief: §10(10) of the 1961 Act, section 19(1) of the 2025 Act from FY 2026-27 ───────────────────────────────────────
    act_2025 = leaving >= INCOME_TAX_ACT_2025_FROM
    relief = "section 19(1) of the Income-tax Act, 2025" if act_2025 else "§10(10)"
    limit = _limit_left(out, act_2025, covered_by_the_act, exemption_already_used_paise)
    if covered_by_the_act:
        # §10(10)(ii), or Sl. No. 5: least of actual, the formula with its own ceiling, and (1961 Act) what is left of the limit.
        out.exempt_paise = min(paid, statutory, limit)
    else:
        out.exempt_paise = min(paid, _uncovered_formula(out, act_2025, average_last_ten_months_paise), limit)

    if not paid:
        out.questions.clear()  # nothing is paid, so nothing turns on them
    if out.questions:
        out.exempt_paise = 0
    else:
        out.taxable_paise = max(0, paid - out.exempt_paise)
    out.statute = (("Code on Social Security, 2020 section 53" if under_the_code else "Payment of Gratuity Act, 1972 section 4")
                   + ("; Income-tax Act, 2025 section 19(1)" if act_2025 else "; IT Act §10(10)"))

    if amount_actually_paid_paise is not None and paid > statutory:
        out.gaps.append(
            f"{rupee_text(paid)} is being paid against a statutory entitlement of "
            f"{rupee_text(statutory)}. {relief[0].upper() + relief[1:]} exempts the FORMULA amount, not "
            f"whatever was paid, so the excess is taxable salary and belongs in "
            f"the year's salary figure."
        )

    return out
