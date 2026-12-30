"""What this year's payslips have taken so far of a professional tax that is charged by the year (POST-A-935).

The rule is `domain/payroll/yearly_professional_tax`: Jharkhand, Madhya Pradesh and Punjab. This reads the client's released payslips of the financial year
before the month being paid. Only for employees whose State is one of the three: a client with none makes no read.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable, Mapping

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import month_end_date
from core.observability import capture_soft_failure
from domain.payroll import age
from domain.payroll import professional_tax as pt
from domain.payroll import yearly_professional_tax as yearly
from domain.payroll.greater_chennai import is_inside

#: A payslip is a payment only once its run is released (PAY-04).
_RELEASED = ("finalized", "paid")


def _state(emp: Mapping[str, Any]) -> str:
    return str(emp.get("pt_state") or "").strip().upper()


def _here(employees: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """{employee: State} for those the three rules reach."""
    return {str(e["id"]): _state(e) for e in employees if e.get("pt_applicable") and yearly.is_yearly(_state(e)) and not is_inside(dict(e))}


def _the_years_slips(db: Any, firm_id: str, client_id: str, month: str) -> list[dict]:
    """The released payslips from April up to the month before `month`."""
    april = f"{int(month[:4]) if int(month[5:7]) >= 4 else int(month[:4]) - 1}-04"
    runs = [r["id"] for r in fetch_all(
        lambda: privileged_for(db).table("payroll_runs").select("id, month").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", list(_RELEASED)),
        label="yearly_pt.runs") if april <= str(r.get("month") or "")[:7] < month[:7]]
    if not runs:
        return []
    return fetch_all(lambda: privileged_for(db).table("payroll_slips").select("id, employee_id, gross_paise, pt_paise, one_time_lines").in_("run_id", sorted(runs)),
                     label="yearly_pt.slips")


def so_far(db: Any, *, firm_id: str, client_id: str, month: str, employees: Iterable[Mapping[str, Any]]) -> dict[str, yearly.PaidSoFar]:
    """{employee: what this year's payslips have taken}, for the payroll of `month`. {} where no employee is in one of the three States."""
    here = _here(employees)
    if not db or not here:
        return {}
    on = date.fromisoformat(month_end_date(month))
    try:
        slips = _the_years_slips(db, firm_id, client_id, month)
    except Exception as exc:  # noqa: BLE001 - the run is still computed at the State's own monthly amount; what could not be read is said by `yearly.gaps`
        capture_soft_failure(exc, operation="yearly_professional_tax.so_far", firm_id=firm_id, client_id=client_id, month=month)
        return {who: yearly.PaidSoFar(unread=True) for who in here}
    out = {who: yearly.PaidSoFar() for who in here}
    for s in slips:
        who = str(s.get("employee_id"))
        schedule = yearly.schedule_on(here.get(who), on)
        if who not in out or schedule is None:
            continue
        bonus = pt.bonus_in(s.get("one_time_lines"))
        charged = yearly.month_is_charged(schedule, int(s.get("gross_paise") or 0) - bonus)
        was = out[who]
        out[who] = yearly.PaidSoFar(months=was.months + int(charged), paid_paise=was.paid_paise + int(s.get("pt_paise") or 0), not_salary_paise=was.not_salary_paise + bonus)
    return out


def gaps(before: Mapping[str, yearly.PaidSoFar], employees: Iterable[Mapping[str, Any]], slips: Iterable[Mapping[str, Any]], fy: str | None) -> list[str]:
    """What a run says about these employees: payslips of the year that could not be read, and a Punjab employee whose age is not known."""
    by_id = {str(e["id"]): e for e in employees}
    out: list[str] = []
    for slip in slips:
        who = str(slip.get("employee_id"))
        so_far_here = before.get(who)
        if so_far_here is None or int(slip.get("gross_paise") or 0) <= 0:
            continue
        emp, name = by_id[who], by_id[who].get("name") or "An employee"
        if so_far_here.unread:
            out.append(f"{name}: {pt.state_name(_state(emp))} charges its professional tax by the year, and what this year's earlier payslips took could not be read. "
                       f"This month's own amount was taken and nothing was put right for the months before. Recompute the run before releasing it.")
        if _state(emp) == "PB" and int(slip.get("pt_paise") or 0) > 0 and age.senior_status_unknown(emp.get("date_of_birth"), fy):
            out.append(f"{name}: Punjab exempts senior citizens from its professional tax (section 4 of the State Development Tax Act), and no date of birth is on "
                       f"file, so it was deducted. Record the date of birth on the employee.")
    return out
