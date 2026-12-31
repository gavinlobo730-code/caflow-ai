"""What an employer paid and deducted before the product ran its payroll, for a client that joins part-way through a year."""

from fastapi import HTTPException
from datetime import datetime, timezone
from pydantic import ValidationError
from models.payroll import OpeningPositionIn, OpeningPositionsIn, OpeningPositionsImportIn
from core.authz import assert_client_access
from services.timeline_service import timeline_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import personal_data_access
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client
from core import db_provider
from domain.payroll import opening_position as opening_domain
from models.fy import FYLabel
from domain.payroll.run_status import PAYROLL_RELEASED as _PAYROLL_RELEASED
from services.payroll import payroll_scope, slip_inputs

_db = db_provider.service_db


#: What an opening position carries and what it does not, in words the screen shows beside the form (POST-A-082).
_OPENING_CARRIES = ("The months already paid, the gross, the tax withheld, the employee's and employer's PF and ESI and the "
                    "professional tax, for the part of the financial year before this product ran payroll for the client, "
                    "as read off the old system. The tax calculation, the spreading of the year's tax over the months left and the ESI coverage "
                    "rule read it.")
_OPENING_DOES_NOT_CARRY = (
    "It is not a payroll run: nothing is posted to the ledger, no payslip is made and nothing is remitted from it. It holds no "
    "salary or tax of another employer (Form 12B or Form 122): that is a different fact, recorded under Other employers. It holds no gratuity or leave-"
    "encashment exemption already used. The year's salary detail (Annexure II) counts it with the months run here and says how much "
    "came from it; a quarter's own statement cannot, because a position is one total and not a month's figure, so tax deducted in "
    "that quarter before the first month here is added from the old system. A payroll run already released keeps the figures it "
    "was computed with.")


def _roster_all(db, firm_id: str, client_id: str) -> dict:
    return {str(e["id"]): e for e in (db.table("payroll_employees")
                                      .select("id, name, status, joining_date")
                                      .eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []}


def get_opening_positions(*, client_id: str, financial_year: FYLabel, current_user: dict):
    """The client's opening positions for a financial year, the employees who have none, and what a position does and does not carry."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    roster = _roster_all(db, firm_id, client_id)
    rows = slip_inputs._opening_positions(db, firm_id, client_id, financial_year)
    have = {str(r["employee_id"]) for r in rows}
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's opening position for the year",
                                route="/api/payroll/opening-positions", client_id=client_id)
    return {
        "client_id": client_id, "financial_year": financial_year,
        "rows": [{**r, "employee_name": (roster.get(str(r["employee_id"])) or {}).get("name")} for r in rows],
        "without": [{"employee_id": i, "employee_name": e.get("name"), "joining_date": e.get("joining_date")}
                    for i, e in roster.items() if i not in have and e.get("status") == "active"],
        "carries": _OPENING_CARRIES, "does_not_carry": _OPENING_DOES_NOT_CARRY,
    }


def put_opening_positions(*, body: OpeningPositionsIn, current_user: dict):
    """Record (or replace) each named employee's opening position. Refused whole, with every problem at once.

    Validated by `domain/payroll/opening_position.validate` against the employee's joining date, and refused for an employee who
    already has a released payslip in a month before the first month (that month would be counted twice). Posts nothing.
    """
    assert_client_access(current_user, body.client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)
    roster = _roster_all(db, firm_id, body.client_id)
    # An employee id the request names is refused unless it is on this client's roster (read by firm and client above).
    strangers = [f"Row {i}: that employee is not on this client's roster." for i, r in enumerate(body.rows, start=1)
                 if str(r.employee_id) not in roster]
    if strangers:
        raise HTTPException(status_code=422, detail=" ".join(strangers))
    problems, prepared = _opening_problems(roster, list(enumerate(body.rows, start=1)), by_row=False)
    if problems:
        raise HTTPException(status_code=422, detail=" ".join(problems))
    clashes = _opening_clashes_with_released_runs(db, firm_id, body.client_id, roster, prepared)
    if clashes:
        raise HTTPException(status_code=409, detail=clashes[0])
    _write_opening_positions(db, current_user, body.client_id, prepared)
    return {"client_id": body.client_id, "saved": len(prepared), "does_not_carry": _OPENING_DOES_NOT_CARRY}


def _opening_problems(roster: dict, numbered: list, *, by_row: bool) -> tuple[list[str], list[dict]]:
    """Every problem with these positions, and the rows to write. `numbered` is [(row number, OpeningPositionIn)]. The form names an
    employee by name; the file (`by_row`) by its spreadsheet row and the name, so the CA can find the line."""
    problems: list[str] = []
    prepared: list[dict] = []
    seen: set = set()
    for i, r in numbered:
        name = (roster.get(str(r.employee_id)) or {}).get("name")
        who = (f"Row {i} ({name})" if name else f"Row {i}") if by_row else (name or f"row {i}")
        if str(r.employee_id) not in roster:
            problems.append(f"Row {i}: that employee is not on this client's roster.")
            continue
        fy = payroll_scope._fy_for_month(r.first_month_here[:7])
        if not fy or len(r.first_month_here) != 7:
            problems.append(f"{who}: the first month is not a month (use YYYY-MM).")
            continue
        if (str(r.employee_id), fy) in seen:
            problems.append(f"{who}: named twice for {fy}.")
            continue
        seen.add((str(r.employee_id), fy))
        data = r.model_dump()
        for msg in opening_domain.validate(data, fy=fy, joining_date=roster[str(r.employee_id)].get("joining_date")):
            problems.append(f"{who}: {msg}")
        prepared.append({**data, "financial_year": fy, "first_month_here": f"{r.first_month_here}-01"})
    return problems, prepared


def _opening_clashes_with_released_runs(db, firm_id: str, client_id: str, roster: dict, prepared: list[dict]) -> list[str]:
    """A month this product has already RELEASED for the employee, before the first month, would be counted twice."""
    out: list[str] = []
    for fy in sorted({p["financial_year"] for p in prepared}):
        runs = (db.table("payroll_runs").select("id, month").eq("firm_id", firm_id).eq("client_id", client_id)
                .in_("status", list(_PAYROLL_RELEASED)).execute().data) or []
        by_run = {r["id"]: r["month"] for r in runs if r.get("month") and payroll_scope._fy_for_month(r["month"]) == fy}
        if not by_run:
            continue
        slips = (db.table("payroll_slips").select("run_id, employee_id").in_("run_id", list(by_run)).execute().data) or []
        for p in prepared:
            if p["financial_year"] != fy:
                continue
            clash = sorted(by_run[sl["run_id"]] for sl in slips
                           if str(sl["employee_id"]) == str(p["employee_id"]) and by_run[sl["run_id"]] < p["first_month_here"][:7])
            if clash:
                out.append(
                    f"{roster[str(p['employee_id'])].get('name')} already has a released payslip for {', '.join(clash)}, before "
                    f"the first month {p['first_month_here'][:7]}: those months would be counted twice. Make the first month the "
                    f"earliest month this product ran, or leave this employee's position out.")
    return out


def _write_opening_positions(db, current_user: dict, client_id: str, prepared: list[dict]) -> None:
    firm_id = current_user["firm_id"]
    stamped = datetime.now(timezone.utc).isoformat()
    for p in prepared:
        before = (db.table("payroll_opening_positions").select("id, first_month_here, months_paid, gross_paise, tds_paise").eq("firm_id", firm_id).eq("client_id", client_id)
                  .eq("employee_id", p["employee_id"]).eq("financial_year", p["financial_year"]).limit(1).execute().data) or []
        db.table("payroll_opening_positions").upsert(
            {"firm_id": firm_id, "client_id": client_id, "employee_id": p["employee_id"],
                           "financial_year": p["financial_year"], "first_month_here": p["first_month_here"],
                           "months_paid": p["months_paid"], "gross_paise": p["gross_paise"], "tds_paise": p["tds_paise"],
                           "pf_employee_paise": p["pf_employee_paise"], "pf_employer_paise": p["pf_employer_paise"],
                           "esi_employee_paise": p["esi_employee_paise"], "esi_employer_paise": p["esi_employer_paise"],
                           "pt_paise": p["pt_paise"],
                           "esi_contributed_earlier_in_period": p["esi_contributed_earlier_in_period"],
                           "source_note": p["source_note"], "entered_by": current_user.get("id"), "updated_at": stamped},
            on_conflict="firm_id,client_id,employee_id,financial_year").execute()
        from services.audit_service import log_event
        log_event(firm_id, "payroll_opening_position", str(p["employee_id"]), "update" if before else "create",
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  old_data=before[0] if before else None, new_data=p,
                  metadata={"client_id": client_id, "financial_year": p["financial_year"]})
    timeline_service.log(
        client_id, "work", "Payroll Opening Positions Recorded",
        f"{len(prepared)} payroll opening position(s) recorded", "info", firm_id=firm_id,
        entity_type="client", entity_id=client_id, actor_id=current_user.get("auth_user_id"))


def import_opening_positions(*, body: OpeningPositionsImportIn, current_user: dict):
    """A spreadsheet of opening positions, read and decided here as a whole and refused as a whole (POST-A-082, part 2).

    The browser sends the file's cells as text; `domain/payroll/opening_position_import.read` turns them into the rows the form's own
    PUT takes, naming each employee by its code, and then the file is asked exactly what the form is asked (the months against the
    joining date, tax against gross, the ESI answer against its period, a released month before the first month). One problem
    anywhere and nothing is written; every problem comes back at once, keyed to the spreadsheet row. A dry run says what would be
    recorded and writes nothing. Posts nothing, makes no payslip and remits nothing, like the form.
    """
    assert_client_access(current_user, body.client_id)
    from domain.payroll import opening_position_import as reader

    db = _db()
    firm_id = current_user["firm_id"]
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, firm_id, body.client_id)
    roster_rows = (db.table("payroll_employees").select("id, name, status, joining_date, employee_code")
                   .eq("firm_id", firm_id).eq("client_id", body.client_id).execute().data) or []
    roster = {str(e["id"]): e for e in roster_rows}
    from domain.payroll.employee_import import code_index
    result = reader.read(body.rows, employee_by_code=code_index(roster_rows))
    problems = list(result.problems)
    numbered = []
    for n, row in result.rows:
        try:
            numbered.append((n, OpeningPositionIn(**row)))
        except ValidationError as exc:
            problems.append(f"Row {n}: " + "; ".join(str(e.get("msg")) for e in exc.errors()))
    more, prepared = _opening_problems(roster, numbered, by_row=True)
    problems.extend(more)
    if not problems:
        problems.extend(_opening_clashes_with_released_runs(db, firm_id, body.client_id, roster, prepared))
    if problems:
        raise HTTPException(status_code=422, detail={
            "message": f"{len(problems)} problem(s); nothing was recorded.", "problems": problems})
    if body.dry_run:
        return {"ok": True, "problems": [], "would_record": len(prepared), "dry_run": True}
    _write_opening_positions(db, current_user, body.client_id, prepared)
    return {"ok": True, "problems": [], "recorded": len(prepared), "does_not_carry": _OPENING_DOES_NOT_CARRY}


def delete_opening_position(*, employee_id: str, client_id: str, financial_year: FYLabel, current_user: dict):
    """Take an employee's opening position back. A released run keeps what it was computed with; a draft is recomputed."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    assert_practice_payroll_is_the_partners(client_id, current_user)
    assert_payroll_enabled(db, firm_id, client_id)
    _employee_of_client(db, current_user, employee_id, client_id)
    gone = (db.table("payroll_opening_positions").delete().eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("employee_id", employee_id).eq("financial_year", financial_year).execute().data) or []
    if not gone:
        raise HTTPException(status_code=404, detail="No opening position for that employee and year")
    from services.audit_service import log_event
    log_event(firm_id, "payroll_opening_position", employee_id, "delete",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=gone[0], new_data=None, metadata={"client_id": client_id, "financial_year": financial_year})
    return {"deleted": len(gone)}
