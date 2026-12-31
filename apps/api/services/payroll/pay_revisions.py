"""The pay in force in a month, and the revisions that change it."""

from fastapi import HTTPException
from datetime import date
import logging
from core.authz import assert_client_access
from services.timeline_service import timeline_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import employer_nps_service, pay_head_service, personal_data_access, pf_terms_service
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client
from core import db_provider
from models.payroll_requests import SalaryRevisionIn

_logger = logging.getLogger("caflow.payroll")
_db = db_provider.service_db


#: What a revision can change. `payroll_salary_revisions` (migration 300)
#: records PAY and nothing else, so everything outside this set — PF
#: applicability, the PT state, EPS eligibility, the joining date — still comes
#: from the master row.
_REVISABLE_COMPONENTS = (
    "basic_paise", "hra_percent", "da_percent", "lta_paise",
    "medical_paise", "special_allowance_paise", "other_allowances_paise",
)


def _pay_in_force(emp: dict, revisions: dict) -> dict:
    """The employee row with this month's revision merged over it.

    ONE merge with two readers, because the two have already disagreed. The
    payroll run has merged revisions since migration 300; `statutory_position`
    read `payroll_employees` directly and never did, so a revision recorded
    through the employee drawer moved the payslip, the PF wage base, the ECR
    and the ledger, and left the Statutory Deductions screen projecting the
    old pay. That is the same defect PAY-20 closed — two PF figures for one
    employee, and no way for a CA to tell which one the challan will carry —
    reopened through a different input.

    MERGED OVER, never substituted for: a revision that omits a component
    leaves the master's in place, which is why this is a key-wise update and
    not a replacement.
    """
    rev = revisions.get(emp.get("id"))
    if not rev:
        return emp
    return {**emp, **{k: rev[k] for k in _REVISABLE_COMPONENTS if k in rev}}


def _with_the_months_own_items(db, firm_id: str, client_id: str, month: str, emps: list[dict]) -> list[dict]:
    """Each employee's row with what this client records about their pay for this month beside it: its own pay heads, the employer's NPS contribution, and the terms of a joint option
    for provident fund (POST-B-161)."""
    emps = pf_terms_service.put_pf_terms_on_all(db, firm_id, client_id, emps)
    return employer_nps_service.put_nps_on_all(db, firm_id, client_id, month, pay_head_service.put_on_all(db, firm_id, client_id, month, emps))


def _salary_in_force(db, firm_id: str, client_id: str, month: str, *, strict: bool = False) -> dict:
    """{employee_id: the component set to pay them this month}.

    An employee's pay lives on payroll_employees as one current value.
    payroll_salary_revisions (migration 300) records what it was and from when,
    so a month uses the LATEST revision effective on or before that month's
    first day — which is what makes a revision enterable in advance, and a
    backdated one recoverable as arrears.

    An employee with no revision is absent from the result and the caller falls
    back to the master. That is deliberate rather than a backfill: inventing an
    effective date for the pay someone happens to be on today would put a fact
    in the record that nobody established.

    Empty on failure, which pays everyone their current master rate — the
    behaviour before revisions existed, and never a stopped payroll. `strict`
    raises instead: a leaver's settlement worked on a pay that was only ASSUMED
    to be in force is paid once and corrected by reversal (POST-A-805).
    """
    try:
        first_of_month = f"{month}-01"
        # Columns named rather than "*", so every one of them is checked against
        # the real schema by tests/test_backend_columns_exist_pg.py — the insert
        # that writes them takes a list variable, which that scanner cannot read.
        rows = (db.table("payroll_salary_revisions")
                .select("employee_id, effective_from, basic_paise, hra_percent, "
                        "da_percent, lta_paise, medical_paise, "
                        "special_allowance_paise, other_allowances_paise, "
                        "reason, source_structure_id")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .execute().data) or []
        latest: dict = {}
        for r in rows:
            # Compared here rather than in the query: the row count is bounded
            # by headcount times revisions, which is small, and an inequality
            # filter is not part of the query surface the in-memory source
            # implements. ISO dates compare correctly as strings.
            if str(r.get("effective_from") or "") > first_of_month:
                continue
            emp = r.get("employee_id")
            best = latest.get(emp)
            if best is None or str(r.get("effective_from")) > str(best.get("effective_from")):
                latest[emp] = r
        return latest
    except Exception:
        if strict:
            raise
        _logger.exception("could not read salary revisions for %s %s", client_id, month)
        return {}


def add_salary_revision(*, employee_id: str, body: SalaryRevisionIn, current_user: dict):
    """Record a salary revision effective from a date.

    A month's payroll uses the latest revision effective on or before that
    month's first day, so one may be entered in advance without affecting the
    months before it — and a BACKDATED one, which is the ordinary case since
    increments are usually agreed months after they take effect, gives arrears
    something to be computed from.

    Recording a revision does not re-run anything. Months already finalised keep
    the figures they were paid on, because payroll_slips stores each component
    as paid; what a backdated revision creates is a DIFFERENCE, and settling it
    is a separate decision (see /arrears-relief for the §89 side).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    try:
        effective = date.fromisoformat(body.effective_from)
    except ValueError as _cause:
        raise HTTPException(status_code=422,
                            detail="effective_from must be ISO (YYYY-MM-DD)") from _cause
    if body.basic_paise < 0:
        raise HTTPException(status_code=422, detail="basic cannot be negative")

    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    _employee_of_client(db, current_user, employee_id, body.client_id)

    row = (db.table("payroll_salary_revisions").insert({
        "firm_id": current_user["firm_id"],
        "client_id": body.client_id,
        "employee_id": employee_id,
        "effective_from": effective.isoformat(),
        "basic_paise": body.basic_paise,
        "hra_percent": body.hra_percent,
        "da_percent": body.da_percent,
        "lta_paise": body.lta_paise,
        "medical_paise": body.medical_paise,
        "special_allowance_paise": body.special_allowance_paise,
        "other_allowances_paise": body.other_allowances_paise,
        "reason": body.reason,
        "created_by": current_user.get("id"),
    }).execute().data or [{}])[0]

    timeline_service.log(
        body.client_id, "work", "Salary Revised",
        f"Revision effective {effective.isoformat()}"
        f"{': ' + body.reason if body.reason else ''}", "info",
        firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_employee", entity_id=employee_id,
        actor_id=current_user.get("auth_user_id"))

    return {"employee_id": employee_id,
                               "revision_id": row.get("id"),
                               "effective_from": effective.isoformat()}


def list_salary_revisions(*, employee_id: str, client_id: str, current_user: dict):
    """An employee's pay history, newest first."""
    assert_client_access(current_user, client_id)
    db = _db()
    _employee_of_client(db, current_user, employee_id, client_id)
    rows = (db.table("payroll_salary_revisions").select("*")
            .eq("firm_id", current_user["firm_id"])
            .eq("employee_id", employee_id).execute().data) or []
    rows.sort(key=lambda r: str(r.get("effective_from") or ""), reverse=True)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="an employee's salary revisions",
                                route="/api/payroll/employees/{employee_id}/salary-revisions", client_id=client_id)
    return {"revisions": rows}
