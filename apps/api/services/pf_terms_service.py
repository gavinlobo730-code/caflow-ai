"""An employee's further terms of the joint option for provident fund, kept and put on their row (POST-B-161, migration 993). `domain/payroll/pf_terms` is the rule."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all
from core.ist_clock import ist_fy_label, ist_today
from domain.payroll import pf_terms, pf_wage_election
from domain.payroll.statutory import pf_rates_for_month
from services.audit_service import log_event


def terms_rows(db: Any, firm_id: str, client_id: str, employee_id: Optional[str] = None) -> list[dict]:
    """What is recorded for the client's employees, or for one. A failed read raises: it is not "nothing recorded"."""
    def query():
        q = (db_provider.privileged_for(db).table("payroll_pf_terms").select("id, employee_id, agreed_wage_paise, higher_pension_from, higher_pension_reference, updated_at")
             .eq("firm_id", firm_id).eq("client_id", client_id))
        return q.eq("employee_id", employee_id) if employee_id else q
    return fetch_all(query, "id", label="payroll_pf_terms", strict=True)


def put_pf_terms_on_all(db: Any, firm_id: str, client_id: str, employees: list[dict]) -> list[dict]:
    """The employees with their terms on their rows, which is where the one contribution function reads them."""
    if not any(e.get(pf_wage_election.ELECTION) for e in employees):
        return employees
    held = {str(r["employee_id"]): r for r in terms_rows(db, firm_id, client_id)}
    return [pf_terms.put_on(e, held.get(str(e.get("id")))) for e in employees]


def terms_for_the_screen(db: Any, firm_id: str, client_id: str, employee: dict) -> dict:
    held = pf_terms.terms_of(next(iter(terms_rows(db, firm_id, client_id, str(employee["id"]))), None))
    return {"agreed_wage_paise": held.agreed_wage_paise, "higher_pension_from": held.higher_pension_from, "higher_pension_reference": held.higher_pension_reference,
            "has_the_option": employee.get(pf_wage_election.ELECTION) is True, "notes": pf_terms.NOTES}


def keep_terms(db: Any, *, firm_id: str, client_id: str, employee: dict, terms: pf_terms.Terms, current_user: dict) -> dict:
    today = ist_today()
    wrong = pf_terms.problems(terms, elected=employee.get(pf_wage_election.ELECTION) is True, eps_eligible=employee.get("eps_eligible", True) is not False,
                              ceiling_paise=pf_rates_for_month(ist_fy_label(today), today.month).wage_ceiling_paise)
    if wrong:
        raise HTTPException(status_code=422, detail=" ".join(wrong))
    was = next(iter(terms_rows(db, firm_id, client_id, str(employee["id"]))), None)
    store = db_provider.service_db_or_503("Recording the terms of a joint option for provident fund")
    store.table("payroll_pf_terms").upsert({
        "firm_id": firm_id, "client_id": client_id, "employee_id": str(employee["id"]), "agreed_wage_paise": terms.agreed_wage_paise,
        "higher_pension_from": f"{terms.higher_pension_from}-01" if terms.higher_pension_from else None, "higher_pension_reference": terms.higher_pension_reference,
        "updated_by": current_user.get("id"), "updated_at": datetime.now(timezone.utc).isoformat()}, on_conflict="employee_id").execute()
    log_event(firm_id, "payroll_pf_terms", str(employee["id"]), "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=None if was is None else {k: was.get(k) for k in ("agreed_wage_paise", "higher_pension_from", "higher_pension_reference")},
              new_data={"agreed_wage_paise": terms.agreed_wage_paise, "higher_pension_from": terms.higher_pension_from, "higher_pension_reference": terms.higher_pension_reference},
              metadata={"client_id": client_id})
    return terms_for_the_screen(db, firm_id, client_id, employee)
