"""Overtime and shifts recorded as so many hours or shifts at a rate, and the least an hour of overtime may be paid at (POST-B-148, migration 980).

THE TEXT, all read from the stored copies (docs/compliance/sources/labour-codes):
    Code on Wages, 2019, section 14, in force from 21-11-2025 (S.O. 5322(E)): where an employee "works on any day in excess of the number of hours constituting a normal
    working day, the employer shall pay him for every hour or for part of an hour so worked in excess, at the overtime rate which shall not be less than twice the normal
    rate of wages".
    Code on Wages (Central) Rules, 2026, rule 2(1)(p): the "normal rate of wage" "means wage as defined under clause (y) of section 2", which is the definition
    in section 2(88) of the Code on Social Security that payroll already works a month's PF wage by (compared word by word: only cross-references differ). Overtime is itself left out of it (clause (h)), so
    the rate never feeds on itself.
    Rule 3(2): "Where the rate of wages for a day is fixed, such amount shall be divided by eight for fixing the rate of wages for an hour and multiplied by twenty six for
    fixing the rate of wages for a month". Rule 5(1): a normal working day is eight hours.

SO THE LEAST RATE IS twice the month's wages, over twenty-six days of eight hours, rounded UP to the paisa because the section says "not less than". The Central Rules
bind the central sphere and state the division for the minimum wage; a State's own rules may divide differently. That is why a rate below the figure is SAID beside the
row and never refused: the employer, the State's rules or an agreement may explain it, and only a person knows.

A MONTH BEFORE THE CODE has no least rate here. The Acts it replaced set theirs, and they were not read.

NOT WORKED: how many hours a person may be kept (the Ministry's FAQs of 22-12-2026 put rule 69 of the Occupational Safety Rules at 144 hours a quarter; the rule itself
is not stored), and work on a rest day (rule 6(4)), which is paid at the same rate and recorded as overtime hours.

Pure. Paise are integers and hours are decimals; nothing here is floating point.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Mapping, Optional

from domain.money_sentence import rupee_text

#: The kinds that may be recorded as a number at a rate, and what the number counts.
UNIT = {"overtime": "hours", "shift": "shifts"}
#: A month has no more hours than this, and nobody works more than two shifts a day of it: a larger figure is a slip of the keyboard.
MOST = {"overtime": Decimal(31 * 24), "shift": Decimal(31 * 2)}

DAYS_A_MONTH, HOURS_A_DAY, TIMES = 26, 8, 2

HOW_THE_RATE_IS_WORKED = (
    "The least rate is twice the month's wages (the Code's definition, so overtime itself and house rent are left out of them), over 26 days of 8 hours. Section 14 of the "
    "Code on Wages, 2019: overtime is paid at \"not less than twice the normal rate of wages\"; the Central Rules divide a day by eight and a month by twenty-six (rule 3(2)). "
    "A State's own rules may divide differently.")


BEFORE_THE_CODE = ("No least rate is given for a month before 21-11-2025: the Acts the Code on Wages replaced set theirs, and they are not worked here.")


def read_quantity(value: Any) -> Optional[Decimal]:
    """Hours or shifts as a decimal of at most two places, or None where it is not one."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None                     # not a number: the caller refuses it in words, and never reads it as nil
    if not number.is_finite() or number != number.quantize(Decimal("0.01")):
        return None
    return number


def amount_paise(quantity: Any, rate_paise: int) -> int:
    """So many at a rate, to the nearest paisa, half a paisa up. Migration 980's CHECK holds the row to the same figure."""
    return int((Decimal(str(quantity)) * int(rate_paise)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def least_rate_paise(months_wages_paise: int) -> int:
    """The least an hour of overtime may be paid at for somebody on these wages a month."""
    return -(-TIMES * max(0, int(months_wages_paise)) // (DAYS_A_MONTH * HOURS_A_DAY))


def in_words(kind: str, quantity: Any, rate_paise: int) -> str:
    """"12.5 hours at ₹250.00 an hour", for a payslip and a screen."""
    number = read_quantity(quantity) or Decimal(0)
    text = format(number.normalize(), "f")
    one = {"overtime": "hour", "shift": "shift"}[kind]
    return f"{text} {one if number == 1 else UNIT[kind]} at {rupee_text(int(rate_paise))} {'an' if kind == 'overtime' else 'a'} {one}"


def problems(row: Mapping[str, Any]) -> list[str]:
    """What is wrong with the number and the rate of one row, in sentences. Nothing where neither is given: an amount alone is still an answer."""
    quantity, rate, kind = row.get("quantity"), row.get("rate_paise"), str(row.get("kind") or "").strip().lower()
    if quantity is None and rate is None:
        return []
    if kind not in UNIT:
        return ["Only overtime and a shift allowance are recorded as a number at a rate. Type the amount for this one."]
    unit = UNIT[kind]
    out = []
    number = read_quantity(quantity)
    if number is None:
        out.append(f"The number of {unit} must be a number with at most two decimals.")
    elif not 0 < number <= MOST[kind]:
        out.append(f"The number of {unit} must be more than nil and at most {MOST[kind]} in a month.")
    if rate is None or int(rate) <= 0:
        out.append(f"Type the rate for each of the {unit}.")
    given = row.get("amount_paise")
    if not out and number is not None and rate is not None and given is not None and int(given) != amount_paise(number, int(rate)):
        out.append(f"{in_words(kind, number, int(rate))} is {rupee_text(amount_paise(number, int(rate)))}, not {rupee_text(int(given))}.")
    return out


def below_the_least(name: str, rate_paise: int, months_wages_paise: int) -> Optional[str]:
    """The sentence beside a row paid at less than the section's least rate."""
    least = least_rate_paise(months_wages_paise)
    if int(rate_paise) >= least:
        return None
    return (f"{name}: overtime at {rupee_text(int(rate_paise))} an hour is below {rupee_text(least)}, which is twice the normal rate on wages of "
            f"{rupee_text(int(months_wages_paise))} a month (section 14 of the Code on Wages, 2019; 26 days of 8 hours under the Central Rules).")
