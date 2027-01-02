"""What else a joint option may say: provident fund on an agreed wage, and pension on higher wages (POST-B-161). Pure.

`pf_wage_election` records that employee and employer opted in writing to contribute above the wage ceiling. Two things about that option were left out of it by name, and are here:

AN AGREED WAGE. Paragraph 9(4) of the Employees' Provident Funds Scheme, 2026 lets the two "jointly opt in writing, to ... allow him to contribute on such wages exceeding wage ceiling
    limit". It does not say whether the option may stop at a figure between the ceiling and the whole wage. Some employers' options do (provident fund on Rs 40,000 of Rs 90,000). The
    figure is recorded as the option states it, the point the paragraph leaves open is shown beside the box with its words, and nothing is assumed where none is recorded: the whole
    wage counts, as before.

PENSION ON HIGHER WAGES. Paragraph 4(2) of the Employees' Pension Scheme, 2026, second proviso: for "members who have exercised joint option for contributing under the provisions of
    paragraph 11 of the erstwhile Employees' Pension Scheme, 1995" (replaced by the Scheme of 2026) "and are found eligible", the employer's contribution "shall be nine and forty-nine hundredths per cent. of the wages of
    each member by increasing it by one and sixteen hundredths per cent. from the extant eight and thirty-three hundredths per cent. and such increased contribution shall be applicable to
    wages exceeding fifteen thousand rupees per month". So the pension share is 8.33 per cent. of the first Rs 15,000 and 9.49 per cent. of what is above it, on the whole wage
    contributed on, and it still comes out of the employer's own twelve (paragraph 4(1): "from and out of the contributions payable by the employer"). Rs 15,000 is the proviso's own
    figure and does not move with the wage ceiling. WHO is found eligible is EPFO's decision: the month it begins and EPFO's reference are recorded, and nothing is inferred.

Neither does anything without the election: a member with no joint option in force is on the ceiling, whatever is recorded here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

from domain.money_sentence import rupee_whole_text

ON_THE_ROW = "pf_terms"

#: The second proviso to paragraph 4(2) of the Employees' Pension Scheme, 2026.
HIGHER_PENSION_ABOVE_PAISE = 15_000_00
HIGHER_PENSION_RATE_BPS = 949
REFERENCE_MAX_CHARS = 200

NOTES = {
    "agreed": ("Leave this blank where the option is on the whole wage. Paragraph 9(4) of the Employees' Provident Funds Scheme, 2026 lets employee and employer \"jointly opt in writing\" to "
               "contribute \"on such wages exceeding wage ceiling limit\". It does not say whether the option may stop at a figure below the whole wage, so read the option you hold before you fill it."),
    "pension": ("Only where EPFO has accepted this member's joint option for pension on higher wages. The employer then pays into the pension fund 8.33% of the first Rs 15,000 and 9.49% of the "
                "wages above it, out of its own provident fund contribution (second proviso to paragraph 4(2) of the Employees' Pension Scheme, 2026). What is owed for earlier years is "
                "settled with EPFO and is not worked out here."),
    "paper": "Keep the signed option with the employee's papers, as a joint option for provident fund or pension.",
}


_NOT_SAID = ("Say whether {who} a member of the Employees' Pension Scheme: 8.33% of the wages up to the wage ceiling goes to the pension fund out of the employer's "
             "share for a member, and none of it for somebody paragraph 7(1) of the scheme leaves out.")


def membership_not_said(pf_applicable: Any, eps_eligible: Optional[bool], who: str = "this employee is") -> Optional[str]:
    """The question, where somebody is in the provident fund and nothing says whether they are in the pension scheme (POST-A-998). None where it is said or not a question."""
    return _NOT_SAID.format(who=who) if pf_applicable and eps_eligible is None else None


@dataclass(frozen=True)
class Terms:
    agreed_wage_paise: Optional[int] = None
    #: The first salary month pension is on higher wages, as YYYY-MM.
    higher_pension_from: Optional[str] = None
    higher_pension_reference: Optional[str] = None


NONE = Terms()


def terms_of(row: Optional[Mapping[str, Any]]) -> Terms:
    if not row:
        return NONE
    agreed = row.get("agreed_wage_paise")
    return Terms(int(agreed) if agreed else None, str(row["higher_pension_from"])[:7] if row.get("higher_pension_from") else None, row.get("higher_pension_reference") or None)


def put_on(emp: Mapping[str, Any], row: Optional[Mapping[str, Any]]) -> dict:
    return {**emp, ON_THE_ROW: terms_of(row)}


def held_by(emp: Mapping[str, Any]) -> Terms:
    return emp.get(ON_THE_ROW) or NONE


def wage_contributed(terms: Terms, wages_paise: int, *, ceiling_paise: int, elected: bool) -> int:
    """The wage provident fund is paid on under the option: the whole of it, or the figure the option states where that is less. Never under the ceiling: the law's own floor."""
    if not elected or terms.agreed_wage_paise is None:
        return wages_paise
    return min(wages_paise, max(terms.agreed_wage_paise, min(wages_paise, ceiling_paise)))


def pension_on_higher_wages(terms: Terms, month: Optional[str], *, elected: bool) -> bool:
    return bool(elected and terms.higher_pension_from and month and month >= terms.higher_pension_from)


def higher_pension_share(wages_paise: int, *, eps_rate_bps: int) -> int:
    """The pension share in paisa before rounding to the rupee."""
    first = min(wages_paise, HIGHER_PENSION_ABOVE_PAISE)
    return (first * eps_rate_bps + (wages_paise - first) * HIGHER_PENSION_RATE_BPS) // 10_000


def is_on_higher_wages(eps_rupees: int, wage_at_ceiling_rupees: int, *, eps_rate_bps: int) -> bool:
    """Whether a slip's pension share can only have come from higher wages: it is more than the ordinary rate gives on the ceiling. A slip keeps its share and not how it was reached."""
    return eps_rupees > (wage_at_ceiling_rupees * eps_rate_bps + 5_000) // 10_000 + 1


def problems(terms: Terms, *, elected: bool, eps_eligible: bool, ceiling_paise: int) -> list[str]:
    out = []
    if (terms.agreed_wage_paise is not None or terms.higher_pension_from) and not elected:
        out.append("Record the joint option on the employee's provident fund details first (contribution on actual wages): these are terms of it.")
    if terms.agreed_wage_paise is not None and terms.agreed_wage_paise <= ceiling_paise:
        out.append(f"An agreed wage at or under the wage ceiling ({rupee_whole_text(ceiling_paise, 'Rs ')}) changes nothing: contribution is on the ceiling already. Leave it blank.")
    if terms.higher_pension_from and not eps_eligible:
        out.append("This employee is recorded as not a member of the pension scheme, so there is no pension share to raise.")
    if bool(terms.higher_pension_from) != bool(terms.higher_pension_reference):
        out.append("Give both the first salary month of pension on higher wages and EPFO's reference for it, or neither.")
    if terms.higher_pension_reference and len(terms.higher_pension_reference) > REFERENCE_MAX_CHARS:
        out.append(f"EPFO's reference is at most {REFERENCE_MAX_CHARS} characters.")
    if terms.higher_pension_from and terms.higher_pension_from < "2014-09":
        out.append("Pension on higher wages at this rate runs from September 2014.")
    return out

