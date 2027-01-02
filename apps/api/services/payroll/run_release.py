"""A payroll run released, paid and reversed. Each is claimed by one conditional write first, so two requests cannot both act."""

from fastapi import BackgroundTasks, HTTPException
from typing import Optional
from datetime import datetime, timezone, date, timedelta
import logging
from domain.day_text import day_text
from models.common import api_response
from models.payroll import PayrollDisburseIn, ReleaseIn
from core.ist_clock import ist_today, month_end_date
from services.timeline_service import timeline_service
from services import employer_nps_service, lwf_service, pay_head_service, payslip_email_service, personal_data_access, voluntary_pf_service
from domain.payroll import employer_nps
from services import greater_chennai_tax_service, yearly_professional_tax_service
from domain.payroll import lwf as lwf_domain
from domain.payroll import identity as identity_domain
from domain.payroll import firm_rates, work_state
from domain.payroll import contribution_rate
from core import db_provider
from domain.payroll import other_employer as other_employer_domain
from domain.income_tax.statutory_rates import current_fy
from domain.money_sentence import rupee_text
from models.payroll_requests import ReverseRunIn
from services.payroll import (
    attendance_sheet, client_payroll, contributions, pay_revisions, payroll_scope, pt_schedule, slip_gaps, slip_inputs, staff_loans,
)

_logger = logging.getLogger("caflow.payroll")
_db = db_provider.service_db


# ── The defensible release ───────────────────────────────────────────────────
# Migration 328. create_run returns two lists of things it could not establish —
# statutory_gaps and attendance_gaps — and both were advice. Nothing stopped a
# run being FINALISED with them outstanding, and finalising posts a real,
# immutable general-ledger journal: the warnings stopped being advice at exactly
# the moment nothing was enforcing them.

#: Matches the CHECK in migration 328. A floor under "ok", "-" and ".", which is
#: what a required free-text field collects when nothing asks for more.
_OVERRIDE_REASON_MIN = 20


def _release_gaps(db, firm_id: str, run: dict) -> list[str]:
    """What this run still cannot establish, RECOMPUTED now.

    Not read from the draft. A CA who records the missing state slabs
    (migration 327) or enters the missing attendance (326) between drafting and
    finalising has genuinely closed the gap, and a stored list would still be
    refusing — which teaches people that the block is noise.

    Reads the same things create_run does, once each for the whole run: the
    roster, the firm's PT slabs, the client's PT registrations and the slips.
    """
    client_id = run.get("client_id")
    month = str(run.get("month") or "")

    emps = (db.table("payroll_employees")
            .select("id, name, joining_date, pt_applicable, pt_state, pt_local_body, pt_half_yearly_income_paise, pt_half_yearly_income_fy, "
                    "pf_applicable, eps_eligible, date_of_birth, eps_deferred_to_60, "
                    "esi_applicable, esi_disability_relief_from, person_with_disability, lwf_left_out_as")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("status", "active").execute().data) or []

    firm_pt_slabs = pt_schedule._read_firm_pt_slabs(db, firm_id)
    try:
        on = date.fromisoformat(month_end_date(month))
    except (ValueError, AttributeError):
        # An unparseable month cannot be dated, so no firm slab can be judged in
        # force. Falling back to today reports MORE gaps, not fewer, which is
        # the safe direction: the other one releases silently.
        on = ist_today()
    covered = pt_schedule._states_the_firm_covers(firm_pt_slabs, on)

    gaps: list[str] = []
    gaps.extend(firm_rates.slabs_recorded_against_a_modelled_state(
        firm_pt_slabs, pt_schedule._PT_MODELLED_STATES))
    gaps.extend(firm_rates.slabs_of_a_tax_that_ended(firm_pt_slabs, on))
    # The FY of the payroll period, not today's — the same date the run was
    # computed against, so the gap a CA saw on the draft is the gap asked again.
    gaps.extend(slip_gaps._withholding_rate_gap(current_fy(on)))
    gaps.extend(slip_gaps._contribution_rate_gap(current_fy(on)))
    gaps.extend(contributions._pension_age_gaps(emps, month))
    gaps.extend(contributions._esi_disability_gaps(emps, month))
    gaps.extend(identity_domain.pt_registration_gaps(
        pt_schedule._states_pt_is_deducted_in(emps, covered), client_payroll._read_statutory_identity(db, firm_id, client_id)[1]))
    fund = lwf_service.registrations(db, firm_id, client_id)
    for emp in emps:
        gaps.extend(slip_gaps._statutory_gaps(emp, covered, on, fund=fund.acts))
    gaps.extend(work_state.gaps(emps))

    # Attendance is read off the SLIPS, not off public.attendance: the slip
    # records what was true when it was computed (migration 324), and an
    # attendance row added afterwards did not go into the figures being
    # released. NULL predates migration 324 and is genuinely unknown, so it is
    # reported rather than assumed in either direction.
    slips = (db.table("payroll_slips").select("employee_id, gross_paise, perquisites_in_tds_estimate_paise, "
                                              "pf_employee_paise, pf_voluntary_paise, pf_on_actual_wages, one_time_pf_wages_paise, "
                                              "pt_paise, tds_paise, loan_recovery_paise, working_days, lop_days, net_paise, lwf_employee_paise, lwf_employer_paise, "
                                              "attendance_entered, esi_employee_paise, pf_wages_paise, "
                                              "pf_wages_rule_applied, one_time_esi_wages_paise, "
                                              "pf_wages_employer_pf_counted, pf_wages_other_reading_paise, "
                                              "tds_with_other_employer_paise, tds_on_own_salary_alone_paise, "
                                              "own_heads, own_deductions_paise, esi_wages_paise, one_time_earnings_paise, one_time_lines, "
                                              "basic_paise, da_paise, pf_employer_paise, nps_employer_paise")
             .eq("run_id", run.get("id")).execute().data) or []
    by_id = {str(e["id"]): e for e in emps}
    client_pf = contributions._client_pf(db, firm_id, client_id)
    gaps.extend(pt_schedule._built_in_pt_gaps(slips, by_id, on))
    gaps.extend(greater_chennai_tax_service.gaps(greater_chennai_tax_service.positions(
        db, firm_id=firm_id, client_id=client_id, month=month, employees=emps), emps, slips, month))
    gaps.extend(yearly_professional_tax_service.gaps(yearly_professional_tax_service.so_far(
        db, firm_id=firm_id, client_id=client_id, month=month, employees=emps), emps, slips, payroll_scope._fy_for_month(month), month))
    gaps.extend(lwf_domain.gaps(emps, year=on.year, month=on.month, registrations=fund))
    gaps.extend(lwf_domain.stored_gaps(slips, by_id, year=on.year, month=on.month, registrations=fund))
    gaps.extend(slip_gaps._wage_ceiling_gap(slips, by_id, month))
    gaps.extend(contributions._half_test_gap(slips, {i: e.get("name") for i, e in by_id.items()}, client_pf.employer_pf_counted))
    gaps.extend(contribution_rate.gaps(slips, month, payroll_scope._fy_for_month(month) or "", client_pf.reduced))
    # Salary reported from another employer, read NOW and not through the draft's forgiving reader: a read that does not come
    # back raises, because the release door does not let a run through on a read it could not make.
    run_fy = current_fy(on)
    gaps.extend(slip_inputs._other_employer_gaps(
        slips, {i: e.get("name") for i, e in by_id.items()}, month, run_fy,
        other_employer_domain.reported_for(slip_inputs._other_employer_records(db, firm_id, client_id, run_fy), month)))
    gaps.extend(contributions._voluntary_pf_gaps(slips, by_id, month, run_fy, voluntary_pf_service.in_force_for(db, firm_id, client_id, month),
                                   client_pf.reduced))
    held_now = pay_head_service.held_for(db, firm_id, client_id, month)
    pay_now = pay_revisions._salary_in_force(db, firm_id, client_id, month, strict=True) if held_now else {}
    gaps.extend(slip_gaps._own_head_gaps(slips, {i: pay_revisions._pay_in_force(e, pay_now) for i, e in by_id.items()}, month, held_now))
    gaps.extend(slip_gaps._claim_gaps(slips, by_id, month, attendance_sheet._claim_rows_for(db, firm_id, client_id, month)))
    with_nps = {str(e["id"]): e for e in employer_nps_service.put_nps_on_all(db, firm_id, client_id, month, emps)}
    for slip in slips:
        gaps.extend(employer_nps.changed_since(slip, with_nps.get(str(slip.get("employee_id"))) or {}, month=month,
                                               who=(by_id.get(str(slip.get("employee_id"))) or {}).get("name") or "An employee"))
    gaps.extend(slip_gaps._employer_nps_gaps(slips, with_nps, month, run_fy, slip_inputs._declarations_for_run(db, firm_id, client_id, run_fy)))
    contributed_earlier = {str(i) for i in contributions._members_contributing_earlier_this_period(db, firm_id, client_id, month)}
    for slip in slips:
        entered = slip.get("attendance_entered")
        emp = by_id.get(str(slip.get("employee_id")))
        who = (emp or {}).get("name") or slip.get("employee_id") or "employee"
        earlier = str(slip.get("employee_id")) in contributed_earlier
        gaps.extend(contributions._esi_one_off_gap(emp or {"name": who}, slip, earlier, current_fy(on)))
        gaps.extend(contributions._esi_higher_limit_gap(emp or {"name": who}, slip, earlier, current_fy(on), on.month))
        if entered is False:
            gaps.extend(slip_gaps._attendance_gap(emp or {"name": who}, False))
        elif entered is None:
            gaps.append(
                f"{who}: this slip predates the attendance record-keeping, so "
                f"whether anybody entered attendance for it cannot be "
                f"established. Recompute the run to find out — it rebuilds "
                f"every slip from the master data as it stands now.")
    return gaps


#: How long a disbursement claim holds the run before another request may take it over. A claim is released the moment the
#: posting fails or the run is marked paid, so this only matters when the process died between the claim and either of
#: them; it is longer than any posting takes and short enough that a Partner is not locked out of paying salaries.
_DISBURSEMENT_LEASE = timedelta(minutes=15)


def _claim_the_run_for_disbursement(db, firm_id: str, run_id: str) -> Optional[str]:
    """Take the lease on a finalized run. Returns the claim's own timestamp if THIS call changed a row, else None.

    Two attempts, each one atomic UPDATE: first the run nobody holds, then the run whose claim has lapsed. A second
    request that arrives while the first holds a live claim changes no row in either, which is the whole point. (One
    `or_()` filter would do it in a single call, but the column names would then sit in a string built at run time, where
    the columns-exist guard cannot read them.) The timestamp is returned because it is the claim's identity: the write
    that marks the run paid and the release are conditional on it, so a request whose lease lapsed and was taken over
    cannot finish, or release, the new holder's claim."""
    now_utc = datetime.now(timezone.utc)
    stamp = now_utc.isoformat()
    lapsed = (now_utc - _DISBURSEMENT_LEASE).isoformat()

    def attempt():
        return (db.table("payroll_runs").update({"disbursement_claimed_at": stamp})
                .eq("id", run_id).eq("firm_id", firm_id).eq("status", "finalized"))

    if attempt().is_("disbursement_claimed_at", "null").execute().data:
        return stamp
    if attempt().lt("disbursement_claimed_at", lapsed).execute().data:
        return stamp
    return None


#: How long a reversal claim holds the run. Released the moment the reversal finishes or fails; this only matters when the
#: process died in the middle of it.
_REVERSAL_LEASE = timedelta(minutes=15)


def _claim_the_run_for_reversal(db, firm_id: str, run_id: str) -> Optional[str]:
    """Take the reversal lease on a released run (POST-A-254). Returns the claim's timestamp if THIS call changed a row.

    The same shape as `_claim_the_run_for_disbursement`, for the same reason: `reverse_entry` hands a second request the
    first one's reversal entry instead of refusing it, so two overlapping reversals both get past it and both go on to
    put the loans back. One conditional UPDATE per attempt (the run nobody holds, then the run whose claim lapsed), and
    only the request whose UPDATE changed a row reverses anything."""
    now_utc = datetime.now(timezone.utc)
    stamp = now_utc.isoformat()
    lapsed = (now_utc - _REVERSAL_LEASE).isoformat()

    def attempt():
        return (db.table("payroll_runs").update({"reversal_claimed_at": stamp})
                .eq("id", run_id).eq("firm_id", firm_id).in_("status", ["finalized", "paid"]))

    if attempt().is_("reversal_claimed_at", "null").execute().data:
        return stamp
    if attempt().lt("reversal_claimed_at", lapsed).execute().data:
        return stamp
    return None


def _release_reversal_claim(db, firm_id: str, run_id: str, stamp: str) -> None:
    """Give the run back after a reversal that did not finish, if the claim is still THIS request's. Never raises."""
    try:
        (db.table("payroll_runs").update({"reversal_claimed_at": None})
           .eq("id", run_id).eq("firm_id", firm_id).eq("reversal_claimed_at", stamp).execute())
    except Exception:                                                       # noqa: BLE001
        _logger.exception("could not release the reversal claim on payroll run %s", run_id)


def _release_disbursement_claim(db, firm_id: str, run_id: str, stamp: str) -> None:
    """Give the run back after a posting that did not happen, if the claim is still THIS request's.
    Never raises: the lease expires on its own."""
    try:
        (db.table("payroll_runs").update({"disbursement_claimed_at": None})
           .eq("id", run_id).eq("firm_id", firm_id).eq("disbursement_claimed_at", stamp).execute())
    except Exception:                                                       # noqa: BLE001
        _logger.exception("could not release the disbursement claim on payroll run %s", run_id)


def _a_disbursement_entry_dated_otherwise(db, run: dict, payment_date: str) -> Optional[str]:
    """The date of a live disbursement entry already in the books for this run's month, if it is not `payment_date`.

    The journal kernel dedupes on (client, reference, ENTRY DATE), so a retry after a crash or a timeout that carries a
    different payment date than the first attempt is not seen as a repeat and would credit the bank a second time. An
    entry on the SAME date needs no check: the kernel hands that one back and the run is marked paid with it."""
    rows = (db.table("journal_entries").select("id, entry_date")
            .eq("firm_id", run["firm_id"]).eq("client_id", run["client_id"])
            .eq("reference_no", f"PAY-DISB-{run['month']}")
            .neq("is_reversed", True).is_("deleted_at", "null").execute().data) or []
    for row in rows:
        existing = str(row.get("entry_date") or "")[:10]
        if existing and existing != payment_date:
            return existing
    return None


def _undo_orphaned_disbursement(db, run: dict, journal_id: str, current_user: dict, stamp: str) -> str:
    """Deal with a disbursement entry whose run could not be marked paid. Never raises. Returns what happened:

      * "kept"   the entry may be another request's payment and is left alone: the run records THIS entry as its
                 payment already, or another request now holds the lease (this request's lapsed and was taken over) and
                 the kernel may have handed it the same entry, so reversing it could undo the payment that request is
                 about to record;
      * "undone" the entry was reversed (a reversal posts, so it is dated the Indian business day);
      * "failed" it could not be reversed, or the run could not be read to decide. The entry may still be in the books,
                 so this is logged at ERROR with its id and the caller says so on the screen."""
    try:
        now = (db.table("payroll_runs").select("status, disbursement_journal_entry_id, disbursement_claimed_at")
               .eq("id", run["id"]).eq("firm_id", run["firm_id"]).maybe_single().execute().data)
        if now and now.get("disbursement_journal_entry_id") == journal_id:
            return "kept"
        if now and now.get("status") == "finalized" and now.get("disbursement_claimed_at") not in (None, stamp):
            return "kept"
        from services.phase2_journal_service import phase2_journal_service
        phase2_journal_service.reverse_entry(
            db, run["firm_id"], journal_id, ist_today().isoformat(),
            narration=f"Reversal of payroll disbursement for {run['month']}: the run was reopened while it was posted",
            created_by=current_user.get("id"))
        return "undone"
    except Exception:                                                       # noqa: BLE001
        _logger.error("payroll run %s could not be marked paid and entry %s could NOT be reversed; reverse it by hand",
                      run.get("id"), journal_id, exc_info=True)
        return "failed"


def _log_transition(db, firm_id: str, run: dict, to_status: str,
                    actor_id: Optional[str], gaps: Optional[list] = None,
                    override_reason: Optional[str] = None) -> None:
    """Append one row to the transition log, and never let that break the move.

    Written AFTER the transition it records, and swallowed rather than raised:
    a run that finalised and posted its journal HAS finalised, and reporting a
    500 at that point would invite a re-finalisation — the one thing the
    immutability guards exist to prevent.
    """
    try:
        db.table("payroll_run_transitions").insert({
            "firm_id": firm_id,
            "run_id": run.get("id"),
            "from_status": run.get("status"),
            "to_status": to_status,
            "gaps": gaps or [],
            "override_reason": (override_reason or "").strip() or None,
            "actor_id": actor_id,
        }).execute()
    except Exception:
        _logger.exception("payroll transition log failed for run=%s -> %s",
                          run.get("id"), to_status)


def _reason_for_releasing_with(gaps: list, override_reason: Optional[str]) -> str:
    """Return the reason to record, or raise the refusal that blocks the release.

    The gaps are NAMED in the refusal. A count would send the CA back to the
    draft screen to work out which; the sentences are the whole point of having
    collected them.
    """
    reason = (override_reason or "").strip()
    if not gaps:
        return reason
    if not reason:
        raise HTTPException(status_code=409, detail={
            "message": (
                f"This run has {len(gaps)} thing(s) it could not establish, and "
                f"finalising posts a journal that cannot be changed afterwards. "
                f"Resolve them, or record why you are releasing anyway."),
            "gaps": gaps,
        })
    if len(reason) < _OVERRIDE_REASON_MIN:
        raise HTTPException(status_code=422, detail=(
            f"Say why in at least {_OVERRIDE_REASON_MIN} characters. This reason "
            f"goes on the release log beside the {len(gaps)} outstanding item(s) "
            f"and is what a reviewer reads months later."))
    return reason


def finalize_run(*, run_id: str, current_user: dict, data: Optional[ReleaseIn] = None, background: Optional[BackgroundTasks] = None):
    """
    Finalize payroll run — Partner only. Immutable after this point.
    Creates journal entry per Product Bible immutability rules:

    Dr  Salaries Expense        (gross wages — IT Act s.17(1))
    Dr  Contribution to Provident and Other Funds
                                (employer PF + EDLI + admin charge + employer ESI)
      Cr  Net Salary Payable    (total net pay)
      Cr  PF Payable            (employee + employer PF, EDLI, admin charge)
      Cr  ESI Payable           (employee + employer ESI)
      Cr  PT Payable
      Cr  TDS Payable - Salary  (feeds 24Q)

    TWO debits since PAY-25 — Schedule III Part II presents Employee Benefits
    Expense split, and one combined line made "contribution to provident and
    other funds" nil on every payroll client's note.

    IT Act §192 TDS recorded for 24Q return. The run is marked finalized ONLY if
    the journal actually posts, so a posting failure leaves the run re-runnable
    rather than immutably finalized with no GL entry.

    BLOCKED BY AN UNRESOLVED GAP (migration 328). Statutory and attendance gaps
    were shown on the draft and enforced nowhere, so they stopped being advice
    at exactly the moment the figures became immutable. They are RECOMPUTED
    here — a CA who has since recorded the state slabs or entered the
    attendance has genuinely closed the gap — and a release with any
    outstanding needs a Partner's typed reason, which goes on the transition
    log beside them.
    """
    payroll_scope._assert_run_scope(_db(), current_user, run_id)
    db = _db()

    # F1/F4 fix: scope by firm_id -- an unscoped lookup let any Partner finalize
    # (and post a real, immutable GL journal for) another firm's payroll run by
    # guessing its run_id. maybe_single() (not single()) so a run belonging to
    # a different firm is indistinguishable from a nonexistent one -- both
    # cleanly 404 instead of the query raising.
    run = (db.table("payroll_runs").select("*").eq("id", run_id)
           .eq("firm_id", current_user["firm_id"]).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    # A "paid" run must be just as terminal as a "finalized" one here: it has
    # already had its accrual journal posted (that's how it reached "paid" in
    # the first place), so re-finalizing it would post a SECOND accrual
    # journal for the same month. journal_for_payroll's idempotency dedup
    # keyed on (client, reference_no=PAY-{month}, entry_date) with the entry
    # dated the month's last day, so a repeat is caught by the kernel today;
    # this guard stays as the cheap first refusal and the backstop if that
    # dating ever changes.
    if run["status"] in ("finalized", "paid"):
        raise HTTPException(status_code=409, detail=f"Run already {run['status']}")

    client_id = run["client_id"]
    firm_id   = run["firm_id"]

    # Nothing to post (no active employees / all-zero run) — refuse gracefully
    # instead of building an empty journal that the kernel rejects (would 500).
    if int(run.get("total_gross_paise") or 0) <= 0:
        raise HTTPException(status_code=400, detail="Cannot finalize an empty payroll run (no computed salary).")

    # A MONTH INSIDE AN OPENING POSITION (POST-A-082). The position already counts this month's pay and tax, so releasing a
    # slip for it here counts them twice in every later month's §192(3) spread, the projection and a settlement. The PUT that
    # records a position refuses the same overlap the other way round (a released month before its first month).
    clash = slip_inputs._employees_whose_opening_position_covers(db, firm_id, client_id, str(run.get("month") or ""), run_id)
    if clash:
        raise HTTPException(status_code=409, detail=(
            f"{', '.join(clash)}: {run.get('month')} is before the first month of their opening position, so its pay and tax "
            f"are already counted in that position; releasing this run would count them twice. Move the position's first "
            f"month back to {run.get('month')} (and take this month out of its figures), or remove the position."))

    # BEFORE the journal, because a refusal after posting would be a run that is
    # not finalized carrying an entry that says it is.
    gaps = _release_gaps(db, firm_id, run)
    reason = _reason_for_releasing_with(gaps, (data.override_reason if data else None))

    # Post the payroll journal FIRST; only mark the run finalized if it posted.
    from services.phase2_journal_service import Phase2JournalService
    journal_svc = Phase2JournalService()
    journal_id = journal_svc.journal_for_payroll(run, firm_id, client_id, created_by=current_user.get("id"))
    if not journal_id:
        # As of task #103, journal_for_payroll re-raises unexpected posting
        # failures instead of swallowing them into a None return — so a
        # falsy journal_id here is not expected any more. Kept
        # as a defensive guard: do NOT mark the run finalized — leaving it
        # re-runnable so the Partner can retry once the cause is cleared (a retry is
        # safe: the kernel dedupes on reference_no=PAY-{month}). Prevents an
        # immutable "finalized" run with no GL entry reported as success.
        raise HTTPException(status_code=500, detail="Payroll journal could not be posted. The run was not finalized; please retry.")

    # THE CLAIM (POST-A-239). Everything above is a read, or a posting that cannot be doubled: the accrual journal is
    # dated the payroll month's last day and keyed on PAY-{month}, so two requests that both reach it get the same entry
    # back. What cannot be doubled safely is what follows, the write-down of the loans, which reads each balance and
    # writes a new one. So the run is moved to finalized by ONE conditional UPDATE that only a run not yet released
    # satisfies, and only the request whose UPDATE changed a row goes on to touch the loans. The status read at the top
    # told this request what it saw, not what is true by now: a second Partner's click, a retry after a timeout and a
    # double-submitted form all arrive here with the same `draft` in their hands. Claimed before the write-down, which
    # is how that function already treats failure: it never raises and a missed write-down leaves the balance too high,
    # visible on the next payslip, so a run that is finalized with the write-down missed is a state it already named.
    owed_stamp = datetime.now(timezone.utc).isoformat()
    claimed = (db.table("payroll_runs").update({
        "status":          "finalized",
        "finalized_at":    datetime.now(timezone.utc).isoformat(),
        "journal_entry_id": journal_id,
        # THE WRITE-DOWN IS OWED FROM THE MOMENT THE RUN IS CLAIMED (POST-A-253, migration 508), in the same UPDATE, and
        # is cleared only when `_apply_loan_recoveries` reports it completed. A process that dies between the claim and
        # the write-down, or a write-down that fails part-way, leaves this set: the screen offers to finish it, and a
        # reversal does not guess at what was taken.
        "loan_writedown_owed_at": owed_stamp,
        # A lease left on a run that was reopened while a payment was in flight (reverse_run clears it too; this is the
        # second hand on the same switch) must not block the payment of the run released here.
        "disbursement_claimed_at": None,
    }).eq("id", run_id).eq("firm_id", firm_id)
      .not_.in_("status", ["finalized", "paid"]).execute())
    if not claimed.data:
        raise HTTPException(status_code=409, detail="Run already finalized or paid by another request")

    # The recovery is real now that the run has released: write the balances down. Once, by the request that won.
    # An int means it completed (the number of loans touched, possibly none), and only then is the debt on the run
    # cleared; None means it did not, and the run keeps saying so.
    writedown = staff_loans._apply_loan_recoveries(db, firm_id, client_id, run_id, current_user.get("id"))
    if writedown is not None:
        staff_loans._clear_loan_writedown_owed(db, firm_id, run_id, owed_stamp)

    # The claim made the run `finalized` before this write-down, so a reversal can land in between: it passes its status
    # check, reverses the journals and reopens the run, and finds no recovery rows to put back because none exist yet.
    # Read the run again. If it is no longer the release this request made, the write-down just applied belongs to a
    # run that is back in review: put it back from the rows it has now recorded, and say so instead of reporting a
    # release (and logging a transition) that was undone before it finished.
    still = (db.table("payroll_runs").select("status, journal_entry_id").eq("id", run_id)
             .eq("firm_id", firm_id).maybe_single().execute().data)
    if not still or still.get("status") != "finalized" or still.get("journal_entry_id") != journal_id:
        staff_loans._undo_loan_recoveries(db, firm_id, client_id, run_id, current_user.get("id"))
        raise HTTPException(
            status_code=409,
            detail="This payroll run was reversed while it was being released, so it was not released and the loan "
                   "balances were left as they were. Correct it and finalize it again.")

    _log_transition(db, firm_id, run, "finalized", current_user.get("id"),
                    gaps=gaps, override_reason=reason)

    timeline_service.log(client_id, "work", "Payroll Finalized",
        f"Payroll for {run['month']} finalized — {run.get('headcount', 0)} employees"
        + (f" with {len(gaps)} item(s) overridden" if gaps else ""),
        "warning" if gaps else "success", firm_id=firm_id, actor_id=current_user.get("auth_user_id"))

    # Each employee who uses the portal is told their payslip is ready (POST-B-158), once the answer has gone: the release does not
    # wait for a mail, and `announce_release` never raises.
    if background is not None:
        background.add_task(payslip_email_service.announce_release, firm_id, run_id)

    return {"id": run_id, "status": "finalized",
                               "journal_entry_id": journal_id,
                               "overridden_gaps": gaps,
                               "loan_writedown_owed": writedown is None}


def payslip_emails(*, run_id: str, current_user: dict):
    """How the emails that tell a released run's employees their payslips are ready stand, employee by employee (POST-B-158): emailed,
    not sent, not on the portal, or chose not to be told. No figure and no address is in the answer."""
    client_id = payroll_scope._assert_run_scope(_db(), current_user, run_id)
    view = payslip_email_service.standing(current_user["firm_id"], run_id)
    if view is None:
        raise HTTPException(status_code=404, detail="Run not found")
    personal_data_access.record(current_user, kind="payroll", what="who has been emailed about their payslip",
                                route="/api/payroll/runs/{run_id}/payslip-emails", client_id=client_id,
                                record_type="payroll_runs", record_id=run_id)
    return view


def send_payslip_emails(*, run_id: str, current_user: dict):
    """Email the employees of a released run who are to be told and have not been: the first send where the release could not make it,
    and the retry of what failed. Nobody gets a second email for one release (POST-B-158)."""
    client_id = payroll_scope._assert_run_scope(_db(), current_user, run_id)
    view = payslip_email_service.send(current_user["firm_id"], run_id)
    if view is None:
        raise HTTPException(status_code=404, detail="Run not found")
    personal_data_access.record(current_user, kind="payroll", what="who has been emailed about their payslip",
                                route="/api/payroll/runs/{run_id}/payslip-emails", client_id=client_id,
                                record_type="payroll_runs", record_id=run_id)
    return view


def disburse_run(*, run_id: str, data: PayrollDisburseIn, current_user: dict):
    """
    Mark a FINALIZED payroll run as PAID — Partner only.

    Posts the salary disbursement journal, clearing the Net Salary Payable
    liability raised at finalization against the bank the salaries were paid from:

        Dr  Net Salary Payable   (total net pay)
          Cr  Bank               (total net pay)

    The run is marked paid ONLY if the journal actually posts, so a posting
    failure leaves it re-runnable rather than 'paid' with no GL entry.
    """
    payroll_scope._assert_run_scope(_db(), current_user, run_id)
    db = _db()

    # Firm-scoped lookup (maybe_single: another firm's run 404s like a missing one).
    run = (db.table("payroll_runs").select("*").eq("id", run_id)
           .eq("firm_id", current_user["firm_id"]).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if run["status"] == "paid":
        raise HTTPException(status_code=409, detail="Payroll run already marked paid.")
    if run["status"] != "finalized":
        raise HTTPException(status_code=400, detail="Only a finalized payroll run can be disbursed. Finalize it first.")
    if int(run.get("total_net_paise") or 0) <= 0:
        raise HTTPException(status_code=400, detail="This payroll run has no net pay to disburse.")

    # Resolve the chosen bank account (same client + firm) and its linked GL account.
    bank = (db.table("bank_accounts").select("id, coa_account_id, bank_name, is_active")
            .eq("id", data.bank_account_id).eq("firm_id", current_user["firm_id"])
            .eq("client_id", run["client_id"]).maybe_single().execute().data)
    if not bank:
        raise HTTPException(status_code=404, detail="Bank account not found for this client.")
    if not bank.get("coa_account_id"):
        raise HTTPException(status_code=400,
                            detail=f"Link {bank.get('bank_name', 'this bank account')} to a ledger account before disbursing salaries from it.")

    # ist_today(), not the UTC date. A disbursement posts on the day the money
    # left, and that day is the Indian business day: between midnight and 05:30
    # IST the UTC date is still YESTERDAY, so a payment made at 2am on the 1st
    # posted into the previous month — and period_validation_service then
    # validated it against the wrong financial year. Same bug the accrual had.
    payment_date = data.payment_date or ist_today().isoformat()

    # THE CLAIM (POST-A-239). The status read above said `finalized` to every request that arrived before the first one
    # finished, and the disbursement journal is deduped on (client, PAY-DISB-{month}, ENTRY DATE): two requests with
    # different payment dates both post, and the bank is credited twice for one payroll. So the run is claimed before
    # anything is posted, by one conditional UPDATE that only a finalized run nobody holds satisfies, and only the
    # request that changed a row posts. The claim is a lease (`disbursement_claimed_at`, migration 504), because the
    # status cannot carry it: migration 498 allows `paid` only with the disbursement journal already on the row.
    stamp = _claim_the_run_for_disbursement(db, current_user["firm_id"], run_id)
    if stamp is None:
        raise HTTPException(
            status_code=409,
            detail="This payroll run cannot be paid now: another request is paying it, it has just been paid, or it "
                   "was reopened. A payment in progress that died holds the run for up to fifteen minutes. Reload to "
                   "see where it stands before paying it again.")

    from services.phase2_journal_service import Phase2JournalService
    journal_svc = Phase2JournalService()
    try:
        # A retry after a crash or a timeout may carry a different date than the attempt that did post; the kernel
        # would not see them as the same payment, so look for it first and say where it is.
        earlier = _a_disbursement_entry_dated_otherwise(db, run, payment_date)
        if earlier:
            raise HTTPException(
                status_code=409,
                detail=f"An entry for this payroll's payment, dated {day_text(earlier)}, is already in the books. Pay with that "
                       "date to record it against the run, or reverse that entry first. Nothing new was posted.")
        journal_id = journal_svc.journal_for_payroll_disbursement(
            run, bank["coa_account_id"], run["firm_id"], run["client_id"], payment_date,
            created_by=current_user.get("id"))
    except Exception:
        _release_disbursement_claim(db, run["firm_id"], run_id, stamp)
        raise
    if not journal_id:
        # Not expected (the service re-raises real posting failures);
        # defensive — do NOT mark paid without a GL entry.
        _release_disbursement_claim(db, run["firm_id"], run_id, stamp)
        raise HTTPException(status_code=500, detail="Salary disbursement journal could not be posted. The run was not marked paid; please retry.")

    paid = (db.table("payroll_runs").update({
        "status":                        "paid",
        "paid_at":                       datetime.now(timezone.utc).isoformat(),
        "disbursement_journal_entry_id": journal_id,
        "paid_from_account_id":          data.bank_account_id,
        "payment_reference":             (data.payment_reference or None),
        "disbursement_claimed_at":       None,
    }).eq("id", run_id).eq("firm_id", current_user["firm_id"]).eq("status", "finalized")
      .eq("disbursement_claimed_at", stamp).execute())
    if not paid.data:
        # The run is not where this request left it: it was reopened while the payment was posting (the claim keeps other
        # payers out, not a reversal), or this request's claim lapsed and another request took over. Decide what the
        # entry just posted is, and tell the Partner the truth about it.
        outcome = _undo_orphaned_disbursement(db, run, journal_id, current_user, stamp)
        _release_disbursement_claim(db, run["firm_id"], run_id, stamp)
        if outcome == "kept":
            raise HTTPException(
                status_code=409,
                detail="Another request is paying or has paid this payroll run while this one was recording it, and the "
                       "entry this one posted may be the same one, so it was left in place. Reload to see where the run "
                       "stands. Nothing further was posted.")
        if outcome == "undone":
            raise HTTPException(
                status_code=409,
                detail="This payroll run was reversed while the payment was being recorded, so it was not marked paid "
                       "and the entry that had just been posted was reversed. Nothing was paid out through the software.")
        raise HTTPException(
            status_code=409,
            detail="This payroll run was reversed while the payment was being recorded, so it was not marked paid. The "
                   f"entry that had just been posted (journal {journal_id}) could NOT be reversed automatically and is "
                   "still in the books: reverse it from the Journal screen before paying this run again.")

    _net = int(run.get("total_net_paise") or 0)  # integer paise → ₹ display, no float
    timeline_service.log(run["client_id"], "work", "Salary Disbursed",
        f"Payroll for {run['month']} paid from {bank.get('bank_name', 'bank')} "
        f"({rupee_text(_net)} net)", "success",
        firm_id=run["firm_id"], entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"))

    # Logged, not gap-checked. Disbursement pays out figures that were already
    # released at finalize, where the check belongs — re-refusing here would
    # strand money that has left the bank in a run the software will not admit
    # was paid.
    _log_transition(db, run["firm_id"], run, "paid", current_user.get("id"))
    _redate_the_salary_deposit(run, payment_date)

    return {"id": run_id, "status": "paid",
                              "disbursement_journal_entry_id": journal_id}


def _redate_the_salary_deposit(run: dict, paid_on: Optional[str]) -> None:
    """Date the wage month's salary TDS deposit on the calendar from the day the salary was paid, or back from the wage month when
    the payment is reversed (`paid_on` None). POST-A-466: tax on salary is deducted at payment (section 192(1); section 392(1) of the
    2025 Act), so the deposit is due from the PAYMENT month (Rule 30(2); rule 218(2)). NEVER FAILS THE PAYMENT OR THE REVERSAL:
    the money has moved either way, and a calendar left on the wage month's date shows the earliest date the law can set."""
    try:
        from services.compliance_obligation_service import redate_salary_deposit_obligation
        redate_salary_deposit_obligation(run["firm_id"], run["client_id"], str(run["month"])[:7],
                                         date.fromisoformat(paid_on[:10]) if paid_on else None)
    except Exception as exc:  # noqa: BLE001 - reported with the run named, never swallowed
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="payroll.redate_salary_deposit", firm_id=run.get("firm_id"),
                             client_id=run.get("client_id"), run_id=run.get("id"))


#: The shortest reason the Release tab's prompt accepts, and the shortest this door accepts when one is sent.
_REVERSAL_REASON_MIN = 10
_REVERSAL_REASON_MAX = 500


def _reversal_reason(body: Optional[ReverseRunIn]) -> Optional[str]:
    """The reason to record, or None when none was sent; a refusal when one was sent and is not a reason.

    A blank reason is no reason (an older client sending an empty string is not saying anything), a short one is
    refused with the screen's own sentence so the two cannot disagree about what "enough" is, and a very long one
    is refused rather than truncated, because a reason cut off mid-sentence is worse than none.
    """
    if body is None or body.reason is None:
        return None
    reason = body.reason.strip()
    if not reason:
        return None
    if len(reason) < _REVERSAL_REASON_MIN:
        raise HTTPException(
            status_code=422,
            detail=f"A reversal needs a reason of at least {_REVERSAL_REASON_MIN} characters.")
    if len(reason) > _REVERSAL_REASON_MAX:
        raise HTTPException(
            status_code=422,
            detail=f"Keep the reason to {_REVERSAL_REASON_MAX} characters or fewer.")
    return reason


def reverse_run(*, run_id: str, current_user: dict, body: Optional[ReverseRunIn] = None):
    """
    Reverse a finalized or paid payroll run — Partner only. Reverses the
    disbursement journal (if the run was paid) and the accrual journal, then
    reopens the run at 'review' so it can be corrected and re-finalized.

    THE REASON THE CA WRITES IS RECORDED (optional body `{"reason": "…"}`). It goes on the timeline event and on
    the audit log, with the AUTH id as actor. It is deliberately NOT written to `payroll_run_transitions`:
    `override_reason` means "this release went ahead over gaps", migration 328's CHECK ties it to a move INTO
    finalized or paid, and putting a reversal's reason there would make the log say the opposite of what it
    means. A column of its own would be a migration, and is not built here.

    Payroll needs its own reversal path because the generic
    POST /api/journal/{id}/reverse explicitly refuses to reverse a
    "Payment"-typed entry (it redirects the caller to
    /api/purchase-payments/{id}/reverse, which does not apply to payroll —
    there is no purchase_payments row for a salary disbursement, a dead
    end), and even for the accrual journal (entry_type="Journal", which that
    endpoint DOES allow) it has no awareness of payroll_runs: it never
    resets status/journal_entry_id, so the run stays stuck 'finalized'/'paid'
    with a journal_entry_id pointing at a now-reversed entry, and
    finalize_run's own guard then permanently blocks re-posting a corrected
    run for that month.
    """
    payroll_scope._assert_run_scope(_db(), current_user, run_id)
    reason = _reversal_reason(body)
    db = _db()

    firm_id = current_user["firm_id"]
    run = (db.table("payroll_runs").select("*").eq("id", run_id)
           .eq("firm_id", firm_id).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if run["status"] not in ("finalized", "paid"):
        raise HTTPException(status_code=400,
                            detail="Only a finalized or paid payroll run can be reversed.")

    from services.period_validation_service import period_validation_service
    # A reversal is a NEW posting dated when it happens — which is the Indian
    # business day, not the UTC one. Before 05:30 IST they are different days,
    # and on 1 April they are different FINANCIAL YEARS: a reversal made at 2am
    # IST on 1 April would post to 31 March, into a year a CA may have just
    # locked, and be validated against it below.
    reversal_date = ist_today().isoformat()
    # FY-lock: a reversal is a new posting — block it if its date is in a locked year.
    period_validation_service.validate_posting_date(firm_id, reversal_date)

    # THE CLAIM (POST-A-254). Everything from here puts something back, and `reverse_entry` hands a second request the
    # first one's reversal entry instead of refusing it, so two overlapping reversals both pass it and both go on to
    # restore the loans. One conditional UPDATE decides which request reverses; the other answers 409 and writes nothing.
    claim = _claim_the_run_for_reversal(db, firm_id, run_id)
    if claim is None:
        raise HTTPException(
            status_code=409,
            detail="This payroll run is already being reversed by another request. Wait for it to finish, then reload.")
    try:
        return _reverse_a_claimed_run(db, firm_id, run_id, run, claim, reason, reversal_date, current_user)
    except Exception:
        _release_reversal_claim(db, firm_id, run_id, claim)
        raise


def _reverse_a_claimed_run(db, firm_id: str, run_id: str, run: dict, claim: str, reason: Optional[str],
                           reversal_date: str, current_user: dict):
    """The body of `reverse_run`, run by the one request that holds the reversal claim."""
    from services.phase2_journal_service import phase2_journal_service

    # Undo in reverse order: disbursement (if any) depends on the accrual
    # having been posted first, so it must be reversed before the accrual.
    if run.get("disbursement_journal_entry_id"):
        phase2_journal_service.reverse_entry(
            db, firm_id, run["disbursement_journal_entry_id"], reversal_date,
            narration=f"Reversal of payroll disbursement for {run['month']}",
            created_by=current_user.get("id"),
        )
    if run.get("journal_entry_id"):
        phase2_journal_service.reverse_entry(
            db, firm_id, run["journal_entry_id"], reversal_date,
            narration=f"Reversal of payroll accrual for {run['month']}",
            created_by=current_user.get("id"),
        )

    # PUT THE LOAN BALANCES BACK (PAY-08). The journals above undo the money;
    # this undoes what the run did to each borrower's outstanding. Without it,
    # the ordinary correction cycle — finalise, reverse, correct, finalise —
    # wrote one recovery down twice, leaving the balance an instalment too low
    # and, where the first run closed the loan, stopping the final instalment
    # from ever being recovered.
    #
    # AFTER the journals and BEFORE the status reset: a failure here must not
    # leave a run still reading 'finalized' with its accrual reversed, and the
    # status reset is what makes the run re-finalisable — so the balances have
    # to be back before that becomes possible.
    loan_notes = staff_loans._undo_loan_recoveries(db, firm_id, run["client_id"], run_id,
                                       current_user.get("id"),
                                       writedown_owed=bool(run.get("loan_writedown_owed_at")))

    reopened = db.table("payroll_runs").update({
        "status":                        "review",
        "journal_entry_id":              None,
        "disbursement_journal_entry_id": None,
        "finalized_at":                  None,
        "paid_at":                       None,
        "paid_from_account_id":          None,
        "payment_reference":             None,
        # A payment that was in flight when the run was reversed must not leave its lease on the reopened run.
        "disbursement_claimed_at":       None,
        # The run is reopened: it owes no write-down (its release is undone) and nobody holds its reversal any more.
        "loan_writedown_owed_at":        None,
        "reversal_claimed_at":           None,
    }).eq("id", run_id).eq("firm_id", firm_id).eq("reversal_claimed_at", claim).execute()
    if not reopened.data:
        # This request's claim lapsed and another request took the run over (or it was reopened under us): that request
        # owns the reopen and the log entries. The journals above are the same entries it reversed (the kernel hands the
        # same one to both), so nothing is doubled, and nothing more is written here.
        raise HTTPException(
            status_code=409,
            detail="This payroll run's reversal was taken over by another request, so this one stopped. Reload to see "
                   "where the run stands.")

    # ONTO THE TRANSITION LOG, like every other status move (migration 328).
    # It was the only one that did not reach it — and it is the move a reviewer
    # would most want there, because it is the one that UNDOES a release. The
    # log said a run was finalised on the 3rd and paid on the 5th, and nothing
    # at all about the reversal on the 6th that took both back; a month later
    # the run reads as a draft that was never released.
    #
    # `run` still carries the pre-update status, so from_status records what was
    # actually reversed — finalized or paid — rather than the 'review' it has
    # just become.
    _log_transition(db, firm_id, run, "review", current_user.get("id"))
    if run.get("status") == "paid":
        # The payment is taken back, so the deposit goes back to the wage month's own date until the run is paid again.
        _redate_the_salary_deposit(run, None)

    timeline_service.log(run["client_id"], "work", "Payroll Reversed",
        f"Payroll for {run['month']} reversed and reopened for correction"
        + (f". Reason: {reason}" if reason else ""), "warning",
        firm_id=firm_id, entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"))

    # The reason the CA wrote, on the edit log as well as the timeline. `old_data` is the status the run was
    # reversed OUT of (the transition row above records it too), which is what a reader of this log asks.
    # Written only when a reason was sent: a reversal with none is exactly what it was before this body existed.
    if reason:
        from services.audit_service import log_event
        log_event(firm_id, "payroll_run", run_id, "status_change",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  old_data={"status": run["status"]}, new_data={"status": "review"},
                  metadata={"what": "reverse", "month": run["month"], "reason": reason})

    # `loan_notes` is non-empty only where the undo could not be exact — a run
    # finalised before migration 367, for an employee with more than one loan.
    # Returned rather than logged, because the person who must check the split
    # is the one who just pressed Reverse.
    return api_response(True, {"id": run_id, "status": "review",
                               "loan_notes": loan_notes})
