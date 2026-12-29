"""What an employer puts into an employee's National Pension System account, as an item of pay (POST-B-155, migration 978).

THE LAW, READ
    IT IS SALARY. Section 17(1)(viii) of the Income-tax Act 1961: salary includes "the contribution made by the Central Government or any other
    employer in the previous year, to the account of an employee under a pension scheme referred to in section 80CCD"; section 16 of the 2025 Act the
    same, of section 124, and section 7(1)(c) deems it received.
    AND IT IS DEDUCTED, UP TO A LIMIT. Section 80CCD(2): "ten per cent, where such contribution is made by any other employer, of his salary in the
    previous year"; its proviso puts fourteen for ten where the income is taxed under section 115BAC(1A), from AY 2025-26 (`itr_engine.
    section_80ccd2_cap_percent` holds the years). Section 124 of the 2025 Act the same. Salary there is basic pay and the dearness allowance the terms
    of employment count (the Explanation). So nothing is added to the tax until the contribution passes the limit, and what passes it is taxed.
    IT IS NOT WAGES. Section 2(88) of the Code on Social Security, 2020, clause (c) leaves out "any contribution paid by the employer to any pension or
    provident fund"; where the employer follows the reading that counts the employer's provident fund in the one-half, this counts with it.
    ABOVE Rs 7.5 LAKH A YEAR. Section 17(2)(vii): the employer's contributions to a recognised provident fund, to this scheme and to an approved
    superannuation fund are together a perquisite "to the extent it exceeds seven lakh and fifty thousand rupees in a previous year".

WHAT THIS WORKS OUT
    From a recorded choice (a rate on basic pay and DA, or a fixed amount a month) and one month's own basic pay and DA: the month's contribution. It is
    never taken from the employee: the net does not move.

WHAT IT DOES NOT DECIDE, AND SAYS
    * The excess over Rs 7.5 lakh. The contribution is already salary under clause (viii), and the section does not say how the part above the limit is kept
      from being counted twice; its yearly growth (clause (viia)) needs the fund's own statement. The person is named and the CA values it.
    * A contribution an employee DECLARES under section 80CCD(2). Only an employer makes one, and it is salary first: until it is recorded here it is
      neither added to the salary nor deducted from it, and the run says so.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

from domain.money_sentence import rupee_text
from domain.money_text import percent_text
from domain.payroll.voluntary_pf import NOTE_MAX_CHARS, _MONTH, _month_of, _nearest_rupee, month_words
from domain.tds.provisions import provision

#: Section 17(2)(vii): "to the extent it exceeds seven lakh and fifty thousand rupees in a previous year".
YEARS_LIMIT_PAISE = 7_50_000_00

#: Where one month's choice travels: on the employee's row, as the client's own pay heads do (`pay_heads.ON_THE_ROW`).
ON_THE_ROW = "employer_nps"


@dataclass(frozen=True)
class Choice:
    first_month: str
    last_month: Optional[str]
    rate_bps: Optional[int]
    amount_paise: Optional[int]


@dataclass(frozen=True)
class Held:
    """What decides one employee's month, and what the year's released payslips already hold of it."""
    choice: Optional[Choice] = None
    #: The contributions of the year's released months before this one, and the basic pay and DA of those months.
    already_paise: int = 0
    already_salary_paise: int = 0


NOTHING = Held()


def choice_of(row: Mapping[str, Any]) -> Choice:
    return Choice(first_month=_month_of(row.get("first_month")), last_month=_month_of(row.get("last_month")) or None,
                  rate_bps=row.get("rate_bps"), amount_paise=row.get("amount_paise"))


def in_force(rows: Iterable[Mapping[str, Any]], month: str) -> Optional[Choice]:
    """The choice that decides a month: the one that BEGAN last, on or before it. If that one has ended, nothing is in force."""
    begun = sorted((c for c in map(choice_of, rows) if c.first_month and c.first_month <= month), key=lambda c: c.first_month)
    if not begun or (begun[-1].last_month and begun[-1].last_month < month):
        return None
    return begun[-1]


def put_on(emp: Mapping[str, Any], held: Held) -> dict:
    return {**emp, ON_THE_ROW: held}


def held_by(emp: Mapping[str, Any]) -> Held:
    return emp.get(ON_THE_ROW) or NOTHING


def of_the_month(emp: Mapping[str, Any], basic_plus_da_paise: int) -> int:
    """The month's contribution: the rate on the basic pay and DA EARNED in it, or the fixed amount where any was earned. To the nearest rupee."""
    choice = held_by(emp).choice
    if choice is None or basic_plus_da_paise <= 0:
        return 0
    if choice.rate_bps is not None:
        return _nearest_rupee(int(basic_plus_da_paise) * int(choice.rate_bps) // 10_000)
    return int(choice.amount_paise or 0)


def _months_still_paid(choice: Optional[Choice], month: str, months_left: int) -> int:
    """This month and the ones after it in which the choice goes on: to March, to the month it stops, and no more than the year's `months_left`. Never the months
    before this one: a contribution that begins in October was not made in April, whatever the salary of April is taken to have been."""
    if choice is None:
        return 0
    to_march = 12 - (int(month[5:7]) - 4) % 12
    if choice.last_month is None:
        return min(months_left, to_march)
    return max(0, min(months_left, to_march, (int(choice.last_month[:4]) - int(month[:4])) * 12 + int(choice.last_month[5:7]) - int(month[5:7]) + 1))


def of_the_year(emp: Mapping[str, Any], month_paise: int, *, month: Optional[str], months_left: int) -> int:
    """The year's contribution as the month's tax estimates it: what the released months hold, and this month's for each month it goes on."""
    held = held_by(emp)
    return held.already_paise + month_paise * (_months_still_paid(held.choice, month, months_left) if month else (months_left if held.choice else 0))


# ── What a run says of it ────────────────────────────────────────────────────

def changed_since(slip: Mapping[str, Any], emp: Mapping[str, Any], *, who: str, month: str) -> list[str]:
    """What a release says where the record was changed after the payslip was worked out."""
    kept, now = int(slip.get("nps_employer_paise") or 0), of_the_month(emp, int(slip.get("basic_paise") or 0) + int(slip.get("da_paise") or 0))
    if kept == now:
        return []
    return [f"{who}, {month_words(month)}: this payslip holds {rupee_text(kept)} of the employer's NPS contribution and the record now gives {rupee_text(now)}. "
            "Recompute the run before releasing it."]


def over_the_years_limit(*, who: str, fy: str, employer_pf_paise: int, nps_of_the_year_paise: int, months_in_year: int) -> list[str]:
    """The person whose employer's contributions pass the year's limit at this month's rate."""
    year = employer_pf_paise * months_in_year + nps_of_the_year_paise
    if year <= YEARS_LIMIT_PAISE:
        return []
    return [f"{who}: at this month's rate the employer's provident fund and NPS contributions come to {rupee_text(year)} in the year, more than "
            f"{rupee_text(YEARS_LIMIT_PAISE)}. What is above it is a perquisite ({provision('employer_contributions_perquisite', fy_label=fy, short=True)}), with its "
            "yearly growth, and it is not in this estimate: value it under Perquisites."]


def declared_and_not_recorded(*, who: str, fy: str, declared_paise: int, nps_of_the_year_paise: int) -> list[str]:
    if declared_paise <= 0:
        return []
    named = provision("employers_nps", fy_label=fy, short=True)
    if nps_of_the_year_paise > 0:
        return [f"{who} declared {rupee_text(declared_paise)} as the employer's NPS contribution ({named}). The contribution recorded in payroll is what is used, so "
                "the declared figure is not counted a second time."]
    return [f"{who} declared {rupee_text(declared_paise)} as the employer's NPS contribution ({named}), and none is recorded in payroll. The contribution is itself "
            "salary and is deducted only up to a limit, so it was left out of both. Record it under Employer NPS in the employee's details."]


# ── The record, at the door ──────────────────────────────────────────────────

def problems(*, first_month: str, last_month: Optional[str], rate_bps: Optional[int], amount_paise: Optional[int], note: Optional[str]) -> list[str]:
    out: list[str] = []
    if not _MONTH.match(first_month or ""):
        out.append("Say the first salary month the contribution is made for, as YYYY-MM.")
    if last_month is not None and not _MONTH.match(last_month):
        out.append("Write the last salary month as YYYY-MM, or leave it blank.")
    elif last_month and _MONTH.match(first_month or "") and last_month < first_month:
        out.append("The last salary month cannot be before the first.")
    if (rate_bps is None) == (amount_paise is None):
        out.append("Give either a rate on basic pay and DA or a fixed amount a month, not both.")
    if rate_bps is not None and not 0 < rate_bps <= 10_000:
        out.append("The rate is a percentage of basic pay and DA, above 0 and up to 100.")
    if amount_paise is not None and (amount_paise <= 0 or amount_paise % 100):
        out.append("The fixed amount is in whole rupees and is more than nil.")
    if len(note or "") > NOTE_MAX_CHARS:
        out.append(f"The note is at most {NOTE_MAX_CHARS} characters.")
    return out


def notes(fy: str, *, new_regime_percent: int, old_regime_percent: int) -> dict[str, str]:
    """What the screen says beside the boxes, in the words of the year's own Act."""
    limit = (percent_text(new_regime_percent * 100) if new_regime_percent == old_regime_percent else
             f"{percent_text(new_regime_percent * 100)} under the new tax regime and {percent_text(old_regime_percent * 100)} under the old one")
    return {
        "what": ("The employer pays this into the employee's National Pension System account on top of the salary. Nothing is taken from the employee, so their "
                 "take-home pay does not change. It is on the payslip among the employer's contributions, and in the books as a cost and an amount to pay over."),
        "tax": (f"It counts as the employee's salary and is then deducted, up to {limit} of the year's basic pay and DA "
                f"({provision('employers_nps', fy_label=fy, short=True)}). Payroll does both, so only what is above the limit is taxed."),
        "wages": "It is not part of the wages provident fund and ESI are worked on.",
        "declared": "The employee does not have to declare it. A figure declared as the employer's NPS is not used beside this record.",
        "stop": "A month already released keeps what was paid in it.",
    }
