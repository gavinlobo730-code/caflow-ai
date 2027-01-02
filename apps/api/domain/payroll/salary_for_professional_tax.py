"""What a State's own Act leaves out of the pay its professional tax goes by, where it goes by more than one month of it (POST-A-935, POST-A-1005).

Each of the States that read a half-year's or a year's pay names what does not count, and no two lists are the same:

  Jharkhand, Madhya Pradesh, Punjab   bonus and gratuity (sections 2(h), 2(p) and 2(m) of their Acts).
  Manipur   section 2(h) of its 1981 Act: "shall not include overtime wages, pensions, local allowances, sumptuary allowances, medical allowances house rent
            allowances conveyance, travelling or such other allowances of compensatory nature as may be specified by the State Government by notification". No such
            notification was found, so nothing is left out on one. Bonus is not in the list and counts.
  Kerala    section 245, Explanation: "shall not include local allowance or allowances for house rent, carriage hire or travelling expenses". Medical is not in it.

It is read off a payslip's own columns, so a month already paid is counted the way it was paid. A head the client named itself is left out by what it was recorded
AS (`pay_heads.EARNINGS`) and never by its name.

Pure: no database.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

from domain.payroll.pay_heads import EARNING


@dataclass(frozen=True)
class LeftOut:
    columns: tuple[str, ...] = ()
    #: The natures of the client's own pay heads.
    heads: tuple[str, ...] = ()
    #: The kinds of one-time payment.
    one_time: tuple[str, ...] = ()


_BONUS = LeftOut(one_time=("bonus",))
LEFT_OUT: dict[str, LeftOut] = {
    "JH": _BONUS, "MP": _BONUS, "PB": _BONUS,
    "MN": LeftOut(("hra_paise", "lta_paise", "medical_paise"), ("house_rent", "conveyance", "overtime"), ("overtime",)),
    "KL": LeftOut(("hra_paise", "lta_paise"), ("house_rent", "conveyance")),
}


def _rule(state: Optional[str]) -> LeftOut:
    return LEFT_OUT.get((state or "").strip().upper(), LeftOut())


def regular_paise(state: Optional[str], slip: Mapping[str, Any]) -> int:
    """What the State leaves out of a month's regular pay."""
    rule = _rule(state)
    return sum(int(slip.get(c) or 0) for c in rule.columns) + sum(
        int(x.get("amount_paise") or 0) for x in slip.get("own_heads") or () if x.get("side") == EARNING and x.get("nature") in rule.heads)


def one_time_paise(state: Optional[str], lines: Optional[Iterable[Mapping[str, Any]]]) -> int:
    """What the State leaves out of a month's one-time payments."""
    kinds = _rule(state).one_time
    return sum(int(x.get("amount_paise") or 0) for x in lines or () if str(x.get("kind") or "").strip().lower() in kinds)


def left_out_paise(state: Optional[str], slip: Mapping[str, Any]) -> int:
    """Both, for a payslip already paid."""
    return regular_paise(state, slip) + one_time_paise(state, slip.get("one_time_lines"))
