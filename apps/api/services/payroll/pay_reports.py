"""The payroll reports: the salary register, month on month, department cost, the bank advice and the statutory summary."""

from fastapi import HTTPException
from models.calendar_month import MonthLabel
from core.authz import assert_client_access
from services import personal_data_access
from core import db_provider
from domain.money_sentence import rupee_text

_db = db_provider.service_db


# ─── Reports ──────────────────────────────────────────────────────────────────

def salary_register(*, client_id: str, month: MonthLabel, current_user: dict):
    assert_client_access(current_user, client_id)
    db = _db()
    run = db.table("payroll_runs").select("id, status, total_gross_paise, total_net_paise, headcount").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).eq("month", month).execute()
    if not run.data:
        return {"month": month, "run": None, "slips": []}
    run_id = run.data[0]["id"]
    slips = db.table("payroll_slips").select("*, payroll_employees(name, pan, designation, department, bank_account_no, bank_ifsc)").eq("run_id", run_id).execute()
    if slips.data:
        personal_data_access.record(current_user, kind="payroll", what=f"the salary register of {month}",
                                    route="/api/payroll/reports/salary-register", client_id=client_id,
                                    record_type="payroll_run", record_id=run_id)
    return {"month": month, "run": run.data[0], "slips": slips.data or []}


def salary_register_csv(*, client_id: str, month: MonthLabel, current_user: dict):
    """The salary register as a file.

    The JSON endpoint above has always existed and a register has always been a
    DOCUMENT — it goes to the client, into the audit file, and beside the bank
    advice. There was no way to get one out of this software except by reading a
    screen and retyping it.

    Column order and the rupee conversion live in domain/payroll/register.py, so
    the file a CA gets in August has the same columns in the same places as the
    one they got in April. A register whose columns move between months cannot
    be diffed, and diffing two months is most of what a register is for.
    """
    assert_client_access(current_user, client_id)
    from fastapi.responses import Response
    from domain.payroll import register as register_domain

    db = _db()

    run = (db.table("payroll_runs").select("id")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .eq("month", month).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404,
                            detail=f"No payroll run for {month}.")

    slips = (db.table("payroll_slips")
             .select("*, payroll_employees(name, pan, designation, department, "
                     "bank_account_no, bank_ifsc)")
             .eq("run_id", run["id"]).execute().data) or []

    personal_data_access.record(current_user, kind="export", what=f"the salary register of {month} (CSV)",
                                route="/api/payroll/reports/salary-register.csv", client_id=client_id,
                                record_type="payroll_run", record_id=run["id"])
    return Response(
        content=register_domain.to_csv(slips),
        media_type="text/csv",
        headers={"Content-Disposition":
                 f'attachment; filename="salary-register-{month}.csv"'},
    )


def payroll_month_on_month(*, client_id: str, month: MonthLabel, current_user: dict):
    """Why is this month's payroll bigger than last month's, and by whom (PAY-27).

    The first question anyone asks on the 3rd, and nothing answered any of it.

    THE TWO MONTHS ARE NOT HELD TO THE SAME STANDARD. The BASELINE must be a
    RELEASED run — PAY-04's rule that a draft has paid nobody, so a draft
    baseline compares this month against something that never happened — while
    the month being looked at may be any status, because catching a ₹2.4 lakh
    jump on the 2nd is the whole point and refusing until the run is finalised
    puts the check after the moment it could prevent anything.

    The baseline is the PRECEDING calendar month and is never reached past: a
    client with no August run is told so, rather than given a silent comparison
    against July labelled last month.
    """
    assert_client_access(current_user, client_id)
    from domain.payroll import month_on_month as mom

    prior = mom.preceding_month(month)
    db = _db()

    def _run(m: str):
        return (db.table("payroll_runs").select("id, status")
                .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
                .eq("month", m).maybe_single().execute().data)

    def _slips(run):
        if not run:
            return []
        return (db.table("payroll_slips")
                .select("*, payroll_employees(name, department)")
                .eq("run_id", run["id"]).execute().data) or []

    this_run, prior_run = _run(month), _run(prior)
    prior_released = mom.is_released((prior_run or {}).get("status"))
    out = mom.compare(month, _slips(this_run), prior,
                      _slips(prior_run) if prior_released else [],
                      prior_released)
    if this_run and not mom.is_released(this_run.get("status")):
        out.notes.insert(0, mom.A_DRAFT_IS_STILL_WORTH_COMPARING)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's pay against last month",
                                route="/api/payroll/reports/month-on-month", client_id=client_id)
    return out.to_dict()


def payroll_department_cost(*, client_id: str, month: MonthLabel, current_user: dict):
    """What each department cost this month (PAY-27).

    `department` has been on the employee master since the module was built and
    nothing ever grouped by it. COST is gross PLUS the employer's own
    contributions — PAY-25's two debits, Schedule III Division I Part II (a)
    and (b) — reported apart, because a single blended figure lets a reader
    take it for either and because the two columns are the two accounts this
    table has to tie to. Net pay is NOT cost and is absent.
    """
    assert_client_access(current_user, client_id)
    from domain.payroll import department_cost as dept

    db = _db()

    run = (db.table("payroll_runs").select("id")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .eq("month", month).maybe_single().execute().data)
    if not run:
        return dept.split([], month).to_dict()

    slips = (db.table("payroll_slips")
             .select("*, payroll_employees(name, department)")
             .eq("run_id", run["id"]).execute().data) or []
    return dept.split(slips, month).to_dict()


def payroll_bank_advice(*, client_id: str, month: MonthLabel, current_user: dict):
    """Who this run pays, how much, and who it cannot pay (PAY-27).

    PREPARE ONLY. Nothing here reaches a bank, holds a credential or schedules
    anything — the CA downloads the CSV below and uploads it to their own
    bank's portal, where their own authorised signatory approves it.

    A DRAFT RUN IS REFUSED: a bank advice built from one is an instruction to
    pay figures nobody has approved, in a file whose whole purpose is that
    somebody uploads it without re-reading every line.
    """
    assert_client_access(current_user, client_id)
    from domain.payroll import bank_advice as advice

    db = _db()

    run = (db.table("payroll_runs").select("id, status")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .eq("month", month).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail=f"No payroll run for {month}.")

    slips = (db.table("payroll_slips")
             .select("*, payroll_employees(name, bank_account_no, bank_ifsc)")
             .eq("run_id", run["id"]).execute().data) or []
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the bank advice (each employee's account and pay)",
                                route="/api/payroll/reports/bank-advice", client_id=client_id)
    return advice.build(slips, month,
                                           run_status=run.get("status")).to_dict()


def payroll_bank_advice_csv(*, client_id: str, month: MonthLabel, current_user: dict):
    """The payment advice as a file the CA uploads to their own bank.

    ONLY THE PAYABLE ROWS. An employee with no account number, no IFSC or a
    malformed one is held out and named in the JSON above — never emitted as a
    row with blanks, because some banks reject the whole upload on a malformed
    row and some process the rest and drop it SILENTLY, which leaves a CA
    believing everybody was paid.

    A 409 rather than a file on an unreleased run: a download that succeeds is
    a download somebody uploads.
    """
    assert_client_access(current_user, client_id)
    from fastapi.responses import Response
    from domain.payroll import bank_advice as advice

    db = _db()

    run = (db.table("payroll_runs").select("id, status")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .eq("month", month).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail=f"No payroll run for {month}.")

    refusal = advice.refusal_for_status(run.get("status"))
    if refusal:
        raise HTTPException(status_code=409, detail=refusal)

    slips = (db.table("payroll_slips")
             .select("*, payroll_employees(name, bank_account_no, bank_ifsc)")
             .eq("run_id", run["id"]).execute().data) or []
    built = advice.build(slips, month, run_status=run.get("status"))
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what="the bank advice (CSV)",
                                route="/api/payroll/reports/bank-advice.csv", client_id=client_id)
    return Response(
        content=advice.to_csv(built),
        media_type="text/csv",
        headers={"Content-Disposition":
                 f'attachment; filename="bank-advice-{month}.csv"'},
    )


def statutory_summary(*, client_id: str, month: MonthLabel, current_user: dict):
    assert_client_access(current_user, client_id)
    db = _db()
    run = db.table("payroll_runs").select("*").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).eq("month", month).execute()
    if not run.data:
        return None
    r = run.data[0]

    # WHAT GOES ON THE EPFO CHALLAN IS NOT total_pf_paise.
    #
    # That column is the 12% either side — employee and employer — and there
    # are two more amounts remitted on the SAME challan, which migration 329
    # added and this summary never learned about:
    #
    #   EDLI          0.5% of PF wages (the insurance rate is "as notified": owner list S49)
    #   admin charge  0.5%, floored at Rs 500 per ESTABLISHMENT per month
    #
    # So a CA reconciling this screen against the challan they are about to pay
    # was short by roughly 1% of PF wages every month — about Rs 150 a member at
    # the Rs 15,000 ceiling — and had no line to explain the difference. The
    # LEDGER was fixed for exactly this in migration 329; this screen was not.
    #
    # Both are reported separately AND totalled, because the separation is what
    # the ECR needs and the total is what gets paid.
    pf_contributions = int(r.get("total_pf_paise") or 0)
    edli = int(r.get("total_edli_paise") or 0)
    pf_admin = int(r.get("total_pf_admin_paise") or 0)

    # apex-payroll-yearend-10: `pf_admin` above is `payroll_admin_charge`'s own
    # FLOORED figure (create_run/recompute_run apply the ₹500-per-establishment
    # minimum once, on the RUN total, because the floor is not per member —
    # domain/payroll/statutory.admin_charge_for_establishment). Each SLIP still
    # carries its own true, unfloored 0.5% — the salary register and the
    # payslip PDF both read it — so summing the slips never foots to this
    # screen's challan figure for a small client the floor actually bit. A
    # reconciling line says why, from the two real figures rather than from a
    # third recomputation: the per-slip sum, and what the floor added on top.
    slip_admin_rows = (
        db.table("payroll_slips").select("pf_admin_paise")
        .eq("run_id", r["id"]).execute().data) or []
    pf_admin_per_slip_paise = sum(int(s.get("pf_admin_paise") or 0) for s in slip_admin_rows)
    pf_admin_topup_paise = max(0, pf_admin - pf_admin_per_slip_paise)
    pf_admin_reconciliation = (
        f"PF Admin (0.5%, per employee) {rupee_text(pf_admin_per_slip_paise)}"
        + (f" + statutory minimum top-up {rupee_text(pf_admin_topup_paise)}"
           if pf_admin_topup_paise else "")
        + f" = {rupee_text(pf_admin)} challan total"
    )

    return {
        "month":          month,
        "pf_total_paise": pf_contributions,
        "edli_paise":     edli,
        "pf_admin_paise": pf_admin,
        # The figure to pay EPFO. Named for the challan rather than for the
        # columns it is made of, because that is the number a CA is reconciling.
        "pf_challan_total_paise": pf_contributions + edli + pf_admin,
        # apex-payroll-yearend-10: the per-slip figures (the salary register
        # CSV, the payslip PDF) are each employee's true 0.5% and never carry
        # the ₹500-per-establishment floor — that floor is settled once, here,
        # on the run total. Serving both numbers, plus the sentence that
        # reconciles them, is what lets the two screens agree instead of
        # silently disagreeing by whatever the floor added.
        "pf_admin_per_slip_paise": pf_admin_per_slip_paise,
        "pf_admin_topup_paise": pf_admin_topup_paise,
        "pf_admin_reconciliation": pf_admin_reconciliation,
        "esi_total_paise": r.get("total_esi_paise", 0),
        "pt_total_paise": r.get("total_pt_paise", 0),
        "tds_24q_paise":  r.get("total_tds_paise", 0),
        "gross_paise":    r.get("total_gross_paise", 0),
        # How much of the gross was NOT the recurring salary bill (migration
        # 331). Reported here because a month whose gross jumped is the first
        # thing a CA looks at on this screen, and a bonus is the usual reason.
        "one_time_paise": int(r.get("total_one_time_paise") or 0),
        "net_paise":      r.get("total_net_paise", 0),
        "headcount":      r.get("headcount", 0),
        "status":         r.get("status"),
    }
