"""An individual or a HUF who buys immovable property from a non-resident pays the tax with Form 141 (POST-A-951).

THE RULE, read in the Income-tax (Fifth Amendment) Rules 2026, G.S.R. 830(E) of 22-09-2026, in force from 1 October 2026
(`docs/compliance/sources/income-tax/rules-2026-amendments/amendment-05-notification-121-2026.txt`): rule 218(3)(e) takes "any consideration for
transfer of any immovable property (being a sum of the nature specified in section 393(2)[Table: Sl. No. 17]) and where such consideration is paid
or credited by a resident individual or Hindu undivided family" off the monthly challan, to be paid "within a period of thirty days from the end of
the month in which the deduction is made ... accompanied by a challan-cum-statement in Form No. 141"; and rule 219(5)(e) takes the same payment off
the quarterly statement of payments to non-residents.

WHAT IS NOT KNOWN, AND IS ASKED. The books record the NATURE OF THE INCOME a payment was charged under and not what was bought: a long-term gain
under section 112 may be on a house or on unlisted shares, and a short-term one is among the other sums. So nothing is taken off the statement or the
monthly challan here. The payments it can be are named, with the rule, and the CA decides.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from domain.tds.section_195_rates import NATURE_LTCG_112, NATURE_OTHER_SUMS

IN_FORCE_FROM = date(2026, 10, 1)

#: The natures a gain on immovable property can be recorded under. A gain on listed shares, a fee, a royalty, interest or a dividend cannot be one.
_NATURES = (NATURE_LTCG_112, NATURE_OTHER_SUMS)

#: The clients.entity_type values that are an individual or a HUF. A proprietorship is the individual who owns it.
_PAYERS = ("Individual", "Proprietorship", "HUF")

_RULE = ("From 1 October 2026 a resident individual or HUF who buys land or a building from a non-resident pays the tax with Form 141, within thirty days "
         "of the end of the month (rules 218(3)(e) and 219(5)(e) of the Income-tax Rules 2026)")

ON_THE_WORKSHEET = (_RULE + ". What was bought is not recorded here. If one of these was for land or a building, leave it out of the monthly challan and "
                    "pay it with Form 141.")


def _day(value: Any) -> Optional[date]:
    try:
        return value if isinstance(value, date) else date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None  # no readable day on the row, so it is not dated and nothing is said of it


def is_payer(entity_type: Optional[str]) -> bool:
    return str(entity_type or "").strip() in _PAYERS


def may_be_one(nature: Any, deducted_on: Any, tax_paise: int) -> bool:
    """Whether a deduction from a non-resident could be this one: tax was deducted, on or after the day the rule began, under a nature it can bear.
    A row that records no nature could be."""
    day, named = _day(deducted_on), str(nature or "").strip().lower()
    return tax_paise > 0 and day is not None and day >= IN_FORCE_FROM and (not named or named in _NATURES)


def on_the_statement(names: str) -> str:
    return (f"{_RULE}, and not on this statement. What was bought is not recorded here, so nothing was left out. If it was land or a building, "
            f"this payment does not belong in this file: {names}.")
