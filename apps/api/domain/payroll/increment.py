"""An increment decided as one monthly amount, worked into the heads of a salary (POST-A-589). Pure: integer paise, no database, no clock.

THE PAY KEEPS ITS SHAPE. The appraisal says how much a month and not on which head, and the head matters: basic carries the percentages, and what counts for
provident fund and gratuity. So every head rises in the proportion the whole pay does, HRA and DA stay the percentages of basic they were, each amount is a
whole rupee, and what rounding leaves over goes on the special allowance, the head a salary is balanced on (`salary_structure`). A Partner who wants another
split records the revision in payroll themselves; nothing here decides it for them.

FROM WHEN. A month is paid at the pay in force on its first day (`services/payroll/pay_revisions._salary_in_force`), so an increment from the middle of a month is first paid
in the next one, and what is owed for the days before is arrears. Months already released keep what they were paid. Arrears are paid in a later run as a
one-time earning: that is where the product already asks how much of it is basic and dearness allowance.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from domain.payroll.salary_structure import percent_of

#: The columns of a salary revision, each a head of pay (migration 300).
FIXED = ("lta_paise", "medical_paise", "special_allowance_paise", "other_allowances_paise")
HEADS = ("basic_paise", "hra_percent", "da_percent", *FIXED)


class CannotBeRaised(ValueError):
    """Why the increment cannot be worked into this pay, in words."""


def monthly_paise(pay: dict) -> int:
    """The month's pay at full attendance, by the arithmetic the payslip uses."""
    basic = int(pay.get("basic_paise") or 0)
    return basic + percent_of(basic, pay.get("hra_percent")) + percent_of(basic, pay.get("da_percent")) + sum(int(pay.get(h) or 0) for h in FIXED)


def pay_on(employee: dict, revisions: Iterable[dict], on: str) -> dict:
    """The heads in force on a day: the latest revision that has begun, over the employee's own row."""
    begun = [r for r in revisions if str(r.get("effective_from") or "")[:10] <= on]
    latest = max(begun, key=lambda r: str(r["effective_from"])) if begun else {}
    return {h: latest[h] if h in latest else employee.get(h) for h in HEADS}


def raised(pay: dict, increment_paise: int) -> dict:
    """The heads after the increment. They add up to the old pay and the increment, to the paisa."""
    before = monthly_paise(pay)
    if increment_paise <= 0:
        raise CannotBeRaised("There is no increment on this appraisal to carry into the payroll.")
    if before <= 0:
        raise CannotBeRaised("No monthly salary is recorded for this employee in the payroll, so there is nothing for an increment to be added to. Record their pay first.")
    after = before + increment_paise

    def share(paise: Optional[int]) -> int:
        return int(paise or 0) * after // before // 100 * 100

    new = {**pay, "basic_paise": share(pay.get("basic_paise")), **{h: share(pay.get(h)) for h in FIXED}}
    new["special_allowance_paise"] += after - monthly_paise(new)
    if new["special_allowance_paise"] < 0:
        raise CannotBeRaised("This increment is too small to be spread over the heads of this salary. Record the new salary in payroll.")
    return new


def first_month_paid(effective_from: date) -> str:
    """The first month paid at the new pay: its own where it begins on the first, else the next."""
    if effective_from.day == 1:
        return effective_from.strftime("%Y-%m")
    return f"{effective_from.year + effective_from.month // 12}-{effective_from.month % 12 + 1:02d}"


def paid_at_the_old_pay(released: Iterable[str], effective_from: date) -> list[str]:
    """The released months from the one it takes effect in, in order: what each was short is arrears."""
    return sorted({m for m in released if m >= effective_from.strftime("%Y-%m")})


def later_revision(revisions: Iterable[dict], effective_from: str) -> Optional[str]:
    """The day of the next revision after this one. It sets the whole pay again, so the increment would end there."""
    later = sorted(str(r["effective_from"])[:10] for r in revisions if str(r.get("effective_from") or "")[:10] > effective_from)
    return later[0] if later else None
