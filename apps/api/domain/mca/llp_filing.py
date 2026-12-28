"""When an LLP's two yearly forms are due, what filing them costs, and what being late costs (POST-A-614).

THE DATES. Form 11: "within sixty days of closure of its financial year" (LLP Act 2008 s.35(1)). Form 8: the Statement is prepared within six months of the end of the
year (s.34(2)) and filed "within a period of thirty days from the end of six months of the financial year" (LLP Rules 2009 rule 24(4)), which MCA's kit counts from
30 September. The two days are `domain/compliance_engine`'s.

THE MONEY. The normal fee goes by the contribution, and a late form costs a multiple of it, from the tables in MCA's own kits. Beside the fee, sections 34(5) and 35(2)
charge a penalty of one hundred rupees a day, on the LLP and on every designated partner, up to a maximum; section 76A says a default put right within thirty days of the
adjudicating officer's notice bears none, and halves it for a small LLP or a start-up.

THE AUDIT. Rule 24(8) and the kit do not say the same thing where only one of the two limits is crossed, so both are shown and neither is chosen.

Pure. Integer paise. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here files.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from domain import compliance_engine as ce
from domain.day_text import day_text
from domain.money_sentence import rupee_whole_text

LlpForm = Literal["form_8", "form_11"]
NAMES: dict[str, str] = {"form_8": "LLP Form 8", "form_11": "LLP Form 11"}

_LAKH = 1_00_000 * 100
#: Table 1 of both kits: up to this contribution, this fee. Above the last, 600 rupees.
_FEES: tuple[tuple[int, int], ...] = ((1 * _LAKH, 50_00), (5 * _LAKH, 100_00), (10 * _LAKH, 150_00), (25 * _LAKH, 200_00), (100 * _LAKH, 400_00))
_FEE_ABOVE = 600_00
#: Table 2 of both kits: up to this many days late, this many times the normal fee, for a small LLP and for any other.
_LATE: tuple[tuple[int, int, int], ...] = ((15, 1, 1), (30, 2, 4), (60, 4, 8), (90, 6, 12), (180, 10, 20), (360, 15, 30))
#: Beyond 360 days the two kits part: (times small, times other, rupees a day small, rupees a day other), the days counted from the 361st.
_BEYOND: dict[str, tuple[int, int, int, int]] = {"form_8": (15, 30, 10_00, 20_00), "form_11": (25, 50, 0, 0)}

SMALL_CONTRIBUTION_PAISE = 25 * _LAKH
SMALL_TURNOVER_PAISE = 40 * _LAKH

PENALTY_A_DAY_PAISE = 100_00
PENALTY_MOST_LLP_PAISE = 1 * _LAKH
PENALTY_MOST_PARTNER_PAISE = 50_000_00

FEE_NOTE = ("From the fee tables in MCA's instruction kits (May 2024 for Form 8, March 2022 for Form 11). The portal works the fee out itself; where it asks for another sum, "
            "the portal's is the one to pay.")


def due_date(form: LlpForm, financial_year: str) -> date:
    end = int(financial_year[:4]) + 1
    return ce.llp_form_8_due_date(end) if form == "form_8" else ce.llp_form_11_due_date(end)


def normal_fee_paise(contribution_paise: int) -> int:
    return next((fee for most, fee in _FEES if contribution_paise <= most), _FEE_ABOVE)


def is_small(contribution_paise: Optional[int], turnover_before_paise: Optional[int]) -> Optional[bool]:
    """A small LLP (s.2(1)(ta)): contribution up to 25 lakh rupees and turnover of the year before, on its Statement, up to 40 lakh. None where it cannot be told."""
    if (contribution_paise or 0) > SMALL_CONTRIBUTION_PAISE or (turnover_before_paise or 0) > SMALL_TURNOVER_PAISE:
        return False
    return None if contribution_paise is None or turnover_before_paise is None else True


def late_fee_paise(form: LlpForm, normal_paise: int, days_late: int, small: bool) -> int:
    if days_late <= 0:
        return 0
    for most, small_times, other_times in _LATE:
        if days_late <= most:
            return normal_paise * (small_times if small else other_times)
    small_times, other_times, small_day, other_day = _BEYOND[form]
    return normal_paise * (small_times if small else other_times) + (days_late - 360) * (small_day if small else other_day)


def cost(form: LlpForm, financial_year: str, filed_on: date, *, contribution_paise: Optional[int], small: Optional[bool]) -> dict:
    """What the form costs filed on that day. A figure that turns on something nobody recorded is None, and `why` says what."""
    due = due_date(form, financial_year)
    days = max((filed_on - due).days, 0)
    out: dict = {"filed_on": filed_on.isoformat(), "days_late": days, "normal_fee_paise": None, "late_fee_paise": None, "total_paise": None, "why": None, "note": FEE_NOTE}
    if contribution_paise is None:
        out["why"] = "The fee goes by the partners' total contribution, which is not recorded for every partner."
        return out
    fee = out["normal_fee_paise"] = normal_fee_paise(contribution_paise)
    small_fee, other_fee = late_fee_paise(form, fee, days, True), late_fee_paise(form, fee, days, False)
    if small is None and small_fee != other_fee:
        out["why"] = (f"Filed on {day_text(filed_on)} the fee for being late is {rupee_whole_text(small_fee)} for a small LLP and {rupee_whole_text(other_fee)} for any other. A small one has a "
                      "contribution of up to ₹25 lakh and, on its Statement for the year before, turnover of up to ₹40 lakh (section 2(1)(ta)).")
        return out
    late = out["late_fee_paise"] = small_fee if small is not False else other_fee
    out["total_paise"] = fee + late
    return out


def penalty(form: LlpForm, days_late: int) -> Optional[dict]:
    """What the Act charges for the delay itself, apart from the fee: sections 34(5) and 35(2)."""
    if days_late <= 0:
        return None
    section = "34(5)" if form == "form_8" else "35(2)"
    each_day = days_late * PENALTY_A_DAY_PAISE
    return {
        "llp_paise": min(each_day, PENALTY_MOST_LLP_PAISE), "partner_paise": min(each_day, PENALTY_MOST_PARTNER_PAISE),
        "words": (f"Section {section} of the LLP Act makes the LLP and its designated partners liable to a penalty of ₹100 a day while the form is not filed, up to ₹1 lakh for the LLP and ₹50,000 "
                  "for a designated partner. An officer has to order it. Under section 76A none is charged if the form is filed before that officer's notice or within thirty days of it, and a "
                  "small LLP or a recognised start-up bears half."),
    }


def audit(turnover_paise: Optional[int], contribution_paise: Optional[int]) -> dict:
    """Whether the accounts must be audited: rule 24(8), and what the form's own kit asks."""
    rule = ("Rule 24(8) of the LLP Rules 2009: an LLP \"whose turnover does not exceed, in any financial year, forty lakh rupees, or whose contribution does not exceed twenty-five lakh rupees\" "
            "is not required to have its accounts audited.")
    if turnover_paise is None or contribution_paise is None:
        return {"needed": None, "words": "Not settled: it turns on the year's turnover and the partners' contribution, and one of them is not recorded.", "rule": rule}
    over = (turnover_paise > SMALL_TURNOVER_PAISE, contribution_paise > SMALL_CONTRIBUTION_PAISE)
    if all(over):
        return {"needed": True, "words": "An audit is needed, and the auditor certifies the form: turnover is above ₹40 lakh and contribution above ₹25 lakh.", "rule": rule}
    if not any(over):
        return {"needed": False, "words": "No audit is needed by turnover or contribution. A designated partner certifies the form, unless the partners decide on an audit.", "rule": rule}
    which = "Turnover is above ₹40 lakh and contribution is not above ₹25 lakh." if over[0] else "Contribution is above ₹25 lakh and turnover is not above ₹40 lakh."
    return {"needed": None, "rule": rule,
            "words": f"{which} The two texts do not agree here, so decide it yourself: the rule excuses the audit where either is within its limit, and MCA's guide to the form asks for the "
                     "auditor's certificate where either is above it."}


#: The way each form is filed, from its kit.
STEPS: tuple[str, ...] = (
    "Sign in to the MCA portal and open MCA services, then the LLP forms.",
    "Pick the LLP by its LLPIN. The portal fills in the name, the address, the partners and what each agreed to contribute, and does not let them be edited there.",
    "Type the figures from here, attach what is needed (each file up to 2 MB) and submit. The portal gives a service request number (SRN).",
    "Sign the PDF it gives with the digital signatures the form asks for, and upload it within fifteen days of the SRN.",
    "Pay the fee. The portal cancels the SRN if it is not paid within seven days of that upload, or by two days after the due date where that is earlier.",
    "Record the SRN here, which closes the form on the client's calendar.",
)
BEFORE: dict[str, str] = {
    "form_11": "The portal does not take Form 11 while a Form 4 (a change of partner) is waiting for its fee or being processed. The return may be revised once for a year.",
    "form_8": "Two designated partners sign it. The form cannot be sent back for correction, so check every figure first.",
}
