"""A fee beside the signed engagement letter it came from (POST-B-332). Pure, no database.

The owner's decision of 1-12-2026: a billing engagement names the signed letter it was made from, and a fee that has come to differ from the signed
one is SAID. Nothing is changed by it and nothing is refused, and there is no tolerance: a figure either is the one the client signed or it is not.

The letter's fee field carries no period (a letter's own text may say "a month" or "a year" and the field does not), so the sentence states both
figures and how often this one is charged, and leaves whether that is a difference in substance to the reader.
"""
from __future__ import annotations

from typing import Optional

from domain.money_sentence import rupee_text

#: How often, in a sentence, for `billing_schedules.cadence` and `fee_engagements.billing_cycle`. A word it does not know is left out.
_EACH = {
    "monthly": "every month", "quarterly": "every quarter", "half-yearly": "every half-year", "annual": "every year", "annually": "every year",
    "one_time": "once", "one-time": "once",
}


def difference(letter: Optional[dict], amount_paise: Optional[int], how_often: Optional[str] = None) -> Optional[str]:
    """The sentence shown beside a fee that is not the signed letter's, or None when they agree, when there is no letter, or when the letter
    states no fee (a fee field left at nil says nothing about what was agreed)."""
    signed = int((letter or {}).get("fee_amount_paise") or 0)
    if not letter or signed <= 0 or amount_paise is None or int(amount_paise) == signed:
        return None
    number = letter.get("engagement_number") or "The signed letter"
    each = _EACH.get(str(how_often or "").strip().lower())
    return (f"{number}, as signed, says {rupee_text(signed)}. This charges {rupee_text(int(amount_paise))}"
            f"{' ' + each if each else ''}. Nothing is changed for you: correct whichever one is wrong.")
