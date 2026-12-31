"""Salary and tax from another employer in the same year (IT Act s.192(2), Form 12B)."""

from fastapi import HTTPException
from typing import Optional
from datetime import datetime, timezone
from models.payroll import OtherEmployerSalaryIn
from core.authz import assert_client_access
from core.ist_clock import ist_today
from services.timeline_service import timeline_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import personal_data_access
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client
from core import db_provider
from domain.payroll import other_employer as other_employer_domain
from models.fy import FYLabel
from services.payroll import opening_figures, slip_inputs

_db = db_provider.service_db


# ── Salary from another employer in the same year (POST-A-084, migration 901) ───────────────────────────────────────────

def _other_employer_notes(fy: str) -> dict:
    """What a record of another employer's salary is and is not, in the words the screen shows beside the form."""
    form, rule, section = other_employer_domain.form_for(fy)
    return {
        "form": form, "rule": rule, "section": section,
        "which_figure": (
            "Enter the salary the other employer reported for the year AFTER any exemption that employer allowed and BEFORE the "
            "standard deduction and professional tax: the deductions from salary are made once, on the year's total, here. If "
            "the paper shows income chargeable under the head Salaries, add back the standard deduction and professional tax "
            "it took off. Enter the tax that employer deducted, and any professional tax it deducted, separately."),
        "carries": (
            f"From the month the employee furnished it ({form}, {rule}; {section}), the salary is added to the year's "
            "estimated salary and the tax to what has already been deducted, and what is left is spread over this employer's "
            "remaining months. Professional tax the other employer deducted is allowed with this employer's where the regime "
            "allows it. The year's salary detail carries the salary and the tax in their own columns."),
        "does_not_carry": (
            "It is a fact about somebody else's payroll: nothing is posted to the ledger, no payslip is made and nothing is "
            "remitted from it, and it changes no contribution worked here. It is not the opening position, which is this "
            "employer's own pay before this product ran. Provident fund the other employer deducted is not read from here: it "
            "is claimed like the rest of the employee's savings, on their declaration. If the regime intimated here differs "
            "from the one the other employer applied, an exemption that employer allowed may not be available: enter the "
            "salary as it stands under the regime intimated here. A payroll run already released keeps the figures it was "
            "computed with; a draft takes the record in when it is recomputed."),
        "open_reading": (
            "Where the other employer deducted so much that its figures would LOWER this employer's monthly deduction below "
            "what its own salary bears, the month is withheld on this employer's salary alone and the run says so. Section "
            "392(4)(b) of the Income-tax Act 2025 says the tax deductible from salary shall not be reduced except for a "
            "house-property loss and tax deducted under other provisions of the Chapter, and whether that reaches another "
            "employer's particulars is not confirmed." if other_employer_domain.floor_applies(fy) else None),
    }


def _other_employer_row(db, firm_id: str, client_id: str, record_id: str) -> dict:
    """The record, read under the firm AND the client the caller named, so a missing record and one of another client say the
    same words. The caller has already asserted the client."""
    rows = slip_inputs._other_employer_query(db, firm_id, client_id).eq("id", record_id).limit(1).execute().data or []
    if not rows:
        raise HTTPException(status_code=404, detail="That record of another employer's salary was not found.")
    return rows[0]


def _other_employer_values(db, current_user: dict, body: OtherEmployerSalaryIn, emp: dict, *,
                           replacing: Optional[dict] = None) -> dict:
    """The row to write, or the refusal: every problem at once (422), a record already there for that employer and period (409).
    `emp` is the employee as the HANDLER read it under the firm and the client; an uploaded proof must be a document of this
    client."""
    firm_id = current_user["firm_id"]
    data = body.model_dump()
    data["employer_name"] = (body.employer_name or "").strip()
    data["employer_tan"] = (body.employer_tan or "").strip().upper() or None
    problems = other_employer_domain.validate(data, fy=body.financial_year, today=ist_today())
    if problems:
        raise HTTPException(status_code=422, detail=" ".join(problems))
    same = [r for r in slip_inputs._other_employer_records(db, firm_id, body.client_id, body.financial_year)
            if str(r["employee_id"]) == str(body.employee_id) and str(r["id"]) != str((replacing or {}).get("id"))
            and str(r.get("employer_name") or "").strip().casefold() == data["employer_name"].casefold()
            and str(r.get("period_from"))[:10] == body.period_from and str(r.get("period_to"))[:10] == body.period_to]
    if same:
        raise HTTPException(
            status_code=409,
            detail=f"{emp.get('name') or 'This employee'} already has a record for {data['employer_name']} for that period in "
                   f"{body.financial_year}. Change that record, or give this one its own period.")
    values = {k: data[k] for k in ("employer_name", "employer_tan", "period_from", "period_to", "salary_paise", "tds_paise",
                                   "professional_tax_paise", "furnished_on")}
    values["source_note"] = (body.source_note or "").strip() or None
    if body.proof_attachments is not None:
        from services import named_row_ownership
        named_row_ownership.attachments_are_the_clients(db, firm_id, body.client_id, body.proof_attachments)
        values["proof_attachments"] = body.proof_attachments
    return values


def get_other_employer_salary(*, client_id: str, financial_year: FYLabel, current_user: dict):
    """What each employee of the client furnished of salary from another employer in the year, and what a record does."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    notes = _other_employer_notes(financial_year)
    assert_practice_payroll_is_the_partners(client_id, current_user)
    roster = opening_figures._roster_all(db, firm_id, client_id)
    rows = sorted(slip_inputs._other_employer_records(db, firm_id, client_id, financial_year),
                  key=lambda r: (str((roster.get(str(r["employee_id"])) or {}).get("name") or ""), str(r.get("period_from")),
                                 str(r.get("id"))))
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's salary from another employer for the year",
                                route="/api/payroll/other-employer-salary", client_id=client_id)
    have = {str(r["employee_id"]) for r in rows}
    return {
        "client_id": client_id, "financial_year": financial_year,
        "rows": [{**r, "employee_name": (roster.get(str(r["employee_id"])) or {}).get("name")} for r in rows],
        # Who a record can be made for: the client's active roster (and anyone who already has one), read by firm and client.
        "employees": sorted(({"employee_id": i, "employee_name": e.get("name"), "joining_date": e.get("joining_date")}
                             for i, e in roster.items() if e.get("status") == "active" or i in have),
                            key=lambda e: (str(e["employee_name"] or ""), e["employee_id"])),
        **notes,
    }


def record_other_employer_salary(*, body: OtherEmployerSalaryIn, current_user: dict):
    """Record what an employee furnished of salary from another employer in the year. Refused whole, with every problem at once.
    Posts nothing; a draft run takes it in when it is recomputed."""
    assert_client_access(current_user, body.client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)
    emp = _employee_of_client(db, current_user, body.employee_id, body.client_id, "id, name")
    values = _other_employer_values(db, current_user, body, emp)
    row = (db.table("payroll_other_employer_salary").insert({
        "firm_id": firm_id, "client_id": body.client_id, "employee_id": body.employee_id,
        "financial_year": body.financial_year, **values, "entered_by": current_user.get("id"),
    }).execute().data or [{}])[0]
    from services.audit_service import log_event
    log_event(firm_id, "payroll_other_employer_salary", str(row.get("id") or body.employee_id), "create",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=None, new_data={"employee_id": body.employee_id, "financial_year": body.financial_year, **values},
              metadata={"client_id": body.client_id, "financial_year": body.financial_year})
    timeline_service.log(
        body.client_id, "work", "Salary From Another Employer Recorded",
        "Salary an employee reported from another employer was recorded for the year's tax", "info", firm_id=firm_id,
        entity_type="client", entity_id=body.client_id, actor_id=current_user.get("auth_user_id"))
    return {**row, **_other_employer_notes(body.financial_year)}


def change_other_employer_salary(*, record_id: str, body: OtherEmployerSalaryIn, current_user: dict):
    """Replace a record's particulars. The employee and the year it belongs to do not change: take the record back and record
    it again for those. A released run keeps what it was computed with."""
    assert_client_access(current_user, body.client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)
    emp = _employee_of_client(db, current_user, body.employee_id, body.client_id, "id, name")
    before = _other_employer_row(db, firm_id, body.client_id, record_id)
    if str(before["employee_id"]) != str(body.employee_id) or before["financial_year"] != body.financial_year:
        raise HTTPException(status_code=422, detail="A record keeps its employee and its financial year. Take this one back and "
                                                    "record it again for the other.")
    values = _other_employer_values(db, current_user, body, emp, replacing=before)
    saved = (db.table("payroll_other_employer_salary")
             .update({**values, "updated_at": datetime.now(timezone.utc).isoformat()})
             .eq("id", record_id).eq("firm_id", firm_id).eq("client_id", body.client_id).execute().data) or []
    if not saved:
        raise HTTPException(status_code=404, detail="That record of another employer's salary was not found.")
    from services.audit_service import log_event
    log_event(firm_id, "payroll_other_employer_salary", record_id, "update",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={k: before.get(k) for k in values}, new_data=values,
              metadata={"client_id": body.client_id, "financial_year": body.financial_year})
    return {**saved[0], **_other_employer_notes(body.financial_year)}


def delete_other_employer_salary(*, record_id: str, client_id: str, current_user: dict):
    """Take a record back. A released run keeps what it was computed with; a draft is recomputed."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    assert_practice_payroll_is_the_partners(client_id, current_user)
    assert_payroll_enabled(db, firm_id, client_id)
    gone = (db.table("payroll_other_employer_salary").delete().eq("id", record_id).eq("firm_id", firm_id)
            .eq("client_id", client_id).execute().data) or []
    if not gone:
        raise HTTPException(status_code=404, detail="That record of another employer's salary was not found.")
    from services.audit_service import log_event
    log_event(firm_id, "payroll_other_employer_salary", record_id, "delete",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=gone[0], new_data=None,
              metadata={"client_id": client_id, "financial_year": gone[0].get("financial_year")})
    return {"deleted": len(gone)}
