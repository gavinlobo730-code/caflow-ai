"""Payroll routes: the employee master, the runs, the statutory returns and the reports.

Each route reads the request, asks who may (`rbac`), calls `services/payroll/` and wraps the answer. Nothing is worked out here and no table is
read here (POST-A-039); `services/payroll/__init__.py` says which module holds what.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from typing import Annotated, Optional
from models.calendar_month import MonthLabel, OptionalMonthLabel
from models.answers import answers
from models.common import api_response
from models.payroll import (
    EmployeeIn, EmployeeUpdateIn, SalaryStructureIn, PayrollRunIn, PayrollDisburseIn, DeclarationIn, DeclarationVerifyIn, StatutoryIdentityIn,
    PTRegistrationIn, AttendanceIn, LeaveBalanceIn, PayrollSettingsIn, PTSlabSetIn, OneTimeEarningsIn, PayrollEnablementIn, OpeningPositionsIn,
    OpeningPositionsImportIn, OtherEmployerSalaryIn, ReleaseIn, ApplyStructureIn, EmployeeImportIn,
)
from core.permissions import rbac
from services.audit_service import audited
from models.fy import FYLabel, OptionalFYLabel
from models.payroll_answers import WorkStates
from models.payroll_requests import (
    AfterLeavingIn, ArrearsReliefIn, BonusDeclarationIn, BonusDisqualificationIn, DeclaredMonthIn, ECRFiledIn, EmployeeLoanIn,
    EmployeePortalInviteIn, InLieuReliefIn, MappedIPsIn, PayHeadFormulaTryIn, PerquisiteRecordIn, PerquisiteValuationIn, RemittanceIn,
    RemittancePaymentIn, ReverseRunIn, SalaryRevisionIn, SettlementIn, SettlementRecordIn, StaffLinkIn,
)
from services.payroll import (
    attendance_sheet, bonus_desk, client_payroll, declaration_desk, employee_records, fund_returns, leaver_settlement, one_time_pay,
    opening_figures, other_employer_pay, pay_reliefs, pay_reports, pay_revisions, pay_structures, perquisite_desk, pt_schedule, run_builder,
    run_release, salary_statement, slip_reads, staff_loans, statutory_standing, tax_projection,
)
router = APIRouter(prefix="/api/payroll", tags=["payroll"])


# A route that releases, pays, reverses or settles asks `payroll:finalize` (a Partner's act) AND `payroll:read` (POST-A-219).
# A Partner whom the Team screen has blocked from READING payroll but not from finalising it used to pass the finalize guard and then
# fail later on a message about something else; refusing at the door says what is wrong. Declared as a route-level dependency so it is
# resolved BEFORE the endpoint's own `rbac("payroll", "finalize")`, and `tests/test_a_finalise_act_also_asks_for_payroll_read.py` holds the rule.
_NEEDS_PAYROLL_READ = [Depends(rbac("payroll", "read"))]


# ─── Employee Master ──────────────────────────────────────────────────────────

@router.get("/employees")
def list_employees(
    client_id: Optional[str] = Query(None),
    include_inactive: bool = Query(False),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """client_id is optional — a firm-wide payroll dashboard lists every client's employees in one call; a per-client workspace passes client_id to scope the
    result."""
    return api_response(True, employee_records.list_employees(client_id=client_id, include_inactive=include_inactive, current_user=current_user))


@router.post("/employees")
def create_employee(
    data: EmployeeIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    return api_response(True, employee_records.create_employee(data=data, current_user=current_user))


@router.get("/practice-staff")
def practice_staff(current_user: dict = Depends(rbac("payroll", "read"))):
    """The firm's OWN payroll as the Team screen needs it (POST-A-540): whether there is one, whether it is switched on, and each employee with the team
    member they are linked to."""
    return api_response(True, employee_records.practice_staff(current_user=current_user))


@router.put("/employees/{employee_id}/staff-link")
def link_employee_to_team_member(
    employee_id: str,
    data: StaffLinkIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Say which team member an employee of the firm's own payroll is, or (null) that they are none (POST-A-540)."""
    return api_response(True, employee_records.link_employee_to_team_member(employee_id=employee_id, data=data, current_user=current_user))


@router.post("/employees/import")
def import_employees(
    data: EmployeeImportIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """A whole employee file, validated as a whole and refused as a whole."""
    return api_response(True, employee_records.import_employees(data=data, current_user=current_user))


@router.patch("/employees/{employee_id}")
def update_employee(
    employee_id: str,
    data: EmployeeUpdateIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    return api_response(True, employee_records.update_employee(employee_id=employee_id, data=data, current_user=current_user))


@router.delete("/employees/{employee_id}")
def delete_employee(
    employee_id: str,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Hard-delete an employee — allowed ONLY when they have never appeared in a payroll run."""
    return api_response(True, employee_records.delete_employee(employee_id=employee_id, current_user=current_user))


# ─── Salary Structures ────────────────────────────────────────────────────────

@router.get("/salary-structures")
def list_salary_structures(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    return api_response(True, pay_structures.list_salary_structures(client_id=client_id, current_user=current_user))


@router.post("/salary-structures")
def create_salary_structure(
    data: SalaryStructureIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    return api_response(True, pay_structures.create_salary_structure(data=data, current_user=current_user))


@router.post("/salary-structures/{structure_id}/apply")
@audited("salary_structure", "apply", id_in=("structure_id",), wrote=lambda d: isinstance(d, dict) and (d.get("applied") or 0) > 0)
def apply_salary_structure(
    structure_id: str,
    data: ApplyStructureIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Apply a named structure to employees, from a date."""
    return api_response(True, pay_structures.apply_salary_structure(structure_id=structure_id, data=data, current_user=current_user))


# ─── Payroll Runs ─────────────────────────────────────────────────────────────

@router.get("/runs")
def list_runs(
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """client_id is optional — see list_employees above for why."""
    return api_response(True, run_builder.list_runs(client_id=client_id, current_user=current_user))


@router.post("/runs")
def create_run(
    data: PayrollRunIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Create a draft payroll run and compute slips for all active employees."""
    return api_response(True, run_builder.create_run(data=data, current_user=current_user))


@router.post("/runs/{run_id}/recompute")
def recompute_run(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Rebuild every slip in a draft run from the master data as it stands now."""
    return api_response(True, run_builder.recompute_run(run_id=run_id, current_user=current_user))


@router.delete("/runs/{run_id}")
def delete_run(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Throw away a draft run — the month becomes creatable again (PAY-21)."""
    return api_response(True, run_builder.delete_run(run_id=run_id, current_user=current_user))


@router.get("/runs/{run_id}/slips")
def get_run_slips(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """R2.10 fix: payroll_slips has no firm_id column (migrations 014/093 — it's tenant-scoped transitively via run_id -> payroll_runs.firm_id, same as the
    RLS policy)."""
    return api_response(True, slip_reads.get_run_slips(run_id=run_id, current_user=current_user))


@router.get("/runs/summary")
def get_run_summaries(
    client_id: Optional[str] = Query(None),
    financial_year: OptionalFYLabel = None,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """The statutory table's five figures per RUN, in one call."""
    return api_response(True, slip_reads.get_run_summaries(client_id=client_id, financial_year=financial_year, current_user=current_user))


@router.get("/slips")
def get_slips(
    run_id: Optional[str] = Query(None),
    month: Annotated[OptionalMonthLabel, Query(description="YYYY-MM")] = None,
    employee_id: Optional[str] = Query(None),
    financial_year: OptionalFYLabel = None,
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Payslips for ONE run, ONE month, or ONE employee — never a whole firm."""
    return api_response(True, slip_reads.get_slips(run_id=run_id, month=month, employee_id=employee_id, financial_year=financial_year,
                                                   client_id=client_id, current_user=current_user))


@router.get("/reports/year-end")
def get_year_end_summary(
    financial_year: Annotated[FYLabel, Query()],
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """One row per EMPLOYEE for a financial year, plus the years on file."""
    return api_response(True, slip_reads.get_year_end_summary(financial_year=financial_year, client_id=client_id, current_user=current_user))


@router.get("/salary-slips/{slip_id}/pdf")
def download_salary_slip_pdf(
    slip_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Render and download a salary slip (payslip) PDF."""
    return slip_reads.download_salary_slip_pdf(slip_id=slip_id, current_user=current_user)


@router.get("/runs/{run_id}/payslips.zip")
def download_run_payslips(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Every payslip in one run, as a zip."""
    return slip_reads.download_run_payslips(run_id=run_id, current_user=current_user)


@router.post("/runs/{run_id}/finalize", dependencies=_NEEDS_PAYROLL_READ)
@audited("payroll_run", "finalize")
def finalize_run(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "finalize")),
    # APPENDED, not inserted. Every caller of this function passes run_id and
    # current_user positionally, so putting the new parameter second silently
    # bound the caller into `data` and left current_user as its Depends
    # sentinel — which surfaced as "'Depends' object is not subscriptable" from
    # inside the scope guard. FastAPI does not care about the order; Python's
    # callers do.
    data: Optional[ReleaseIn] = None,
    background: BackgroundTasks = None,  # type: ignore[assignment]  # FastAPI fills it; a direct caller sends no mail
):
    """Finalize payroll run — Partner only."""
    return api_response(True, run_release.finalize_run(run_id=run_id, current_user=current_user, data=data, background=background))


@router.get("/runs/{run_id}/payslip-emails")
def payslip_emails(run_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """How the emails that tell a released run's employees their payslips are ready stand, employee by employee (POST-B-158): emailed, not sent, not on the
    portal, or chose not to be told."""
    return api_response(True, run_release.payslip_emails(run_id=run_id, current_user=current_user))


@router.post("/runs/{run_id}/payslip-emails", dependencies=_NEEDS_PAYROLL_READ)
@audited("payroll_run", "email_payslips")
def send_payslip_emails(run_id: str, current_user: dict = Depends(rbac("payroll", "write"))):
    """Email the employees of a released run who are to be told and have not been: the first send where the release could not make it, and the retry of what
    failed."""
    return api_response(True, run_release.send_payslip_emails(run_id=run_id, current_user=current_user))


@router.post("/runs/{run_id}/loan-writedown", dependencies=_NEEDS_PAYROLL_READ)
@audited("payroll_run", "write_down_loans", wrote=lambda d: isinstance(d, dict) and bool(d.get("written_down")))
def write_down_owed_loans(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "finalize")),
):
    """Finish the loan write-down a release did not complete (POST-A-253) — Partner only."""
    return api_response(True, staff_loans.write_down_owed_loans(run_id=run_id, current_user=current_user))


@router.post("/runs/{run_id}/disburse", dependencies=_NEEDS_PAYROLL_READ)
def disburse_run(
    run_id: str,
    data: PayrollDisburseIn,
    current_user: dict = Depends(rbac("payroll", "finalize"))
):
    """Mark a FINALIZED payroll run as PAID — Partner only."""
    return api_response(True, run_release.disburse_run(run_id=run_id, data=data, current_user=current_user))


@router.post("/runs/{run_id}/reverse", dependencies=_NEEDS_PAYROLL_READ)
def reverse_run(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "finalize")),
    body: Optional[ReverseRunIn] = None,
):
    """Reverse a finalized or paid payroll run — Partner only."""
    return run_release.reverse_run(run_id=run_id, current_user=current_user, body=body)


# ─── Reports ──────────────────────────────────────────────────────────────────

@router.get("/reports/salary-register")
def salary_register(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    return api_response(True, pay_reports.salary_register(client_id=client_id, month=month, current_user=current_user))


@router.get("/reports/salary-register.csv")
def salary_register_csv(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The salary register as a file."""
    return pay_reports.salary_register_csv(client_id=client_id, month=month, current_user=current_user)


@router.get("/reports/month-on-month")
def payroll_month_on_month(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query(description="YYYY-MM — the month being looked at")],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Why is this month's payroll bigger than last month's, and by whom (PAY-27)."""
    return api_response(True, pay_reports.payroll_month_on_month(client_id=client_id, month=month, current_user=current_user))


@router.get("/reports/department-cost")
def payroll_department_cost(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """What each department cost this month (PAY-27)."""
    return api_response(True, pay_reports.payroll_department_cost(client_id=client_id, month=month, current_user=current_user))


@router.get("/reports/bank-advice")
def payroll_bank_advice(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Who this run pays, how much, and who it cannot pay (PAY-27)."""
    return api_response(True, pay_reports.payroll_bank_advice(client_id=client_id, month=month, current_user=current_user))


@router.get("/reports/bank-advice.csv")
def payroll_bank_advice_csv(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """The payment advice as a file the CA uploads to their own bank."""
    return pay_reports.payroll_bank_advice_csv(client_id=client_id, month=month, current_user=current_user)


@router.get("/statutory-values")
def get_statutory_values(
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """What this firm has recorded, and which states still need it."""
    return api_response(True, pt_schedule.get_statutory_values(current_user=current_user))


@router.get("/work-states", responses=answers(WorkStates))
def get_work_states(current_user: dict = Depends(rbac("payroll", "read"))):
    """Every State an employee may work in, in words: what payroll works out there and what it does not."""
    return api_response(True, {"states": pt_schedule.work_states(current_user=current_user)})


@router.put("/statutory-values/pt")
@audited("pt_slabs", "update")
def put_pt_slabs(
    body: PTSlabSetIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record one state's slab set, as at one notification."""
    return api_response(True, pt_schedule.put_pt_slabs(body=body, current_user=current_user))


@router.delete("/statutory-values/pt")
@audited("pt_slabs", "delete")
def delete_pt_slabs(
    state: str = Query(..., description='Two-letter state code, e.g. "GJ"'),
    effective_from: str = Query(..., description="The version to remove, YYYY-MM-DD"),
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Remove one recorded version."""
    return api_response(True, pt_schedule.delete_pt_slabs(state=state, effective_from=effective_from, current_user=current_user))


@router.get("/attendance")
def get_attendance(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query(description='Payroll month, e.g. "2026-08"')],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """This client's roster for the month, each employee entered or NOT ENTERED."""
    return api_response(True, attendance_sheet.get_attendance(client_id=client_id, month=month, current_user=current_user))


@router.get("/attendance-board")
def attendance_board(
    month: Annotated[MonthLabel, Query(description='Payroll month, e.g. "2026-08"')],
    # `Annotated` with a real default, so a direct call (a test, another handler) gets None and not the `Query` object.
    client_id: Annotated[Optional[str], Query(description="The client the screen was opened for, whose roster is included even when it is the firm's own practice")] = None,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """The firm-wide attendance sheet for one month: every employee the caller may see, and the attendance rows entered."""
    return api_response(True, attendance_sheet.attendance_board(month=month, client_id=client_id, current_user=current_user))


@router.get("/leave-ledger")
def leave_ledger(
    year: int = Query(..., ge=2000, le=2100, description="The calendar year the rows are kept under, e.g. 2026"),
    *,
    client_id: Annotated[Optional[str], Query(description="The client the screen was opened for, whose staff are included even when it is the firm's own practice")] = None,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """One line per employee the caller may see: the leave entitlement recorded for the year, and the leave taken in it."""
    return api_response(True, attendance_sheet.leave_ledger(year=year, client_id=client_id, current_user=current_user))


@router.put("/attendance")
def put_attendance(
    body: AttendanceIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record attendance for the employees in this request, and no others."""
    return api_response(True, attendance_sheet.put_attendance(body=body, current_user=current_user))


@router.put("/leave-balance")
def put_leave_balance(
    body: LeaveBalanceIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record one employee's leave allotment for a calendar year (POST-A-235)."""
    return api_response(True, attendance_sheet.put_leave_balance(body=body, current_user=current_user))


@router.get("/opening-positions")
def get_opening_positions(
    client_id: str,
    financial_year: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """The client's opening positions for a financial year, the employees who have none, and what a position does and does not carry."""
    return api_response(True, opening_figures.get_opening_positions(client_id=client_id, financial_year=financial_year, current_user=current_user))


@router.put("/opening-positions")
def put_opening_positions(
    body: OpeningPositionsIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record (or replace) each named employee's opening position."""
    return api_response(True, opening_figures.put_opening_positions(body=body, current_user=current_user))


@router.post("/opening-positions/import")
def import_opening_positions(
    body: OpeningPositionsImportIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """A spreadsheet of opening positions, read and decided here as a whole and refused as a whole (POST-A-082, part 2)."""
    return api_response(True, opening_figures.import_opening_positions(body=body, current_user=current_user))


@router.delete("/opening-positions/{employee_id}")
def delete_opening_position(
    employee_id: str,
    client_id: str,
    financial_year: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Take an employee's opening position back."""
    return api_response(True, opening_figures.delete_opening_position(employee_id=employee_id, client_id=client_id, financial_year=financial_year,
                                                                      current_user=current_user))


@router.get("/other-employer-salary")
def get_other_employer_salary(
    client_id: str,
    financial_year: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """What each employee of the client furnished of salary from another employer in the year, and what a record does."""
    return api_response(True, other_employer_pay.get_other_employer_salary(client_id=client_id, financial_year=financial_year,
                                                                           current_user=current_user))


@router.post("/other-employer-salary")
def record_other_employer_salary(
    body: OtherEmployerSalaryIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record what an employee furnished of salary from another employer in the year."""
    return api_response(True, other_employer_pay.record_other_employer_salary(body=body, current_user=current_user))


@router.put("/other-employer-salary/{record_id}")
def change_other_employer_salary(
    record_id: str,
    body: OtherEmployerSalaryIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Replace a record's particulars."""
    return api_response(True, other_employer_pay.change_other_employer_salary(record_id=record_id, body=body, current_user=current_user))


@router.delete("/other-employer-salary/{record_id}")
def delete_other_employer_salary(
    record_id: str,
    client_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Take a record back."""
    return api_response(True, other_employer_pay.delete_other_employer_salary(record_id=record_id, client_id=client_id, current_user=current_user))


@router.get("/one-time-earnings")
def get_one_time_earnings(
    client_id: str,
    month: MonthLabel,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """This client-month's one-time earnings, and what the statute says of each."""
    return api_response(True, one_time_pay.get_one_time_earnings(client_id=client_id, month=month, current_user=current_user))


@router.get("/one-time-earnings/overtime-rates")
def overtime_rates(client_id: str, month: MonthLabel, current_user: dict = Depends(rbac("payroll", "read"))):
    """The least an hour of overtime may be paid at for each employee in this month: twice the normal rate (section 14 of the Code on Wages, 2019)."""
    return api_response(True, one_time_pay.overtime_rates(client_id=client_id, month=month, current_user=current_user))


@router.put("/one-time-earnings")
@audited("payroll_one_time_earnings", "update")
def put_one_time_earnings(
    body: OneTimeEarningsIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Replace this client-month's one-time earnings for the employees named."""
    return api_response(True, one_time_pay.put_one_time_earnings(body=body, current_user=current_user))


@router.get("/one-time-earnings/defaults")
def one_time_earning_defaults(
    kind: str,
    payment_interval_months: Optional[int] = None,
    month: OptionalMonthLabel = None,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """What the three Acts say about this kind of payment, with the reasoning."""
    return api_response(True, one_time_pay.one_time_earning_defaults(kind=kind, payment_interval_months=payment_interval_months, month=month,
                                                                     current_user=current_user))


@router.put("/attendance/settings")
@audited("payroll_settings", "update")
def put_payroll_settings(
    body: PayrollSettingsIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record the day of the month this client has agreed to send inputs by."""
    return api_response(True, attendance_sheet.put_payroll_settings(body=body, current_user=current_user))


@router.get("/wage-definition")
def payroll_wage_definition(
    client_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The one point the definition of wages leaves to the employer: its two readings with their sources, and the recorded answer (POST-A-768)."""
    return api_response(True, client_payroll.payroll_wage_definition(client_id=client_id, current_user=current_user))


@router.get("/client-states")
def payroll_client_states(
    month: Annotated[OptionalMonthLabel, Query(description='Payroll month, e.g. "2026-08". Defaults to the current IST month.')] = None,
    *,
    client_id: Annotated[Optional[str], Query(description="The client whose Payroll page is asking, whose line is included even when it is the firm's own practice")] = None,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Where every client of this firm stands on one payroll month."""
    return api_response(True, client_payroll.payroll_client_states(month=month, client_id=client_id, current_user=current_user))


@router.get("/employee-exceptions")
def payroll_employee_exceptions(
    financial_year: Annotated[OptionalFYLabel, Query(
        description='e.g. "2026-27". Defaults to the current IST financial year.')] = None,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Which employees will make a statutory output fail, before it is built."""
    return api_response(True, client_payroll.payroll_employee_exceptions(financial_year=financial_year, current_user=current_user))


@router.put("/enablement")
@audited("payroll_settings", "update")
def put_payroll_enablement(
    body: PayrollEnablementIn,
    current_user: dict = Depends(rbac("payroll", "enable"))
):
    """Switch payroll on or off for one client."""
    return api_response(True, client_payroll.put_payroll_enablement(body=body, current_user=current_user))


@router.get("/statutory-identity")
def get_statutory_identity(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """What this client files its statutory returns under, and what is missing."""
    return api_response(True, client_payroll.get_statutory_identity(client_id=client_id, current_user=current_user))


@router.put("/statutory-identity")
@audited("statutory_identity", "update")
def put_statutory_identity(
    body: StatutoryIdentityIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record or amend the entity's registrations."""
    return api_response(True, client_payroll.put_statutory_identity(body=body, current_user=current_user))


@router.put("/statutory-identity/pt")
@audited("pt_registration", "update")
def put_pt_registration(
    body: PTRegistrationIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record one state's professional-tax registration."""
    return api_response(True, client_payroll.put_pt_registration(body=body, current_user=current_user))


@router.delete("/statutory-identity/pt")
@audited("pt_registration", "delete")
def delete_pt_registration(
    client_id: str = Query(...),
    state: str = Query(..., description='Two-letter state code, e.g. "MH"'),
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Remove a state's PT registration — the client no longer employs there."""
    return api_response(True, client_payroll.delete_pt_registration(client_id=client_id, state=state, current_user=current_user))


@router.get("/runs/{run_id}/ecr")
def run_ecr(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Build the EPFO Electronic Challan cum Return for a finalised run."""
    return api_response(True, fund_returns.run_ecr(run_id=run_id, current_user=current_user))


@router.post("/runs/{run_id}/ecr/filed")
@audited("epfo_ecr_filing", "create", id_in=("filing.id",), wrote=lambda d: isinstance(d, dict) and bool(d.get("filing")))
def record_ecr_filed(
    run_id: str,
    body: ECRFiledIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record that this run's ECR was filed with EPFO."""
    return api_response(True, fund_returns.record_ecr_filed(run_id=run_id, body=body, current_user=current_user))


@router.get("/clients/{client_id}/remittances")
def list_remittances(
    client_id: str,
    wage_month: OptionalMonthLabel = None,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Every ESI, professional-tax and provident fund payment recorded for a client."""
    return api_response(True, fund_returns.list_remittances(client_id=client_id, wage_month=wage_month, current_user=current_user))


@router.post("/clients/{client_id}/remittances")
@audited("statutory_remittance", "create", id_in=("remittance.id",), wrote=lambda d: isinstance(d, dict) and bool(d.get("remittance")))
def record_remittance(
    client_id: str,
    body: RemittanceIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record an ESI, EPF or PT payment the CA made at the portal."""
    return api_response(True, fund_returns.record_remittance(client_id=client_id, body=body, current_user=current_user))


@router.patch("/clients/{client_id}/remittances/{remittance_id}/payment")
def link_remittance_payment(
    client_id: str,
    remittance_id: str,
    body: RemittancePaymentIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Tie a remittance to the journal entry that paid it."""
    return api_response(True, fund_returns.link_remittance_payment(client_id=client_id, remittance_id=remittance_id, body=body,
                                                                   current_user=current_user))


@router.delete("/clients/{client_id}/remittances/{remittance_id}/payment")
def unlink_remittance_payment(
    client_id: str,
    remittance_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Take back the link between a remittance and a ledger entry (POST-A-272)."""
    return api_response(True, fund_returns.unlink_remittance_payment(client_id=client_id, remittance_id=remittance_id, current_user=current_user))


@router.delete("/clients/{client_id}/remittances/{remittance_id}")
@audited("statutory_remittance", "retract")
def retract_remittance(
    client_id: str,
    remittance_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Retract a remittance recorded in error — a SOFT delete."""
    return api_response(True, fund_returns.retract_remittance(client_id=client_id, remittance_id=remittance_id, current_user=current_user))


@router.get("/clients/{client_id}/remittance-reconciliation")
def remittance_reconciliation(
    client_id: str,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Statutory remittances paid with no journal entry tied to them (F4)."""
    return api_response(True, fund_returns.remittance_reconciliation(client_id=client_id, current_user=current_user))


@router.get("/clients/{client_id}/ecr-sequence")
def client_ecr_sequence(
    client_id: str,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Which of this client's wage months EPFO is still waiting for, in order."""
    return api_response(True, fund_returns.client_ecr_sequence(client_id=client_id, current_user=current_user))


@router.post("/clients/{client_id}/ecr-months")
@audited("epfo_ecr_filing", "declare", id_in=("filing.id",), wrote=lambda d: isinstance(d, dict) and bool(d.get("recorded")))
def declare_ecr_month(
    client_id: str,
    body: DeclaredMonthIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Declare a wage month run elsewhere, or one with no employees, so the filing order can count it (POST-B-165)."""
    return api_response(True, fund_returns.declare_ecr_month(client_id=client_id, body=body, current_user=current_user))


@router.post("/ecr-filings/{filing_id}/retract")
@audited("epfo_ecr_filing", "retract")
def retract_ecr_filing(
    filing_id: str,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Withdraw a filing recorded in error."""
    return api_response(True, fund_returns.retract_ecr_filing(filing_id=filing_id, current_user=current_user))


@router.get("/runs/{run_id}/esic")
def run_esic(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Build the ESIC monthly contribution return for a finalised run."""
    return api_response(True, fund_returns.run_esic(run_id=run_id, current_user=current_user))


@router.get("/runs/{run_id}/handoff")
def run_handoff(
    run_id: str,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Everything a CA needs to settle this month's statutory dues, in one place."""
    return api_response(True, fund_returns.run_handoff(run_id=run_id, current_user=current_user))


@router.post("/runs/{run_id}/esic/mapped-ips")
def esic_mapped_ip_check(
    run_id: str,
    body: MappedIPsIn,
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Who ESIC has mapped, against who is in this month's contribution file."""
    return api_response(True, fund_returns.esic_mapped_ip_check(run_id=run_id, body=body, current_user=current_user))


@router.get("/24q-source")
def form_24q_from_payroll(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='e.g. "2026-27"')],
    quarter: str = Query(..., description="Q1 | Q2 | Q3 | Q4"),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Assemble Form 24Q's deductee rows from finalised payroll."""
    return api_response(True, salary_statement.form_24q_from_payroll(client_id=client_id, financial_year=financial_year, quarter=quarter,
                                                                     current_user=current_user))


@router.get("/24q-source.csv")
def form_24q_csv(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='e.g. "2026-27"')],
    quarter: str = Query(..., description="Q1 | Q2 | Q3 | Q4"),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The quarter's 24Q working paper, as a file."""
    return salary_statement.form_24q_csv(client_id=client_id, financial_year=financial_year, quarter=quarter, current_user=current_user)


@router.get("/24q-annexure-ii")
def form_24q_annexure_ii(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='e.g. "2026-27"')],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The annual salary detail that TRACES turns into Form 16 Part B."""
    return api_response(True, salary_statement.form_24q_annexure_ii(client_id=client_id, financial_year=financial_year, current_user=current_user))


@router.get("/24q-annexure-ii.csv")
def form_24q_annexure_ii_csv(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='e.g. "2026-27"')],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """The same annexure, as the file the CA keys into the FVU utility."""
    return salary_statement.form_24q_annexure_ii_csv(client_id=client_id, financial_year=financial_year, current_user=current_user)


@router.get("/reports/statutory-summary")
def statutory_summary(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    return api_response(True, pay_reports.statutory_summary(client_id=client_id, month=month, current_user=current_user))


@router.post("/pay-heads/{head_id}/formula-preview")
def try_a_pay_head_formula(head_id: str, body: PayHeadFormulaTryIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """What a formula would give each active employee for a full month on the pay in force then."""
    return api_response(True, pay_structures.try_a_pay_head_formula(head_id=head_id, body=body, current_user=current_user))


@router.post("/employees/{employee_id}/portal-invite")
def invite_employee_portal(
    employee_id: str,
    data: EmployeePortalInviteIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Invite one employee to the payslip portal: the server mails them a single-use activation link."""
    return api_response(True, employee_records.invite_employee_portal(employee_id=employee_id, data=data, current_user=current_user))


@router.post("/employees/{employee_id}/portal-revoke")
def revoke_employee_portal(
    employee_id: str,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Withdraw portal access."""
    return api_response(True, employee_records.revoke_employee_portal(employee_id=employee_id, current_user=current_user))


@router.get("/employees/{employee_id}/portal-status")
def employee_portal_status(
    employee_id: str,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Whether this employee has been invited / activated."""
    return api_response(True, employee_records.employee_portal_status(employee_id=employee_id, current_user=current_user))


# ─── Employee income-tax declarations (IT Act §192, Rule 26C / Form 12BB) ─────

@router.put("/declarations")
def upsert_declaration(
    body: DeclarationIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record or replace an employee's declaration for a financial year."""
    return api_response(True, declaration_desk.upsert_declaration(body=body, current_user=current_user))


@router.get("/declarations")
def list_declarations(
    client_id: str = Query(...),
    *,
    fy: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Every declaration for a client and financial year, with what is wrong with it and what the CA must know about it."""
    return api_response(True, declaration_desk.list_declarations(client_id=client_id, fy=fy, current_user=current_user))


@router.post("/declarations/{declaration_id}/verify")
@audited("payroll_it_declaration", "verify")
def verify_declaration(
    declaration_id: str,
    body: DeclarationVerifyIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record what the proofs actually support."""
    return api_response(True, declaration_desk.verify_declaration(declaration_id=declaration_id, body=body, current_user=current_user))


# ─── Statutory position, computed here rather than in the browser ─────────────

@router.get("/tds-projection")
def tds_projection(
    client_id: str = Query(...),
    employee_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description='e.g. "2026-27"')],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """The STAFF door onto one employee's §192 projection."""
    return api_response(True, tax_projection.tds_projection(client_id=client_id, employee_id=employee_id, financial_year=financial_year,
                                                            current_user=current_user))


@router.get("/statutory-position")
def statutory_position(
    client_id: Annotated[str, Query()],
    month: Annotated[MonthLabel, Query(description='"YYYY-MM"')],
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """PF, ESI and gratuity for every employee of a client, as at a month."""
    return api_response(True, statutory_standing.statutory_position(client_id=client_id, month=month, current_user=current_user))


@router.get("/profits-in-lieu/kinds")
def profits_in_lieu_kinds(current_user: dict = Depends(rbac("payroll", "read"))):
    """The other payments a settlement may hold and what may be paid to somebody who has already left: what each is and where the Act says it."""
    return api_response(True, leaver_settlement.profits_in_lieu_kinds(current_user=current_user))


@router.post("/employees/{employee_id}/settlement")
def preview_settlement(
    employee_id: str,
    body: SettlementIn,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """What a leaver is owed — computed, not written."""
    return api_response(True, leaver_settlement.preview_settlement(employee_id=employee_id, body=body, current_user=current_user))


@router.post("/employees/{employee_id}/settlement/record", dependencies=_NEEDS_PAYROLL_READ)
@audited("employee", "record_settlement", wrote=lambda d: not (isinstance(d, dict) and d.get("recorded") is False))
def record_settlement(
    employee_id: str,
    body: SettlementRecordIn,
    current_user: dict = Depends(rbac("payroll", "finalize"))
):
    """Record a leaver's settlement: store it, withhold on it, post it, close them."""
    return api_response(True, leaver_settlement.record_settlement(employee_id=employee_id, body=body, current_user=current_user))


@router.get("/settlements/{settlement_id}")
def get_settlement(
    settlement_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """One RECORDED full-and-final settlement, as it was stored (POST-A-096)."""
    return api_response(True, leaver_settlement.get_settlement(settlement_id=settlement_id, client_id=client_id, current_user=current_user))


@router.post("/employees/{employee_id}/after-leaving")
def preview_payment_after_leaving(
    employee_id: str,
    body: AfterLeavingIn,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """What a payment to a former employee comes to after tax."""
    return api_response(True, leaver_settlement.preview_payment_after_leaving(employee_id=employee_id, body=body, current_user=current_user))


@router.post("/employees/{employee_id}/after-leaving/record", dependencies=_NEEDS_PAYROLL_READ)
@audited("employee", "record_payment_after_leaving", wrote=lambda d: not (isinstance(d, dict) and d.get("recorded") is False))
def record_payment_after_leaving(
    employee_id: str,
    body: AfterLeavingIn,
    current_user: dict = Depends(rbac("payroll", "finalize"))
):
    """Keep a payment to a former employee, deduct its tax and post it."""
    return api_response(True, leaver_settlement.record_payment_after_leaving(employee_id=employee_id, body=body, current_user=current_user))


@router.post("/employees/{employee_id}/arrears-relief")
def arrears_relief(
    employee_id: str,
    body: ArrearsReliefIn,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """§89(1) relief on salary arrears, per Rule 21A(2)."""
    return api_response(True, pay_reliefs.arrears_relief(employee_id=employee_id, body=body, current_user=current_user))


@router.post("/employees/{employee_id}/in-lieu-relief")
def in_lieu_relief_on_a_payment(
    employee_id: str,
    body: InLieuReliefIn,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """§89 relief on a payment that is not arrears: Rule 21A(3) to (5), rule 73(1) of the 2026 Rules."""
    return api_response(True, pay_reliefs.in_lieu_relief_on_a_payment(employee_id=employee_id, body=body, current_user=current_user))


@router.post("/employees/{employee_id}/perquisites/value")
def value_perquisites(
    employee_id: str,
    body: PerquisiteValuationIn,
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """Value an employee's perquisites under Rule 3 of the 1962 Rules, or Rule 15 of the 2026 Rules from FY 2026-27."""
    return api_response(True, perquisite_desk.value_perquisites(employee_id=employee_id, body=body, current_user=current_user))


@router.put("/employees/{employee_id}/perquisites")
@audited("employee", "record_perquisites", wrote=lambda d: isinstance(d, dict) and bool(d.get("recorded")))
def record_perquisites(
    employee_id: str,
    body: PerquisiteRecordIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record the year's perquisite valuations for an employee."""
    return api_response(True, perquisite_desk.record_perquisites(employee_id=employee_id, body=body, current_user=current_user))


@router.post("/employees/{employee_id}/salary-revisions")
@audited("payroll_salary_revision", "create", id_in=("revision_id",), wrote=lambda d: isinstance(d, dict) and bool(d.get("revision_id")))
def add_salary_revision(
    employee_id: str,
    body: SalaryRevisionIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record a salary revision effective from a date."""
    return api_response(True, pay_revisions.add_salary_revision(employee_id=employee_id, body=body, current_user=current_user))


@router.get("/employees/{employee_id}/salary-revisions")
def list_salary_revisions(
    employee_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    """An employee's pay history, newest first."""
    return api_response(True, pay_revisions.list_salary_revisions(employee_id=employee_id, client_id=client_id, current_user=current_user))


@router.post("/employees/{employee_id}/loans")
@audited("payroll_loan", "create", id_in=("loan_id",), wrote=lambda d: isinstance(d, dict) and bool(d.get("loan_id")))
def add_employee_loan(
    employee_id: str,
    body: EmployeeLoanIn,
    current_user: dict = Depends(rbac("payroll", "write"))
):
    """Record a loan or advance to be recovered through the payslip."""
    return api_response(True, staff_loans.add_employee_loan(employee_id=employee_id, body=body, current_user=current_user))


@router.get("/employees/{employee_id}/loans")
def list_employee_loans(
    employee_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("payroll", "read"))
):
    return api_response(True, staff_loans.list_employee_loans(employee_id=employee_id, client_id=client_id, current_user=current_user))


@router.get("/bonus-register")
def bonus_register_for_year(
    client_id: str = Query(...),
    *,
    accounting_year: Annotated[FYLabel, Query(description='e.g. "2025-26"')],
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """Who is owed statutory bonus for this accounting year, and why."""
    return api_response(True, bonus_desk.bonus_register_for_year(client_id=client_id, accounting_year=accounting_year, current_user=current_user))


@router.put("/bonus-declaration")
def put_bonus_declaration(
    data: BonusDeclarationIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record the employer's §10/§11 rate and §12 minimum wage for the year."""
    return api_response(True, bonus_desk.put_bonus_declaration(data=data, current_user=current_user))


@router.put("/bonus-disqualification")
def put_bonus_disqualification(
    data: BonusDisqualificationIn,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Record a §9 forfeiture for one employee for one accounting year."""
    return api_response(True, bonus_desk.put_bonus_disqualification(data=data, current_user=current_user))


@router.delete("/bonus-disqualification")
def delete_bonus_disqualification(
    client_id: str = Query(...),
    employee_id: str = Query(...),
    *,
    accounting_year: Annotated[FYLabel, Query()],
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Undo a §9 forfeiture."""
    return api_response(True, bonus_desk.delete_bonus_disqualification(client_id=client_id, employee_id=employee_id, accounting_year=accounting_year,
                                                                       current_user=current_user))
