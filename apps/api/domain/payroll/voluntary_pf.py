"""An employee's own additional provident fund contribution, which the employer need not match (POST-A-806, migration 912).

THE LAW, READ
    The Employees' Provident Funds Scheme, 2026, paragraph 19 (docs/compliance/sources/labour-codes/epf-scheme-2026-gazette-473-2026-06-29.txt):
      (1) "an employee may opt to contribute on a voluntary basis, an additional contribution on wages exceeding the statutory wage ceiling at
          statutory rate or at any rate in excess of statutory rate and the employer shall accordingly transfer such voluntary contributions to the
          Commissioner through the Electronic Challan-cum-Returns", with the proviso that they "shall not exceed wages after such deductions as
          permitted under sub-section 2 of section 18 of the Code" (the Code on Wages, 2019);
      (2) the employer "shall be under no obligation to match" them;
      (3) the employer "shall be liable to pay additional administrative charges on such wages, on which voluntary contributions are paid";
      (4) "The employee or employer may at any time, opt to reduce or stop making such additional voluntary contributions."

WHAT THIS WORKS OUT
    From a recorded choice (a rate on the wages ABOVE the ceiling, or a fixed amount a month) and one slip's own figures: the voluntary contribution, the
    wages above the ceiling it is on, and the sentence that says why it is nothing or less than was asked. It never changes what the employer contributes,
    the pension share or the insurance.

WHAT IT REFUSES TO DECIDE, AND SAYS
    * A wage that does not exceed the ceiling: the paragraph is about wages that do, so nothing is deducted that month.
    * A RATE beside the joint option of paragraph 9(4) (`pf_wage_election`): both already contribute 12% on the wages above the ceiling there, and no text
      read says whether the rate chosen includes that 12% or comes on top. A fixed AMOUNT is additional by its own words and is taken.
    * A month before July 2026: the 2026 Scheme came into force on 29 June 2026, and the 1952 Scheme's paragraph 29(2), which governed a contribution at a
      higher rate before it, is not held.
    * Whether the total of all deductions may pass fifty per cent of the wages: section 18(3) of the Code on Wages says it may not, "subject to the
      provisions of any other law", and the proviso above allows the whole of what is left. The proviso is applied and a month past the half is named.
    * EPFO's answer 18 of 08-10-2025, given under the 1952 Scheme, charges the employer's administrative charge only up to the ceiling where the voluntary
      part is the employee's alone. Paragraph 19(3) is later and says "on such wages": it is followed, and the older answer is shown beside it.

Section 80C is untouched: the provident fund an employee pays is claimed on their declaration here, voluntary or not, so the month's tax does not move with
this record.
"""
from __future__ import annotations

import re
from calendar import month_name
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from domain.money_sentence import rupee_text
from domain.money_text import percent_text
from domain.payroll import pay_heads

PARA = "Employees' Provident Funds Scheme, 2026, para 19"

#: The first whole wage month after the 2026 Scheme came into force (29-06-2026).
FROM_MONTH = "2026-07"

_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
NOTE_MAX_CHARS = 500


@dataclass(frozen=True)
class Choice:
    first_month: str
    last_month: Optional[str]
    rate_bps: Optional[int]
    amount_paise: Optional[int]


@dataclass(frozen=True)
class Worked:
    """The voluntary contribution of one employee-month, the wages above the ceiling it is on, and what to say about it."""
    contribution_paise: int = 0
    wages_paise: int = 0
    said: tuple[str, ...] = ()


NOTHING = Worked()


def month_words(month: str) -> str:
    """"2026-09" as "September 2026"."""
    return f"{month_name[int(month[5:7])]} {month[:4]}"


def _month_of(value: Any) -> str:
    return str(value or "")[:7]


def choice_of(row: dict) -> Choice:
    return Choice(first_month=_month_of(row.get("first_month")), last_month=_month_of(row.get("last_month")) or None,
                  rate_bps=row.get("rate_bps"), amount_paise=row.get("amount_paise"))


def in_force(rows: Iterable[dict], month: str) -> Optional[Choice]:
    """The choice that decides a wage month: the one that BEGAN last, on or before it. If that one has ended, nothing is in force: an earlier choice does
    not come back because a later one stopped."""
    begun = sorted((c for c in map(choice_of, rows) if c.first_month and c.first_month <= month), key=lambda c: c.first_month)
    if not begun:
        return None
    last = begun[-1]
    return None if last.last_month and last.last_month < month else last


def by_employee(rows: Iterable[dict], month: str) -> dict[str, Choice]:
    held: dict[str, list[dict]] = {}
    for r in rows:
        held.setdefault(str(r.get("employee_id")), []).append(r)
    return {e: c for e, c in ((e, in_force(rs, month)) for e, rs in held.items()) if c is not None}


def _nearest_rupee(paise: int) -> int:
    """Para 18(5): each contribution "to the nearest rupee, fifty paise or more to be counted as the next higher rupee"."""
    return (paise + 50) // 100 * 100


def work(choice: Optional[Choice], *, who: str, month: str, pf_applicable: bool, pf_wages_paise: int, ceiling_paise: int, statutory_rate_bps: int,
         on_actual_wages: bool, wages_left_paise: int, all_wages_paise: int, other_deductions_paise: int) -> Worked:
    """`wages_left_paise` is the wages less every other deduction of the month (`other_deductions_paise`); `all_wages_paise` the wages section 18(3) takes the
    half of, which are not the provident fund's (`pay_heads.payment_wages_paise`)."""
    if choice is None:
        return NOTHING
    where = f"{who}, {month_words(month)}: "
    if not pf_applicable:
        return Worked(said=(f"{where}a voluntary provident fund contribution is recorded, but provident fund does not apply to this employee, so nothing "
                            "was deducted for it.",))
    above = max(0, int(pf_wages_paise) - int(ceiling_paise))
    if above == 0:
        return Worked(said=(f"{where}the voluntary provident fund contribution was not deducted. It is on wages above the ceiling of "
                            f"{rupee_text(ceiling_paise)} ({PARA}(1)), and the wages of this month do not pass it.",))
    if on_actual_wages and choice.rate_bps is not None:
        return Worked(said=(f"{where}the voluntary provident fund contribution was not deducted. The joint option already puts {percent_text(statutory_rate_bps)} "
                            "on the wages above the ceiling, and no text read says whether the rate recorded includes it. Record the extra as a fixed "
                            "amount a month.",))
    asked = _nearest_rupee(above * int(choice.rate_bps) // 10000) if choice.rate_bps is not None else int(choice.amount_paise or 0)
    said: list[str] = []
    given = min(asked, max(0, int(wages_left_paise)) // 100 * 100)
    if given < asked:
        said.append(f"{where}the voluntary provident fund contribution recorded comes to {rupee_text(asked)} and only {rupee_text(given)} was deducted: it "
                    f"cannot be more than what is left of the wages after the other deductions ({PARA}(1), proviso).")
    least = _nearest_rupee(above * int(statutory_rate_bps) // 10000)
    if given and given == asked and not on_actual_wages and given < least:
        said.append(f"{where}the voluntary provident fund contribution of {rupee_text(given)} is less than {percent_text(statutory_rate_bps)} of the wages above "
                    f"the ceiling ({rupee_text(least)}), and {PARA}(1) speaks of that rate or a higher one. It was deducted as recorded.")
    deducted = int(other_deductions_paise) + given
    if given and 2 * deducted > int(all_wages_paise):
        said.append(f"{where}with the voluntary provident fund contribution the deductions come to {rupee_text(deducted)}, more than half of the wages of "
                    f"{rupee_text(all_wages_paise)}. Section 18(3) of the Code on Wages limits all deductions to fifty per cent, subject to any other law, "
                    "and the provident fund scheme allows the whole of what is left. Check it with the employee.")
    return Worked(contribution_paise=given, wages_paise=above if given else 0, said=tuple(said))


def pf_wages_of(slip: dict) -> int:
    """The provident fund wage of a computed slip: the month's own and what was paid once in it."""
    return int(slip.get("pf_wages_paise") or 0) + int(slip.get("one_time_pf_wages_paise") or 0)


def of_slip(choice: Optional[Choice], slip: dict, *, who: str, month: str, pf_applicable: bool, ceiling_paise: int, statutory_rate_bps: int) -> Worked:
    """`work` on a computed slip's own figures, whether or not a voluntary contribution is already in them: the run adds what this answers, and the
    release asks it again of the stored slip."""
    if choice is None:
        return NOTHING
    gross, wages = int(slip.get("gross_paise") or 0), pf_wages_of(slip)
    others = sum(int(slip.get(k) or 0) for k in ("pf_employee_paise", "esi_employee_paise", "pt_paise", "lwf_employee_paise", "tds_paise",
                                               "loan_recovery_paise", "own_deductions_paise")) \
        - int(slip.get("pf_voluntary_paise") or 0)
    return work(choice, who=who, month=month, pf_applicable=pf_applicable, pf_wages_paise=wages, ceiling_paise=ceiling_paise,
                statutory_rate_bps=statutory_rate_bps, on_actual_wages=bool(slip.get("pf_on_actual_wages")),
                wages_left_paise=min(gross, wages) - others, all_wages_paise=pay_heads.payment_wages_paise(slip), other_deductions_paise=others)


def added_to(slip: dict, worked: Worked, *, ceiling_paise: int, admin_rate_bps: int) -> dict:
    """The slip with the voluntary part in it. The employee's deduction and the net move by the contribution; the employer's shares, the pension and the
    insurance do not; the administrative charge is worked on the wages up to the ceiling and those above it together (para 19(3))."""
    given = worked.contribution_paise
    out = {**slip, "pf_voluntary_paise": given, "pf_voluntary_wages_paise": worked.wages_paise}
    if not given:
        return out
    out["pf_employee_paise"] = int(slip["pf_employee_paise"]) + given
    out["net_paise"] = int(slip["net_paise"]) - given
    if not slip.get("pf_on_actual_wages"):
        out["pf_admin_paise"] = _nearest_rupee((int(ceiling_paise) + worked.wages_paise) * int(admin_rate_bps) // 10000)
    return out


def release_gaps(choice: Optional[Choice], slip: dict, *, who: str, month: str, pf_applicable: bool, ceiling_paise: int, statutory_rate_bps: int) -> list[str]:
    """What a run says about a slip's voluntary contribution, read off the slip: the sentences above, or that the record changed after it was computed."""
    worked = of_slip(choice, slip, who=who, month=month, pf_applicable=pf_applicable, ceiling_paise=ceiling_paise, statutory_rate_bps=statutory_rate_bps)
    held = int(slip.get("pf_voluntary_paise") or 0)
    if held != worked.contribution_paise:
        return [f"{who}, {month_words(month)}: this slip deducts a voluntary provident fund contribution of {rupee_text(held)} and the record now gives "
                f"{rupee_text(worked.contribution_paise)}. Recompute the run before releasing it."]
    return list(worked.said)


# ── The record, at the door ──────────────────────────────────────────────────

def problems(*, first_month: str, last_month: Optional[str], rate_bps: Optional[int], amount_paise: Optional[int], note: Optional[str],
             statutory_rate_bps: int, joint_option_in_force: bool) -> list[str]:
    """Every problem with a choice somebody typed, in sentences."""
    out: list[str] = []
    if not _MONTH.match(first_month or ""):
        out.append("Say the first salary month the contribution applies to, as YYYY-MM.")
    elif first_month < FROM_MONTH:
        out.append(f"A voluntary contribution can be recorded from {month_words(FROM_MONTH)}. The scheme that provides for it came into force on "
                   "29 June 2026, and the rule that applied before it is not held here.")
    if last_month is not None and not _MONTH.match(last_month):
        out.append("Write the last salary month as YYYY-MM, or leave it blank.")
    elif last_month and _MONTH.match(first_month or "") and last_month < first_month:
        out.append("The last salary month cannot be before the first.")
    if (rate_bps is None) == (amount_paise is None):
        out.append("Give either a rate on the wages above the ceiling or a fixed amount a month, not both.")
    if rate_bps is not None and not statutory_rate_bps <= rate_bps <= 10000:
        out.append(f"The rate is on the wages above the ceiling and is {percent_text(statutory_rate_bps)} or more, up to 100%: {PARA}(1) says \"at statutory rate "
                   "or at any rate in excess of statutory rate\".")
    if rate_bps is not None and joint_option_in_force:
        out.append("The employer's joint option is recorded for this employee, so both already contribute on the wages above the ceiling. Record the extra "
                   "as a fixed amount a month.")
    if amount_paise is not None and (amount_paise <= 0 or amount_paise % 100):
        out.append("The fixed amount is in whole rupees and is more than nil.")
    if len(note or "") > NOTE_MAX_CHARS:
        out.append(f"The note is at most {NOTE_MAX_CHARS} characters.")
    return out


#: What the screen says beside the boxes.
NOTES = {
    "what": ("The employee pays this from their own salary on top of the ordinary provident fund, and the employer does not match it. It is on the wages "
             f"above the wage ceiling ({PARA})."),
    "admin": ("The employer pays its administrative charge on those wages too: para 19(3) says so. EPFO's own answer 18 of 8 October 2025, given under the "
              "scheme this one replaced, charged it only up to the ceiling. The payroll follows the scheme."),
    "file": ("It goes in the ordinary monthly return, inside the employee's contribution. No document read says how EPFO's portal checks the employer's "
             "column for such a member, or where the extra administrative charge is raised: compare the challan with the figures here."),
    "tax": ("Under the old tax regime it lowers the tax only through the employee's declaration, as the rest of their provident fund does here."),
    "stop": "It can be reduced or stopped at any time. A month already released keeps what was deducted in it.",
}

#: Beside the return, once per file that carries such a member.
FILE_WARNING = (
    "{n} member(s) in this file pay a voluntary provident fund contribution of {amount} in all, on wages above the ceiling of {wages}. It is inside the "
    "employee's column (7). The employer does not match it, so for them column 9 is the employer's own share and not column 7 less column 8, and no document "
    "read says how the portal checks that. The administrative charge here is also on those wages (para 19(3)), which the file has no column for: compare the "
    "challan before paying.")
