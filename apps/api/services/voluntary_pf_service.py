"""The recorded choices of an employee to pay more provident fund than the employer matches (migration 912, POST-A-806).

`domain/payroll/voluntary_pf` is the rule; this reads and writes `payroll_voluntary_pf`, which only the API may touch: every read and write here goes through
the privileged client whatever client the caller holds, and names the firm and the client.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all
from core.ist_clock import ist_fy_label
from domain.payroll import contribution_rate, pf_wage_election, voluntary_pf
from services import pf_rate_service
from services.audit_service import log_event

_RELEASED = ("finalized", "paid")


def rows(db, firm_id: str, client_id: str, employee_id: Optional[str] = None) -> list[dict]:
    """Every choice recorded for the client's employees, or for one of them. A failed read raises: it is not "none recorded"."""

    def query():
        q = (db_provider.privileged_for(db).table("payroll_voluntary_pf")
             .select("id, employee_id, first_month, last_month, rate_bps, amount_paise, note, recorded_by, created_at, updated_at")
             .eq("firm_id", firm_id).eq("client_id", client_id))
        return q.eq("employee_id", employee_id) if employee_id else q
    return sorted(fetch_all(query, "id", label="payroll_voluntary_pf", strict=True), key=lambda r: str(r["first_month"]))


def in_force_for(db, firm_id: str, client_id: str, month: str) -> dict[str, voluntary_pf.Choice]:
    return voluntary_pf.by_employee(rows(db, firm_id, client_id), month)


def released_months(db, firm_id: str, client_id: str, employee_id: str, *, since: str) -> list[str]:
    """The salary months from `since` that are released and in which this employee has a slip, in order."""
    runs = (db_provider.privileged_for(db).table("payroll_runs").select("id, month").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(_RELEASED)).gte("month", since).execute().data) or []
    by_id = {str(r["id"]): str(r["month"])[:7] for r in runs}
    if not by_id:
        return []
    slips = (db_provider.privileged_for(db).table("payroll_slips").select("run_id").eq("employee_id", employee_id).in_("run_id", list(by_id)).execute().data) or []
    return sorted({by_id[str(s["run_id"])] for s in slips if str(s.get("run_id")) in by_id})


def _refuse_a_released_month(db, firm_id: str, client_id: str, employee_id: str, since: str, what: str) -> None:
    months = released_months(db, firm_id, client_id, employee_id, since=since)
    if months:
        raise HTTPException(status_code=409, detail=(
            f"{what} The payroll of {voluntary_pf.month_words(months[-1])} is released and keeps what was deducted in it, so choose a later month or take "
            "that release back first."))


def record(db, *, firm_id: str, client_id: str, employee: dict, values: dict, current_user: dict) -> dict:
    """Record a choice from its first month. The one before it is over from then, because the latest that has begun decides a month."""
    first, last = str(values.get("first_month") or "").strip(), (str(values.get("last_month") or "").strip() or None)
    if not employee.get("pf_applicable"):
        raise HTTPException(status_code=422, detail="Provident fund does not apply to this employee, so there is nothing for a voluntary contribution to add to.")
    note = (values.get("note") or "").strip() or None
    known = first if voluntary_pf._MONTH.match(first) else voluntary_pf.FROM_MONTH
    wrong = voluntary_pf.problems(
        first_month=first, last_month=last, rate_bps=values.get("rate_bps"), amount_paise=values.get("amount_paise"), note=note,
        statutory_rate_bps=contribution_rate.rates(ist_fy_label(date.fromisoformat(f"{known}-01")), int(known[5:7]),
                                                   pf_rate_service.of_client(db, firm_id, client_id).reduced).employee_rate_bps,
        joint_option_in_force=pf_wage_election.applies(employee, fy_label=ist_fy_label(date.fromisoformat(f"{known}-01")), month=int(known[5:7])))
    if wrong:
        raise HTTPException(status_code=422, detail=" ".join(wrong))
    _refuse_a_released_month(db, firm_id, client_id, str(employee["id"]), first, "This cannot start in that month.")
    store = db_provider.service_db_or_503("Recording a voluntary provident fund contribution")
    if any(voluntary_pf.choice_of(r).first_month == first for r in rows(store, firm_id, client_id, str(employee["id"]))):
        raise HTTPException(status_code=409, detail=f"A contribution starting in {voluntary_pf.month_words(first)} is already recorded for this employee. "
                                                    "Remove it first.")
    row = {"firm_id": firm_id, "client_id": client_id, "employee_id": employee["id"], "first_month": f"{first}-01",
           "last_month": f"{last}-01" if last else None, "rate_bps": values.get("rate_bps"), "amount_paise": values.get("amount_paise"), "note": note,
           "recorded_by": current_user.get("id")}
    saved = (store.table("payroll_voluntary_pf").insert({
        "firm_id": firm_id, "client_id": client_id, "employee_id": row["employee_id"], "first_month": row["first_month"], "last_month": row["last_month"],
        "rate_bps": row["rate_bps"], "amount_paise": row["amount_paise"], "note": note, "recorded_by": row["recorded_by"]}).execute().data or [row])[0]
    _log(firm_id, client_id, saved, "create", current_user, old=None, new=row)
    return saved


def _one(db, firm_id: str, client_id: str, choice_id: str) -> dict:
    found = [r for r in rows(db, firm_id, client_id) if str(r["id"]) == str(choice_id)]
    if not found:
        raise HTTPException(status_code=404, detail="That voluntary contribution was not found.")
    return found[0]


def stop(db, *, firm_id: str, client_id: str, choice_id: str, last_month: str, current_user: dict) -> dict:
    """The employee or the employer stops it (para 19(4)): the last month it applies to."""
    row = _one(db, firm_id, client_id, choice_id)
    choice = voluntary_pf.choice_of(row)
    last = (last_month or "").strip()
    if not voluntary_pf._MONTH.match(last) or last < choice.first_month:
        raise HTTPException(status_code=422, detail="Say the last salary month it applies to, as YYYY-MM, not before the month it started.")
    y, m = int(last[:4]), int(last[5:7])
    after = f"{y + m // 12}-{m % 12 + 1:02d}"
    _refuse_a_released_month(db, firm_id, client_id, str(row["employee_id"]), after, "It cannot stop then.")
    store = db_provider.service_db_or_503("Stopping a voluntary provident fund contribution")
    changes = {"last_month": f"{last}-01", "updated_at": datetime.now(timezone.utc).isoformat()}
    saved = (store.table("payroll_voluntary_pf").update({"last_month": changes["last_month"], "updated_at": changes["updated_at"]})
             .eq("id", choice_id).eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
    if not saved:
        raise HTTPException(status_code=404, detail="That voluntary contribution was not found.")
    _log(firm_id, client_id, saved[0], "update", current_user, old={"last_month": row.get("last_month")}, new=changes)
    return saved[0]


def remove(db, *, firm_id: str, client_id: str, choice_id: str, current_user: dict) -> dict:
    """Take away one recorded by mistake. Refused once a released month could hold it: that one is stopped, not removed."""
    row = _one(db, firm_id, client_id, choice_id)
    _refuse_a_released_month(db, firm_id, client_id, str(row["employee_id"]), voluntary_pf.choice_of(row).first_month, "It cannot be removed.")
    store = db_provider.service_db_or_503("Removing a voluntary provident fund contribution")
    store.table("payroll_voluntary_pf").delete().eq("id", choice_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    _log(firm_id, client_id, row, "delete", current_user, old=row, new=None)
    return {"removed": 1}


def _log(firm_id: str, client_id: str, row: dict, action: str, user: dict, *, old: Optional[dict], new: Optional[dict]) -> None:
    log_event(firm_id, "payroll_voluntary_pf", str(row.get("id") or row.get("employee_id")), action, actor_id=user.get("auth_user_id"),
              actor_email=user.get("email"), old_data=old, new_data=new, metadata={"client_id": client_id, "employee_id": str(row.get("employee_id"))})
