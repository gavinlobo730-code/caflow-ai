"""One calendar-month type, 'YYYY-MM', for every place a payroll or remittance month enters the API (POST-A-958).

Some sixteen payroll routes took their month as a plain string. '11', 'november' and '2026-13' reached whatever the handler did with it first:
two answered 500 with a traceback in the log (`/api/payroll/one-time-earnings`, `/api/payroll/reports/month-on-month`), found by opening every
address of a seeded firm, and the rest answered 200 with an empty month, which reads as "nobody was paid". Neither tells the person what to
correct. The same family as `PeriodMMYYYY` and `FYLabel`: the annotation is the rule, a 422 names the field, and
`tests/test_a_payroll_month_is_a_month.py` fails a new parameter that goes in as a bare `str`.

The year bounds are a sanity bound on a typo, not a statutory fact.
"""
from typing import Annotated, Optional

from pydantic import BeforeValidator

_FIRST_YEAR, _LAST_YEAR = 2000, 2099
_SAY = "The month is written YYYY-MM, for example 2026-12."


def normalise_month(value) -> str:
    """'2026-12' -> '2026-12'; ValueError (a 422 naming the field) for anything that is not a month. Only the spaces around it are trimmed."""
    text = value.strip() if isinstance(value, str) else ""
    # ASCII digits only: the text is compared with the month a run is stored under, and a second spelling of the digits is another month there.
    if len(text) != 7 or not text.isascii() or text[4] != "-" or not (text[:4] + text[5:]).isdigit():
        raise ValueError(_SAY)
    if not 1 <= int(text[5:]) <= 12 or not _FIRST_YEAR <= int(text[:4]) <= _LAST_YEAR:
        raise ValueError(_SAY)
    return text


def _optional(value):
    # Absent is None, and an empty box is the same statement: the caller named no month.
    return None if value is None or (isinstance(value, str) and not value.strip()) else normalise_month(value)


#: A month that must be present: '2026-12'.
MonthLabel = Annotated[str, BeforeValidator(normalise_month)]

#: The same, where the caller may name none.
OptionalMonthLabel = Annotated[Optional[str], BeforeValidator(_optional)]
