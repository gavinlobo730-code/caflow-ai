"""Whether the employer's pension share is due for a wage month, by the member's age (POST-A-521).

THE TEXTS (stored under docs/compliance/sources/labour-codes/):
    * The Code on Social Security, 2020, s.2(82): "superannuation" is the age in the contract of service, with the proviso that "for
      the purposes of Chapter III, the age of superannuation shall be fifty-eight years".
    * The Employees' Pension Scheme, 2026 (G.S.R. 527(E)) ends pension membership "on attaining the age of superannuation" (paras
      2(1)(h) Explanation, 7(1) Explanation, 7(2)(a)), and para 12(9) lets a member who has attained it defer drawing pension, and at
      the member's option continue contributions, up to sixty.
    * EPFO's revamped-ECR circular (26-09-2025, para 8(ii)) and FAQs (08-10-2025, questions 8(b), 11 and 14): the return refuses the
      pension part for a member of 58 or more whom the employer has not flagged for deferred pension, and accepts only the provident
      fund part. The insurance contribution goes on while the member is in service.

WHAT IS BUILT (the reading of 15-12-2026, docs/compliance/readings-2026-12-15.md Part 3): for a wage month AFTER the month that holds
the 58th birthday the pension share is not due unless the member's deferral is recorded (`payroll_employees.eps_deferred_to_60`,
migration 845); with it, the share stays due until the month that holds the 60th birthday, and is not due after that.

WHAT IS NOT DECIDED, AND IS SAID: the month that HOLDS the birthday (58, or 60 for a deferring member). The texts end membership on
the birthday itself and none read says whether that month's share is due in full, in part or not at all (POST-A-726). The share is
computed in full for that month, as it always was, and the run names it, so finalising takes the CA's typed reason. A member born on
29 February reaches the age on a day the calendar does not hold in most years, and which month that is is not stated either: it is
named too. An unrecorded date of birth decides nothing (the share is computed as before) and is not named here, because the run's
other checks already ask for it.
"""
from __future__ import annotations

from datetime import date
from typing import Optional, Union
from domain.day_text import day_text

SUPERANNUATION_AGE = 58
DEFERRAL_LIMIT_AGE = 60

DUE = "due"
NOT_DUE = "not_due"
BIRTHDAY_MONTH = "birthday_month"


def _as_date(value: Union[str, date, None]) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        # Not a date. A DATE column always reads back as ISO text, so this is text that was never a date: no date of birth is
        # recorded, and the share is computed as before (the run's other checks already ask for the date).
        return None


def _birthday_month(born: date, age: int) -> tuple[tuple[int, int], bool]:
    """(year, month) of the birthday at `age`, and whether it is a 29 February the calendar does not hold that year."""
    year = born.year + age
    try:
        date(year, born.month, born.day)
        return (year, born.month), False
    except ValueError:                              # 29 February in a year that has none
        return (year, born.month), True


def pension_share(date_of_birth: Union[str, date, None], wage_year: int, wage_month: int,
                  deferred_to_60: bool) -> tuple[str, Optional[str]]:
    """(DUE, NOT_DUE or BIRTHDAY_MONTH, the sentence for the run or None) for one member and one wage month."""
    born = _as_date(date_of_birth)
    if born is None:
        return DUE, None
    asked = (wage_year, wage_month)
    at_58, leap_58 = _birthday_month(born, SUPERANNUATION_AGE)
    at_60, leap_60 = _birthday_month(born, DEFERRAL_LIMIT_AGE)
    if asked < at_58:
        return DUE, None
    if asked == at_58:
        return BIRTHDAY_MONTH, _birthday_sentence(born, SUPERANNUATION_AGE, leap_58)
    if not deferred_to_60:
        return NOT_DUE, None
    if asked < at_60:
        return DUE, None
    if asked == at_60:
        return BIRTHDAY_MONTH, _birthday_sentence(born, DEFERRAL_LIMIT_AGE, leap_60)
    return NOT_DUE, None


def _birthday_sentence(born: date, age: int, leap: bool) -> str:
    why = ("the Employees' Pension Scheme, 2026 ends pension membership on attaining the age of superannuation, 58 by the Code on "
           "Social Security s.2(82)" if age == SUPERANNUATION_AGE else
           "a deferring member's contributions end at sixty (Employees' Pension Scheme, 2026 para 12(9))")
    leap_note = (" The member was born on 29 February, a day this year does not have, and which day of which month the age is reached "
                 "is not stated either." if leap else "")
    return (f"A member born on {day_text(born)} turns {age} in this wage month: {why}, and no text read says whether this month's "
            f"pension share is due in full, in part or not at all. The full share is computed, as before; correct it if the month's share "
            f"is not due.{leap_note}")
