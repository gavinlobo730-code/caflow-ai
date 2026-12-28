"""What an employer puts into its employees' National Pension System accounts, as recorded (migration 978, POST-B-155).

`domain/payroll/employer_nps` is the rule; this reads and writes `payroll_employer_nps`, which only the API may touch: every read and write goes through the
privileged client whatever client the caller holds, and names the firm and the client.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all, fetch_all_in
from core.ist_clock import ist_fy_label
from domain.income_tax.itr_engine import section_80ccd2_cap_percent
from domain.payroll import employer_nps
from domain.payroll.employer_nps import month_words
from services.audit_service import log_event
from services.voluntary_pf_service import released_months

_RELEASED = ("finalized", "paid")


def nps_rows(db: Any, firm_id: str, client_id: str, employee_id: Optional[str] = None) -> list[dict]:
    """Every contribution recorded for the client's employees, or for one of them. A failed read raises: it is not "none recorded"."""

    def query():
        q = (db_provider.privileged_for(db).table("payroll_employer_nps")
             .select("id, employee_id, first_month, last_month, rate_bps, amount_paise, note, recorded_by, created_at, updated_at")
             .eq("firm_id", firm_id).eq("client_id", client_id))
        return q.eq("employee_id", employee_id) if employee_id else q
    return sorted(fetch_all(query, "id", label="payroll_employer_nps", strict=True), key=lambda r: str(r["first_month"]))


def _years_first_month(month: str) -> str:
    return f"{int(month[:4]) - (int(month[5:7]) < 4)}-04"


def of_the_released_months(db: Any, firm_id: str, client_id: str, month: str, *, before: bool = True) -> dict[str, tuple[int, int]]:
    """employee: (contribution, basic pay and DA) of the financial year's released months: the ones before `month`, or all of them."""
    first = _years_first_month(month)
    last = f"{int(first[:4]) + 1}-03"
    runs = (db_provider.privileged_for(db).table("payroll_runs").select("id, month").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(_RELEASED)).gte("month", first).lte("month", last).execute().data) or []
    ids = [str(r["id"]) for r in runs if not before or str(r["month"])[:7] < month]
    out: dict[str, tuple[int, int]] = {}
    for s in fetch_all_in(lambda: db_provider.privileged_for(db).table("payroll_slips").select("id, employee_id, basic_paise, da_paise, nps_employer_paise"),
                          "run_id", ids, label="payroll_slips.employer_nps") if ids else []:
        nps, salary = out.get(str(s["employee_id"]), (0, 0))
        out[str(s["employee_id"])] = (nps + int(s.get("nps_employer_paise") or 0), salary + int(s.get("basic_paise") or 0) + int(s.get("da_paise") or 0))
    return out


def put_nps_on_all(db: Any, firm_id: str, client_id: str, month: str, employees: list[dict]) -> list[dict]:
    """The employees with this month's contribution on their rows, which is where every computation reads it (`employer_nps.held_by`)."""
    by_employee: dict[str, list[dict]] = {}
    for r in nps_rows(db, firm_id, client_id):
        by_employee.setdefault(str(r["employee_id"]), []).append(r)
    if not by_employee:
        return employees
    paid = of_the_released_months(db, firm_id, client_id, month)
    return [employer_nps.put_on(e, employer_nps.Held(employer_nps.in_force(by_employee.get(str(e.get("id")), ()), month), *paid.get(str(e.get("id")), (0, 0))))
            for e in employees]


def screen_notes(fy: Optional[str] = None) -> dict[str, str]:
    """The sentences beside the boxes, with the limit of the year asked about."""
    year = fy or ist_fy_label()
    new, old = (section_80ccd2_cap_percent(is_government_employee=False, use_new_regime=n, fy=year) for n in (True, False))
    return employer_nps.notes(year, new_regime_percent=new, old_regime_percent=old)


def _refuse_a_released_month(db: Any, firm_id: str, client_id: str, employee_id: str, since: str, what: str) -> None:
    months = released_months(db, firm_id, client_id, employee_id, since=since)
    if months:
        raise HTTPException(status_code=409, detail=(
            f"{what} The payroll of {month_words(months[-1])} is released and keeps what was paid in it, so choose a later month or take that release back first."))


def record_nps(db: Any, *, firm_id: str, client_id: str, employee_id: str, values: dict, current_user: dict) -> dict:
    """Record a contribution from its first month. The one before it is over from then, because the latest that has begun decides a month."""
    first, last = str(values.get("first_month") or "").strip(), (str(values.get("last_month") or "").strip() or None)
    note = (values.get("note") or "").strip() or None
    wrong = employer_nps.problems(first_month=first, last_month=last, rate_bps=values.get("rate_bps"), amount_paise=values.get("amount_paise"), note=note)
    if wrong:
        raise HTTPException(status_code=422, detail=" ".join(wrong))
    _refuse_a_released_month(db, firm_id, client_id, employee_id, first, "This cannot start in that month.")
    store = db_provider.service_db_or_503("Recording an employer's NPS contribution")
    if any(employer_nps.choice_of(r).first_month == first for r in nps_rows(store, firm_id, client_id, employee_id)):
        raise HTTPException(status_code=409, detail=f"A contribution starting in {month_words(first)} is already recorded for this employee. Remove it first.")
    saved = (store.table("payroll_employer_nps").insert({
        "firm_id": firm_id, "client_id": client_id, "employee_id": employee_id, "first_month": f"{first}-01", "last_month": f"{last}-01" if last else None,
        "rate_bps": values.get("rate_bps"), "amount_paise": values.get("amount_paise"), "note": note, "recorded_by": current_user.get("id")}).execute().data or [])
    if not saved:
        raise HTTPException(status_code=503, detail="The contribution could not be recorded. Try again.")
    _log_nps(firm_id, client_id, saved[0], "create", current_user, old=None, new=saved[0])
    return saved[0]


def _one_nps(db: Any, firm_id: str, client_id: str, choice_id: str) -> dict:
    found = [r for r in nps_rows(db, firm_id, client_id) if str(r["id"]) == str(choice_id)]
    if not found:
        raise HTTPException(status_code=404, detail="That NPS contribution was not found.")
    return found[0]


def stop_nps(db: Any, *, firm_id: str, client_id: str, choice_id: str, last_month: str, current_user: dict) -> dict:
    row = _one_nps(db, firm_id, client_id, choice_id)
    last = (last_month or "").strip()
    if employer_nps.problems(first_month=employer_nps.choice_of(row).first_month, last_month=last, rate_bps=1, amount_paise=None, note=None):
        raise HTTPException(status_code=422, detail="Say the last salary month it is made for, as YYYY-MM, not before the month it started.")
    y, m = int(last[:4]), int(last[5:7])
    _refuse_a_released_month(db, firm_id, client_id, str(row["employee_id"]), f"{y + m // 12}-{m % 12 + 1:02d}", "It cannot stop then.")
    store = db_provider.service_db_or_503("Stopping an employer's NPS contribution")
    saved = (store.table("payroll_employer_nps").update({"last_month": f"{last}-01", "updated_at": datetime.now(timezone.utc).isoformat()})
             .eq("id", choice_id).eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
    if not saved:
        raise HTTPException(status_code=404, detail="That NPS contribution was not found.")
    _log_nps(firm_id, client_id, saved[0], "update", current_user, old={"last_month": row.get("last_month")}, new={"last_month": f"{last}-01"})
    return saved[0]


def remove_nps(db: Any, *, firm_id: str, client_id: str, choice_id: str, current_user: dict) -> dict:
    """Take away one recorded by mistake. Refused once a released month could hold it: that one is stopped, not removed."""
    row = _one_nps(db, firm_id, client_id, choice_id)
    _refuse_a_released_month(db, firm_id, client_id, str(row["employee_id"]), employer_nps.choice_of(row).first_month, "It cannot be removed.")
    store = db_provider.service_db_or_503("Removing an employer's NPS contribution")
    store.table("payroll_employer_nps").delete().eq("id", choice_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    _log_nps(firm_id, client_id, row, "delete", current_user, old=row, new=None)
    return {"removed": 1}


def _log_nps(firm_id: str, client_id: str, row: dict, action: str, user: dict, *, old: Optional[dict], new: Optional[dict]) -> None:
    log_event(firm_id, "payroll_employer_nps", str(row.get("id") or row.get("employee_id")), action, actor_id=user.get("auth_user_id"),
              actor_email=user.get("email"), old_data=old, new_data=new, metadata={"client_id": client_id, "employee_id": str(row.get("employee_id"))})
