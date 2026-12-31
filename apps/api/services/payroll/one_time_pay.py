"""One-off pay for a month, and overtime at its rates."""

from fastapi import HTTPException
from typing import Optional
from datetime import datetime, timezone, date
import re
from models.calendar_month import MonthLabel, OptionalMonthLabel
from models.payroll import OneTimeEarningsIn
from core.authz import assert_client_access
from core.db_paging import fetch_all
from services.timeline_service import timeline_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import personal_data_access
from services.payroll_access_service import assert_payroll_enabled
import calendar
from domain.payroll import attendance as attendance_domain
from domain.payroll import one_time_earnings as one_time_domain
from domain.payroll import overtime
from core import db_provider
from services.payroll import attendance_sheet, contributions, pay_revisions

_db = db_provider.service_db


def _one_time_for(db, firm_id: str, client_id: str, month: str, declarations: Optional[dict] = None) -> dict:
    """Every one-time earning recorded for this client-month, and every claim approved into it, bundled per employee.

    ONE query for the whole run, like the attendance read above and for the same
    reason: a 200-employee run must not make 200 round trips to Mumbai. Scoped
    by client as well as firm — the earnings belong to a client-month the same
    way the run does — and the firm filter is the primary isolation control
    because the service-role key bypasses RLS.

    `month` is the run's "YYYY-MM"; the column is a DATE pinned to the first of
    the month by migration 331's CHECK, so the equality is exact.
    """
    rows = (db.table("payroll_one_time_earnings")
            # Columns named inline, not `*`: a select list is the only place
            # these get checked against the real schema by
            # tests/test_backend_columns_exist_pg.py.
            .select("id, employee_id, kind, label, amount_paise, quantity, rate_paise, "
                    "pf_wages, esi_wages, taxable, payment_interval_months")
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .eq("month", f"{month}-01")
            .execute().data) or []
    return one_time_domain.bundles_by_employee([*rows, *attendance_sheet._claim_rows_for(db, firm_id, client_id, month, declarations)])


def get_one_time_earnings(*, client_id: str, month: MonthLabel, current_user: dict):
    """This client-month's one-time earnings, and what the statute says of each.

    `divergence` is the sentence where a saved row disagrees with the statutory
    default — a CA may know something the default cannot, but a disagreement in
    what the ECR and the ESIC return are built from should be VISIBLE rather
    than silent.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    rows = (db.table("payroll_one_time_earnings")
            .select("id, employee_id, kind, label, amount_paise, quantity, rate_paise, pf_wages, "
                    "esi_wages, taxable, payment_interval_months, note, "
                    "entered_by, entered_at")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("month", f"{month}-01")
            .execute().data) or []

    by_hour = [r for r in rows if r.get("kind") == "overtime" and r.get("rate_paise") is not None]
    wages = _wages_of_a_month(db, firm_id, client_id, month) if by_hour and one_time_domain.governed_by_code(month) else {}
    out = []
    for r in rows:
        name, a_month = wages.get(str(r["employee_id"]), ("", 0)) if r in by_hour else ("", 0)
        low = overtime.below_the_least(name, r["rate_paise"], a_month) if a_month else None
        out.append({**r, "divergence": " ".join(x for x in (one_time_domain.divergence_note(r, month), low) if x) or None})

    b = one_time_domain.bundle(rows)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's one-time earnings",
                                route="/api/payroll/one-time-earnings", client_id=client_id)
    return {
        "client_id": client_id, "month": month, "rows": out,
        "total_paise": b.total_paise,
        "pf_wages_paise": b.pf_wages_paise,
        "esi_wages_paise": b.esi_wages_paise,
        "taxable_paise": b.taxable_paise,
        "locked": (attendance_sheet._attendance_is_locked(db, firm_id, client_id, month) is not None),
        # Migration 332. Reported here as well as on the attendance read,
        # because this is the tab the switch lives on and a client payroll is
        # off for still answers every read — the screen would look ordinary
        # right up until Save is refused.
        "payroll_enabled": bool(
            (attendance_sheet._payroll_settings(db, firm_id, client_id) or {}).get("payroll_enabled")),
        "kinds": list(one_time_domain.KINDS),
    }


def _wages_of_a_month(db, firm_id: str, client_id: str, month: str) -> dict[str, tuple[str, int]]:
    """Employee id -> (name, the month's wages by the Code's definition at the rate of pay in force), overtime and loss of pay left out: what a rate of overtime is
    measured by. Where the client has not recorded which reading of the one-half test it follows, the higher of the two, so a rate below either is said."""
    year, number = attendance_domain.parse_month(month)
    last = date(year, number, calendar.monthrange(year, number)[1])
    staff = fetch_all(lambda: db.table("payroll_employees").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "active"),
                      label="payroll.overtime_staff")
    client_pf, revisions = contributions._client_pf(db, firm_id, client_id), pay_revisions._salary_in_force(db, firm_id, client_id, month)
    out = {}
    for emp in pay_revisions._with_the_months_own_items(db, firm_id, client_id, month, staff):
        found = contributions._gratuity_wages(pay_revisions._pay_in_force(emp, revisions), last, client_pf)
        out[str(emp["id"])] = (str(emp.get("name") or "An employee"), max(found.get("code_wages_paise") or 0, found.get("code_wages_other_reading_paise") or 0))
    return out


def overtime_rates(*, client_id: str, month: MonthLabel, current_user: dict):
    """The least an hour of overtime may be paid at for each employee in this month: twice the normal rate (section 14 of the Code on Wages, 2019)."""
    assert_client_access(current_user, client_id)
    assert_practice_payroll_is_the_partners(client_id, current_user)
    db, governed = _db(), one_time_domain.governed_by_code(month)
    wages = _wages_of_a_month(db, current_user["firm_id"], client_id, month) if governed else {}
    personal_data_access.record(current_user, kind="payroll", what="the least overtime rate of each employee",
                                route="/api/payroll/one-time-earnings/overtime-rates", client_id=client_id)
    return {
        "month": month,
        "how": overtime.HOW_THE_RATE_IS_WORKED if governed else overtime.BEFORE_THE_CODE,
        "rates": [{"employee_id": i, "least_rate_paise": overtime.least_rate_paise(w)} for i, (_name, w) in wages.items() if w > 0]}


def put_one_time_earnings(*, body: OneTimeEarningsIn, current_user: dict):
    """Replace this client-month's one-time earnings for the employees named.

    REPLACE, PER EMPLOYEE. An employee named in `cleared_employee_ids` has their earnings for
    the month cleared; an employee not sent at all is untouched. Upserting row
    by row instead would make "I deleted the duplicate bonus" impossible to
    express, and keying on (employee, month, kind) would make two separate
    incentives in one month collide into one.

    Refused whole, like attendance: a partial write leaves half a client-month
    saved with nothing on the screen saying which half.
    """
    assert_client_access(current_user, body.client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)

    # The same refusal attendance carries, for the same reason: the slips
    # are STORED, so editing the inputs under a released run does not change
    # a figure — it just stops the inputs explaining the output, and stops
    # the ECR's PF wages agreeing with anything a CA can now read.
    locked = attendance_sheet._attendance_is_locked(db, firm_id, body.client_id, body.month)
    if locked:
        raise HTTPException(
            status_code=409,
            detail=(f"Payroll for {body.month} is {locked}. Its payslips already "
                    f"carry these earnings, so changing them now would leave the "
                    f"inputs disagreeing with the payslips, the ECR and the "
                    f"ledger. Reverse the run first."))
    roster = {str(e["id"]) for e in attendance_sheet._client_roster(db, firm_id, body.client_id)}
    strangers = sorted({str(i or "").strip() for i in (*(r.employee_id for r in body.rows), *body.cleared_employee_ids)}
                       - roster - {""})
    if strangers:
        raise HTTPException(
            status_code=422,
            detail=("These employees are not on this client's roster: "
                    + ", ".join(strangers)))

    try:
        attendance_domain.parse_month(body.month)
    except attendance_domain.AttendanceError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    # Whole-request validation. Every problem at once, addressed to a row a CA
    # can find on the screen, rather than the first one the loop happens to hit.
    rows = [one_time_domain.worked(r.model_dump()) for r in body.rows]
    problems = [f"Row {i}: {msg}" for i, r in enumerate(rows, start=1) for msg in one_time_domain.validate(r)]
    if problems:
        raise HTTPException(status_code=422, detail=" ".join(problems))

    touched = sorted({str(i).strip() for i in (*(r["employee_id"] for r in rows), *body.cleared_employee_ids)})
    stamped = datetime.now(timezone.utc).isoformat()

    # Delete-then-insert, scoped to the employees in the request. Not a
    # transaction — PostgREST exposes none here — so the insert is attempted
    # first for a single employee's worth of rows only after that employee's
    # rows are gone, and a failure leaves the month emptier rather than
    # doubled. Duplicated earnings are the worse outcome: they are paid.
    for i in range(0, len(touched), 200):
        (db.table("payroll_one_time_earnings").delete()
         .eq("firm_id", firm_id).eq("client_id", body.client_id)
         .eq("month", f"{body.month}-01")
         .in_("employee_id", touched[i:i + 200]).execute())

    if rows:
        db.table("payroll_one_time_earnings").insert(
            [{"firm_id": firm_id, "client_id": body.client_id,
              "month": f"{body.month}-01",
              "employee_id": str(r["employee_id"]).strip(),
              "kind": r["kind"].strip().lower(),
              "label": r["label"],
              "amount_paise": int(r["amount_paise"]),
              "quantity": None if r["quantity"] is None else str(r["quantity"]),
              "rate_paise": r["rate_paise"],
              "pf_wages": bool(r["pf_wages"]),
              "esi_wages": bool(r["esi_wages"]),
              "taxable": bool(r["taxable"]),
              "payment_interval_months": r["payment_interval_months"],
              "note": r["note"],
              "entered_by": current_user.get("id"),
              "entered_at": stamped} for r in rows]).execute()

    timeline_service.log(
        body.client_id, "work", "Payroll Earnings Recorded",
        f"{len(body.rows)} one-time earning(s) recorded for {body.month}",
        "info", firm_id=firm_id, entity_type="client", entity_id=body.client_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return {"client_id": body.client_id, "month": body.month,
                               "saved": len(body.rows),
                               "employees_touched": len(touched)}


def one_time_earning_defaults(*, kind: str, payment_interval_months: Optional[int] = None, month: OptionalMonthLabel = None, current_user: dict):
    """What the three Acts say about this kind of payment, with the reasoning.

    A PROPOSAL for the form to prefill, not a decision. The row stores what was
    saved, because the interval test means "an incentive" answers differently at
    two clients and because a slip has to stay readable after these defaults
    change.
    """
    if month is not None and not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", month):
        raise HTTPException(status_code=422, detail="The month is written YYYY-MM, for example 2026-12.")
    try:
        # `month` decides which law answers (POST-A-751): the Code's s.2(88) for a month from 21-11-2025.
        d = one_time_domain.statutory_defaults(kind, payment_interval_months,
                                               code_governs=one_time_domain.governed_by_code(month), month=month)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {
        "kind": kind, "payment_interval_months": payment_interval_months, "month": month,
        "pf_wages": d.pf_wages, "esi_wages": d.esi_wages, "taxable": d.taxable,
        "reason": d.reason,
    }
