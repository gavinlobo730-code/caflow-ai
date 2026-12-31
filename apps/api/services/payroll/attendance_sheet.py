"""The attendance sheet, the leave ledger and the settings that decide what an unmarked day means."""

from fastapi import HTTPException
from typing import Any, Optional
from datetime import datetime, timezone
import logging
from models.calendar_month import MonthLabel
from models.payroll import AttendanceIn, LeaveBalanceIn, PayrollSettingsIn
from core.authz import assert_client_access
from core.db_paging import fetch_all
from core.ist_clock import ist_today
from services.timeline_service import timeline_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import expense_claim_service, personal_data_access
from services.payroll_access_service import assert_payroll_enabled
from domain.payroll import attendance as attendance_domain
from domain.payroll import declarations as decl_domain
from core import db_provider
from domain.payroll.run_status import PAYROLL_RELEASED as _PAYROLL_RELEASED
from services.payroll import payroll_scope

_logger = logging.getLogger("caflow.payroll")
_db = db_provider.service_db


def _payroll_settings(db, firm_id: str, client_id: str) -> dict:
    """This client's payroll configuration, or {} — never a default.

    A firm that has not agreed a cut-off with this client has not agreed one,
    and cutoff_state reports that as `agreed: false` rather than as being on
    time. See migration 326.
    """
    try:
        return (db.table("client_payroll_settings")
                .select("inputs_due_day, note, payroll_enabled, "
                        "payroll_enabled_by, payroll_enabled_on")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .maybe_single().execute().data) or {}
    except Exception:
        _logger.exception("payroll settings read failed for client=%s", client_id)
        return {}


def _client_roster(db, firm_id: str, client_id: str) -> list[dict]:
    # status = active, matching create_run's own roster query exactly. Showing
    # a leaver here would invite attendance for somebody the run will not
    # compute a slip for, which then reads as entered and explains nothing.
    return (db.table("payroll_employees")
            .select("id, name, designation, status")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("status", "active")
            .execute().data) or []


def _attendance_for(db, firm_id: str, emp_ids: list[str], year: int, month: int) -> dict:
    """Every entered row for these employees in this month, keyed by employee.

    Firm-filtered as well as employee-filtered. The employee ids are already
    firm-scoped by the caller, so this is belt and braces — but the service-role
    key bypasses RLS and CLAUDE.md is explicit that the app-layer firm filter is
    the primary isolation control, not an optimisation.

    Chunked because PostgREST puts the id list in the URL.
    """
    out: dict[str, dict] = {}
    for i in range(0, len(emp_ids), 200):
        # Columns named inline, not via a constant: a select list is the only
        # place these get checked against the real schema by
        # tests/test_backend_columns_exist_pg.py, and it cannot read a Name.
        rows = (db.table("attendance")
                .select("employee_id, working_days, days_present, casual_leaves, "
                        "sick_leaves, earned_leaves, other_leaves, lop_days, entered_by, entered_at")
                .eq("firm_id", firm_id)
                .in_("employee_id", emp_ids[i:i + 200])
                .eq("month", month).eq("year", year)
                .execute().data) or []
        for r in rows:
            out[str(r.get("employee_id"))] = r
    return out


def _claim_rows_for(db, firm_id: str, client_id: str, month: str, declarations: Optional[dict] = None) -> list[dict]:
    """The approved claims this month pays, as one-time rows (POST-B-149). Some are left out of salary under the old tax regime only, so each person's is asked."""
    regimes = {str(e): decl_domain.REGIME_NEW if d.uses_new_regime else decl_domain.REGIME_OLD for e, d in (declarations or {}).items()}
    return expense_claim_service.claim_rows_of_a_month(db, firm_id, client_id, month, regimes)


def get_attendance(*, client_id: str, month: MonthLabel, current_user: dict):
    """This client's roster for the month, each employee entered or NOT ENTERED.

    `entered` is the absence or presence of a row and nothing else. There is no
    third value and no flag: having no row is what not-entered IS, and the
    moment a default row exists the question can never be asked again — which
    is precisely what the old bulk save did to every employee in the firm.
    """
    assert_client_access(current_user, client_id)
    try:
        year, mon = attendance_domain.parse_month(month)
    except attendance_domain.AttendanceError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    db = _db()
    firm_id = current_user["firm_id"]

    roster = _client_roster(db, firm_id, client_id)
    entered = _attendance_for(db, firm_id, [e["id"] for e in roster], year, mon)

    employees = []
    for emp in roster:
        row = entered.get(str(emp["id"]))
        employees.append({
            "employee_id": emp["id"],
            "name": emp.get("name"),
            "designation": emp.get("designation"),
            "status": emp.get("status"),
            "entered": row is not None,
            **{f: (row or {}).get(f) for f in attendance_domain.DAY_FIELDS},
            "entered_at": (row or {}).get("entered_at"),
        })

    settings = _payroll_settings(db, firm_id, client_id)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's attendance",
                                route="/api/payroll/attendance", client_id=client_id)
    return {
        "client_id": client_id,
        "month": month,
        "days_in_month": attendance_domain.days_in_month(month),
        "employees": employees,
        "entered_count": sum(1 for e in employees if e["entered"]),
        "not_entered_count": sum(1 for e in employees if not e["entered"]),
        "cutoff": attendance_domain.cutoff_state(
            month, settings.get("inputs_due_day"), ist_today()),
        "locked": _attendance_is_locked(db, firm_id, client_id, month) is not None,
        # Migration 332. Reported on the screen a CA opens first, because a
        # client payroll is switched OFF for still answers every read — the
        # roster, last month's slips — and would otherwise look ordinary right
        # up until Save is refused.
        "payroll_enabled": bool(settings.get("payroll_enabled")),
        "payroll_enabled_on": settings.get("payroll_enabled_on"),
    }


def _firm_employees(db, firm_id: str) -> list[dict]:
    """Every employee of the firm, leavers included: id, name, designation, client and nothing else. The CALLER narrows them to
    the clients the user is assigned to (`filter_by_client`), in the handler, where the client-scope audit can see it.

    The attendance and leave screens need a name beside a row and the client the row belongs to; they do not need a PAN,
    a salary or a bank account, and a read that served them would be handing those to a screen that never shows them. The
    columns are named here, in the query, so the column-existence guard reads them."""
    rows = fetch_all(
        lambda: db.table("payroll_employees").select("id, name, designation, client_id")
        .eq("firm_id", firm_id),
        "id", label="payroll_employees")
    rows.sort(key=lambda r: str(r.get("id") or ""))
    return rows


def attendance_board(*, month: MonthLabel, client_id: Optional[str] = None, current_user: dict):
    """The firm-wide attendance sheet for one month: every employee the caller may see, and the attendance rows entered.

    The Attendance screen used to read `payroll_employees` and `attendance` straight from PostgREST (POST-A-010). This is
    exactly what it loaded: the employees (leavers included, four columns) and the month's rows, both in the server's own
    pages and both narrowed to the clients the caller is assigned to. A row is an entered month; an employee with no row
    has none entered, and the screen says so (the per-client `GET /attendance` is the one that reports `entered`).

    THE PRACTICE'S OWN STAFF ARE ON THE SHEET ONLY WHEN THE PRACTICE IS NAMED (POST-A-532). The firm-wide sheet is the firm's
    clients' and leaves the practice out (guardrail G2). But this screen is the one editor of attendance, and a client's Payroll
    page links to it with its own client and month; opened that way for the practice, by a Partner, it must show the practice's
    roster or the firm's own staff could have no attendance entered at all. `client_id` adds that one client's roster to the
    sheet, after the scope check and the practice check, and the answer says so (`practice_client_id`) so the screen can name it."""
    try:
        year, mon = attendance_domain.parse_month(month)
    except attendance_domain.AttendanceError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    db = _db()
    firm_id = current_user["firm_id"]
    everyone = _firm_employees(db, firm_id)
    employees = payroll_scope._the_firms_clients_only(current_user, everyone)
    practice_client_id = payroll_scope._the_practice_when_named(current_user, client_id)
    if practice_client_id:
        employees = employees + [e for e in everyone if str(e.get("client_id") or "") == practice_client_id]
    reach = {str(e["id"]) for e in employees}
    rows = fetch_all(
        lambda: db.table("attendance").select(
            "id, employee_id, working_days, days_present, casual_leaves, sick_leaves, earned_leaves, other_leaves")
        .eq("firm_id", firm_id).eq("month", mon).eq("year", year),
        "id", label="attendance")
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record_for_clients(current_user, (e.get("client_id") for e in employees), kind="payroll",
                                            what="each employee's attendance", route="/api/payroll/attendance-board")
    return {
        "month": month,
        "employees": employees,
        "attendance": [r for r in rows if str(r.get("employee_id")) in reach],
        # The practice's client id when its roster was added because the practice was named, else null. Always present.
        "practice_client_id": practice_client_id,
    }


def leave_ledger(*, year: int, client_id: Optional[str] = None, current_user: dict):
    """One line per employee the caller may see: the leave entitlement recorded for the year, and the leave taken in it.

    The Attendance screen's Leave tab used to read `leave_balances` and a year of `attendance` straight from PostgREST
    and add the days taken up in the browser (POST-A-010). The sum is the server's now, over every attendance row of the
    year in its own pages (an unpaged read stopped at a thousand rows and the total came out SHORT, which overstates the
    balance left to everybody past the cut). An entitlement nobody recorded is `null`, never a default: nothing in this
    product accrues leave, so there is no figure to derive."""
    db = _db()
    firm_id = current_user["firm_id"]
    everyone = _firm_employees(db, firm_id)
    employees = payroll_scope._the_firms_clients_only(current_user, everyone)
    # The practice's own staff, when the sheet was opened for the practice by a Partner (see `attendance_board`): the Leave
    # tab draws only the lines it is sent, so without this the firm's own staff could have no entitlement recorded.
    practice_client_id = payroll_scope._the_practice_when_named(current_user, client_id)
    if practice_client_id:
        employees = employees + [e for e in everyone if str(e.get("client_id") or "") == practice_client_id]
    # The lines are built from the employees in reach, so a balance or an attendance row of anyone else is never looked up.
    balances = {
        str(b.get("employee_id")): b
        for b in fetch_all(
            lambda: db.table("leave_balances").select(
                "id, employee_id, casual_leave_balance, sick_leave_balance, earned_leave_balance")
            .eq("firm_id", firm_id).eq("year", year),
            "id", label="leave_balances")}
    used: dict[str, dict[str, int]] = {}
    for a in fetch_all(
            lambda: db.table("attendance").select("id, employee_id, casual_leaves, sick_leaves, earned_leaves")
            .eq("firm_id", firm_id).eq("year", year),
            "id", label="attendance"):
        taken = used.setdefault(str(a.get("employee_id")), {"casual": 0, "sick": 0, "earned": 0})
        taken["casual"] += a.get("casual_leaves") or 0
        taken["sick"] += a.get("sick_leaves") or 0
        taken["earned"] += a.get("earned_leaves") or 0
    rows = []
    for e in employees:
        key = str(e["id"])
        recorded = balances.get(key) or {}
        taken = used.get(key) or {"casual": 0, "sick": 0, "earned": 0}
        rows.append({
            "id": recorded.get("id"),
            "employee_id": e["id"],
            "year": year,
            "casual_leave_balance": recorded.get("casual_leave_balance"),
            "sick_leave_balance": recorded.get("sick_leave_balance"),
            "earned_leave_balance": recorded.get("earned_leave_balance"),
            "casual_used": taken["casual"],
            "sick_used": taken["sick"],
            "earned_used": taken["earned"],
        })
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record_for_clients(current_user, (e.get("client_id") for e in employees), kind="payroll",
                                            what="each employee's leave", route="/api/payroll/leave-ledger")
    return {"year": year, "rows": rows}


def _attendance_is_locked(db, firm_id: str, client_id: str, month: str) -> Optional[str]:
    """The status of a released run for this client-month, or None.

    Attendance is what the slips were computed FROM. Editing it under a
    finalised run does not change a single figure on that run — the slips are
    stored — it just makes the inputs stop explaining the output, and the ECR's
    NCP days stop agreeing with the attendance somebody can now read. Refused
    rather than allowed-and-warned, because nothing downstream re-reads it.
    """
    run = (db.table("payroll_runs").select("status")
           .eq("firm_id", firm_id).eq("client_id", client_id).eq("month", month)
           .maybe_single().execute().data)
    status = (run or {}).get("status")
    return status if status in _PAYROLL_RELEASED else None


def put_attendance(*, body: AttendanceIn, current_user: dict):
    """Record attendance for the employees in this request, and no others.

    ONLY THE EMPLOYEES SENT. The old page saved its whole editor, which seeded a
    default 26/26 row for everybody with none — so one Save asserted a confident
    full month for the entire firm and there was never a gap to report again.

    Validated and refused WHOLE (domain/payroll/attendance.py): a partial write
    leaves some of a client-month saved and some not, and the ones that failed
    are then indistinguishable from the ones nobody entered.
    """
    assert_client_access(current_user, body.client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)

    locked = _attendance_is_locked(db, firm_id, body.client_id, body.month)
    if locked:
        raise HTTPException(
            status_code=409,
            detail=(f"Payroll for {body.month} is {locked}. Its payslips were "
                    f"computed from this attendance and are already posted, so "
                    f"changing it now would leave the inputs disagreeing with "
                    f"the payslips and the ECR. Reverse the run first."))
    roster = {str(e["id"]): (e.get("name") or "") for e in
              _client_roster(db, firm_id, body.client_id)}

    sent_ids = [str(r.employee_id or "").strip() for r in body.rows]
    # A row for somebody else's employee would be written under this firm's
    # id and be invisible to the client it actually belongs to.
    strangers = sorted({i for i in sent_ids if i and i not in roster})
    if strangers:
        raise HTTPException(
            status_code=422,
            detail=("These employees are not on this client's roster: "
                    + ", ".join(strangers)))

    try:
        rows = attendance_domain.build_rows(
            [r.model_dump() for r in body.rows], period=body.month,
            names_by_id=roster)
    except attendance_domain.AttendanceError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    year, mon = attendance_domain.parse_month(body.month)
    # UTC on disk, as every timestamptz in this schema is. CLAUDE.md's IST
    # rule is about REPORTING a time, not storing one.
    stamped = datetime.now(timezone.utc).isoformat()

    db.table("attendance").upsert(
        [{"firm_id": firm_id, "month": mon, "year": year,
          "entered_by": current_user.get("id"), "entered_at": stamped,
          **row.as_write()} for row in rows],
        on_conflict="employee_id,month,year").execute()

    timeline_service.log(
        body.client_id, "work", "Attendance Entered",
        f"Attendance recorded for {len(rows)} employee(s) for {body.month}",
        "info", firm_id=firm_id, entity_type="client", entity_id=body.client_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return {"client_id": body.client_id, "month": body.month,
                               "saved": len(rows)}


def put_leave_balance(*, body: LeaveBalanceIn, current_user: dict):
    """Record one employee's leave allotment for a calendar year (POST-A-235).

    The attendance screen used to upsert `leave_balances` straight over PostgREST, where the only rule was the ROLE (a
    Manager passed, whatever the per-person grid said about payroll:write). It asks the grid here, like every other payroll
    write, and migration 515 takes the signed-in write away.

    The employee is resolved first and refused as "no such employee" when it is not in the caller's firm or client scope.
    A row of three empty boxes is refused: it would say "recorded" and hold no entitlement (migration 428). The change is
    written to the audit log with what it replaced, because an entitlement is what the leave in a payslip is judged against.
    """
    db = _db()
    firm_id = current_user["firm_id"]
    payroll_scope._assert_employee_scope(db, current_user, body.employee_id)

    allotment = {
        "casual_leave_balance": body.casual_leave_balance,
        "sick_leave_balance": body.sick_leave_balance,
        "earned_leave_balance": body.earned_leave_balance,
    }
    if all(v is None for v in allotment.values()):
        raise HTTPException(
            status_code=422,
            detail=("Give at least one of casual, sick or earned leave. A row with none of them would say the allotment was "
                    "recorded and hold no entitlement."))

    before = (db.table("leave_balances")
              .select("id, casual_leave_balance, sick_leave_balance, earned_leave_balance")
              .eq("firm_id", firm_id).eq("employee_id", body.employee_id).eq("year", body.year)
              .limit(1).execute().data) or []
    saved = (db.table("leave_balances")
             .upsert({"firm_id": firm_id, "employee_id": body.employee_id, "year": body.year,
                      "casual_leave_balance": allotment["casual_leave_balance"],
                      "sick_leave_balance": allotment["sick_leave_balance"],
                      "earned_leave_balance": allotment["earned_leave_balance"]},
                     on_conflict="employee_id,year")
             .execute().data) or []
    row = saved[0] if saved else {}
    old = {k: before[0].get(k) for k in allotment} if before else None
    from services.audit_service import log_event
    log_event(
        firm_id, "leave_balance", str(row.get("id") or body.employee_id), "update" if before else "create",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data=old, new_data={"employee_id": body.employee_id, "year": body.year, **allotment},
    )
    return row


def put_payroll_settings(*, body: PayrollSettingsIn, current_user: dict):
    """Record the day of the month this client has agreed to send inputs by.

    PATCH-shaped like the statutory identity: an explicit null clears the
    cut-off, which is a firm saying it has no agreed date — different from not
    saying, and the read reports the two differently.
    """
    assert_client_access(current_user, body.client_id)
    sent = body.model_dump(exclude_unset=True)
    update: dict[str, Any] = {k: sent[k] for k in ("inputs_due_day", "note", "employer_pf_in_half_test") if k in sent}
    if not update:
        raise HTTPException(status_code=422, detail="Nothing was sent to record.")
    if isinstance(update.get("note"), str):
        update["note"] = update["note"].strip() or None

    db = _db()
    firm_id = current_user["firm_id"]

    # Inline, not a payload variable, so the fixed column names are readable to
    # tests/test_backend_columns_exist_pg.py — see its MAX_UNREADABLE note.
    row = (db.table("client_payroll_settings")
           .upsert({"firm_id": firm_id, "client_id": body.client_id,
                    "updated_by": current_user.get("id"), **update},
                   on_conflict="firm_id,client_id").execute().data or [{}])[0]
    return {"client_id": body.client_id,
                               "inputs_due_day": row.get("inputs_due_day"),
                               "note": row.get("note"),
                               "employer_pf_in_half_test": row.get("employer_pf_in_half_test")}
