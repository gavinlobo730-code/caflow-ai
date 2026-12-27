"""What Greater Chennai's professional tax is read against, for one client's payroll of one month (POST-A-885).

The rule is `domain/payroll/greater_chennai`. This reads what the rule needs and the month being paid does not hold: last year's released payslips, the
perquisites valued for that year, and whether this half-year's tax is still to be taken from somebody who drew no pay in August or January.

Only for employees the record places inside the Corporation's limits: a client with none makes no read.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Iterable, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_fy_label, month_end_date, preceding_fy
from core.observability import capture_soft_failure
from domain.money_sentence import rupee_text
from domain.payroll import greater_chennai as gc

#: A payslip is a payment only once its run is released (PAY-04).
_RELEASED = ("finalized", "paid")


def _day(value: Any) -> Optional[date]:
    text = str(value or "")[:10]
    return date.fromisoformat(text) if len(text) == 10 else None


def _months_between(first: date, last: date) -> list[str]:
    """Every month from `first` up to and not including the month of `last`, as "YYYY-MM"."""
    out, y, m = [], first.year, first.month
    while (y, m) < (last.year, last.month):
        out.append(f"{y}-{m:02d}")
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    return out


def _slips_by_month(db, firm_id: str, client_id: str, months: set[str]) -> dict[str, dict[str, dict]]:
    """{employee: {month: the released payslip}} for the months asked."""
    runs = {r["id"]: r["month"] for r in fetch_all(
        lambda: privileged_for(db).table("payroll_runs").select("id, month").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", list(_RELEASED)),
        label="greater_chennai.runs") if r.get("month") in months}
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    if not runs:
        return out
    for s in fetch_all(lambda: privileged_for(db).table("payroll_slips").select("id, run_id, employee_id, gross_paise, one_time_earnings_paise, pt_paise")
                       .in_("run_id", sorted(runs)), label="greater_chennai.slips"):
        out[str(s["employee_id"])][runs[s["run_id"]]] = s
    return out


def _perquisites(db, firm_id: str, client_id: str, fy: str) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for r in fetch_all(lambda: privileged_for(db).table("payroll_perquisites").select("id, employee_id, value_paise").eq("firm_id", firm_id)
                       .eq("client_id", client_id).eq("fy", fy), label="greater_chennai.perquisites"):
        out[str(r["employee_id"])] += max(0, int(r.get("value_paise") or 0))
    return out


def _owed_from_an_unpaid_month(mine: dict[str, dict], on: date) -> bool:
    """No pay was drawn in the half-year's August or January, and no payslip since has taken the tax (rule 277(5))."""
    taken_in = gc.deduction_month(gc.half_year_of(on))
    then = mine.get(f"{taken_in:%Y-%m}")
    if then is None or int(then.get("gross_paise") or 0) > 0:
        return False
    return not any(int(mine[m].get("pt_paise") or 0) for m in _months_between(taken_in, on) if m in mine)


def positions(db, *, firm_id: str, client_id: str, month: str, employees: Iterable[dict]) -> dict[str, gc.Position]:
    """{employee: their position} for the employees inside the Corporation's limits, for the payroll of `month`."""
    here = [e for e in employees if gc.is_inside(e)]
    if not db or not here:
        return {}
    on = date.fromisoformat(month_end_date(month))
    income_year = preceding_fy(ist_fy_label(on))
    april = date(int(income_year[:4]), 4, 1)
    year = _months_between(april, date(april.year + 1, 4, 1))
    since = _months_between(gc.deduction_month(gc.half_year_of(on)), on)
    unread = False
    slips: dict[str, dict[str, dict]] = {}
    perquisites: dict[str, int] = {}
    try:
        slips = _slips_by_month(db, firm_id, client_id, {*year, *since})
        perquisites = _perquisites(db, firm_id, client_id, income_year)
    except Exception as exc:  # noqa: BLE001 - the run is still computed; each employee this decides is named with what could not be read
        capture_soft_failure(exc, operation="greater_chennai.positions", firm_id=firm_id, client_id=client_id, month=month)
        unread = True
    out: dict[str, gc.Position] = {}
    for e in here:
        who = str(e["id"])
        mine = slips.get(who, {})
        paid = [mine[m] for m in year if m in mine]
        joined = _day(e.get("joining_date"))
        out[who] = gc.Position(
            income_year=income_year, unread=unread,
            stated_paise=(int(e["pt_half_yearly_income_paise"]) if e.get("pt_half_yearly_income_paise") is not None
                          and e.get("pt_half_yearly_income_fy") == income_year else None),
            paid_here=None if unread else gc.YearPaidHere(
                months=len(paid), gross_paise=sum(int(s.get("gross_paise") or 0) for s in paid),
                one_time_paise=sum(int(s.get("one_time_earnings_paise") or 0) for s in paid),
                perquisites_paise=perquisites.get(who, 0), employed_all_year=joined is None or joined <= april),
            owed_from_an_unpaid_month=_owed_from_an_unpaid_month(mine, on))
    return out


def gaps(held: dict[str, gc.Position], employees: Iterable[dict], slips: Iterable[dict], month: str) -> list[str]:
    """What the run says about these employees: tax that could not be worked out, somebody who joined after it was taken, and a payslip that no longer
    agrees with what is on record."""
    by_id = {str(e["id"]): e for e in employees}
    on = date.fromisoformat(month_end_date(month))
    out: list[str] = []
    for slip in slips:
        who = str(slip.get("employee_id"))
        position = held.get(who)
        gross = int(slip.get("gross_paise") or 0)
        if position is None or gross <= 0:
            continue
        name = by_id[who].get("name") or "An employee"
        for said in (position.gap(on), gc.joined_after_the_deduction(_day(by_id[who].get("joining_date")), on)):
            if said:
                out.append(f"{name}: {said}")
        due, on_the_slip = position.deducted_in(on, gross), int(slip.get("pt_paise") or 0)
        if due != on_the_slip:
            out.append(f"{name}: the payslip takes {rupee_text(on_the_slip)} of Greater Chennai professional tax and it works out to {rupee_text(due)} on what "
                       f"is recorded now. Recompute the run before releasing it.")
    return out
