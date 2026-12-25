"""When dealings with a related party reach the transfer-pricing sections, and what the record can say about it (POST-C-204).

THE TESTS, read from the Acts and Rules stored under docs/compliance/sources/income-tax/:

  * AN INTERNATIONAL TRANSACTION (s.92B; s.163 of the 2025 Act) is one between two ASSOCIATED enterprises, "either or both of whom are
    non-residents". Two enterprises are associated by control, or by any of a list of tests (s.92A(2); s.162), the first of them shares
    carrying 26 per cent or more of the voting power. A related party for AS 18 is not the same thing: AS 18 asks nothing about
    residence, and its own line is 20 per cent.
  * THE ACCOUNTANT'S REPORT (s.92E; s.172) is owed by every person who has entered into one, whatever the amount.
  * THE DOCUMENTATION (s.92D with rule 10D(1); s.171 with rule 84(1)) is owed too, except that rule 10D(2) (rule 84(2)) excuses it where
    the year's international transactions TOGETHER, as recorded in the books, "does not exceed one crore rupees". The Rs 1 crore is the
    assessee's whole year, never one party's or one loan's.
  * A SPECIFIED DOMESTIC TRANSACTION (s.92BA; s.164) is one of a short list tied to a profit-linked deduction or a concessional company
    rate, and only where they come to more than Rs 20 crore in the year. No record here says a transaction is of that list.

WHAT IS SAID AND WHAT IS NOT. The supplier master is the one place a party's residence is recorded. So the bills of a related party
recorded there as a NON-RESIDENT are totalled for the year against the Rs 1 crore, and whether that party is an associated enterprise is
left to the CA, with the 26 per cent named where a holding is recorded. A flag that every "inter-company" loan needs documentation was
taken off two screens on 18-10-2026 because it asserted this about a fact no loan records, and it stays off.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from domain.money_sentence import rupee_text

DOCUMENTATION_THRESHOLD_PAISE = 1_00_00_000_00      # rule 10D(2); rule 84(2) of the 2026 Rules
SPECIFIED_DOMESTIC_THRESHOLD_PAISE = 20_00_00_000_00     # s.92BA; s.164
ASSOCIATED_BY_HOLDING_PERCENT = 26      # s.92A(2)(a) and (b); s.162(1)(a)(ii) and (iii)


@dataclass(frozen=True)
class NonResidentDealing:
    """What the client was billed in the year by a related party its supplier master records as a non-resident."""
    name: str
    ownership_percent: Optional[float]
    billed_paise: int


def _sections(financial_year: str) -> dict[str, str]:
    if financial_year >= "2026-27":
        return {"associated": "section 162", "report": "section 172", "documents": "section 171 with rule 84", "domestic": "section 164",
                "act": " of the Income-tax Act 2025"}
    return {"associated": "section 92A", "report": "section 92E", "documents": "section 92D with rule 10D", "domestic": "section 92BA",
            "act": " of the Income-tax Act 1961"}


def assess(financial_year: str, dealings: Sequence[NonResidentDealing]) -> dict:
    """What the books of one year say. `documentation` is None where no such dealing is recorded: that is not known, never "not owed"."""
    s = _sections(financial_year)
    found = [d for d in dealings if d.billed_paise > 0]
    total = sum(d.billed_paise for d in found)
    said: list[str] = []
    documentation: Optional[bool] = None
    if found:
        documentation = total > DOCUMENTATION_THRESHOLD_PAISE
        names = ", ".join(sorted(d.name for d in found))
        said.append(
            f"Bills of {rupee_text(total)} in FY {financial_year} came from {names}, recorded as non-resident. If that party is an "
            f"associated enterprise ({s['associated']}{s['act']}), these are international transactions, and an accountant's report is "
            f"owed whatever the amount ({s['report']}).")
        said.append(
            f"They are {'above' if documentation else 'not above'} the {rupee_text(DOCUMENTATION_THRESHOLD_PAISE)} a year at which the "
            f"transfer-pricing documents must be kept ({s['documents']}). That limit is on all the year's international transactions "
            "together, so add any loan, sale or other dealing not counted here.")
        held = [d for d in found if d.ownership_percent is not None and d.ownership_percent >= ASSOCIATED_BY_HOLDING_PERCENT]
        if held:
            said.append(
                f"{', '.join(sorted(d.name for d in held))}: a recorded holding of {ASSOCIATED_BY_HOLDING_PERCENT}% or more makes the two "
                "associated, if it carries that share of the voting power.")
    return {"financial_year": financial_year, "non_resident_billed_paise": total, "parties": sorted(d.name for d in found),
            "documentation_threshold_paise": DOCUMENTATION_THRESHOLD_PAISE, "above_documentation_threshold": documentation, "sentences": said}


def not_assessed(financial_year: str) -> str:
    """What the note cannot say, printed with it whatever the figures are."""
    s = _sections(financial_year)
    return (
        "Transfer pricing is only partly read here. A party's residence is recorded on the supplier master alone, so a loan, a sale, or a "
        "supplier whose residence or PAN is not recorded is not counted, and whether a party is an associated enterprise is yours to decide "
        f"({s['associated']}{s['act']}: a holding of {ASSOCIATED_BY_HOLDING_PERCENT}% of the voting power is one of its tests). A specified "
        f"domestic transaction ({s['domestic']}) needs its listed kinds of dealing to pass {rupee_text(SPECIFIED_DOMESTIC_THRESHOLD_PAISE)} "
        "in the year, and nothing recorded says which dealings are of those kinds.")
