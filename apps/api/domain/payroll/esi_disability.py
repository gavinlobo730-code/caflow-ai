"""The employer's ESI share, and the ESI wage limit, for an employee with a disability (POST-A-746, POST-B-145).

Rule 19(2) of the Code on Social Security (Central) Rules, 2026 (G.S.R. 344(E), stored under docs/compliance/sources/labour-codes/,
read 18-12-2026): "In respect of an employee who is a person with disability under the Rights of Persons with Disabilities Act, 2016
(49 of 2016) and under the National Trust for Welfare of Persons with Autism, Cerebral Palsy, Mental Retardation and Multiple
Disabilities Act, 1999 (44 of 1999), the employer shall not be required to pay employer's share of contribution up to a maximum period
of three years or for such period as may be specified by the Central Government, from the date of commencement of the contribution
period." Rule 19(3) has the Central Government reimburse the Corporation, so the employee's own share is unchanged.

WHAT IS DECIDED HERE AND WHAT IS NOT
  * The start is the date the CA records (`payroll_employees.esi_disability_relief_from`, migration 847), the date of commencement of
    the contribution period the relief runs from. Whether the employee is such a person is the CA's fact; nothing infers it.
  * The relief covers the wage months from the month of that date for THREE YEARS (thirty-six wage months), the rule's maximum.
  * "Or for such period as may be specified by the Central Government": no such specification is held, so the month after the three
    years charges the share again and NAMES the point (`ended_gap`), for the CA to say whether a longer period applies.
  * Wages and the employee's share are untouched: the rule relieves the employer's share only.

THE WAGE LIMIT IS RS 25,000 FOR SUCH AN EMPLOYEE (POST-B-145, migration 883)
  ESIC's Coverage page (reviewed 04-04-2025, stored): "Rs.21,000/- per month (Rs.25,000/- per month in the case of Persons with
  Disability)". Whether the person is one is `payroll_employees.person_with_disability`, recorded by the CA; a recorded date of relief
  says the same, because rule 19(2) reaches nobody else.
  What is left open, and is named on the run (`higher_limit_gap`): the page was reviewed before the Code on Social Security came into
  force (21-11-2025); the ESI (Central) Rules, 1950 were superseded on 08-05-2026 by Central Rules that state no limit; and the
  Ministry's answers of 25-10-2026 (questions 97 and 114) name Rs 21,000 and are silent about a person with disability. The person is KEPT
  COVERED, because the other mistake leaves them uninsured and the employer owing both shares with interest.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from domain.day_text import day_text
from domain.money_sentence import rupee_text, rupee_whole_text

#: Rule 19(2)'s "maximum period of three years", in wage months.
RELIEF_MONTHS = 36

_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December")


def _start(value) -> Optional[date]:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        # Not a date: the column is a DATE and reads back as ISO text, so this is nothing recorded, never a relief.
        return None


def recorded(emp: dict) -> bool:
    """Whether the CA has recorded this employee as a person with disability: the tick, or the date rule 19(2)'s relief runs from."""
    return bool(emp.get("person_with_disability")) or _start(emp.get("esi_disability_relief_from")) is not None


def wage_limit_paise(emp: dict, esi_rates) -> int:
    """The month's wage up to which this employee is within ESI."""
    return esi_rates.disability_wage_ceiling_paise if recorded(emp) else esi_rates.wage_ceiling_paise


def not_said_gap(emp: dict, wages_paise: int, esi_rates) -> Optional[str]:
    """The question, where the month's wage is between the two limits and nobody said whether the higher one is theirs (POST-A-998)."""
    if emp.get("person_with_disability", False) is not None or recorded(emp):
        return None
    if not esi_rates.wage_ceiling_paise < wages_paise <= esi_rates.disability_wage_ceiling_paise:
        return None
    return (f"{emp.get('name') or 'An employee'}: is this person one with a disability? Their ESI wage this month is {rupee_text(wages_paise)}. ESI covers a wage up to "
            f"{rupee_whole_text(esi_rates.disability_wage_ceiling_paise)} for such a person and {rupee_whole_text(esi_rates.wage_ceiling_paise)} for anybody else, so nothing "
            "has been charged. Record it on the employee.")


def higher_limit_gap(emp: dict, wages_paise: int, esi_rates) -> Optional[str]:
    """The run's sentence where the Rs 25,000 limit, and nothing else, keeps the employee in ESI for a month under the Code."""
    if not recorded(emp) or not esi_rates.wage_ceiling_paise < wages_paise <= esi_rates.disability_wage_ceiling_paise:
        return None
    usual, higher = rupee_whole_text(esi_rates.wage_ceiling_paise), rupee_whole_text(esi_rates.disability_wage_ceiling_paise)
    return (f"{emp.get('name') or 'An employee'}: ESI is charged on a wage of {rupee_text(wages_paise)} because the limit for a person "
            f"with disability is {higher}, not {usual}. That limit is from ESIC's own page as reviewed on {day_text(date(2025, 4, 4))}, "
            f"before the Code on Social Security. The labour ministry's answers under the Code name {usual} and do not say whether the "
            "higher limit goes on. They are kept in ESI, so that nobody is left uninsured: check it with ESIC before releasing.")


def _index(year: int, month: int) -> int:
    return year * 12 + (month - 1)


def relieved(relief_from, year: int, month: int) -> bool:
    """Whether rule 19(2) relieves the employer's share for the wage month (year, month)."""
    start = _start(relief_from)
    if start is None:
        return False
    offset = _index(year, month) - _index(start.year, start.month)
    return 0 <= offset < RELIEF_MONTHS


def last_relieved_month(relief_from) -> Optional[tuple[int, int]]:
    start = _start(relief_from)
    if start is None:
        return None
    last = _index(start.year, start.month) + RELIEF_MONTHS - 1
    return last // 12, last % 12 + 1


def ended_gap(name: str, relief_from, year: int, month: int) -> Optional[str]:
    """The run's sentence for the first wage month after the three years, or None in every other month."""
    last = last_relieved_month(relief_from)
    if last is None:
        return None
    following = _index(*last) + 1
    if _index(year, month) != following:
        return None
    start = _start(relief_from)
    if start is None:
        return None
    return (f"{name}: the three years of rule 19(2) of the Code on Social Security (Central) Rules 2026 from "
            f"{day_text(start)} ended with {_MONTH_NAMES[last[1] - 1]} {last[0]}, so the employer's ESI share is charged again "
            f"from this month. The rule also allows \"such period as may be specified by the Central Government\", and none is "
            f"held here: check whether a longer period applies before finalising.")
