"""Loans to employees: the instalments a run recovers, the balances a release writes down, and what a reversal puts back."""

from fastapi import HTTPException
from typing import Optional
from datetime import datetime, timezone
import logging
from core.authz import assert_client_access
from core.ist_clock import ist_today, ist_fy_label
from services.timeline_service import timeline_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services import personal_data_access
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client
from domain.payroll import perquisites as perq_domain
from core import db_provider
from domain.money_sentence import rupee_whole_text
from models.payroll_requests import EmployeeLoanIn
from services.payroll import payroll_scope

_logger = logging.getLogger("caflow.payroll")
_db = db_provider.service_db


def _loan_instalments_for_run(db, firm_id: str, client_id: str) -> dict:
    """{employee_id: instalment to recover this month}, capped at what is owed.

    An instalment larger than the balance would over-recover, which is the
    employer taking money they are not owed. Closed loans are excluded by the
    query, not filtered afterwards, so a settled loan cannot come back.

    Empty on failure — recovering nothing is recoverable next month; recovering
    twice is not.
    """
    try:
        rows = (db.table("payroll_loans").select("*")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .is_("closed_on", "null").execute().data) or []
        out: dict = {}
        for r in rows:
            owed = int(r.get("outstanding_paise") or 0)
            due = min(int(r.get("monthly_instalment_paise") or 0), max(0, owed))
            if due > 0:
                emp = r.get("employee_id")
                out[emp] = out.get(emp, 0) + due
        return out
    except Exception:
        _logger.exception("could not read employee loans for %s", client_id)
        return {}


def _record_loan_movement(db, firm_id: str, client_id: str, loan: dict,
                          run_id: str, amount_paise: int, kind: str,
                          closed_the_loan: bool, created_by: str | None) -> bool:
    """One append-only row saying what a run did to one loan (migration 367).

    `amount_paise` is given UNSIGNED and signed here from `kind`, so no caller
    has to remember the convention the CHECK enforces: positive recovers,
    negative gives back.

    Never raises. This is the history, not the balance — the balance has
    already been written by the caller, and refusing to finalise a correct
    payroll because a history row would not insert is the worse failure. A
    missing row degrades a later reversal to the fallback path, which SAYS it
    is falling back.

    Returns whether the row is on record (POST-A-253): the apply path needs to
    know, because a balance written down with no row behind it is the state a
    later reversal cannot see, and a rerun cannot tell from a loan that was
    never touched.
    """
    if amount_paise <= 0:
        return True
    try:
        db.table("payroll_loan_recoveries").insert({
            "firm_id": firm_id,
            "client_id": client_id,
            "loan_id": loan["id"],
            "run_id": run_id,
            "employee_id": loan["employee_id"],
            "amount_paise": (amount_paise if kind == "recovered" else -amount_paise),
            "kind": kind,
            "closed_the_loan": closed_the_loan,
            "created_by": created_by,
        }).execute()
        return True
    except Exception:                                           # noqa: BLE001
        _logger.exception("could not record loan movement for run %s loan %s",
                          run_id, loan.get("id"))
        return False


def _net_recovered_per_loan(rows: list) -> dict:
    """{loan_id: what this run has taken from the loan and not given back}, from its signed history rows."""
    net: dict[str, int] = {}
    for row in rows:
        loan_id = row.get("loan_id")
        if loan_id:
            net[loan_id] = net.get(loan_id, 0) + int(row.get("amount_paise") or 0)
    return net


def _undo_loan_recoveries(db, firm_id: str, client_id: str, run_id: str,
                          created_by: str | None = None,
                          writedown_owed: bool = False) -> list[str]:
    """Put back what this run recovered. Returns anything the CA must be told.

    THE DEFECT THIS CLOSES (PAY-08). `_apply_loan_recoveries` writes a loan
    balance down at finalisation and reverse_run never put it back, so the
    ordinary correction cycle — finalise, spot a wrong attendance figure,
    reverse, correct, finalise again — wrote ONE recovery down TWICE. The
    employee's pay is only ever reduced once (the reversed run's journals are
    reversed), so the money that goes wrong is the EMPLOYER'S: the balance ends
    one instalment too low and the employer under-recovers. A loan the first
    run closed is worse — `closed_on` is set, the open-loans query stops
    reading it, and the last instalment is never recovered at all.

    EXACT WHERE THERE IS A RECORD. Migration 367 has the apply path write one
    row per loan it touched, so the undo is that row read back and negated —
    the right loan and the right amount. The row's `closed_the_loan` flag is
    history rather than an instruction: `_restore_one_loan` clears `closed_on`
    whatever it says, because money going back onto a loan means it is owed
    again however it stood before.

    HONEST WHERE THERE IS NOT. A run finalised BEFORE migration 367 has no
    rows, and its history cannot be reconstructed: the apply walk applied
    min(remaining, owed) in row order, so the balances afterwards do not say
    which loan moved. Rather than guess, those runs fall back to the slip's
    per-employee total spread over that employee's loans — newest first,
    reopening a closed one — and the caller is handed a sentence saying the
    balance was restored on a best-effort basis and should be checked. A
    restored balance that is right for a single-loan employee (which is nearly
    all of them) beats a balance left one instalment short with nothing said.

    A WRITE-DOWN THAT IS STILL OWED RESTORES NOTHING BY GUESSING (POST-A-253).
    `writedown_owed` is the run's own record that its release claimed the run and
    the loans were never (fully) written down. With no rows the slip-based
    fallback below would add `min(slip amount, principal - outstanding)` back
    onto a loan the run never reduced, and for a borrower with earlier
    repayments that is an instalment that was never taken. So a run that still
    owes its write-down and has no recovery rows restores nothing and says so;
    with SOME rows the exact path above puts back precisely what was taken.
    """
    notes: list[str] = []
    try:
        rows = (db.table("payroll_loan_recoveries").select("*")
                .eq("firm_id", firm_id).eq("run_id", run_id)
                .execute().data) or []
    except Exception:                                           # noqa: BLE001
        _logger.exception("could not read loan recoveries for run %s", run_id)
        return ["This run's loan recoveries could not be read, so no loan "
                "balance was restored. Check each borrower's outstanding "
                "before re-finalising — it may be one instalment too low."]

    if rows:
        # THE NET, PER LOAN, ACROSS EVERY CYCLE — not "skip any loan this run
        # has reversed once".
        #
        # The first version read the `recovered` rows and the `reversed` rows
        # separately and skipped a loan whose id appeared in the second set. It
        # was right for one correction cycle and wrong for the second, which is
        # the cycle a CA reaches by doing exactly what this function exists to
        # support: finalise, reverse, correct, finalise, spot something else,
        # reverse again. By then there are TWO recovered rows and one reversed
        # row, and an id-keyed skip drops BOTH — the loan is written down twice
        # and given back once. That is PAY-08's own arithmetic, one cycle later.
        #
        # `amount_paise` is already signed by `_record_loan_movement` (positive
        # recovers, negative gives back, enforced by migration 367's CHECK), so
        # the whole question is a sum. A positive net is what this run has taken
        # and not yet returned; zero or negative means it is square and there is
        # nothing to do. This is the invariant migration 367's own test names —
        # the balance reconstructs from the history — rather than a second rule
        # sitting beside it.
        net = _net_recovered_per_loan(rows)
        for loan_id, outstanding in net.items():
            if outstanding > 0:
                _restore_one_loan(db, firm_id, client_id, loan_id,
                                  outstanding, run_id, created_by)
        return notes

    # ── A release whose write-down never happened ───────────────────────────
    if writedown_owed:
        return ["This run was released but its loan balances were never written "
                "down, so there was nothing to put back and no balance was "
                "changed."]

    # ── Fallback: a run finalised before migration 367 ──────────────────────
    try:
        slips = ((db.table("payroll_slips").select("employee_id, loan_recovery_paise")
                  .eq("run_id", run_id).execute().data) or [])
    except Exception:                                           # noqa: BLE001
        _logger.exception("could not read slips to undo loan recoveries for %s", run_id)
        return ["This run's loan recoveries could not be read, so no loan "
                "balance was restored. Check each borrower's outstanding."]

    owed_back: dict = {}
    for sl in slips:
        amount = int(sl.get("loan_recovery_paise") or 0)
        if amount:
            owed_back[sl["employee_id"]] = owed_back.get(sl["employee_id"], 0) + amount
    if not owed_back:
        return notes

    for employee_id, amount in owed_back.items():
        try:
            loans = (db.table("payroll_loans").select("*")
                     .eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("employee_id", employee_id)
                     .order("created_at", desc=True).execute().data) or []
        except Exception:                                       # noqa: BLE001
            _logger.exception("could not read loans for employee %s", employee_id)
            continue
        left = amount
        for loan in loans:
            if left <= 0:
                break
            # Only up to what has actually been repaid on this loan — putting
            # back more than that would break payroll_loans' own
            # outstanding <= principal CHECK.
            room = int(loan.get("principal_paise") or 0) - int(loan.get("outstanding_paise") or 0)
            give = min(left, max(0, room))
            if give <= 0:
                continue
            _restore_one_loan(db, firm_id, client_id, loan["id"], give, run_id,
                              created_by)
            left -= give
        if len(loans) > 1:
            notes.append(
                f"This run was finalised before the software recorded WHICH loan "
                f"each recovery came off, and this employee has {len(loans)} "
                f"loans. {rupee_whole_text(amount)} was put back, newest loan first — "
                f"check the split before re-finalising.")
    return notes


def _restore_one_loan(db, firm_id: str, client_id: str, loan_id: str,
                      amount_paise: int, run_id: str,
                      created_by: str | None) -> None:
    """Add `amount_paise` back to one loan and record that we did.

    Reads the loan fresh rather than trusting a balance carried from the apply
    row: months may have passed and other runs may have recovered against it
    since. The offsetting history row is written even where the balance update
    fails, because a reversal that is recorded and not applied is findable, and
    one that is applied and not recorded is the state this whole table exists
    to prevent.
    """
    try:
        loan = (db.table("payroll_loans").select("*")
                .eq("id", loan_id).eq("firm_id", firm_id)
                .maybe_single().execute().data)
        if not loan:
            return
        restored = min(int(loan.get("principal_paise") or 0),
                       int(loan.get("outstanding_paise") or 0) + amount_paise)
        # Payload written INLINE with literal keys — a dict built in a variable
        # is invisible to tests/test_backend_columns_exist_pg.py's scanner, and
        # its unreadable-reference RATCHET caught this one at 448 against a
        # budget of 447. Same shape as the `{**header}` spread that tripped it
        # on migration 366: the budget is not raised, the reference is made
        # readable.
        #
        # `closed_on` is cleared UNCONDITIONALLY rather than under the
        # `reopen or restored > 0` branch the variable form carried, and that is
        # a simplification rather than a behaviour change: money is going back
        # ONTO this loan, so it is owed again whatever it was before. The one
        # case the branch distinguished — a loan whose principal is zero, so
        # `restored` is zero too — leaves an open loan with nothing outstanding,
        # which `_loan_recoveries_for_run` reads and computes min(instalment, 0)
        # = 0 against. It recovers nothing, which is right. A loan left CLOSED
        # with something outstanding is the failure that matters, and it is the
        # one this clears: such a loan is invisible to next month's recovery,
        # which is how the final instalment went missing.
        db.table("payroll_loans").update({
            "outstanding_paise": restored,
            "closed_on": None,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", loan_id).execute()
        _record_loan_movement(db, firm_id, client_id, loan, run_id,
                              amount_paise, "reversed", False, created_by)
    except Exception:                                           # noqa: BLE001
        _logger.exception("could not restore loan %s for run %s", loan_id, run_id)


def _apply_loan_recoveries(db, firm_id: str, client_id: str, run_id: str,
                           created_by: str | None = None) -> Optional[int]:
    """Reduce each loan's outstanding balance by what this run recovered.

    Done at FINALISATION and nowhere else. A draft run can be deleted and
    recomputed, so reducing a balance when the slips are first computed would
    let one recovery be applied twice — and the second application would look
    exactly like the first. Finalisation is guarded against running twice: the
    run is claimed by one conditional UPDATE (POST-A-239) and only the request
    that changed a row calls this, so it runs once per run.

    A loan whose balance reaches zero is closed, so it stops being read at all
    next month rather than being filtered out every time.

    RETURNS how many loans were written down, or NONE WHEN IT DID NOT COMPLETE
    (POST-A-253). It still never raises: the run's journal has already posted
    by the time this is called, and refusing to finalise a correct payroll
    because a balance could not be written down would be the worse failure. But
    "zero loans touched" and "the write-down failed" used to be the same
    return, so a release whose write-down died left a run that read as complete.
    The caller records the difference on the run (`loan_writedown_owed_at`,
    migration 508) and clears it only for an int.

    SAFE TO RUN AGAIN. A loan that already carries a positive net recovery row
    for THIS run was written down by an earlier attempt, so it is skipped:
    running the owed write-down a second time finishes the loans an interrupted
    first attempt did not reach and touches none it did. A balance written down
    whose history row would not insert is put back, because a balance moved with
    no row behind it is exactly what neither the reversal nor a rerun can see.
    """
    try:
        recovered: dict = {}
        for sl in ((db.table("payroll_slips").select("employee_id, loan_recovery_paise")
                    .eq("run_id", run_id).execute().data) or []):
            amount = int(sl.get("loan_recovery_paise") or 0)
            if amount:
                recovered[sl["employee_id"]] = recovered.get(sl["employee_id"], 0) + amount
        if not recovered:
            return 0

        history = (db.table("payroll_loan_recoveries").select("loan_id, employee_id, amount_paise")
                   .eq("firm_id", firm_id).eq("run_id", run_id).execute().data) or []
        already = _net_recovered_per_loan(history)
        # What an earlier attempt already took from each EMPLOYEE's slip amount, whichever of their loans it hit: a loan
        # that attempt closed is no longer in the open-loans list below, so its share has to come off the pool here or it
        # would be taken again from the next loan.
        for row in history:
            emp = row.get("employee_id")
            if emp in recovered:
                recovered[emp] = max(0, recovered[emp] - int(row.get("amount_paise") or 0))

        loans = (db.table("payroll_loans").select("*")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .is_("closed_on", "null").execute().data) or []
        touched = 0
        complete = True
        for loan in loans:
            if already.get(loan.get("id"), 0) > 0:
                continue                      # written down by an earlier attempt; its share is off the pool above
            left = recovered.get(loan.get("employee_id"), 0)
            if left <= 0:
                continue
            owed = int(loan.get("outstanding_paise") or 0)
            # Oldest-first is not modelled; where an employee has two loans the
            # recovery is applied in the order the rows come back, and the
            # instalments were summed the same way when it was computed.
            applied = min(left, owed)
            recovered[loan["employee_id"]] = left - applied
            new_balance = owed - applied
            db.table("payroll_loans").update({
                "outstanding_paise": new_balance,
                "closed_on": (str(ist_today()) if new_balance == 0 else None),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }).eq("id", loan["id"]).execute()
            # WHICH loan took WHAT — migration 367. Written because the undo
            # cannot be derived: this walk applies min(remaining, owed) in
            # whatever order the rows came back, so with two loans the balances
            # afterwards do not say which one moved, and a loan this closes
            # drops out of the `closed_on IS NULL` query the undo would use to
            # find it. Also the loan's repayment history, which nothing held.
            if not _record_loan_movement(db, firm_id, client_id, loan, run_id, applied,
                                         "recovered", new_balance == 0, created_by):
                # Balance written, history not: put the balance back so a rerun
                # (which skips a loan by its row) cannot miss it and a reversal
                # does not restore an instalment nobody can see was taken.
                try:
                    db.table("payroll_loans").update({
                        "outstanding_paise": owed,
                        "closed_on": loan.get("closed_on"),
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }).eq("id", loan["id"]).execute()
                except Exception:                               # noqa: BLE001
                    _logger.exception(
                        "could not put loan %s back after its history row failed for run %s; "
                        "its balance is %s paise lower than the record shows", loan.get("id"), run_id, applied)
                complete = False
                continue
            touched += 1
        return touched if complete else None
    except Exception:
        _logger.exception("could not apply loan recoveries for run %s", run_id)
        return None


def _clear_loan_writedown_owed(db, firm_id: str, run_id: str, stamp: str) -> None:
    """The write-down is done: clear the run's record that it was owed, if the record is still THIS release's.
    Never raises. A clear that fails leaves the debt on the run, and the owed write-down (which skips every loan already
    on record) finishes it and clears it."""
    try:
        (db.table("payroll_runs").update({"loan_writedown_owed_at": None})
           .eq("id", run_id).eq("firm_id", firm_id).eq("loan_writedown_owed_at", stamp).execute())
    except Exception:                                                       # noqa: BLE001
        _logger.exception("could not clear the owed loan write-down on payroll run %s", run_id)


def write_down_owed_loans(*, run_id: str, current_user: dict):
    """Finish the loan write-down a release did not complete (POST-A-253) — Partner only.

    A release claims the run and writes each borrower's balance down afterwards; if the process died between the two,
    or the write-down failed part-way, the run says so (`loan_writedown_owed_at`, migration 508) and this is the way to
    finish it. It is SAFE TO PRESS TWICE: the debt is taken off the run by one conditional UPDATE first (the request that
    changed a row proceeds, the other answers 409), every loan already on record for the run is skipped, and a write-down
    that fails again puts the debt back on the run.

    # CA REVIEW REQUIRED — it moves loan balances: look at the Loans list afterwards.
    """
    payroll_scope._assert_run_scope(_db(), current_user, run_id)
    db = _db()

    firm_id = current_user["firm_id"]
    run = (db.table("payroll_runs").select("*").eq("id", run_id)
           .eq("firm_id", firm_id).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    owed_at = run.get("loan_writedown_owed_at")
    if not owed_at or run.get("status") not in ("finalized", "paid"):
        raise HTTPException(status_code=409,
                            detail="No loan write-down is owed on this payroll run.")

    taken = (db.table("payroll_runs").update({"loan_writedown_owed_at": None})
             .eq("id", run_id).eq("firm_id", firm_id).eq("loan_writedown_owed_at", owed_at)
             .in_("status", ["finalized", "paid"]).execute())
    if not taken.data:
        raise HTTPException(status_code=409,
                            detail="Another request is already writing these loan balances down, or the run was "
                                   "reversed. Reload to see where it stands.")

    written = _apply_loan_recoveries(db, firm_id, run["client_id"], run_id, current_user.get("id"))
    if written is None:
        # Put the debt back, so the screen keeps offering it. Only onto a run nobody has since marked owed or reversed.
        try:
            (db.table("payroll_runs").update({"loan_writedown_owed_at": owed_at})
               .eq("id", run_id).eq("firm_id", firm_id).is_("loan_writedown_owed_at", "null")
               .in_("status", ["finalized", "paid"]).execute())
        except Exception:                                                   # noqa: BLE001
            _logger.exception("could not put the owed loan write-down back on payroll run %s", run_id)
        raise HTTPException(status_code=500, detail=(
            "The loan balances could not be written down. Nothing was left half-done that a retry cannot finish: the write-down is still owed on this run, "
            "so try again, and check the Loans list if it keeps failing."))

    timeline_service.log(run["client_id"], "work", "Payroll Loan Write-down Completed",
        f"Loan balances written down for the payroll run of {run['month']} ({written} loan(s) updated)",
        "success", firm_id=firm_id, entity_type="payroll_run", entity_id=run_id,
        actor_id=current_user.get("auth_user_id"))
    return {"id": run_id, "written_down": written, "loan_writedown_owed": False}


def add_employee_loan(*, employee_id: str, body: EmployeeLoanIn, current_user: dict):
    """Record a loan or advance to be recovered through the payslip.

    Recovery happens AFTER the statutory deductions and only out of what is
    left: PF, ESI, professional tax and TDS are owed to somebody else and come
    first, and a recovery that pushed net pay below zero would be an overdrawn
    payslip rather than a debt collected.

    An interest-free or concessional loan is also a PERQUISITE (Rule 3(7)(i) of the 1962 Rules, Rule 15(5) Table IV of the 2026
    Rules), valued at the SBI rate less what was charged. Recording the
    recovery does not value it — that is /perquisites/value — and the response
    says so when the rate is nil, because an employer who lends interest-free
    and records only the recovery has an unvalued perquisite in the employee's
    Form 16.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, body.client_id)
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    if body.principal_paise <= 0:
        raise HTTPException(status_code=422, detail="principal must be positive")
    if body.monthly_instalment_paise <= 0:
        raise HTTPException(status_code=422, detail="instalment must be positive")

    db = _db()
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    notices = []
    if body.interest_rate_bps == 0:
        # The Rules of the year it is valued in: this one, or the year it starts in where that is later.
        notices.append(perq_domain.loan_notice(ist_fy_label(max(str(body.started_on or ""), ist_today().isoformat()))))
    _employee_of_client(db, current_user, employee_id, body.client_id)

    row = (db.table("payroll_loans").insert({
        "firm_id": current_user["firm_id"],
        "client_id": body.client_id,
        "employee_id": employee_id,
        "principal_paise": body.principal_paise,
        "outstanding_paise": body.principal_paise,
        "monthly_instalment_paise": body.monthly_instalment_paise,
        "interest_rate_bps": body.interest_rate_bps,
        "purpose": body.purpose,
        "started_on": body.started_on,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }).execute().data or [{}])[0]

    return {"employee_id": employee_id,
                               "loan_id": row.get("id"),
                               "outstanding_paise": body.principal_paise,
                               "notices": notices}


def list_employee_loans(*, employee_id: str, client_id: str, current_user: dict):
    assert_client_access(current_user, client_id)
    db = _db()
    _employee_of_client(db, current_user, employee_id, client_id)
    rows = (db.table("payroll_loans").select("*")
            .eq("firm_id", current_user["firm_id"])
            .eq("employee_id", employee_id).execute().data) or []
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="an employee's loans",
                                route="/api/payroll/employees/{employee_id}/loans", client_id=client_id)
    return {"loans": rows}
