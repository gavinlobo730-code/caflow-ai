"""The employer's ESI share for an employee with a disability (POST-A-746).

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
"""
from __future__ import annotations

from datetime import date
from typing import Optional
from domain.day_text import day_text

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
