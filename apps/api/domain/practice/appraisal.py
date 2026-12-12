"""A team member's yearly appraisal (POST-A-589): what may be saved, and nothing that proposes a figure.

The owner decided on 29-11-2026: one appraisal per member per financial year, beside the year's performance figures, with a rating
from 1 to 5 the Partner chooses, the Partner's notes, and the increment decided with the date it takes effect. No formula proposes
an increment or a rating, so this module only says what cannot be saved. The increment is a monthly amount in paise from a date;
carrying it into the practice's own payroll is not built, because how arrears of a back-dated increment are treated for PF wages
and for section 192 is a statutory reading not yet taken from the primary text.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

MAX_NOTES_CHARS = 4000


def problem(rating: object, notes: Optional[str], increment_monthly_paise: Optional[int],
            increment_effective_from: Optional[date | str]) -> Optional[str]:
    """Why an appraisal cannot be saved, in words, or None."""
    if not isinstance(rating, int) or isinstance(rating, bool) or not 1 <= rating <= 5:
        return "The rating is a whole number from 1 to 5."
    if notes is not None and len(notes) > MAX_NOTES_CHARS:
        return f"The notes are at most {MAX_NOTES_CHARS} characters."
    if increment_monthly_paise is not None and increment_monthly_paise < 0:
        return "An increment is an amount added to the monthly salary; it cannot be less than nothing."
    if (increment_monthly_paise is None) != (increment_effective_from is None):
        return "An increment needs both its monthly amount and the date it takes effect, or neither."
    return None
