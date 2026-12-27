"""Who pays provident fund at ten per cent. and not twelve, and from which salary month (POST-A-933, migration 940).

THE LAW, READ
    Code on Social Security, 2020, section 16(1)(a) (docs/compliance/sources/labour-codes/code-on-social-security-2020.txt): the employer's contribution
    "shall be ten per cent. of the wages", the employee's "shall be equal to" it and may be more if the employee so desires, and the first proviso puts
    "twelve per cent." in both places for the establishments the Central Government notifies.
    S.O. 3582(E) of 1 July 2026 (labour-codes/epf-contribution-rate-so-3582e-2026-07-01.txt) notifies every establishment EXCEPT, in its paragraph 2:
    one for which a resolution plan or repayment plan has been approved under the Insolvency and Bankruptcy Code, 2016; and one in the jute, beedi or
    brick industry, in the coir industry other than the spinning sector, or a guar gum factory. Those stay at ten. "Deemed to come into force from the
    21st day of November, 2025", in supersession of S.O. 320(E) of 9 April 1997. It has no words about how many people an employer has.

WHAT THIS HOLDS
    The class a client was RECORDED in, with the salary months it is for: nothing here infers an industry. A client with none recorded is at twelve. The
    pension share is still 8.33 per cent. of the wages and still comes out of the employer's contribution (section 16(1)(b)(i)), so at ten the provident
    fund keeps 1.67; the insurance and the administrative charge do not move.

WHAT IT LEAVES TO A PERSON
    * A salary month up to November 2025. The 1997 notification governed until 20 November 2025 and is not held, so such a month is worked at twelve and
      the run says so.
    * The month a plan was approved in. The notification gives the establishment and not a day inside a month, so the first salary month is stated by
      whoever records it.
"""
from __future__ import annotations

import re
from calendar import month_name
from dataclasses import dataclass, replace
from typing import Any, NamedTuple, Optional

from domain.money_text import percent_text
from domain.payroll.statutory import PFRates, pf_rates_for_month, wage_month_of

NOTIFICATION = "S.O. 3582(E) of 1 July 2026"
#: Section 16(1)(a), before its first proviso.
REDUCED_BPS = 1000
#: The first whole salary month after the notification's own day, 21-11-2025.
FROM_MONTH = "2025-12"

#: What the client was recorded as -> the words of paragraph 2, as a person reads them. The order is the notification's.
CLASSES: dict[str, str] = {
    "approved_plan": "A resolution plan or repayment plan has been approved for it under the Insolvency and Bankruptcy Code, 2016",
    "jute": "It is in the jute industry",
    "beedi": "It is in the beedi industry",
    "brick": "It is in the brick industry",
    "coir": "It is in the coir industry, other than spinning",
    "guar_gum": "It is a guar gum factory",
}

QUESTION = "The provident fund contribution is 12% of the wages for each side. A few kinds of employer stay at 10%."
NOTE = (f"{NOTIFICATION} names them, and it counts from 21 November 2025. Having fewer than 20 employees is not one of them. At 10% the pension "
        "share is still 8.33% of the wages and comes out of the employer's part. An employee may still put in more on their own.")

_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


@dataclass(frozen=True)
class Reduced:
    """The client's recorded place on the list, for the salary months it covers (both "YYYY-MM"; no last month: until it is ended)."""
    kind: str
    first_month: str
    last_month: Optional[str] = None

    def covers(self, month: str) -> bool:
        return self.first_month <= month and (self.last_month is None or month <= self.last_month)


class ClientPf(NamedTuple):
    """What a client's payroll settings decide of its provident fund: the reading of the one-half test (POST-A-768) and the class above. Read together,
    so no caller can take one and forget the other."""
    employer_pf_counted: Optional[bool] = None
    reduced: Optional[Reduced] = None


NOTHING_RECORDED = ClientPf()


def month_words(month: str) -> str:
    return f"{month_name[int(month[5:7])]} {month[:4]}"


def of_settings(row: Optional[dict]) -> Optional[Reduced]:
    """The class held on a `client_payroll_settings` row, or None. The database keeps the class and its first month together."""
    if not row or not row.get("pf_reduced_class") or not row.get("pf_reduced_from"):
        return None
    last = row.get("pf_reduced_to")
    return Reduced(str(row["pf_reduced_class"]), str(row["pf_reduced_from"])[:7], str(last)[:7] if last else None)


def rates(fy: Optional[str], month: Optional[int], reduced: Optional[Reduced]) -> PFRates:
    """The provident fund rates of a salary month for this client: the year's, with both contributions at ten where the class covers the month. A month
    that is not known takes the year's own figures, as `pf_rates_for_month` does."""
    base = pf_rates_for_month(fy, month)
    ym = wage_month_of(fy, month)
    if reduced is None or ym is None or not reduced.covers(f"{ym[0]:04d}-{ym[1]:02d}"):
        return base
    return replace(base, employee_rate_bps=REDUCED_BPS, employer_rate_bps=REDUCED_BPS)


def gaps(slips: list[dict], month: str, fy: str, reduced: Optional[Reduced]) -> list[str]:
    """What a run says about the rate, read off its slips so the draft and the release ask alike: a month the older notification governed, and slips worked
    out before the class was recorded, changed or ended."""
    out: list[str] = []
    contributing = [s for s in slips if int(s.get("pf_employee_paise") or 0) > 0]
    if not contributing:
        return out
    if reduced is not None and month < FROM_MONTH:
        out.append(f"This client is recorded as paying provident fund at 10% from {month_words(reduced.first_month)}. {month_words(month)} was worked out at "
                   f"12%: until 20 November 2025 an older notification said who paid 10%, and it is not held here.")
    here = rates(fy, int(month[5:7]), reduced)
    if any(_worked_at_the_other_rate(s, here) for s in contributing):
        out.append(f"Provident fund on these payslips was not worked out at {percent_text(here.employee_rate_bps)}, the rate this client's payroll Setup now gives "
                   f"for {month_words(month)}. Recompute the run before releasing it.")
    return out


def _worked_at_the_other_rate(slip: dict, here: PFRates) -> bool:
    """Whether a slip's own contribution is the other rate's figure on the wage it holds, to the rupee. A slip that is neither is somebody else's question."""
    wages = int(slip.get("pf_wages_paise") or 0) + int(slip.get("one_time_pf_wages_paise") or 0)
    on = wages if slip.get("pf_on_actual_wages") else min(wages, here.ceiling_for(wages))
    held = int(slip.get("pf_employee_paise") or 0) - int(slip.get("pf_voluntary_paise") or 0)
    other = 1200 if here.employee_rate_bps == REDUCED_BPS else REDUCED_BPS
    return held != _rupee(on, here.employee_rate_bps) and held == _rupee(on, other)


def _rupee(wages_paise: int, bps: int) -> int:
    return (wages_paise * bps // 10000 + 50) // 100 * 100


def problems(*, kind: Any, first_month: Any, last_month: Any) -> list[str]:
    """Every problem with a class somebody chose, in sentences."""
    out: list[str] = []
    if kind not in CLASSES:
        out.append("Choose which kind of employer on the list this client is.")
    first_reads = bool(_MONTH.match(str(first_month or "")))
    if not first_reads:
        out.append("Choose the first salary month at 10%.")
    elif str(first_month) < FROM_MONTH:
        out.append(f"10% can be recorded from {month_words(FROM_MONTH)}. The notification that names these employers counts from 21 November 2025, and the "
                   "older one that came before it is not held here.")
    if last_month not in (None, ""):
        if not _MONTH.match(str(last_month)):
            out.append("Choose the last salary month at 10%, or leave it blank.")
        elif first_reads and str(last_month) < str(first_month):
            out.append("The last salary month at 10% cannot be before the first.")
    return out
