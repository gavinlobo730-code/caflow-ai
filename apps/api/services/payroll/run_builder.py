"""A month's payroll run: listed, made, worked out again and deleted while it is a draft."""

from fastapi import HTTPException
from typing import Optional
from datetime import datetime, date
from models.payroll import PayrollRunIn
from core.authz import assert_client_access
from core.db_paging import fetch_all
from core.ist_clock import month_end_date
from services.timeline_service import timeline_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import lwf_service
from services.payroll_access_service import assert_payroll_enabled
from domain.payroll import pay_formula, pay_heads
from services import greater_chennai_tax_service, yearly_professional_tax_service
from domain.payroll import lwf as lwf_domain
from domain.payroll import identity as identity_domain
from domain.payroll import firm_rates, work_state
from domain.payroll import contribution_rate
from domain.payroll.statutory import admin_charge_for_establishment as payroll_admin_charge
from core import db_provider
from domain.income_tax.statutory_rates import current_fy
from domain.payroll.run_status import PAYROLL_UNRELEASED as _PAYROLL_UNRELEASED
from services.payroll import (
    attendance_sheet, client_payroll, contributions, one_time_pay, pay_revisions, payroll_scope, pt_schedule, slip_engine, slip_gaps, slip_inputs,
    staff_loans,
)

_db = db_provider.service_db


# ─── Payroll Runs ─────────────────────────────────────────────────────────────

def list_runs(*, client_id: Optional[str], current_user: dict):
    """client_id is optional — see list_employees above for why."""
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    def _query():
        q = db.table("payroll_runs").select("*").eq("firm_id", firm_id)
        if client_id:
            q = q.eq("client_id", client_id)
        return q

    # EVERY row, in the server's own pages: a run is a row per client per month, so a fifty-client practice passes the
    # thousand-row cut inside two years. Newest month first, ties on the id, applied after the read.
    rows = fetch_all(_query, "id", label="payroll_runs")
    rows.sort(key=lambda r: str(r.get("id") or ""))
    rows.sort(key=lambda r: str(r.get("month") or ""), reverse=True)
    if not client_id:
        rows = payroll_scope._the_firms_clients_only(current_user, rows)
    return rows


def _months_to_march(month: str) -> int:
    """The months of the financial year from this one to its end, this one counted."""
    return 12 - (int(month[5:7]) - 4) % 12


def _with_own_deductions(slip: dict, emp: dict, month: str, gaps: list[str]) -> dict:
    """The slip with the deductions under the client's own pay heads in it; what had no room goes to `gaps`."""
    out = pay_heads.with_deductions(slip, pay_heads.held_by(emp, pay_formula.Days.of(slip)), month=month)
    gaps.extend(pay_heads.said_of(out, who=emp.get("name") or "An employee", month=month))
    return out


def _with_the_fund(slip: dict, emp: dict, *, year: int, month: int, recorded: dict, gaps: list[str]) -> dict:
    """The slip with the State's Labour Welfare Fund in it, in the months its Act counts; what has to be said of it goes to `gaps`."""
    due = lwf_domain.of_employee(emp, year=year, month=month, registrations=recorded, wages_left_paise=slip["net_paise"] + slip["loan_recovery_paise"])
    gaps.extend([due.note] if due.note else [])
    return lwf_domain.on_the_slip(slip, due)


def _compute_and_store_slips(db, firm_id: str, client_id: str, month: str,
                             run_id: str) -> dict:
    """Compute every slip for `run_id` and store them, and stamp the run's totals.

    ONE COMPUTATION, TWO DOORS (PAY-21). This was the body of `create_run`, and
    `POST /runs/{run_id}/recompute` needs exactly it — a CA who entered the
    attendance after creating the run, or corrected a salary revision, has to be
    able to rebuild the month from the same inputs. Copying two hundred lines
    would be two payrolls that agree until the day one of them is changed.

    IT WRITES SLIPS AND A RUN HEADER AND NOTHING ELSE. No journal is posted, no
    TDS is registered, no loan recovery is recorded — those all happen at
    FINALISE — which is what makes recomputing a draft safe. PAY-04's rule is
    the other half of that: `_tds_already_deducted_this_fy` reads only RELEASED
    runs, so deleting and rebuilding a draft cannot disturb what an earlier
    month withheld. `_members_contributing_earlier_this_period` reads every
    earlier run of the ESI period (POST-B-146): it asks about wages, which a
    draft records, and not about what was withheld.

    The caller owns the run row: on a create it deletes the header if this
    raises, and on a recompute it leaves the row in place with no slips, which
    is recoverable by recomputing again.
    """
    # Fetch active employees, each with this month's own pay heads on the row (POST-A-086), read where basic pay is.
    emps = pay_revisions._with_the_months_own_items(db, firm_id, client_id, month, db.table("payroll_employees").select("*").eq("firm_id", firm_id).eq(
        "client_id", client_id).eq("status", "active").execute().data or [])

    m, y = int(month.split("-")[1]), int(month.split("-")[0])
    fy = current_fy(date(y, m, 1))  # FY of the payroll period, not "today"

    slips = []
    totals = {"gross": 0, "net": 0, "pf": 0, "esi": 0, "pt": 0, "tds": 0,
              "loan_recovery": 0, "edli": 0, "admin": 0, "one_time": 0}

    # ESI Rule 50: someone whose wages rise above the ceiling PART WAY THROUGH a
    # contribution period stays in the scheme until that period ends. Answering
    # that needs the payroll history, which _compute_slip cannot see — so it is
    # resolved once here, for the whole run, and passed in.
    #
    # "Was this member contributing earlier in THIS period?" is read off the
    # slips already posted for the same period rather than inferred from their
    # current wage, because the current wage is exactly the thing that changed.
    esi_covered_earlier = contributions._members_contributing_earlier_this_period(
        db, firm_id, client_id, month)

    # What each employee declared under §192, and what has already been withheld
    # from them this financial year. Both are read once for the whole run.
    declarations = slip_inputs._declarations_for_run(
        db, firm_id, client_id, fy)
    tds_ytd = slip_inputs._tds_already_deducted_this_fy(
        db, firm_id, client_id, month, fy)
    # What each employee furnished of salary from another employer in the year
    # (s.192(2), Form 12B; s.392(4) of the 2025 Act, Form 122), for this month.
    other_reported, other_unread = slip_inputs._other_employer_reported(db, firm_id, client_id, month, fy)
    # The year's §17(2) valuations, which §192 estimates on and which nothing
    # but the 24Q Annexure II builder had ever read (PAY-07).
    perquisites = slip_inputs._perquisites_for_run(db, firm_id, client_id, fy)

    # The pay in force this month, and any advance being recovered from it.
    revisions = pay_revisions._salary_in_force(db, firm_id, client_id, month)
    loan_due = staff_loans._loan_instalments_for_run(db, firm_id, client_id)

    # Statutory deductions this run did NOT compute because the state's rules are
    # not modelled. Collected per employee and returned with the run: a zero PT
    # for Delhi and a zero PT for Gujarat are the same number meaning opposite
    # things, and only one of them is a liability nobody has settled.
    statutory_gaps: list[str] = []
    if other_unread:
        statutory_gaps.append(
            f"The records of salary from another employer could not be read, so the {month} tax of every employee was worked on "
            f"this employer's salary alone. Recompute the run before releasing it.")
    voluntary_chosen, voluntary_unread = contributions._voluntary_pf_chosen(db, firm_id, client_id, month)
    if voluntary_unread:
        statutory_gaps.append(f"The voluntary provident fund contributions recorded for the client could not be read, so none was deducted for {month}. "
                              "Recompute the run before releasing it.")

    # The firm's own reading of the state PT notifications (migration 327), read
    # ONCE for the whole run rather than per employee — a 200-employee run in
    # three states is one query, and the slabs cannot change mid-run. `pt_on` is
    # the payroll MONTH's end, not today: a run for an earlier month computes at
    # the figures that applied to it.
    firm_pt_slabs = pt_schedule._read_firm_pt_slabs(db, firm_id)
    pt_on = date.fromisoformat(month_end_date(month))
    pt_covered = pt_schedule._states_the_firm_covers(firm_pt_slabs, pt_on)
    # Recorded against a state the code models: reported, never applied. One
    # typo must not replace a table verified against the state Act for every
    # client of this firm.
    statutory_gaps.extend(firm_rates.slabs_recorded_against_a_modelled_state(
        firm_pt_slabs, pt_schedule._PT_MODELLED_STATES))
    statutory_gaps.extend(firm_rates.slabs_of_a_tax_that_ended(firm_pt_slabs, pt_on))
    # The income-tax rates §192 is withheld at, when the registry has not
    # confirmed them for this year. Once per run: it is a fact about the year.
    statutory_gaps.extend(slip_gaps._withholding_rate_gap(fy))
    # The contribution rates, when the year is not one the registry holds (POST-A-732): named, never silently another year's.
    statutory_gaps.extend(slip_gaps._contribution_rate_gap(fy))
    # A member whose 58th (or, deferring, 60th) birthday falls in this wage month: the month's pension share is not settled by any text.
    statutory_gaps.extend(contributions._pension_age_gaps(emps, month))
    # An employee whose three years of rule 19(2) ESI relief have just ended: a longer period is not held (POST-A-746).
    statutory_gaps.extend(contributions._esi_disability_gaps(emps, month))
    # Employees for whom NOBODY entered attendance this month. Reported with
    # the run, never silently defaulted — see _attendance_gap.
    attendance_gaps: list[str] = []

    # ONE query for the whole roster, not one per employee. This read used to
    # sit inside the loop, so a 200-employee run made 200 sequential round
    # trips to Mumbai for rows totalling a few kilobytes.
    #
    # Through _attendance_for so the run and the attendance screen read the
    # same shape, and so the firm filter lives in one place. The employee ids
    # are already firm-scoped, but the service-role key bypasses RLS and
    # CLAUDE.md is explicit that the app-layer firm filter is the primary
    # isolation control rather than an optimisation — this query omitted it.
    attendance_by_emp = attendance_sheet._attendance_for(
        db, firm_id, [e["id"] for e in emps], y, m)

    # One-time and variable earnings for the month (migration 331), also one
    # query for the whole run.
    one_time_by_emp = one_time_pay._one_time_for(db, firm_id, client_id, month, declarations)
    client_pf = contributions._client_pf(db, firm_id, client_id)
    chennai = greater_chennai_tax_service.positions(db, firm_id=firm_id, client_id=client_id, month=month, employees=emps)
    pt_so_far = yearly_professional_tax_service.so_far(db, firm_id=firm_id, client_id=client_id, month=month, employees=emps)
    lwf_recorded = lwf_service.registrations(db, firm_id, client_id)

    for emp in emps:
        # None means NOT ENTERED, and that is now recorded on the slip rather
        # than being indistinguishable from a confirmed full month.
        attendance = attendance_by_emp.get(str(emp["id"]))

        # A revision in force REPLACES the master's components for this month.
        # Through the shared merge, so the projection on the Statutory
        # Deductions screen cannot describe a different employee from the one
        # this run pays.
        emp = pay_revisions._pay_in_force(emp, revisions)

        slip = slip_engine._compute_slip(emp, attendance, fy=fy, pt_month=m,
                             esi_covered_at_period_start=emp["id"] in esi_covered_earlier,
                             declaration=declarations.get(emp["id"]),
                             tds_already_deducted_paise=tds_ytd.get(emp["id"], (0, 0, 0))[0],
                             months_already_paid=tds_ytd.get(emp["id"], (0, 0, 0))[1],
                             gross_already_paid_paise=tds_ytd.get(emp["id"], (0, 0, 0))[2],
                             months_employed_in_fy=slip_inputs._months_employed_in_fy(
                                 emp.get("joining_date"), fy),
                             loan_instalment_paise=loan_due.get(emp["id"], 0),
                             firm_pt_slabs=firm_pt_slabs, pt_on=pt_on,
                             perquisites_paise=perquisites.get(emp["id"], 0),
                             one_time=one_time_by_emp.get(str(emp["id"])),
                             client_pf=client_pf,
                             other_employer=other_reported.get(str(emp["id"])),
                             chennai=chennai.get(str(emp["id"])), pt_so_far=pt_so_far.get(str(emp["id"])))
        # The State's Labour Welfare Fund, before the voluntary provident fund: that one is taken only out of what the law's own deductions leave.
        # The client's own deductions come between the two: a voluntary contribution is taken from what the deductions of section 18(2) leave (para 19(1)).
        slip = _with_own_deductions(_with_the_fund(slip, emp, year=y, month=m, recorded=lwf_recorded, gaps=statutory_gaps), emp, month, statutory_gaps)
        slip, voluntary_said = contributions._with_voluntary_pf(slip, voluntary_chosen.get(str(emp["id"])), who=emp.get("name") or "An employee", month=month,
                                                  fy=fy, pf_applicable=bool(emp.get("pf_applicable")), reduced=client_pf.reduced)
        statutory_gaps.extend(voluntary_said)
        statutory_gaps.extend(slip_gaps._statutory_gaps(emp, pt_covered, pt_on, fund=lwf_recorded.acts))
        statutory_gaps.extend(
            slip_gaps._age_gap(emp, declarations.get(emp["id"]), fy))
        statutory_gaps.extend(slip_gaps._opening_position_gap(emp, month, fy, tds_ytd))
        statutory_gaps.extend(contributions._esi_one_off_gap(emp, slip, emp["id"] in esi_covered_earlier, fy))
        statutory_gaps.extend(contributions._esi_higher_limit_gap(emp, slip, emp["id"] in esi_covered_earlier, fy, m))
        attendance_gaps.extend(slip_gaps._attendance_gap(emp, attendance is not None))
        # The cost centre is the one they worked in that month: a move later changes no month before it (POST-A-965).
        slip.update(run_id=run_id, employee_id=emp["id"], cost_centre_id=emp.get("cost_centre_id"), attendance_entered=attendance is not None)

        slips.append(slip)
        totals["gross"] += slip["gross_paise"]
        totals["net"]   += slip["net_paise"]
        totals["pf"]    += slip["pf_employee_paise"] + slip["pf_employer_paise"]
        # EDLI and the administrative charge are EMPLOYER costs outside the 12%,
        # deducted from nobody and remitted on the same challan. They were
        # computed, stored on the slip and shown on the statutory card, and they
        # never reached the ledger — see migration 329.
        totals["edli"]  += int(slip.get("edli_paise") or 0)
        totals["admin"] += int(slip.get("pf_admin_paise") or 0)
        totals["esi"]   += slip["esi_employee_paise"] + slip["esi_employer_paise"]
        totals["pt"]    += slip["pt_paise"]
        totals["tds"]   += slip["tds_paise"]
        totals["loan_recovery"] += slip.get("loan_recovery_paise", 0)
        totals["one_time"] += slip.get("one_time_earnings_paise", 0)

    by_id = {str(e["id"]): e for e in emps}
    statutory_gaps.extend(pt_schedule._built_in_pt_gaps(slips, by_id, pt_on) + greater_chennai_tax_service.gaps(chennai, emps, slips, month)
                          + yearly_professional_tax_service.gaps(pt_so_far, emps, slips, fy, month))
    statutory_gaps.extend(lwf_domain.gaps(emps, year=y, month=m, registrations=lwf_recorded) + work_state.gaps(emps))
    statutory_gaps.extend(slip_gaps._wage_ceiling_gap(slips, by_id, month) + slip_gaps._employer_nps_gaps(slips, by_id, month, fy, declarations))
    statutory_gaps.extend(contributions._half_test_gap(slips, {str(e["id"]): e.get("name") for e in emps}, client_pf.employer_pf_counted))
    statutory_gaps.extend(contribution_rate.gaps(slips, month, fy, client_pf.reduced))
    statutory_gaps.extend(slip_inputs._other_employer_gaps(slips, {str(e["id"]): e.get("name") for e in emps}, month, fy, other_reported))

    # THE HEADER ROW IS THE CALLER'S, so a failure here simply propagates.
    # `create_run` deletes the run it just inserted — without that, a failed
    # slip insert strands an empty run whose (firm, client, month)
    # duplicate-guard then 409s every retry and permanently blocks that month.
    # `recompute_run` deliberately does NOT: the run already existed, and
    # leaving it with no slips is recoverable by recomputing again, while
    # deleting it would destroy a row a CA has been working on because one
    # round trip to Mumbai failed.
    if slips:
        db.table("payroll_slips").insert(slips).execute()

    # The ₹500-per-ESTABLISHMENT floor on the admin charge can only be settled
    # here: it is not per member, so summing payslips under-states it for every
    # small client. One rule, in domain/payroll/statutory.py, shared with
    # /statutory-position — which had the floor and was the only place that did.
    totals["admin"] = payroll_admin_charge(totals["admin"], fy)

    # Update run totals
    header = db.table("payroll_runs").update({
        "total_gross_paise": totals["gross"],
        "total_net_paise":   totals["net"],
        "total_pf_paise":    totals["pf"],
        "total_esi_paise":   totals["esi"],
        "total_pt_paise":    totals["pt"],
        "total_own_deductions_paise": sum(s["own_deductions_paise"] for s in slips),
        "total_lwf_paise":   sum(s["lwf_employee_paise"] + s["lwf_employer_paise"] for s in slips),
        "total_nps_paise":   sum(s["nps_employer_paise"] for s in slips),
        "total_tds_paise":   totals["tds"],
        "total_loan_recovery_paise": totals["loan_recovery"],
        "total_edli_paise":     totals["edli"],
        "total_pf_admin_paise": totals["admin"],
        # How much of this month's gross was NOT the recurring salary bill —
        # the single number that answers "why is this month bigger than last
        # month" before anybody opens a slip.
        "total_one_time_paise": totals["one_time"],
        "headcount":         len(emps),
    }).eq("id", run_id).in_("status", list(_PAYROLL_UNRELEASED)).execute()
    if not header.data:
        # POST-A-254. The run was released between the status check at the top of the request and this write. Its slips
        # have just been rebuilt under a journal that was posted from the old ones, so say so instead of reporting a
        # rebuild: the way back is to reverse the run (which posts the contra entry) and recompute the reopened run.
        raise HTTPException(
            status_code=409,
            detail="This payroll run was released while it was being rebuilt, so its totals were not updated. The "
                   "slips may no longer match the journal that was posted: reverse the run, then recompute it.")

    # States this run deducts professional tax in with no PTRC on file. Added
    # to statutory_gaps rather than a list of its own: it is the same kind of
    # fact — a deduction the employer cannot settle — and a screen with three
    # ideas of "incomplete" teaches nobody to read any of them.
    #
    # Reported once per STATE, not once per employee: the registration is a
    # fact about the employer there, and naming it forty times because forty
    # people work in Karnataka would bury every other gap. See
    # domain/payroll/identity.py::pt_registration_gaps.
    _, pt_registrations = client_payroll._read_statutory_identity(db, firm_id, client_id)
    statutory_gaps.extend(identity_domain.pt_registration_gaps(
        pt_schedule._states_pt_is_deducted_in(emps, pt_covered), pt_registrations))

    # Returned WITH the run rather than logged: an omitted statutory deduction
    # that only appears in a log is an omitted statutory deduction.
    return {
        "totals": totals,
        "headcount": len(emps),
        "statutory_gaps": statutory_gaps,
        "attendance_gaps": attendance_gaps,
    }


def create_run(*, data: PayrollRunIn, current_user: dict):
    """
    Create a draft payroll run and compute slips for all active employees.
    Computation is deterministic from employee master + attendance.
    """
    assert_client_access(current_user, data.client_id)
    db = _db()
    client_id = data.client_id
    month     = data.month  # e.g. "2026-06"

    # Guardrail G4: the practice's own payroll is the Partner's alone (a non-Partner is told 404).
    assert_practice_payroll_is_the_partners(client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], client_id)

    # Check for duplicate run
    existing = db.table("payroll_runs").select("id").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).eq("month", month).execute()
    if existing.data:
        raise HTTPException(status_code=409, detail=f"Payroll run for {month} already exists")

    # task #229 audit finding: the SELECT above is a check-then-act race with
    # no backing DB constraint until migration 237 — two concurrent requests
    # for the same (firm, client, month) could both pass it and both insert a
    # run row. The UNIQUE index (migration 237) is the authoritative backstop
    # for the race this SELECT can't close; translate a concurrent collision
    # into the same friendly 409 instead of a raw 500, mirroring
    # services/sales_invoices's identical duplicate-number guard.
    from services.numbering import is_unique_violation
    try:
        run_res = db.table("payroll_runs").insert({
            "firm_id":   current_user["firm_id"],
            "client_id": client_id,
            "month":     month,
            "status":    "draft",
        }).execute()
    except Exception as e:
        if is_unique_violation(e):
            raise HTTPException(status_code=409, detail=f"Payroll run for {month} already exists") from e
        raise
    run = (run_res.data or [{}])[0]
    run_id = run["id"]

    try:
        computed = _compute_and_store_slips(
            db, current_user["firm_id"], client_id, month, run_id)
    except Exception:
        # Atomicity: the header row went in first and PostgREST exposes no
        # multi-statement transaction, so a failure here would strand an empty
        # run whose (firm, client, month) duplicate-guard then 409s every retry,
        # permanently blocking that month. (The compensation used to sit around
        # the slip INSERT alone; it covers the whole computation now, which is
        # where it belonged — a fetch that fails strands the run just as badly.)
        db.table("payroll_runs").delete().eq("id", run_id).eq("firm_id", current_user["firm_id"]).execute()
        raise

    run["totals"] = computed["totals"]
    run["headcount"] = computed["headcount"]
    timeline_service.log(
        client_id, "work", "Payroll Run Created",
        f"Draft payroll run for {month} created with {computed['headcount']} employees",
        "info", firm_id=current_user.get("firm_id", ""),
        entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"),
    )
    # Returned WITH the run rather than logged: an omitted statutory deduction
    # that only appears in a log is an omitted statutory deduction.
    return {**run,
                               "statutory_gaps": computed["statutory_gaps"],
                               "attendance_gaps": computed["attendance_gaps"]}


def _assert_run_is_unreleased(db, run_id: str, firm_id: str, verb: str) -> dict:
    """The run row, or a 409 naming what has already happened to it (PAY-21).

    A finalised run has posted a journal, registered its §192 TDS and recorded
    its loan recoveries; a paid one has also disbursed. Rebuilding or deleting
    either would leave the ledger describing slips that no longer exist, so both
    are refused and `POST /runs/{run_id}/reverse` is named instead — that path
    exists, posts the reversal and puts the loans back.
    """
    rows = (db.table("payroll_runs").select("id, client_id, month, status")
            .eq("id", run_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Payroll run not found")
    run = rows[0]
    status = str(run.get("status") or "")
    if status not in _PAYROLL_UNRELEASED:
        raise HTTPException(
            status_code=409,
            detail=(f"This run is {status}, so it cannot be {verb}. A finalised run has "
                    "posted its journal and registered the tax deducted from its salaries; reverse it first "
                    "(the reversal posts the contra entry and puts any loan recovery "
                    "back), then recompute or delete the reopened run."))
    return run


def recompute_run(*, run_id: str, current_user: dict):
    """Rebuild every slip in a draft run from the master data as it stands now.

    WHAT THIS EXISTS FOR (PAY-21). A run computed before the attendance was
    entered, or before a salary revision was recorded, or while an employee was
    still missing from the roster, could not be fixed at all: creating the month
    again 409s on migration 237's unique index, there was no delete, and
    reversing a finalised run reopened it at `review` with the SAME slips — so
    re-finalising posted the identical wrong figures. The only escape was a
    direct edit against the database.

    IT IS THE CREATE PATH, NOT A SECOND ONE. `_compute_and_store_slips` is the
    same function `create_run` calls, so a recomputed month cannot differ from a
    month created today on the same inputs.

    NOTHING IS UNWOUND, BECAUSE A DRAFT DID NOTHING. No journal was posted, no
    TDS was registered and no loan recovery was recorded — all three happen at
    FINALISE. The slips are deleted and rebuilt; the run row, its id and its
    month stay, so anything already pointing at the run still does.

    # CA REVIEW REQUIRED — the rebuilt figures are a draft, exactly as the
    # first computation was.
    """
    db = _db()

    payroll_scope._assert_run_scope(db, current_user, run_id)
    firm_id = current_user["firm_id"]
    run = _assert_run_is_unreleased(db, run_id, firm_id, "recomputed")
    client_id, month = run["client_id"], run["month"]

    # The status read above told this request what it saw, not what is true by now (POST-A-254). Hold it with one
    # conditional UPDATE that only a run still in the status we saw satisfies, BEFORE the slips are deleted: a release
    # that landed in between would otherwise lose its slips to this request. A release can still land after this and
    # before the totals are written; that is caught there and said.
    if not (db.table("payroll_runs").update({"status": run["status"]})
            .eq("id", run_id).eq("firm_id", firm_id).eq("status", run["status"]).execute().data):
        raise HTTPException(
            status_code=409,
            detail="This payroll run changed while it was being recomputed, so nothing was rebuilt. Reload and try "
                   "again.")

    # The slips go first and the run keeps its header. If the computation below
    # fails the run is left with none, which is recoverable by recomputing
    # again — deliberately NOT the create path's compensating delete, which
    # would destroy a row the CA has been working on because one round trip to
    # Mumbai failed.
    db.table("payroll_slips").delete().eq("run_id", run_id).execute()

    computed = _compute_and_store_slips(db, firm_id, client_id, month, run_id)

    from services.audit_service import log_event
    log_event(firm_id, "payroll_run", run_id, "update",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              metadata={"what": "recompute", "month": month,
                        "headcount": computed["headcount"]})
    timeline_service.log(
        client_id, "work", "Payroll Run Recomputed",
        f"Payroll run for {month} rebuilt from current master data "
        f"({computed['headcount']} employees)",
        "info", firm_id=firm_id,
        entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return {**run, "totals": computed["totals"],
                               "headcount": computed["headcount"],
                               "statutory_gaps": computed["statutory_gaps"],
                               "attendance_gaps": computed["attendance_gaps"]}


def delete_run(*, run_id: str, current_user: dict):
    """Throw away a draft run — the month becomes creatable again (PAY-21).

    The other half of recompute, and it is not the same thing: recompute keeps
    the month and rebuilds it, while this is for a run that should not exist at
    all — created against the wrong client, or for a month the engagement had
    not started. Without it, migration 237's unique index makes that month
    permanently uncreatable.

    THE CHILDREN CASCADE. `payroll_slips`, the release-override row (migration
    328) and any loan-recovery rows (367) are `ON DELETE CASCADE` on `run_id`,
    and the ECR and remittance tables are `ON DELETE SET NULL` — so nothing is
    orphaned and nothing that survives points at a run that is gone. A draft has
    none of the last three anyway; they are named because the guarantee is the
    schema's, not this function's.

    Refused on anything released, for the reason `_assert_run_is_unreleased`
    gives.
    """
    db = _db()

    payroll_scope._assert_run_scope(db, current_user, run_id)
    firm_id = current_user["firm_id"]
    run = _assert_run_is_unreleased(db, run_id, firm_id, "deleted")
    client_id, month = run["client_id"], run["month"]

    # WHAT IT WAS, read BEFORE the row goes (the slips cascade with it). A delete that logs only an id
    # leaves an audit trail nobody can read afterwards — the same reason a
    # journal deletion writes the whole entry and its lines (migration 275).
    slips = (db.table("payroll_slips").select("employee_id, gross_paise, net_paise")
             .eq("run_id", run_id).execute().data) or []

    # CONDITIONAL ON STILL BEING A DRAFT (POST-A-254). The status was read by `_assert_run_is_unreleased` and a release
    # can land before this DELETE; an unconditional delete would then remove a finalized run whose journal is posted,
    # and the cascade takes its slips and its transition log with it. Only a delete that removed a row is logged, so the
    # edit log never says a run was deleted when it was not.
    removed = (db.table("payroll_runs").delete().eq("id", run_id).eq("firm_id", firm_id)
               .in_("status", list(_PAYROLL_UNRELEASED)).execute())
    if not removed.data:
        raise HTTPException(
            status_code=409,
            detail="This payroll run was released while it was being deleted, so it was not deleted. A released run "
                   "has posted its journal: reverse it first, then delete the reopened run.")
    from services.audit_service import log_event
    log_event(firm_id, "payroll_run", run_id, "delete",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              old_data={"month": month, "client_id": client_id,
                        "status": run.get("status"),
                        "slip_count": len(slips),
                        "total_gross_paise": sum(int(x.get("gross_paise") or 0) for x in slips),
                        "total_net_paise": sum(int(x.get("net_paise") or 0) for x in slips)})

    timeline_service.log(
        client_id, "work", "Payroll Run Deleted",
        f"Draft payroll run for {month} deleted ({len(slips)} slips)",
        "warning", firm_id=firm_id,
        entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return {"id": run_id, "month": month, "deleted": True,
                               "slip_count": len(slips)}


def _parse_timestamp(value) -> Optional[datetime]:
    """A PostgREST timestamptz string as an aware `datetime`, or None.

    apex-payroll-yearend-04 (code half). Comparing two ISO strings lexically
    (as services/reconciliation_service.py does elsewhere) is only safe when
    both carry the same fractional-second precision, which `entered_at` and
    `created_at` do not promise to — so these are parsed rather than compared
    as text. `str(...)` first because a bare `datetime` can already reach here
    from a row that never went through PostgREST.
    """
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        # Not a timestamp. A timestamptz column always reads back as ISO text, so a stored instant never lands here: this is an absent value or a
        # hand-built one, and None says there is no instant.
        return None


def _stamp_attendance_staleness(db, run: dict, slips: list[dict]) -> None:
    """Marks each slip `attendance_changed_since_compute` (apex-payroll-
    yearend-04, the code half of FA-04's naming — a payroll month, not a
    depreciation one). A slip's earnings were computed off `attendance` as it
    stood at the moment the run was (re)computed; a CA correcting an
    employee's days afterwards leaves that slip silently wrong, with nothing
    on the Register tab to say so until somebody notices the figures do not
    match what was entered.

    ONLY ASKED PRE-FINALISATION. `_PAYROLL_UNRELEASED` (draft, review) is the
    only state `POST .../recompute` accepts — PAY-04/PAY-21, migration 251 —
    so the flag would name a staleness a finalised or paid run has no action
    for. Every slip on a released run reads False.

    `attendance.entered_at` is the fact of when a row was entered or last
    amended (migration 326); a row written before that migration carries no
    author or entered_at and falls back to `created_at`, the row's own
    insertion time. Compared against the SLIP's own `created_at` — fresh on
    every compute and recompute, since `_compute_and_store_slips` deletes and
    re-inserts every slip — rather than `payroll_runs.generated_at`, which
    nothing in this router ever updates on a recompute and so is stale from
    the moment a draft is rebuilt even once.
    """
    for s in slips:
        s["attendance_changed_since_compute"] = False
    if run.get("status") not in _PAYROLL_UNRELEASED:
        return

    month_str = str(run.get("month") or "")
    try:
        year, month = int(month_str[:4]), int(month_str[5:7])
    except (ValueError, IndexError):
        # The run's month cannot be read: every slip keeps the False set above (no staleness is claimed).
        return

    emp_ids = [s.get("employee_id") for s in slips if s.get("employee_id")]
    if not emp_ids:
        return

    rows = (db.table("attendance").select("employee_id, entered_at, created_at")
            .eq("year", year).eq("month", month)
            .in_("employee_id", emp_ids).execute().data) or []
    touched_at: dict[str, datetime] = {}
    for r in rows:
        eid = r.get("employee_id")
        stamp = _parse_timestamp(r.get("entered_at")) or _parse_timestamp(r.get("created_at"))
        if eid and stamp:
            touched_at[eid] = stamp

    for s in slips:
        eid = s.get("employee_id")
        slip_created = _parse_timestamp(s.get("created_at"))
        attendance_stamp = touched_at.get(eid) if eid else None
        s["attendance_changed_since_compute"] = bool(
            slip_created and attendance_stamp and attendance_stamp > slip_created)
