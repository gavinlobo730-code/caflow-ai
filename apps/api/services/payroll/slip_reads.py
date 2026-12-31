"""Runs and payslips read back: the slips of a run, the summaries, a year's end and the PDFs."""

from fastapi import HTTPException
from typing import Optional
from models.calendar_month import OptionalMonthLabel
from core.authz import assert_client_access
from core.db_paging import fetch_all
from services import payroll_report_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import personal_data_access
from core import db_provider
from models.fy import FYLabel, OptionalFYLabel
from services.payroll import payroll_scope, run_builder

_db = db_provider.service_db


def get_run_slips(*, run_id: str, current_user: dict):
    """R2.10 fix: payroll_slips has no firm_id column (migrations 014/093 —
    it's tenant-scoped transitively via run_id -> payroll_runs.firm_id, same
    as the RLS policy). The previous .eq("firm_id", ...) filter directly on
    payroll_slips referenced a column that doesn't exist, which PostgREST
    rejects outright against a real (non-mock) database — this endpoint
    could never return data in production. Fixed to verify the run belongs
    to the caller's firm first (like salary_register below), then query
    slips by run_id alone."""
    run_client = payroll_scope._assert_run_scope(_db(), current_user, run_id)
    db = _db()
    run = db.table("payroll_runs").select("id, month, status").eq("id", run_id).eq("firm_id", current_user["firm_id"]).execute()
    if not run.data:
        raise HTTPException(status_code=404, detail=f"Payroll run {run_id} not found")
    slips = db.table("payroll_slips").select("*, payroll_employees(name, pan, designation, department)").eq("run_id", run_id).execute()
    rows = slips.data or []
    # apex-payroll-yearend-04 (code half): a draft's attendance can be entered
    # or corrected AFTER the slip was generated, and nothing said so.
    run_builder._stamp_attendance_staleness(db, run.data[0], rows)
    if rows:
        personal_data_access.record(current_user, kind="payroll", what=f"the salary slips of the {run.data[0].get('month')} run",
                                    route="/api/payroll/runs/{run_id}/slips", client_id=run_client,
                                    record_type="payroll_run", record_id=run_id)
    return rows


def get_run_summaries(*, client_id: Optional[str], financial_year: OptionalFYLabel = None, current_user: dict):
    """The statutory table's five figures per RUN, in one call.

    What this replaced was one `GET /runs/{id}/slips` PER RUN, issued
    concurrently on mount for a tab that is not the default, each returning
    every column of every payslip in the run — to render a count, a gross, a
    TDS and two member counts. CLAUDE.md's reporting rule: what crosses the
    wire is the size of the ANSWER, and the answer is one row per month.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()

    def _runs():
        q = (db.table("payroll_runs")
             .select("id, client_id, month, status")
             .eq("firm_id", current_user["firm_id"]))
        if client_id:
            q = q.eq("client_id", client_id)
        if financial_year:
            # payroll_runs has NO financial_year column — it carries `month`, and
            # the year is derived from it. April to March, so January to March
            # belong to the year that started the previous April.
            q = q.in_("month", payroll_report_service.months_of_fy(financial_year))
        return q

    # Paged (POST-A-535): with no client and no year named this is every run the firm has, and one request answers at
    # most a thousand rows, so the oldest months dropped off the table with no word. The pager walks on `id`; the
    # newest-month-first order the table shows is put back here.
    runs = sorted(fetch_all(_runs, label="payroll.run_summaries", strict=True),
                  key=lambda r: (str(r.get("month") or ""), str(r.get("id") or "")), reverse=True)
    if not client_id:
        runs = payroll_scope._the_firms_clients_only(current_user, runs)

    summaries = payroll_report_service.run_summaries(
        db, current_user["firm_id"], [str(r["id"]) for r in runs])
    return {"runs": [
        {**r,
         "financial_year": payroll_report_service.fy_of_month(str(r.get("month") or "")),
         **summaries.get(str(r["id"]), {})}
        for r in runs]}


def get_slips(*, run_id: Optional[str], month: OptionalMonthLabel = None, employee_id: Optional[str], financial_year: OptionalFYLabel = None,
              client_id: Optional[str], current_user: dict):
    """Payslips for ONE run, ONE month, or ONE employee — never a whole firm.

    The refusal is the point. Every screen that shows payslips shows a slice,
    and both firm-level screens asked for the entire history because nothing
    stopped them; an endpoint that will hand over the whole table is one the
    next screen will ask. See services/payroll_report_service.assert_narrowed.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    try:
        payroll_report_service.assert_narrowed(run_id, month, employee_id)
    except payroll_report_service.PayrollReportRefused as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    db = _db()

    # The runs this request may see, resolved FIRST: payroll_slips has no
    # firm_id (migrations 014/093 — it is tenant-scoped transitively through
    # run_id), so filtering it directly on the firm names a column that does
    # not exist and PostgREST rejects it outright.
    rq = (db.table("payroll_runs").select("id, client_id, month")
          .eq("firm_id", current_user["firm_id"]))
    if run_id:
        rq = rq.eq("id", run_id)
    if month:
        rq = rq.eq("month", month)
    if financial_year:
        # Derived from `month` — see get_run_summaries above.
        rq = rq.in_("month", payroll_report_service.months_of_fy(financial_year))
    if client_id:
        rq = rq.eq("client_id", client_id)
    runs = rq.execute().data or []
    if not client_id:
        runs = payroll_scope._the_firms_clients_only(current_user, runs)
    if not runs:
        return {"slips": [], "runs": []}

    sq = (db.table("payroll_slips")
          .select("*, payroll_employees(name, pan, designation, department)")
          .in_("run_id", [str(r["id"]) for r in runs]))
    if employee_id:
        sq = sq.eq("employee_id", employee_id)
    slips = sq.execute().data or []
    run_client = {str(r["id"]): r.get("client_id") for r in runs}
    personal_data_access.record_for_clients(current_user, (run_client.get(str(x.get("run_id"))) for x in slips), kind="payroll",
                                            what="salary slips" + (" of one employee" if employee_id else ""),
                                            route="/api/payroll/slips", record_type="payroll_slips")
    return {"slips": slips, "runs": runs}


def get_year_end_summary(*, financial_year: FYLabel, client_id: Optional[str], current_user: dict):
    """One row per EMPLOYEE for a financial year, plus the years on file.

    An aggregate rather than a narrowed slip read, and the distinction is the
    point: a run's payslips or a month's are a row set the same size as the
    table they render, so fetching the rows IS fetching the answer. A firm's
    whole financial year is not — a hundred employees over twelve months is
    1,200 payslips to render a hundred rows.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    if client_id:
        assert_practice_payroll_is_the_partners(client_id, current_user)

    # WITH NO CLIENT NAMED THIS IS A LIST ACROSS CLIENTS, AND IT WAS NOT NARROWED AT ALL (found by the review of
    # POST-A-532): the service reads every run of the firm through the privileged client, so a Manager assigned to
    # nothing read the name, PAN, gross, net and TDS of every employee of every client. The runs are narrowed here, in
    # the handler where the scope audit reads it, to the caller's clients and without the practice's own staff (G2).
    def _runs_in_reach(runs: list[dict]) -> list[dict]:
        return runs if client_id else payroll_scope._the_firms_clients_only(current_user, runs)

    rows = payroll_report_service.employee_year_totals(
        db, current_user["firm_id"], financial_year, client_id, narrow=_runs_in_reach)
    if rows:
        # Who read whose year is kept (POST-B-008); the rows carry no client, so across clients the clients are read off the
        # year's runs in the caller's reach.
        clients = [client_id] if client_id else [r.get("client_id") for r in _runs_in_reach(fetch_all(
            lambda: db.table("payroll_runs").select("id, client_id").eq("firm_id", current_user["firm_id"])
            .in_("month", payroll_report_service.months_of_fy(financial_year)), "id", label="payroll_runs"))]
        personal_data_access.record_for_clients(current_user, clients, kind="payroll",
                                                what=f"every employee's pay for {financial_year}",
                                                route="/api/payroll/reports/year-end", record_type="payroll_year")
    return {
        "rows": rows,
        "financial_years": payroll_report_service.financial_years(
            db, current_user["firm_id"], narrow=_runs_in_reach),
    }


def download_salary_slip_pdf(*, slip_id: str, current_user: dict):
    """
    Render and download a salary slip (payslip) PDF.

    Shows firm/employer header, employee name + PAN, pay period, an earnings
    table, a deductions table (PF/ESI/PT/TDS), gross & net pay, and a footer.
    All rupee amounts are formatted from integer paise — no float arithmetic.
    Firm-scoped: the slip's payroll run must belong to the caller's firm.
    """
    slip_client = payroll_scope._assert_slip_scope(_db(), current_user, slip_id)
    from fastapi.responses import Response
    from services.payslip_pdf_service import get_payslip_pdf

    try:
        pdf_bytes, filename = get_payslip_pdf(slip_id, current_user.get("firm_id"))
    except ValueError as e:
        # `str(e)`, not a fixed sentence. The service raises "Salary slip not
        # found" itself when the slip is genuinely missing, but it also refuses
        # when the RUN carries no client — because a payslip whose employer is
        # unknown would go out headed with the CA firm's name (PAY-03). Mapping
        # both to "not found" told the CA the slip does not exist when it does,
        # and hid the one thing they could act on. The runs ZIP route below has
        # always done this correctly; this one had not.
        raise HTTPException(status_code=404, detail=str(e)) from e
    except PermissionError as _cause:
        raise HTTPException(status_code=403, detail="Access denied") from _cause

    personal_data_access.record(current_user, kind="payroll", what="a salary slip (PDF)",
                                route="/api/payroll/salary-slips/{slip_id}/pdf", client_id=slip_client,
                                record_type="payroll_slip", record_id=slip_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def download_run_payslips(*, run_id: str, current_user: dict):
    """Every payslip in one run, as a zip. The month-end pack, in one action.

    The single-slip endpoint above is unchanged and still right for one
    employee asking for theirs. This is for the CA who has thirty and was
    clicking thirty times — and getting thirty files called
    `payslip-2026-08.pdf`, because that endpoint's filename carries the month
    and not the person.

    A SLIP THAT WILL NOT RENDER IS NAMED, NOT SKIPPED. The zip still contains
    the ones that worked — twenty-nine payslips are worth having — but the
    names of the ones that did not come back on a header rather than vanishing,
    because a zip quietly one file short is a trap nobody counts their way out
    of.
    """
    zip_client = payroll_scope._assert_run_scope(_db(), current_user, run_id)
    from fastapi.responses import Response
    from services.payslip_pdf_service import build_run_payslip_zip

    try:
        blob, filename, problems = build_run_payslip_zip(run_id, current_user.get("firm_id"))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except PermissionError as _cause:
        raise HTTPException(status_code=403, detail="Access denied") from _cause

    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    if problems:
        # A header, because the body is a zip and cannot carry a message. The
        # frontend reads it and says which employees are missing from the file.
        headers["X-Payslip-Problems"] = "; ".join(problems)[:900]
    personal_data_access.record(current_user, kind="payroll", what="every salary slip of a run (ZIP)",
                                route="/api/payroll/runs/{run_id}/payslips.zip", client_id=zip_client,
                                record_type="payroll_run", record_id=run_id)
    return Response(content=blob, media_type="application/zip", headers=headers)
