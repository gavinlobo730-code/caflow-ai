"""What one late filing cost in fee and interest, and what a member's late filings cost together (POST-B-344, its last measure; decided by the owner 29-11-2026).

EVERY FIGURE IS AN ENGINE'S THE PRODUCT ALREADY HAS (the GST late fee and interest, the TDS statement's fee, the company forms' additional fee, the income-tax
return's own). This says which one an obligation takes and adds them up. WHAT IS NOT KNOWN IS NAMED: a filing whose cost cannot be told has none, with why, and a
total says how many it leaves out. It is never counted as nothing.

It is what the law charges for the delay, not what the client paid, except where the payment itself was recorded (interest on a TDS challan).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional


@dataclass(frozen=True)
class LateCost:
    """`why` is what is not in the figures; where neither is known it is why there is no figure at all."""
    fee_paise: Optional[int] = None
    interest_paise: Optional[int] = None
    basis: Optional[str] = None
    why: Optional[str] = None

    @property
    def known(self) -> bool:
        return self.fee_paise is not None or self.interest_paise is not None

    @property
    def total_paise(self) -> Optional[int]:
        return (self.fee_paise or 0) + (self.interest_paise or 0) if self.known else None

    def as_dict(self) -> dict:
        return {"fee_paise": self.fee_paise, "interest_paise": self.interest_paise, "total_paise": self.total_paise, "basis": self.basis, "why": self.why}


_EPFO = "EPFO works out the interest and damages on a late contribution and asks for them itself. They are not recorded here."
_ESIC = "ESIC works out the interest and damages on a late contribution and asks for them itself. They are not recorded here."
_STATE = "What the State charges for a late payment is not recorded here."

#: The obligations no figure is worked for, each with why.
_BY_ITS_TAX = "What a late return of this kind costs goes by the tax in it, which is not kept with the obligation."
NO_FIGURE: dict[str, str] = {
    "ADVANCE_TAX": "Interest on a late or short instalment is charged in the year's return, on the year's own tax, so it is not counted against the instalment.",
    "PMT06": "The interest on a late monthly payment of a quarterly filer goes by the tax of that month, which is not kept with the payment.",
    "CMP08": "The interest on a late quarterly payment goes by the tax of that quarter, which is not kept with the obligation.",
    "GSTR4": _BY_ITS_TAX, "GSTR5": "The late fee of this return is not held here.",
    "GSTR6": "The late fee of this return is not held here.", "GSTR7": _BY_ITS_TAX,
    "GSTR8": _BY_ITS_TAX,
    "ITR_E_VERIFICATION": "A return verified late counts as furnished on the day it is verified. The cost of that is the return's.",
    "MCA_ADT1": "The additional fee on Form ADT-1 goes by the company's share capital and the number of days, which is not worked out here.",
    "EPF_DEPOSIT": _EPFO, "ESI_DEPOSIT": _ESIC, "ESI_FORM_8B": _ESIC,
    "LABOUR_ANNUAL_RETURN": "No fee is charged by the day for this return.",
}
_NO_FIGURE_BY_START = {"PT_": _STATE, "LWF_": _STATE}


def no_figure(obligation_type: str) -> LateCost:
    """An obligation this module has no engine for, with why."""
    why = NO_FIGURE.get(obligation_type) or next((w for start, w in _NO_FIGURE_BY_START.items() if obligation_type.startswith(start)), None)
    return LateCost(why=why or "What the delay cost is not worked out for this kind of filing.")


def by_member(filings: Iterable[dict]) -> dict[str, dict]:
    """Each member's late filings on the clients they carry: what those with a figure cost, and how many have none. A client two members carry counts for both, as
    the number of late filings does."""
    out: dict[str, dict] = {}
    for f in filings:
        for member in f.get("members") or []:
            held = out.setdefault(str(member), {"late": 0, "with_a_figure": 0, "fee_paise": 0, "interest_paise": 0, "total_paise": 0})
            held["late"] += 1
            cost = f["cost"]
            if cost["total_paise"] is None:
                continue
            held["with_a_figure"] += 1
            held["fee_paise"] += cost["fee_paise"] or 0
            held["interest_paise"] += cost["interest_paise"] or 0
            held["total_paise"] += cost["total_paise"]
    return out
