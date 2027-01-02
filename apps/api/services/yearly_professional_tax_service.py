"""What this year's payslips have taken so far of a professional tax that is charged by the year or the half-year (POST-A-935, POST-A-1005).

The rules are `domain/payroll/yearly_professional_tax` (Jharkhand, Madhya Pradesh, Manipur and Punjab) and `domain/payroll/half_yearly_professional_tax` (Kerala).
This reads the client's released payslips of the financial year before the month being paid. Only for employees in one of those States: a client with none makes
no read.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable, Mapping

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import month_end_date
from core.observability import capture_soft_failure
from domain.payroll import age
from domain.payroll import half_yearly_professional_tax as half_yearly
from domain.payroll import professional_tax as pt
from domain.payroll import salary_for_professional_tax as counted
from domain.payroll import yearly_professional_tax as yearly
from domain.payroll.greater_chennai import is_inside

#: A payslip is a payment only once its run is released (PAY-04).
_RELEASED = ("finalized", "paid")


def _state(emp: Mapping[str, Any]) -> str:
    return str(emp.get("pt_state") or "").strip().upper()


def _here(employees: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """{employee: State} for those the rules reach."""
    return {str(e["id"]): _state(e) for e in employees if e.get("pt_applicable") and (yearly.is_yearly(_state(e)) or half_yearly.is_half_yearly(_state(e)))
            and not is_inside(dict(e))}


def _the_years_slips(db: Any, firm_id: str, client_id: str, month: str) -> list[dict]:
    """The released payslips from April up to the month before `month`, each with the month it is for."""
    april = f"{int(month[:4]) if int(month[5:7]) >= 4 else int(month[:4]) - 1}-04"
    runs = {r["id"]: str(r.get("month"))[:7] for r in fetch_all(
        lambda: privileged_for(db).table("payroll_runs").select("id, month").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", list(_RELEASED)),
        label="yearly_pt.runs") if april <= str(r.get("month") or "")[:7] < month[:7]}
    if not runs:
        return []
    slips = fetch_all(lambda: privileged_for(db).table("payroll_slips")
                      .select("id, run_id, employee_id, gross_paise, pt_paise, hra_paise, lta_paise, medical_paise, own_heads, one_time_lines").in_("run_id", sorted(runs)),
                      label="yearly_pt.slips")
    return [{**s, "month": runs.get(s.get("run_id"), "")} for s in slips]


def so_far(db: Any, *, firm_id: str, client_id: str, month: str, employees: Iterable[Mapping[str, Any]]) -> dict[str, yearly.PaidSoFar]:
    """{employee: what this year's payslips have taken}, for the payroll of `month`. {} where no employee is in one of those States."""
    here = _here(employees)
    if not here:
        return {}
    on = date.fromisoformat(month_end_date(month))
    try:
        slips = _the_years_slips(db, firm_id, client_id, month)
    except Exception as exc:  # noqa: BLE001 - the run is still computed at the State's own monthly amount; what could not be read is said by `yearly.gaps`
        capture_soft_failure(exc, operation="yearly_professional_tax.so_far", firm_id=firm_id, client_id=client_id, month=month)
        return {who: yearly.PaidSoFar(unread=True, half=half_yearly.ThisHalf(unread=True)) for who in here}
    out = {who: yearly.PaidSoFar() for who in here}
    first_of_the_half = half_yearly.half_of(on).isoformat()[:7]
    for s in slips:
        who = str(s.get("employee_id"))
        if who not in out:
            continue
        state, was = here[who], out[who]
        left_out, gross, taken = counted.left_out_paise(state, s), int(s.get("gross_paise") or 0), int(s.get("pt_paise") or 0)
        schedule = yearly.schedule_on(state, on)
        charged = schedule is not None and yearly.month_is_charged(schedule, gross - counted.one_time_paise(state, s.get("one_time_lines")))
        half = was.half if s["month"] < first_of_the_half else half_yearly.ThisHalf(
            months=was.half.months + 1, income_paise=was.half.income_paise + gross - left_out, taken_paise=was.half.taken_paise + taken)
        out[who] = yearly.PaidSoFar(months=was.months + int(charged), paid_paise=was.paid_paise + taken, not_salary_paise=was.not_salary_paise + left_out, half=half)
    return out


def gaps(before: Mapping[str, yearly.PaidSoFar], employees: Iterable[Mapping[str, Any]], slips: Iterable[Mapping[str, Any]], fy: str | None,
         month: str) -> list[str]:
    """What a run says about these employees: payslips of the year that could not be read, a Punjab employee whose age is not known, and in August and February
    what Kerala's half-year was worked out from."""
    by_id = {str(e["id"]): e for e in employees}
    out: list[str] = []
    for slip in slips:
        who = str(slip.get("employee_id"))
        so_far_here = before.get(who)
        if so_far_here is None:
            continue
        emp, name = by_id[who], by_id[who].get("name") or "An employee"
        if half_yearly.is_half_yearly(_state(emp)):
            out.extend(half_yearly.gaps(_state(emp), name, on=date.fromisoformat(month_end_date(month)), joined=half_yearly.joined_on(emp),
                                        gross_paise=int(slip.get("gross_paise") or 0), before=so_far_here.half))
            continue
        if int(slip.get("gross_paise") or 0) <= 0:
            continue
        if so_far_here.unread:
            out.append(f"{name}: {pt.state_name(_state(emp))} charges its professional tax by the year, and what this year's earlier payslips took could not be read. "
                       f"This month's own amount was taken and nothing was put right for the months before. Recompute the run before releasing it.")
        if _state(emp) == "PB" and int(slip.get("pt_paise") or 0) > 0 and age.senior_status_unknown(emp.get("date_of_birth"), fy):
            out.append(f"{name}: Punjab exempts senior citizens from its professional tax (section 4 of the State Development Tax Act), and no date of birth is on "
                       f"file, so it was deducted. Record the date of birth on the employee.")
    return out
