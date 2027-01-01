"""Profits in lieu of salary: which payments they are, and the part of each that is exempt (POST-B-166).

WHAT WAS MISSING
    A leaver's settlement put gratuity on the section 17(3) line and had nowhere for anything else, so compensation for ending the employment, money paid
    under a voluntary-retirement scheme or retrenchment money could only be typed into "Salary to the last day", with no exemption. A joining bonus due before
    the person joined, compensation for changed terms and anything paid after they had left had no place at all, and the year's salary statement said the
    line was "not modelled".

THE TEXT (read 28-12-2026, both Acts as stored in docs/compliance/sources/income-tax/)
    Section 17(3) of the Income-tax Act 1961: "profits in lieu of salary" includes
      (i)   "the amount of any compensation due to or received by an assessee from his employer or former employer at or in connection with the termination
            of his employment or the modification of the terms and conditions relating thereto";
      (ii)  any payment from an employer, a former employer or a fund, other than one section 10(10), (10A), (10B), (11), (12), (13) or (13A) names, so far
            as it is not the assessee's own contributions or interest on them, "or any sum received under a Keyman insurance policy";
      (iii) "any amount due to or received ... from any person (A) before his joining any employment with that person; or (B) after cessation of his
            employment with that person".
    Section 18(1) of the Income-tax Act 2025 keeps the three, as clauses (a), (c) and (b).

WHAT IS EXEMPT
    Retrenchment compensation (section 10(10B)) and voluntary-retirement money (section 10(10C)); section 19(1), Table Sl. Nos. 10 to 12, of the 2025 Act.
    The limits are worked by `domain/income_tax/retirement_benefits`, the module the employee's own return uses, so an employer's figure and the return's
    cannot disagree. A fact that decides the limit and is not given leaves the exemption at nil, and the answer names the fact.

WHAT IS NOT HERE, AND WHY
    A payment out of an unrecognised provident fund or an unapproved superannuation fund is section 17(3)(ii) too, and the FUND pays it: it is no part of the
    employer's payroll. The employee's return takes it on its own worksheet.

All amounts are integer paise.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from domain.income_tax import act_2025_places, retirement_benefits as rb
from domain.money_sentence import rupee_whole_text
from domain.payroll.settlement import HEAD_17_1, HEAD_17_3, SettlementComponent
from domain.tds.provisions import provision

TERMINATION, RETRENCHMENT, VOLUNTARY, KEYMAN = "termination", "retrenchment", "voluntary_retirement", "keyman"
AFTER_LEAVING, SALARY_LATER = "after_leaving", "salary_paid_later"


@dataclass(frozen=True)
class Kind:
    label: str
    #: The clause, as a name in `provisions`.
    clause: str
    hint: str
    tax_head: str = HEAD_17_3


#: What a leaver's settlement may hold beside gratuity, leave and bonus.
AT_LEAVING: dict[str, Kind] = {
    TERMINATION: Kind("Compensation for ending the employment", "in_lieu_termination",
                      "Severance or any other sum for the employment ending. All of it is taxed."),
    RETRENCHMENT: Kind("Retrenchment compensation", "in_lieu_termination",
                       "Paid to a workman on retrenchment. Exempt up to the least of three figures, one of which is the sum section 25F(b) of the Industrial "
                       "Disputes Act gives."),
    VOLUNTARY: Kind("Voluntary retirement compensation", "in_lieu_termination",
                    "Under a scheme that meets the income-tax rule for one. Exempt up to a limit, once in a lifetime."),
    KEYMAN: Kind("Sum under a Keyman insurance policy", "in_lieu_keyman", "The policy's sum with any bonus on it. All of it is taxed."),
}

#: What may be paid to somebody who has already left. Salary they earned before leaving and are paid later is salary, not a profit in lieu of it.
AFTER: dict[str, Kind] = {
    AFTER_LEAVING: Kind("Paid after leaving", "in_lieu_after_leaving",
                        "A sum from the employer after the employment ended, such as a bonus decided afterwards. All of it is taxed."),
    SALARY_LATER: Kind("Salary earned before leaving, paid later", "salary", "Arrears of pay for the time they worked. Salary, and all of it is taxed.", HEAD_17_1),
    TERMINATION: Kind("Compensation for ending the employment, paid later", "in_lieu_termination", "Severance paid after the settlement. All of it is taxed."),
}

_EXEMPT_AS = {RETRENCHMENT: "10(10B)", VOLUNTARY: "10(10C)"}


@dataclass(frozen=True)
class Payment:
    kind: str
    amount_paise: int
    label: str = ""
    #: Retrenchment: under a scheme the Central Government approved, where the limits do not apply. None is "nobody said".
    approved_scheme: Optional[bool] = None
    section_25f_paise: int = 0
    #: Voluntary retirement: never claimed before, no relief under section 89 taken on it, and the scheme meets Rule 2BA. None is "nobody said".
    vrs_conditions_met: Optional[bool] = None


def problems(payments: list[Payment], kinds: dict[str, Kind]) -> list[str]:
    """Everything wrong with the lines, each naming its line."""
    out = []
    for i, p in enumerate(payments, start=1):
        if p.kind not in kinds:
            out.append(f"Line {i}: choose what the payment is for.")
        elif p.amount_paise <= 0:
            out.append(f"Line {i} ({kinds[p.kind].label}): enter what is being paid.")
        elif p.section_25f_paise < 0:
            out.append(f"Line {i} ({kinds[p.kind].label}): the sum section 25F(b) gives cannot be negative.")
    chosen = [p.kind for p in payments]
    if RETRENCHMENT in chosen and VOLUNTARY in chosen:
        out.append("A person is retrenched or retires voluntarily, not both: keep one of the two lines.")
    out += [f"{kinds[k].label} is entered twice. Its limit is worked on the whole, so enter one line." for k in _EXEMPT_AS if chosen.count(k) > 1]
    return out


def _worked(p: Payment, fy: str) -> rb.Worked:
    if p.kind == RETRENCHMENT:
        b = rb.Benefit(kind=rb.RETRENCHMENT, received_paise=p.amount_paise, paid_by={True: "approved_scheme", False: "other", None: ""}[p.approved_scheme],
                       section_25f_paise=p.section_25f_paise)
    else:
        b = rb.Benefit(kind=rb.VRS, received_paise=p.amount_paise, vrs_conditions_met=p.vrs_conditions_met)
    return rb.work(b, fy=fy)


def components(payments: list[Payment], *, paid_on: date, fy: str, kinds: Optional[dict[str, Kind]] = None) -> tuple[list[SettlementComponent], list[str], list[str], list[str]]:
    """(the lines, how each exemption was worked, what to know about it, what its exemption waits for), in the words of the Act of the day the money is paid."""
    kinds = AT_LEAVING if kinds is None else kinds
    lines, workings, gaps, questions = [], [], [], []
    for p in payments:
        kind = kinds[p.kind]
        exempt = 0
        if p.kind in _EXEMPT_AS:
            got = _worked(p, fy)
            exempt = got.exempt_paise
            workings += got.workings
            gaps += got.gaps
            questions += got.questions
        lines.append(SettlementComponent(
            label=p.label.strip() or kind.label, gross_paise=p.amount_paise, exempt_paise=exempt, statute=provision(kind.clause, event_date=paid_on),
            tax_head=kind.tax_head, exempt_section=_EXEMPT_AS.get(p.kind, "") if exempt else ""))
    said = act_2025_places.say({"workings": workings, "gaps": gaps, "questions": questions}, fy)
    return lines, said["workings"], said["gaps"], said["questions"]


def for_the_screen(on: date) -> dict:
    """The kinds each door offers, with what each is and where the Act says it."""
    def rows(kinds: dict[str, Kind]) -> list[dict]:
        return [{"key": k, "label": v.label, "hint": v.hint, "section": provision(v.clause, event_date=on)} for k, v in kinds.items()]
    return {"at_leaving": rows(AT_LEAVING), "after_leaving": rows(AFTER),
            "voluntary_retirement_limit": rupee_whole_text(rb.VRS_LIMIT_PAISE), "retrenchment_limit": rupee_whole_text(rb.RETRENCHMENT_LIMIT_PAISE)}
