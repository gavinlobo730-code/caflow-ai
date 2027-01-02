"""The robot's payroll and TDS: each month's payroll, the director's loan interest, the deposits and the quarterly statements
(POST-A-648, stage 3).

WHAT A MONTH HOLDS, in the order a small company's accountant keeps it:
  * the last working day of the month: attendance (everyone present), the payroll run created and finalised (the run posts the
    month's accrual: salary, PF, ESI, professional tax and the tax on salary), and the director's interest for the month, the tax on
    it computed by the product's TDS engine (`tds-workspace/deductions`) and credited to the loan less that tax;
  * the first working day of the next month: the salaries paid (payroll's own disbursement, which posts its own entry);
  * the seventh (or the working day before): the TDS deposited, one challan per section the deposit worksheet says is owed, and
    one for the tax on salary, each recorded from its counterfoil;
  * the fifteenth (or the working day before): the PF return recorded as filed and the month's PF deposit deadline closed, and
    the ESI payment recorded, each through payroll's own record and the calendar's own mark-filed, as a CA records them after
    the portal;
  * a quarterly TDS statement on the day the calendar holds for it: built from the books, saved, approved and recorded as
    filed through the statement's own status.

NOTHING IS FILED, AND EACH RECORD SAYS SO. These four filings had walk-throughs that recorded them until 17-12-2026, when the
owner retired them (POST-A-476): no software can file them. The robot records each through the door a CA uses after filing on
the portal, under the SIM-NOT-FILED reference the walk-throughs used, so every screen shows on its face that nothing reached
EPFO, ESIC or the TDS portal.

THE BANK SHOWS IT, AND THE ROBOT SAYS WHICH ENTRY EACH LINE IS. The salary payment, each challan, the PF and the ESI payments and
the director's loan arrive on the bank statement (`lines`). The salary line is TIED to payroll's own disbursement entry
(POST-A-660), never posted again; each deposit is posted to the liability it clears, and a challan is then linked to the entry
that paid it. Every amount comes from the product: the run's own totals and its accrual entry, the engine's tax, the worksheet's
deposit.

LOOKS BEFORE IT WRITES. The runs, the challans, the deductions and the saved statements are read once a night; a month already
run, paid or deposited is skipped.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Optional

from domain import compliance_engine as ce
from domain.payroll import ledger_accounts as L
from domain.practice.compliance_overdue import is_settled
from scripts.robot_ca import company as co
from scripts.robot_ca.reference import honest_reference
from scripts.robot_ca import world
from scripts.robot_ca.api import Refused, free_account_code, id_of, rows
from scripts.robot_ca.share import Share


def _day(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def last_working_day(year: int, month: int) -> date:
    d = date(year, month, calendar.monthrange(year, month)[1])
    while not world.working(d):
        d -= timedelta(days=1)
    return d


def on_or_before(d: date) -> date:
    """A due day, or the working day before it when it falls on a Sunday."""
    while not world.working(d):
        d -= timedelta(days=1)
    return d


def month_of(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def previous_month(d: date) -> tuple[int, int]:
    return (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)


def challan_serial(*parts) -> str:
    """A five-digit challan serial the bank would print, the same every night for the same challan."""
    return f"{world.h('challan', *parts) % 90000 + 10000}"


BSR_CODE = "0999999"


class Payroll:
    """Stage 3. `setup(client_id, bank_account_id)` once a night, before the GST stage reads the calendar, then `day(d)`."""

    def __init__(self, api, say=print):
        self.api, self.say = api, say
        self.client = ""
        self.bank_account = ""
        self.employees: dict[str, str] = {}
        self.runs: dict[str, dict] = {}
        self.challans: list[dict] = []
        self.accounts: dict[str, str] = {}
        self.statements: dict[tuple[str, str, str], dict] = {}
        self.certified: set[tuple[str, str]] = set()
        self.salary_certified: set[str] = set()
        self.gaps_released = 0
        #: What the browser robot does by clicking instead (share.py): nothing, unless the night says so.
        self.share = Share()
        self.done = {"payroll_runs": 0, "salaries_paid": 0, "challans": 0, "pf_returns": 0, "esi_payments": 0,
                     "interest_months": 0, "tds_statements": 0, "certificates": 0}

    # ── once a night ──────────────────────────────────────────────────────────────────────────────────────────────────
    def setup(self, client_id: str, bank_account_id: str) -> None:
        self.client, self.bank_account = client_id, bank_account_id
        self._engagements()
        self._payroll_on()
        self._employees()
        self._accounts()
        self._load()

    def _engagements(self) -> None:
        self.api.doing = "recording the firm's engagements for the company"
        held = {str(e.get("service_type")) for e in rows(self.api.get("/api/engagements", {"client_id": self.client}),
                                                         "engagements")}
        for service, fee in co.ENGAGEMENTS:
            if service not in held:
                self.api.post("/api/engagements", {"client_id": self.client, "service_type": service, "fee_paise": fee,
                                                   "billing_cycle": "Monthly", "start_date": co.START.isoformat()})

    def _payroll_on(self) -> None:
        self.api.doing = "switching payroll on and recording the payroll registrations"
        self.api.put("/api/payroll/enablement", {"client_id": self.client, "enabled": True,
                                                 "note": "The robot CA runs this made-up company's payroll (POST-A-648)."})
        self.api.put("/api/payroll/statutory-identity", {"client_id": self.client, **co.REGISTRATIONS})
        self.api.put("/api/payroll/statutory-identity/pt", {"client_id": self.client, "state": co.PT_STATE,
                                                            **co.PT_REGISTRATIONS})
        # Six people in a workshop: an establishment the Act reaches. Unanswered, June's and December's runs name it and take nothing.
        self.api.put("/api/payroll/labour-welfare-fund", {"client_id": self.client, "state": co.PT_STATE, "reached": True})

    def _employees(self) -> None:
        self.api.doing = "setting up the company's employees"
        held = {str(e.get("employee_code")): e for e in rows(self.api.get("/api/payroll/employees", {"client_id": self.client}), "employees")}
        have = {code: str(e["id"]) for code, e in held.items()}
        for e in co.EMPLOYEES:
            if e.code not in have:
                have[e.code] = id_of(self.api.post("/api/payroll/employees", {
                    "client_id": self.client, "name": e.name, "employee_code": e.code, "designation": e.designation,
                    "pan": e.pan, "uan": e.uan, "joining_date": co.START.isoformat(), "basic_paise": e.basic_paise,
                    "hra_percent": e.hra_percent, "da_percent": 0, "special_allowance_paise": e.special_paise,
                    "pf_applicable": True, "eps_eligible": True, "gratuity_act_covered": True,
                    "bank_account_no": f"0000{e.uan[-8:]}", "bank_ifsc": co.DEMO_IFSC, "bank_name": co.DEMO_BANK_NAME,
                    "pt_applicable": True, "pt_state": co.PT_STATE, "esi_applicable": e.esi,
                    **({"lwf_left_out_as": "manager"} if e.manager else {}),
                    **({"esi_number": f"99{e.uan[-8:]}"} if e.esi else {})}))
            elif e.manager and held[e.code].get("lwf_left_out_as") != "manager":
                self.api.patch(f"/api/payroll/employees/{have[e.code]}", {"lwf_left_out_as": "manager"})
            self.employees[e.code] = have[e.code]

    def _accounts(self) -> None:
        self.api.doing = "setting up the loan and interest accounts"
        chart = rows(self.api.get("/api/accounting/accounts", {"client_id": self.client}), "accounts")
        by_name = {(a.get("account_name") or a.get("name")): str(a["id"]) for a in chart}
        wanted = ((co.LOAN_ACCOUNT, "2501", "Liability", "Long-term Borrowings"),
                  (co.INTEREST_ACCOUNT, "6101", "Expense", "Finance Costs"))
        for name, code, kind, subtype in wanted:
            if name not in by_name:
                by_name[name] = id_of(self.api.post(f"/api/accounting/accounts?client_id={self.client}", {
                    "name": name, "code": free_account_code(self.api, code), "account_type": kind, "account_subtype": subtype}))
        self.accounts = by_name

    def _read_runs(self) -> None:
        """The runs as the server holds them. The robot's own copy is read again after each change it makes to a run: a write's
        answer does not carry every figure (a run created and released answered without its net pay, so the salary transfer
        the bank statement owed was built as nothing and dropped, November and December 2025, 7 December 2026)."""
        for r in rows(self.api.get("/api/payroll/runs", {"client_id": self.client}), "runs"):
            self.runs[str(r.get("month"))] = r

    def _load(self) -> None:
        self.api.doing = "reading the payroll runs, challans and TDS statements so far"
        self._read_runs()
        self.challans = rows(self.api.get("/api/tds-workspace/challans", {"client_id": self.client, "limit": 500}),
                             "challans")
        for r in rows(self.api.get("/api/tds-workspace/returns", {"client_id": self.client}), "returns"):
            self.statements[(str(r.get("return_type")), str(r.get("financial_year")), str(r.get("quarter")))] = r
        self.certified = {(str(c.get("financial_year")), str(c.get("quarter")))
                          for c in rows(self.api.get("/api/tds-workspace/certificates", {"client_id": self.client, "limit": 2000}),
                                        "certificates")
                          if c.get("certificate_type") == "16A" and c.get("quarter")}
        self.salary_certified = {str(c.get("financial_year"))
                                 for c in rows(self.api.get("/api/tds-workspace/certificates", {"client_id": self.client,
                                                                                                "limit": 2000}), "certificates")
                                 if c.get("certificate_type") == "16"}

    # ── each day ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def day(self, d: date) -> None:
        if d == last_working_day(d.year, d.month):
            self.run_month(d)
            self.interest(d)
            self.form_8b(d)
        prev = date(*previous_month(d), 1)
        if prev < date(co.START.year, co.START.month, 1):
            # The month before the company's first: nothing was paid, deducted or contributed.
            self.statements_due(d)
            return
        if d == world.next_working(date(d.year, d.month, 1)):
            self.pay_salaries(month_of(prev), d)
        if d == on_or_before(date(d.year, d.month, 7)):
            self.deposit_tds(prev, d)
        if d == on_or_before(date(d.year, d.month, 14)):
            self.labour_welfare_fund(month_of(prev), d)
        if d == on_or_before(date(d.year, d.month, 15)):
            self.pf_and_esi(month_of(prev), d)
        self.statements_due(d)
        self.certificates_due()

    def run_month(self, d: date) -> None:
        month = month_of(d)
        run = self.runs.get(month)
        if run is None:
            working = sum(1 for x in world.days(date(d.year, d.month, 1), d) if world.working(x))
            self.api.doing = f"recording {month}'s attendance"
            self.api.put("/api/payroll/attendance", {"client_id": self.client, "month": month, "rows": [
                {"employee_id": eid, "working_days": working, "days_present": working} for eid in self.employees.values()]})
            if self.share.takes_the_payroll(d):
                self.share.leave("payroll", month=month, employees=len(self.employees))
                self.say(f"{d}: {month}'s payroll is left for the browser robot")
                return
            self.api.doing = f"running {month}'s payroll"
            run = self.api.post("/api/payroll/runs", {"client_id": self.client, "month": month})
            self.runs[month] = run
        if run.get("status") in (None, "draft", "review"):
            self.api.doing = f"finalising {month}'s payroll"
            self._finalise(month, str(run["id"]))
            self._read_runs()
            self.done["payroll_runs"] += 1

    def _finalise(self, month: str, run_id: str) -> dict:
        """Release the run. Where the product names things the run could not establish (it refuses a release with any
        outstanding until a reason is recorded), each is printed in the night's log, where a person reads what the product
        said, and the run is released with a reason that says so: the robot's company is made up, and stopping on a named
        gap every night would hide every later step. A refusal of any other kind still stops the robot."""
        path = f"/api/payroll/runs/{run_id}/finalize"
        try:
            return self.api.post(path, {}) or {}
        except Refused as e:
            gaps = (e.detail or {}).get("gaps") if e.status == 409 else None
            if not gaps:
                raise
        for gap in gaps:
            self.say(f"robot: {month}'s payroll names a gap: {gap}")
        self.gaps_released += len(gaps)
        return self.api.post(path, {"override_reason": (
            f"Released by the robot CA on its made-up company with {len(gaps)} named item(s) outstanding; each is printed in "
            f"the night's log for a person to read.")}) or {}

    def pay_salaries(self, month: str, d: date) -> None:
        run = self.runs.get(month)
        if not run or run.get("status") == "paid":
            return
        self.api.doing = f"paying {month}'s salaries"
        self.api.post(f"/api/payroll/runs/{run['id']}/disburse", {
            "bank_account_id": self.bank_account, "payment_date": d.isoformat(), "payment_reference": f"SAL/{month}"})
        self._read_runs()
        self.done["salaries_paid"] += 1

    def interest(self, d: date) -> None:
        """The month's interest on the director's loan, by the day from the day it was lent to the month's end, the tax on it
        from the engine, credited to the loan less that tax. Nothing for a month that ended before the loan."""
        month = month_of(d)
        month_end = date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])
        held_from = max(date(d.year, d.month, 1), co.DIRECTOR_LOAN_ON)
        days = (month_end - held_from).days + 1
        if days <= 0:
            return
        ref = f"INT/{month}"
        self.api.doing = f"looking for {month}'s loan interest"
        # The register has no search: the month's financial year, read whole (the route's own most), is where the deduction would be.
        fy, _ = _fy_and_quarter(d)
        found = rows(self.api.get("/api/tds-workspace/deductions",
                                  {"client_id": self.client, "financial_year": fy, "limit": 2000}), "deductions")
        if any(str(x.get("notes") or "") == ref for x in found):
            return
        interest = co.DIRECTOR_LOAN_PAISE * co.DIRECTOR_LOAN_INTEREST_BPS * days // (10_000 * 365)
        self.api.doing = f"recording the tax on {month}'s loan interest"
        made = self.api.post("/api/tds-workspace/deductions", {
            "client_id": self.client, "deductee_name": co.DIRECTOR.name, "deductee_pan": co.DIRECTOR.pan, "section": "194A",
            "payment_amount_paise": interest, "transaction_date": d.isoformat(),
            "nature_of_payment": "Interest on a loan from a director", "notes": ref}) or {}
        tax = int(made.get("tds_amount_paise") or made.get("tds_paise") or 0)
        lines = [{"account_id": self.accounts[co.INTEREST_ACCOUNT], "debit_paise": interest, "credit_paise": 0},
                 {"account_id": self.accounts[co.LOAN_ACCOUNT], "debit_paise": 0, "credit_paise": interest - tax}]
        if tax:
            lines.append({"account_id": self._tds_payable("194A"), "debit_paise": 0, "credit_paise": tax})
        self.api.doing = f"posting {month}'s loan interest"
        self.api.post("/api/accounting/journal", {
            "client_id": self.client, "entry_date": d.isoformat(), "reference_no": ref, "status": "posted",
            "narration": f"Interest on the director's loan for {month}, less tax deducted at source", "lines": lines})
        self.done["interest_months"] += 1

    def _tds_payable(self, section: str) -> str:
        name = L.TDS_PAYABLE_SALARY.name if section == "192" else "TDS Payable"
        if name not in self.accounts:
            chart = rows(self.api.get("/api/accounting/accounts", {"client_id": self.client}), "accounts")
            self.accounts.update({(a.get("account_name") or a.get("name")): str(a["id"]) for a in chart})
        return self.accounts[name]

    def deposit_tds(self, month_start: date, d: date) -> None:
        """Each section owed for the month, deposited on one challan each, recorded from the counterfoil."""
        month = month_of(month_start)
        fy, quarter = _fy_and_quarter(month_start)
        owed: list[tuple[str, int]] = []
        self.api.doing = f"reading {month}'s TDS deposit worksheet"
        sheet = self.api.get("/api/tds-workspace/deposit-due", {"client_id": self.client, "month": month}) or {}
        for s in rows(sheet, "sections"):
            if int(s.get("outstanding_paise") or 0) > 0:
                owed.append((str(s["section"]), int(s["outstanding_paise"])))
        run = self.runs.get(month)
        if run and int(run.get("total_tds_paise") or 0) > 0:
            owed.append(("192", int(run["total_tds_paise"])))
        for section, owed_paise in owed:
            # A challan is paid in whole rupees and the counterfoil prints that figure, so the robot deposits the owed amount
            # rounded UP to the rupee: never less than it deducted, as tax.py and year_end.py already do. The deposit worksheet
            # answers in paise (ten per cent of a month's interest by the day is seldom a whole rupee), and the route refuses a
            # fraction (19 December 2026: November's 194A deposit of Rs 1,972.60 stopped two nights).
            amount = -(-owed_paise // 100) * 100
            serial = challan_serial(self.client, month, section)
            if any(str(c.get("challan_no")) == serial for c in self.challans):
                continue
            self.api.doing = f"recording the {section} challan for {month}"
            made = self.api.post("/api/tds-workspace/challans", {
                "client_id": self.client, "bsr_code": BSR_CODE, "challan_no": serial, "challan_date": d.isoformat(),
                "amount_paise": amount, "section": section, "financial_year": fy, "quarter": quarter, "minor_head": "200",
                **({"deduction_month": month} if section == "192" else {})}) or {}
            self.challans.append({**made, "challan_no": serial, "challan_date": d.isoformat(), "amount_paise": amount,
                                  "section": section})
            self.done["challans"] += 1

    def pf_and_esi(self, month: str, d: date) -> None:
        run = self.runs.get(month)
        if not run or run.get("status") not in ("finalized", "paid"):
            return
        run_id, on = str(run["id"]), d.isoformat()
        if not run.get("pf_recorded"):
            reference = honest_reference("pf", run_id)
            self.api.doing = f"recording {month}'s PF return as filed (nothing is sent to EPFO) on {d}"
            self.api.post(f"/api/payroll/runs/{run_id}/ecr/filed", {
                "status": "approved", "submitted_on": on, "approved_on": on, "return_file_id": reference})
            # The payment is its own record and closes the month's deadline by itself (POST-A-267): both shares, EDLI and the charge.
            self.api.doing = f"recording {month}'s PF payment (nothing is sent to EPFO) on {d}"
            self.api.post(f"/api/payroll/clients/{self.client}/remittances", {
                "scheme": "epf", "wage_month": month, "status": "paid", "submitted_on": on, "paid_on": on,
                "challan_number": honest_reference("pfpay", run_id), "challan_date": on,
                "amount_paise": sum(int(run.get(k) or 0) for k in ("total_pf_paise", "total_edli_paise", "total_pf_admin_paise")),
                "run_id": run_id, "notes": "Recorded by the robot CA on the demo company; nothing was sent to EPFO."})
            run["pf_recorded"] = on
            self.done["pf_returns"] += 1
        if not run.get("esi_recorded") and int(run.get("total_esi_paise") or 0) > 0:
            self.api.doing = f"recording {month}'s ESI payment (nothing is sent to ESIC) on {d}"
            self.api.post(f"/api/payroll/clients/{self.client}/remittances", {
                # Filed and paid on the same day: a payment dated before its filing is refused (POST-A-667).
                "scheme": "esic", "wage_month": month, "status": "paid", "submitted_on": on, "paid_on": on,
                "challan_number": honest_reference("esi", run_id), "challan_date": on,
                "amount_paise": int(run.get("total_esi_paise") or 0), "run_id": run_id,
                "notes": "Recorded by the robot CA on the demo company; nothing was sent to ESIC."})
            run["esi_recorded"] = on
            self.done["esi_payments"] += 1

    def labour_welfare_fund(self, month: str, d: date) -> None:
        """June's and December's Labour Welfare Fund, both shares, before the fifteenth of the month after (section 6BB of Maharashtra's Act)."""
        run = self.runs.get(month) or {}
        if run.get("lwf_recorded") or run.get("status") not in ("finalized", "paid") or int(run.get("total_lwf_paise") or 0) <= 0:
            return
        run_id, on = str(run["id"]), d.isoformat()
        self.api.doing = f"recording {month}'s Labour Welfare Fund payment (nothing is sent to the Board) on {d}"
        self.api.post(f"/api/payroll/clients/{self.client}/remittances", {
            "scheme": "lwf", "state": co.PT_STATE, "wage_month": month, "status": "paid", "submitted_on": on, "paid_on": on,
            "challan_number": honest_reference("lwf", run_id), "challan_date": on, "amount_paise": int(run["total_lwf_paise"]), "run_id": run_id,
            "notes": "Recorded by the robot CA on the demo company; nothing was sent to the Labour Welfare Board."})
        run["lwf_recorded"] = on

    def form_8b(self, d: date) -> None:
        """The month's return to ESIC in Form 8B, owed at least once in every month from December 2026 and nil here: nobody in this company
        is certified unfit for work or on benefit. The product prepares no such form, so only its deadline is closed, under a
        reference that says nothing was filed."""
        if ce.esi_form_8b_due_date(d.year, d.month) is None:
            return
        month = month_of(d)
        self._close_the_deadline(ce.ESI_FORM_8B_TYPE, "ESI Form 8B", month, honest_reference("esi8b", month), d.isoformat())

    def _close_the_deadline(self, kind: str, called: str, month: str, reference: str, on: str) -> None:
        """A deadline nothing the robot records closes, closed through the calendar's own mark-filed, when the calendar holds one that is
        still open."""
        self.api.doing = f"reading {month}'s {called} deadline"
        open_ones = [o for o in rows(self.api.get("/api/compliance/obligations", {
            "client_id": self.client, "compliance_type": "Payroll"}), "obligations")
            if o.get("obligation_type") == kind and str(o.get("period_start"))[:10] == f"{month}-01"
            and not is_settled(o.get("status"))]
        for o in open_ones[:1]:
            self.api.doing = f"closing {month}'s {called} deadline"
            self.api.post(f"/api/compliance/obligations/{id_of(o)}/mark-filed",
                          {"acknowledgement_no": reference, "filed_date": on})

    # ── the quarterly statements ──────────────────────────────────────────────────────────────────────────────────────
    def read_deadlines(self) -> None:
        """The quarterly statement deadlines, read after the GST stage has generated the calendar."""
        self.api.doing = "reading the TDS statement deadlines"
        self.deadlines = [o for o in rows(self.api.get("/api/compliance/obligations", {
            "client_id": self.client, "compliance_type": "TDS"}), "obligations")
            if o.get("obligation_type") in ("TDS24Q", "TDS26Q") and not is_settled(o.get("status"))]

    def statements_due(self, d: date) -> None:
        for o in sorted(getattr(self, "deadlines", []), key=lambda o: (str(o.get("due_date")), str(o.get("obligation_type")))):
            due, start = _day(o.get("due_date")), _day(o.get("period_start"))
            if due is None or start is None or due > d or is_settled(o.get("status")):
                continue
            self.statement("24Q" if o["obligation_type"] == "TDS24Q" else "26Q", start, due)
            o["status"] = "Filed"

    def statement(self, form: str, quarter_start: date, filed_on: date) -> None:
        fy, quarter = _fy_and_quarter(quarter_start)
        label = f"the {form} statement for {fy} {quarter}"
        saved = self.statements.get((form, fy, quarter))
        if saved and saved.get("status") == "filed":
            return
        if not saved or saved.get("status") != "ca_approved":
            self.api.doing = f"building {label} from the books"
            built = self.api.post(f"/api/tds/{form.lower()}/from-books", {
                "client_id": self.client, "financial_year": fy, "quarter": quarter}) or {}
            if built.get("validation_errors"):
                raise SystemExit(f"robot: {label} built from the books is invalid, and a CA would stop here: "
                                 f"{str(built['validation_errors'])[:300]}")
            # A quarter in which no tax was deducted builds a statement with nobody in it, and the product refuses to approve one
            # unless a CA confirms it (7 December 2026, 24Q for 2025-26 Q3: every salary in the company is under the tax). Whether
            # such a quarter is filed as a nil statement, declared on TRACES or left alone is a reading of the Act and its rules
            # nobody has done here, so the robot neither confirms nor files it: it says so for a person, once a night.
            if not int(built.get("deductee_count") or 0) and not (built.get("deductees") or []):
                self.say(f"robot: {label} has nobody in it, as no tax was deducted in the quarter; not saved or filed, "
                         "for a person to decide")
                self.statements[(form, fy, quarter)] = {"status": "filed"}       # this night only: asked again tomorrow
                self.done["tds_statements_left_for_a_person"] = self.done.get("tds_statements_left_for_a_person", 0) + 1
                return
            self.api.doing = f"saving {label}"
            saved = self.api.post("/api/tds-workspace/returns", {
                "client_id": self.client, "return_type": form, "quarter": quarter, "financial_year": fy,
                "deductee_details": built.get("deductees") or [], "deductee_count": int(built.get("deductee_count") or 0),
                "total_deductions_paise": int(built.get("total_tds_deducted_paise") or 0),
                "total_deposits_paise": int(built.get("total_tds_deposited_paise") or 0),
                "validation_errors": built.get("validation_errors") or []}) or {}
            self.api.doing = f"approving {label}"
            self.api.patch(f"/api/tds-workspace/returns/{id_of(saved)}/status", {"status": "ca_approved", "ca_approved": True})
            saved = {"id": id_of(saved), "status": "ca_approved"}
            self.statements[(form, fy, quarter)] = saved
        self.api.doing = f"recording {label} as filed (nothing is sent to the TDS portal) on {filed_on}"
        self.api.patch(f"/api/tds-workspace/returns/{saved['id']}/status", {
            "status": "filed", "ca_approved": True, "prn": honest_reference("tds", str(saved["id"])),
            "filing_date": filed_on.isoformat()})
        saved["status"] = "filed"
        self.done["tds_statements"] += 1
        self.certificates_due()

    def certificates_due(self) -> None:
        """Each filed non-salary statement's certificates, recorded in the register: one per person and section for the quarter,
        Form 16A (Form 131 from FY 2026-27), each furnished within fifteen days of the statement's due date (Rule 31(3) of the 1962
        Rules; Rule 215(1) of the 2026 Rules). Recorded the day the statement is filed, inside that window; a quarter whose
        certificates are already in the register is left alone. The register row is all the product makes: the certificate is
        generated on TRACES, which this robot does not reach, and the row says so (POST-A-691)."""
        for (form, fy, quarter), r in sorted(self.statements.items()):
            if form != "26Q" or r.get("status") != "filed" or (fy, quarter) in self.certified:
                continue
            self.api.doing = f"reading the deductions of {fy} {quarter} for its certificates"
            by_person: dict[tuple[str, str], list] = {}
            for t in rows(self.api.get("/api/tds-workspace/deductions", {
                    "client_id": self.client, "financial_year": fy, "quarter": quarter, "limit": 2000}), "deductions"):
                tax = int(t.get("tds_paise") or 0)
                if t.get("return_type") not in (None, "26Q") or tax <= 0 or not t.get("deductee_pan"):
                    continue
                held = by_person.setdefault((str(t["deductee_pan"]), str(t.get("section") or "")), [t.get("deductee_name"), 0])
                held[1] += tax
            for (pan, section), (name, tax) in sorted(by_person.items()):
                self.api.doing = f"recording the {fy} {quarter} certificate of {name} (section {section})"
                self.api.post("/api/tds-workspace/certificates", {
                    "client_id": self.client, "deductee_pan": pan, "deductee_name": name, "financial_year": fy,
                    "certificate_type": "16A", "quarter": quarter, "section": section, "tds_amount_paise": tax})
                self.done["certificates"] += 1
            self.certified.add((fy, quarter))
        self.salary_certificates_due()

    def salary_certificates_due(self) -> None:
        """The year's salary certificate, Form 130 (Form 16 before FY 2026-27), for each employee whose salary had tax deducted, in
        a year whose fourth-quarter salary statement is filed: it is furnished by 15 June after the year (Rule 215(1) of the 2026
        Rules, Sl. 1; Rule 31(3) of the 1962 Rules, Sl. 1), and is recorded the day that statement is filed. The tax is the year's
        payslips' own, read once per run; a year the register already holds a salary certificate for is left alone. The register
        keeps the 1961-Act key "16" for both forms and the screen names the year's own (POST-A-696)."""
        for (form, fy, quarter), r in sorted(self.statements.items()):
            if form != "24Q" or quarter != "Q4" or r.get("status") != "filed" or fy in self.salary_certified:
                continue
            start = int(fy[:4])
            months = {f"{start}-{m:02d}" for m in range(4, 13)} | {f"{start + 1}-{m:02d}" for m in range(1, 4)}
            tax_by_employee: dict[str, int] = {}
            for month, run in sorted(self.runs.items()):
                if month not in months or run.get("status") not in ("finalized", "paid"):
                    continue
                self.api.doing = f"reading {month}'s payslips for the year's salary certificates"
                for slip in rows(self.api.get(f"/api/payroll/runs/{run['id']}/slips"), "slips"):
                    key = str(slip.get("employee_id"))
                    tax_by_employee[key] = tax_by_employee.get(key, 0) + int(slip.get("tds_paise") or 0)
            who = {str(self.employees.get(e.code)): e for e in co.EMPLOYEES}
            for employee_id, tax in sorted(tax_by_employee.items()):
                person = who.get(employee_id)
                if tax <= 0 or person is None:
                    continue
                self.api.doing = f"recording the {fy} salary certificate of {person.name}"
                self.api.post("/api/tds-workspace/certificates", {
                    "client_id": self.client, "deductee_pan": person.pan, "deductee_name": person.name, "financial_year": fy,
                    "certificate_type": "16", "section": "192", "tds_amount_paise": tax})
                self.done["certificates"] += 1
            self.salary_certified.add(fy)

    # ── the bank ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def _liability(self, run: dict, account: str) -> int:
        """What the run's accrual credited to one liability account, read from the entry itself."""
        key = f"_credited_{account}"
        if key not in run:
            entry = self.api.get(f"/api/accounting/journal/{run['journal_entry_id']}") or {}
            lines = rows(entry, "lines", "journal_lines")
            run[key] = sum(int(x.get("credit_paise") or 0) - int(x.get("debit_paise") or 0) for x in lines
                           if (x.get("account_name") or "") == account or str(x.get("account_id")) == self.accounts.get(account))
        return run[key]

    def lines(self, until: date) -> list[tuple[date, str, int]]:
        """The bank lines payroll and TDS put on the statement, up to a day: (date, narration, signed paise)."""
        out = [(co.DIRECTOR_LOAN_ON, f"LOAN FROM {co.DIRECTOR.name.upper()}", co.DIRECTOR_LOAN_PAISE)]
        for month, run in sorted(self.runs.items()):
            if run.get("status") not in ("finalized", "paid"):
                continue
            y, m = (int(x) for x in month.split("-"))
            nxt = date(y + (m == 12), m % 12 + 1, 1)
            if run.get("status") == "paid":
                out.append((world.next_working(nxt), f"SALARY TRANSFER {month}", -int(run.get("total_net_paise") or 0)))
            due = on_or_before(nxt.replace(day=15))
            if run.get("journal_entry_id") and due <= until:
                pf, esi = self._liability(run, L.PF_PAYABLE.name), self._liability(run, L.ESI_PAYABLE.name)
                if pf:
                    out.append((due, f"EPFO CHALLAN {month}", -pf))
                if esi:
                    out.append((due, f"ESIC CHALLAN {month}", -esi))
        for c in self.challans:
            # The register lists a challan under its columns' names (`payment_date`, `total_paise`); the robot's own copy of one
            # it has just recorded carries the request's (`challan_date`, `amount_paise`). Reading only the second dropped every
            # challan from the bank's figures after a night started again (7 December 2026).
            on = _day(c.get("challan_date") or c.get("payment_date"))
            if on:
                paid = c.get("amount_paise") if c.get("amount_paise") is not None else c.get("total_paise")
                out.append((on, f"TDS CHALLAN {c.get('section')} {c.get('challan_no')}", -int(paid or 0)))
        return [x for x in out if x[0] <= until]

    def settle(self, t: dict, words: list[str]) -> bool:
        """Say which entry a payroll or TDS bank line is. False for a line that is not one of these."""
        text = " ".join(words)
        tid = str(t["id"])
        if text.startswith("SALARY TRANSFER"):
            run = self.runs.get(words[-1]) or {}
            entry = run.get("disbursement_journal_entry_id")
            if not entry:
                raise SystemExit(f"robot: the salary line {text} has no payroll payment to tie it to; stopping")
            self.api.post(f"/api/banking/transactions/{tid}/tie", {"journal_entry_id": str(entry)})
            return True
        account = {"EPFO": L.PF_PAYABLE.name, "ESIC": L.ESI_PAYABLE.name, "LOAN": co.LOAN_ACCOUNT}.get(words[0])
        if text.startswith("TDS CHALLAN"):
            account = self.accounts.get(L.TDS_PAYABLE_SALARY.name) if words[2] == "192" else None
            account = account or self._tds_payable(words[2])
            posted = self._post_to(tid, account) or {}
            challan = next((c for c in self.challans if str(c.get("challan_no")) == words[-1]), None)
            entry = posted.get("posted_journal_id")
            if challan and challan.get("id") and entry:
                self.api.post(f"/api/tds-workspace/challans/{challan['id']}/link-payment", {"journal_entry_id": str(entry)})
            return True
        if account:
            self._post_to(tid, self.accounts.get(account) or self._chart_id(account))
            return True
        return False

    def _chart_id(self, name: str) -> str:
        chart = rows(self.api.get("/api/accounting/accounts", {"client_id": self.client}), "accounts")
        self.accounts.update({(a.get("account_name") or a.get("name")): str(a["id"]) for a in chart})
        return self.accounts[name]

    def _post_to(self, tid: str, account_id: str) -> dict:
        self.api.patch(f"/api/banking/transactions/{tid}", {"account_id": account_id, "derive_category": True})
        return self.api.post(f"/api/banking/transactions/{tid}/pass", {}) or {}


def _fy_and_quarter(d: date) -> tuple[str, str]:
    start = d.year if d.month >= 4 else d.year - 1
    quarter = {4: "Q1", 5: "Q1", 6: "Q1", 7: "Q2", 8: "Q2", 9: "Q2", 10: "Q3", 11: "Q3", 12: "Q3"}.get(d.month, "Q4")
    return f"{start}-{(start + 1) % 100:02d}", quarter
