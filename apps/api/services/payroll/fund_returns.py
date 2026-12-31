"""The PF and ESI files of a run, what was filed, and the deposits recorded against them. Nothing is sent to a portal from here."""

from fastapi import HTTPException
from typing import Optional
from models.calendar_month import OptionalMonthLabel
from core.authz import assert_client_access
from services import lwf_service, personal_data_access
import calendar
from domain.payroll.ecr import build_ecr, ecr_file_name
from domain.payroll import ecr_sequence
from services import epfo_ecr_filing_service as ecr_filings
from services import statutory_remittance_service as remittances
from domain.compliance import dates_in_force
from domain.payroll.esic import build_esic_return
from domain.payroll import esic_mapped_ips
from domain.payroll import identity as identity_domain
from domain.payroll import handoff as handoff_domain
from domain.payroll import remittance_match
from domain.payroll import greater_chennai
from domain.payroll.statutory import esi_contribution_period
from domain.payroll import contribution_rate
from domain.payroll.statutory import rates_for as payroll_rates_for
from core import db_provider
from models.payroll_requests import DeclaredMonthIn, ECRFiledIn, MappedIPsIn, RemittanceIn, RemittancePaymentIn
from services.payroll import client_payroll, contributions, payroll_scope

_db = db_provider.service_db


def _finalised_run_inputs(db, current_user: dict, run_id: str, *, what: str):
    """(run, month, days_in_month, slips, employees_by_id) — fetched ONCE.

    Every statutory return a wage month produces reads the same two things: the
    run's payslips, and the employees behind them. The ECR builder and the ESIC
    builder each used to fetch both for themselves, which was harmless while
    they were two separate downloads and is not once ONE screen asks for both —
    apps/api runs in Singapore and Postgres is in Mumbai, so each fetch is a
    cross-region round trip.

    The employee select is the UNION of what the two returns need plus the two
    professional-tax columns, named literally so
    tests/test_backend_columns_exist_pg.py checks every one of them against the
    real schema. A handful of extra columns on one row per employee costs
    nothing; a second round trip to Mumbai does.

    `what` names the return in the 409, because "the ECR reports contributions
    actually made" and "the return reports contributions actually made" are the
    same refusal about two different documents and a CA should be told which.
    """
    run = (db.table("payroll_runs").select("*").eq("id", run_id)
           .eq("firm_id", current_user["firm_id"]).maybe_single().execute().data)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.get("status") not in ("finalized", "paid"):
        raise HTTPException(
            status_code=409,
            detail=f"This run is not finalised yet. The {what} reports "
                   f"contributions actually made, and a draft run's figures can "
                   f"still change.")

    slips = (db.table("payroll_slips").select("*")
             .eq("run_id", run_id).execute().data) or []
    emp_ids = [s.get("employee_id") for s in slips if s.get("employee_id")]
    employees: list = []
    if emp_ids:
        employees = (db.table("payroll_employees")
                     .select("id, name, uan, pf_applicable, eps_eligible, "
                             "pf_on_actual_wages, "
                             "esi_number, esi_applicable, pt_applicable, pt_state, pt_local_body")
                     .eq("firm_id", current_user["firm_id"])
                     .in_("id", emp_ids).execute().data) or []
    by_id = {e["id"]: e for e in employees}

    month = str(run.get("month") or "")
    try:
        y, m = int(month[:4]), int(month[5:7])
        days_in_month = calendar.monthrange(y, m)[1]
    except (ValueError, IndexError) as _cause:
        # An unparseable month must not silently become 31 and let a bad NCP
        # figure through the day-count check.
        raise HTTPException(status_code=422,
                            detail=f"Run month {month!r} is not YYYY-MM; cannot bound NCP days.") from _cause
    return run, month, days_in_month, slips, by_id


def _build_run_ecr(db, current_user: dict, run_id: str, inputs=None):
    """(run, month, ECRFile) for a finalised run, or the right HTTP refusal.

    ONE implementation, called by the download, by the record-what-you-filed
    endpoint and by the handoff screen. The members frozen onto a filing record
    have to be the members the CA actually uploaded, and the surest way to
    guarantee that is for every path to come through the same builder rather
    than assembling the figures again.

    `inputs` lets a caller that has already fetched the month pass it in rather
    than fetching it twice; it is the same tuple _finalised_run_inputs returns.
    """
    run, month, days_in_month, slips, by_id = (
        inputs or _finalised_run_inputs(db, current_user, run_id, what="ECR"))

    # The ceiling of the wage month the run is FOR (a run for August keeps Rs 15,000, one for October takes Rs 25,000, and September 2026
    # works each wage in two parts), the same rule the slips were computed on, so the file's wage columns and its contributions agree.
    pf_rates = contribution_rate.rates(payroll_scope._fy_for_month(month), int(month[5:7]), contributions._client_pf(db, current_user["firm_id"], run["client_id"]).reduced)
    return run, month, build_ecr(slips=slips, employees_by_id=by_id,
                                 days_in_month=days_in_month,
                                 wage_ceiling_for=pf_rates.ceiling_for,
                                 employee_rate_bps=pf_rates.employee_rate_bps, eps_rate_bps=pf_rates.eps_rate_bps)


def _build_run_esic(db, current_user: dict, run_id: str, inputs=None):
    """(run, month, ESICReturn) for a finalised run, or the right HTTP refusal.

    The ESIC twin of _build_run_ecr, extracted for the same reason: the download
    and the handoff screen must be looking at the same return, and two
    assemblies of one statutory file drift.
    """
    run, month, days_in_month, slips, by_id = (
        inputs or _finalised_run_inputs(db, current_user, run_id, what="return"))
    # The run's own ESI employee rate, so a slip whose deduction does not agree with the declared wage is named.
    esi_rates = payroll_rates_for(payroll_scope._fy_for_month(month)).esi
    return run, month, build_esic_return(slips=slips, employees_by_id=by_id,
                                         days_in_month=days_in_month,
                                         employee_rate_bps=esi_rates.employee_rate_bps)


def run_ecr(*, run_id: str, current_user: dict):
    """Build the EPFO Electronic Challan cum Return for a finalised run.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Returns the file's text for a human to download and upload at
    unifiedportal-emp.epfindia.gov.in. Nothing here transmits anything, and
    nothing is written.

    Every figure comes off the stored payslips. The split between EPS and EPF is
    read, never recomputed — a return that disagreed with the general ledger
    would be worse than no return, and two implementations of one statutory
    split drift the first time a ceiling moves.

    A run that is not yet finalised is refused rather than filed: the ECR is a
    return of contributions actually made, and a draft run's figures can still
    change. `problems` names every member the file cannot carry — no UAN, a
    ceiling breached, absent all month yet contributing — so they are fixed
    before the upload rather than after the portal rejects the batch.
    """
    db = _db()
    run_client = payroll_scope._assert_run_scope(db, current_user, run_id)
    run, month, ecr = _build_run_ecr(db, current_user, run_id)

    # BESIDE the file, never inside ecr.problems. The establishment code is not
    # a field on an ECR — EPFO takes the establishment from the portal login —
    # so folding a missing one into problems would flip is_filable and withhold
    # a correct return over a piece of reference data. See
    # domain/payroll/identity.py.
    ident, _pt = client_payroll._read_statutory_identity(db, current_user["firm_id"], run.get("client_id"))
    estab_gaps = identity_domain.ecr_gaps(ident)

    # WHERE THIS MONTH SITS IN THE CLIENT'S FILING ORDER. Reported BESIDE the
    # file for the same reason the establishment code is (domain/payroll/
    # identity.py): a blocked month's file is not WRONG, and folding this into
    # ecr.problems would flip is_filable and withhold a correct return. What it
    # changes is whether the portal will accept the upload today, which the CA
    # needs to know before they try, not after.
    prior = ecr_filings.read_filings(db, firm_id=current_user["firm_id"],
                                     client_id=run.get("client_id"))
    sequence = ecr_sequence.sequence_for(
        month,
        finalised_months=ecr_filings.finalised_months(
            db, firm_id=current_user["firm_id"], client_id=run.get("client_id")),
        filings=prior)
    decision = ecr_sequence.decide_returns(
        month, members=ecr_filings.members_from_ecr(ecr), filings=prior)

    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what="the PF return (ECR) of a run",
                                route="/api/payroll/runs/{run_id}/ecr", client_id=run_client)
    return {
        "run_id": run_id,
        "month": month,
        "filename": ecr_file_name(month),
        "lines": ecr.to_text(),
        "members": [m.to_line() for m in ecr.members],
        "problems": ecr.problems,
        "totals": ecr.totals(),
        "filable": ecr.is_filable,
        "establishment_code": ident.get("epf_establishment_code"),
        "identity_gaps": [g.note for g in estab_gaps],
        # The revamped ECR, effective wage month September 2025. The file format
        # did not change; the workflow around it did. See
        # docs/compliance/04-mca-epfo-esic.md.
        "outstanding_months": list(sequence.outstanding),
        "blocking_months": list(sequence.blocking),
        "sequence_note": sequence.note,
        "required_returns": list(decision.required_returns),
        "return_type_reason": decision.reason,
        "new_members": list(decision.new_members),
        "changed_members": list(decision.changed_members),
        "withdrawn_members": list(decision.withdrawn_members),
        "interest_and_damages": ecr_sequence.INTEREST_AND_DAMAGES_NOTE,
        "disclaimer": "CA REVIEW REQUIRED — upload this to the EPFO portal yourself. "
                      "Nothing has been transmitted.",
    }


def record_ecr_filed(*, run_id: str, body: ECRFiledIn, current_user: dict):
    """Record that this run's ECR was filed with EPFO.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    This transmits nothing and files nothing. It writes down what a human
    already did on unifiedportal-emp.epfindia.gov.in, because there is no EPFO
    API to observe it with, and because without that record the product cannot
    tell which months are outstanding or whether the next return is a Regular,
    a Supplementary or a Revised.

    Nothing else in the codebase infers a filing. Finalising a run closes the
    books; it does not upload anything, and treating it as a filing would mark
    every month clear and blind the CA to the sequence exactly when it matters.

    The member figures frozen onto the record come from the run's own ECR,
    rebuilt through the one builder the download uses, so what is stored is what
    was uploaded rather than a second reading of the payslips.
    """
    db = _db()
    payroll_scope._assert_run_scope(db, current_user, run_id)
    run, month, ecr = _build_run_ecr(db, current_user, run_id)

    try:
        row = ecr_filings.record_filing(
            db, firm_id=current_user["firm_id"], client_id=run.get("client_id"),
            wage_month=month, return_type=body.return_type, status=body.status,
            submitted_on=body.submitted_on, approved_on=body.approved_on,
            trrn=body.trrn, return_file_id=body.return_file_id, run_id=run_id,
            members=ecr_filings.members_from_ecr(ecr),
            recorded_by=current_user.get("id"))
    except ecr_filings.ECRFilingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    prior = ecr_filings.read_filings(db, firm_id=current_user["firm_id"],
                                     client_id=run.get("client_id"))
    sequence = ecr_sequence.sequence_for(
        month,
        finalised_months=ecr_filings.finalised_months(
            db, firm_id=current_user["firm_id"], client_id=run.get("client_id")),
        filings=prior)
    return {
        "run_id": run_id, "month": month, "filing": row,
        "outstanding_months": list(sequence.outstanding),
        "interest_and_damages": ecr_sequence.INTEREST_AND_DAMAGES_NOTE,
    }


def list_remittances(*, client_id: str, wage_month: OptionalMonthLabel = None, current_user: dict):
    """Every ESI, professional-tax and provident fund payment recorded for a client.

    `unlinked` is the one a CA acts on at month end: a remittance marked paid
    with no journal entry tied to it. Without that distinction a statutory
    liability nobody has paid and one that was paid but never matched to its
    bank line look identical on the ledger — both sit uncleared.
    """
    db = _db()
    assert_client_access(current_user, client_id)
    firm_id = current_user["firm_id"]
    return {
        "client_id": client_id,
        "remittances": remittances.read(db, firm_id=firm_id, client_id=client_id,
                                        wage_month=wage_month),
        "unlinked": remittances.unlinked(db, firm_id=firm_id, client_id=client_id),
    }


def _obligation_closer(remittance: dict):
    """The module that closes the calendar's month for this remittance: ESI's, provident fund's, or professional tax's, which asks one state's month."""
    from services import epf_payment_closes_obligation, esi_deposit_closes_obligation, lwf_payment_closes_obligation, pt_payment_closes_obligation
    return {remittances.PROFESSIONAL_TAX: pt_payment_closes_obligation,
            remittances.EPF: epf_payment_closes_obligation, remittances.LWF: lwf_payment_closes_obligation}.get(remittance.get("scheme"), esi_deposit_closes_obligation)


def _close_the_deposit_obligation(db, current_user: dict, client_id: str, remittance: dict) -> list[dict]:
    """Close the wage month's ESI, EPF, professional tax or Labour Welfare Fund obligation when the remittance just recorded paid it on time and in full, and say
    what became of it (POST-A-267, POST-A-894). NEVER FAILS THE RECORDING: the remittance is stored. Whatever stops the obligation closing comes
    back in the answer for the screen to show and goes to the error reporter."""
    from core.observability import capture_soft_failure
    from core.permissions import can_user
    firm_id = current_user["firm_id"]
    try:
        return _obligation_closer(remittance).close_for_recorded_remittance(
            db=db, firm_id=firm_id, client_id=client_id, remittance=remittance, actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"),
            # The route asks payroll:write only, the closer reads payroll with the privileged client and its sentences name the
            # figures it read, so a person blocked from READING payroll is not shown them (the write-without-read shape of
            # POST-A-219).
            may_read_payroll=can_user(current_user, "payroll", "read"))
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="payroll.close_the_deposit_obligation", firm_id=firm_id, client_id=client_id)
        return [{"state": "not_closed", "closed": False, "obligation_id": None, "month": remittance.get("wage_month"),
                 "needs_action": True,
                 "message": "The remittance is recorded, but the compliance calendar could not be updated just now. "
                            "Mark the month's obligation filed from Compliance."}]


def _calendar_note_after_retraction(db, firm_id: str, client_id: str, row: Optional[dict]) -> Optional[str]:
    """Say that a retraction leaves a closed ESI, EPF, professional tax or Labour Welfare Fund obligation closed (reopening is its own door, with a reason). NEVER FAILS
    THE RETRACTION: the sentence is a courtesy and the entry is already gone."""
    if not row:
        return None
    from core.observability import capture_soft_failure
    try:
        return _obligation_closer(row).note_after_retraction(db=db, firm_id=firm_id, client_id=client_id, remittance=row)
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="payroll.calendar_note_after_retraction", firm_id=firm_id, client_id=client_id)
        return None


def record_remittance(*, client_id: str, body: RemittanceIn, current_user: dict):
    """Record an ESI, EPF or PT payment the CA made at the portal.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here reaches any portal;
    this writes down what a human already did on the scheme's or the state's own
    site, because there is no API to observe it with.

    Recording the payment UPDATES the filing rather than adding a row: filing
    the return and paying the challan are two entries about one remittance, and
    migration 365's unique index would reject the second as a duplicate.
    """
    db = _db()
    assert_client_access(current_user, client_id)
    # `statutory_remittances.run_id` is a global foreign key: another client's run id was stored on this client's remittance (POST-A-353).
    from services import named_row_ownership
    named_row_ownership.payroll_run_is_the_clients(db, current_user["firm_id"], client_id, body.run_id)
    try:
        row = remittances.record(
            db, firm_id=current_user["firm_id"], client_id=client_id,
            scheme=body.scheme, wage_month=body.wage_month, state=body.state,
            status=body.status, submitted_on=body.submitted_on,
            paid_on=body.paid_on, challan_number=body.challan_number,
            challan_date=body.challan_date, amount_paise=body.amount_paise,
            run_id=body.run_id, notes=body.notes,
            recorded_by=current_user.get("id"))
    except remittances.RemittanceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"client_id": client_id, "remittance": row,
                               "compliance_obligations": _close_the_deposit_obligation(db, current_user, client_id, row)}


def link_remittance_payment(*, client_id: str, remittance_id: str, body: RemittancePaymentIn, current_user: dict):
    """Tie a remittance to the journal entry that paid it.

    A LINK, NEVER A POSTING. services/bank_posting_service.post already writes
    Dr <liability> / Cr Bank when the CA passes the bank statement line, and it
    is the one path for money movement — posting from here as well would debit
    the statutory liability twice.
    """
    db = _db()
    assert_client_access(current_user, client_id)
    try:
        linked = remittances.link_payment(
            db, firm_id=current_user["firm_id"], client_id=client_id,
            remittance_id=remittance_id, journal_entry_id=body.journal_entry_id)
    except remittances.RemittanceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not linked:
        raise HTTPException(status_code=404, detail="Remittance not found")
    from services.audit_service import log_event
    log_event(current_user["firm_id"], "statutory_remittance", remittance_id, "update",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"journal_entry_id": None}, new_data={"journal_entry_id": body.journal_entry_id},
              metadata={"client_id": client_id, "change": "payment_linked"})
    return {"remittance_id": remittance_id, "linked": True}


def unlink_remittance_payment(*, client_id: str, remittance_id: str, current_user: dict):
    """Take back the link between a remittance and a ledger entry (POST-A-272). The remittance and the entry are untouched: the remittance
    reads "paid, not tied to an entry" again and is offered its candidates. For a link whose entry was later reversed, deleted or never
    posted (`remittance-reconciliation` lists those in `stale_links`, in the server's words). Audited as the person who took it back.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this edits the practice's own register and transmits nothing."""
    db = _db()
    assert_client_access(current_user, client_id)
    was = remittances.unlink_payment(db, firm_id=current_user["firm_id"], client_id=client_id, remittance_id=remittance_id)
    if not was:
        raise HTTPException(status_code=404, detail="Remittance not found, or it is not tied to a ledger entry.")
    from services.audit_service import log_event
    log_event(current_user["firm_id"], "statutory_remittance", remittance_id, "update",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"journal_entry_id": was}, new_data={"journal_entry_id": None},
              metadata={"client_id": client_id, "change": "payment_unlinked"})
    return {"remittance_id": remittance_id, "unlinked": True, "was": was}


def retract_remittance(*, client_id: str, remittance_id: str, current_user: dict):
    """Retract a remittance recorded in error — a SOFT delete.

    The challan number, the date and the amount that actually left the bank are
    held nowhere else, so a row that simply vanished would leave no trace that a
    liability had ever been reported settled.
    """
    db = _db()
    assert_client_access(current_user, client_id)
    firm_id = current_user["firm_id"]
    # Read before it is retracted: the sentence below needs the wage month, and the row is gone from the live register afterwards.
    row = next((r for r in remittances.read(db, firm_id=firm_id, client_id=client_id) if r.get("id") == remittance_id), None)
    if not remittances.retract(db, firm_id=firm_id, client_id=client_id, remittance_id=remittance_id):
        raise HTTPException(status_code=404, detail="Remittance not found")
    return {"remittance_id": remittance_id, "retracted": True,
                               "calendar_note": _calendar_note_after_retraction(db, firm_id, client_id, row)}


def remittance_reconciliation(*, client_id: str, current_user: dict):
    """Statutory remittances paid with no journal entry tied to them (F4).

    THE QUESTION THIS ANSWERS, and it is the reason migration 365 carries a
    journal_entry_id at all: on the ledger, a statutory liability NOBODY HAS
    PAID and one that was PAID AND NEVER TIED BACK look identical. Both sit
    uncleared on ESI Payable at year end, and a CA closing the books has to
    open the bank statement to tell them apart, one account at a time.

    Each row comes back with the entries that could be its payment, ranked, so
    the second kind can be matched and only the first kind is left to chase.
    A THIRD KIND is listed apart, in `stale_links`: a remittance that IS tied, to an entry that was later reversed or deleted, is still a
    remittance whose liability the ledger shows uncleared. It says so in the server's words and the link can be taken back.

    NOTHING IS LINKED HERE. This endpoint reads; PATCH
    /clients/{client_id}/remittances/{id}/payment is the one that writes, and
    it writes a LINK — never a posting. services/bank_posting_service.post
    already writes Dr <liability> / Cr Bank when the CA passes the bank
    statement line, and posting from here as well would debit the statutory
    liability twice.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here reaches a portal.
    """
    db = _db()
    assert_client_access(current_user, client_id)
    return {
        "client_id": client_id,
        "unmatched": remittances.unmatched_with_candidates(
            db, firm_id=current_user["firm_id"], client_id=client_id),
        # Remittances TIED to an entry that no longer records the payment (reversed, deleted, still a draft, a reversal, gone), each with the
        # server's own label and note. They are not in `unmatched` (they have a link) and a live link is not listed.
        "stale_links": remittances.stale_links(db, firm_id=current_user["firm_id"], client_id=client_id),
        "window_days": remittance_match.DEFAULT_WINDOW_DAYS,
    }


def client_ecr_sequence(*, client_id: str, current_user: dict):
    """Which of this client's wage months EPFO is still waiting for, in order.

    The queue view for the revamped ECR's blocking rule. `outstanding` is the
    months this system holds a finalised run for with no approved Regular
    return recorded — oldest first, which is the order they have to be filed in.

    A month the client ran elsewhere, or in which it had no employees, counts
    once the CA declares it (`POST .../ecr-months`). Read `months_known_from`
    and `unknown_between` with the list: an empty one means "nothing outstanding
    that we know about", never "nothing outstanding".
    """
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    known = ecr_filings.finalised_months(db, firm_id=firm_id, client_id=client_id)
    prior = ecr_filings.read_filings(db, firm_id=firm_id, client_id=client_id)
    rows = (db.table("epfo_ecr_filings")
            .select("id, wage_month, return_type, status, return_file_id, trrn, "
                    "submitted_on, approved_on, run_id, declared_kind")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .is_("deleted_at", "null").execute().data) or []
    # apex-payroll-yearend-11: asked ONLY to tell `outstanding_note` apart a
    # client with a genuine draft on the Month selector from one with no run
    # of any status at all — `known` (finalised_months) cannot see the
    # difference, and neither can EPFO's own sequence, which this run does
    # not enter until it is finalised.
    latest_draft = (ecr_filings.latest_unreleased_month(
        db, firm_id=firm_id, client_id=client_id) if not known else None)
    months = ecr_sequence.known_months(finalised_months=known, filings=prior)
    outstanding = ecr_sequence.outstanding_months(finalised_months=known, filings=prior)
    unknown = ecr_sequence.unknown_between(finalised_months=known, filings=prior)
    return {
        "client_id": client_id,
        "outstanding": list(outstanding),
        "months_known_from": months[0] if months else None,
        "unknown_between": list(unknown),
        "note": ecr_sequence.outstanding_note(outstanding, months[0] if months else None, latest_draft, unknown),
        "filings": sorted(({**r, "description": ecr_sequence.describe(r)} for r in rows),
                          key=lambda r: (str(r.get("wage_month") or ""), str(r.get("return_type") or ""))),
        "declared_kinds": _declared_kinds(),
        "interest_and_damages": ecr_sequence.INTEREST_AND_DAMAGES_NOTE,
    }


def _declared_kinds() -> list[dict]:
    return [{"value": k, **words} for k, words in ecr_sequence.DECLARED_KINDS.items()]


def declare_ecr_month(*, client_id: str, body: DeclaredMonthIn, current_user: dict):
    """Declare a wage month run elsewhere, or one with no employees, so the filing order can count it (POST-B-165).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Nothing is filed or transmitted, and the month is shown as declared, never as a return filed from here."""
    assert_client_access(current_user, client_id)
    db = _db()
    try:
        row = ecr_filings.declare_month(
            db, firm_id=current_user["firm_id"], client_id=client_id, wage_month=body.wage_month, kind=body.kind, done=body.done,
            done_on=body.done_on, return_file_id=body.return_file_id, trrn=body.trrn, recorded_by=current_user.get("id"))
    except ecr_filings.ECRFilingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"recorded": True, "filing": row, "description": ecr_sequence.describe(row)}


def retract_ecr_filing(*, filing_id: str, current_user: dict):
    """Withdraw a filing recorded in error.

    Soft delete, never a hard one. Retracting a Regular re-opens its month and
    every later month with it, so the row stays with `deleted_at` set rather
    than vanishing — a sequence that changed with nothing recording that it had
    is worse than a wrong entry somebody can see.
    """
    db = _db()
    row = (db.table("epfo_ecr_filings").select("client_id")
           .eq("id", filing_id).eq("firm_id", current_user["firm_id"])
           .maybe_single().execute().data)
    if not row:
        raise HTTPException(status_code=404, detail="Filing record not found")
    assert_client_access(current_user, row.get("client_id"), detail="Filing record not found")
    done = ecr_filings.retract_filing(db, firm_id=current_user["firm_id"],
                                      filing_id=filing_id)
    if not done:
        raise HTTPException(status_code=409,
                            detail="That filing record is already retracted.")
    return {"filing_id": filing_id, "retracted": True}


def run_esic(*, run_id: str, current_user: dict):
    """Build the ESIC monthly contribution return for a finalised run.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Returns CSV for a human to upload at esic.gov.in. Nothing transmits.

    A member with no wages this month comes back as a PROBLEM rather than a row:
    ESIC wants a reason code and, for some reasons, a last working day, and this
    system does not record why somebody was unpaid. Guessing would be a false
    statement about their service on a filed return. See domain/payroll/esic.py.
    """
    db = _db()
    run_client = payroll_scope._assert_run_scope(db, current_user, run_id)
    run, month, ret = _build_run_esic(db, current_user, run_id)

    _esic_identity, _ = client_payroll._read_statutory_identity(
        db, current_user["firm_id"], run.get("client_id"))
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what="the ESI return of a run",
                                route="/api/payroll/runs/{run_id}/esic", client_id=run_client)
    return {
        "run_id": run_id,
        "month": month,
        "contribution_period": esi_contribution_period(month),
        "filename": f"ESIC_{month.replace('-', '')}.csv",
        "csv": ret.to_csv(),
        "problems": ret.problems,
        "totals": ret.totals(),
        "filable": ret.is_filable,
        # Beside the file, for the same reason the ECR's establishment code is:
        # esic.gov.in takes the employer from the portal login, so a missing
        # code does not make the return wrong.
        "employer_code": _esic_identity.get("esic_employer_code"),
        "identity_gaps": [g.note for g in identity_domain.esic_gaps(_esic_identity)],
        "disclaimer": "CA REVIEW REQUIRED — upload this to the ESIC portal yourself. "
                      "Nothing has been transmitted.",
    }


def _fund_obligations(db, firm_id: str, client_id: str, month: str, slips: list[dict], by_id: dict, recorded: list[dict]) -> list:
    """The Labour Welfare Fund's panels, a State each, for a month whose payslips carry it."""
    shares: dict[str, tuple[int, int, int]] = {}
    for slip in slips:
        mine = (int(slip.get("lwf_employee_paise") or 0), int(slip.get("lwf_employer_paise") or 0))
        state = str((by_id.get(slip.get("employee_id")) or {}).get("pt_state") or "").strip().upper()
        if any(mine):
            people, employees, employer = shares.get(state, (0, 0, 0))
            shares[state] = (people + 1, employees + mine[0], employer + mine[1])
    if not shares:
        return []
    fund = lwf_service.registrations(db, firm_id, client_id)
    return handoff_domain.labour_welfare_fund_obligations(
        wage_month=month, shares=shares, numbers={s: r.number for s, r in fund.items()}, acts=fund.acts,
        recorded_by_state={str(r.get("state") or "").strip().upper(): r for r in recorded if r.get("scheme") == remittances.LWF})


def run_handoff(*, run_id: str, current_user: dict):
    """Everything a CA needs to settle this month's statutory dues, in one place.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This transmits nothing, files
    nothing and signs nothing. It answers "what do I type in which box" for a
    human who has the portal open in the next tab, which is step 4 of the seven
    between correct books and a closed obligation — and the only one of the six
    that are ours that nothing did. See
    docs/compliance/08-government-api-access-the-verified-position.md §5.

    WHAT IT REFUSES TO CONTAIN

    No credential field, no OTP field, no embedded portal frame — for EPFO, for
    ESIC or for any state. A password box here is a credential-capture surface
    whatever it is labelled, and an EVC or OTP is typed on the portal, never in
    the software that prepared the return. Those are the same three refusals the
    GST filing demo and the Account Aggregator consent flow already make, and
    they do not weaken when a real filing integration exists: they are what makes
    one safe to build.

    WHY THE ASSEMBLY IS HERE AND NOT IN THE SCREEN

    Which obligations a month raises, in what order, with which warnings, is a
    statutory judgement. Professional tax has no due date this product will
    state, ESI's period is not the wage month, and EPFO's blocking rule can make
    a correct file unacceptable today. domain/payroll/handoff.py holds all of
    that with its own tests; this endpoint only feeds it the figures.

    ONE FETCH OF THE MONTH. The ECR and the ESIC return read the same slips and
    the same employees, and this screen wants both — so _finalised_run_inputs
    reads them once and both builders are handed the result. apps/api runs in
    Singapore and Postgres is in Mumbai.
    """
    db = _db()
    run_client = payroll_scope._assert_run_scope(db, current_user, run_id)

    firm_id = current_user["firm_id"]
    # A run not finalised yet is a 409 with the sentence that says so, which every screen that asks for the hand-off shows (POST-A-033).
    inputs = _finalised_run_inputs(db, current_user, run_id,
                                   what="statutory return")
    run, month, _days, slips, by_id = inputs
    client_id = run.get("client_id")
    y, m = int(month[:4]), int(month[5:7])

    _run, _month, ecr = _build_run_ecr(db, current_user, run_id, inputs=inputs)
    _run, _month, esic = _build_run_esic(db, current_user, run_id, inputs=inputs)
    ident, pt_registrations = client_payroll._read_statutory_identity(db, firm_id, client_id)

    # WHERE THIS MONTH SITS IN EPFO'S QUEUE. The revamped ECR will not accept a
    # month while an earlier one is unapproved, which is a fact about the upload
    # rather than about the file — so it reaches the panel as `blocking`, beside
    # the download and never instead of it.
    prior = ecr_filings.read_filings(db, firm_id=firm_id, client_id=client_id)
    sequence = ecr_sequence.sequence_for(
        month,
        finalised_months=ecr_filings.finalised_months(
            db, firm_id=firm_id, client_id=client_id),
        filings=prior)
    decision = ecr_sequence.decide_returns(
        month, members=ecr_filings.members_from_ecr(ecr), filings=prior)
    # THE MONTH'S SETTLED RETURN, as a row, and only when the month needs nothing further. `prior` is a list of RecordedFiling
    # dataclasses, which have no `.get`: this line called it, so the hand-off raised AttributeError for every client the moment
    # any return was recorded for it, and the panel could never show one (found under POST-A-518). A Regular that is submitted
    # but not approved, or a month that still needs a Supplementary or a Revised, keeps the record form on the screen.
    epf_recorded = (ecr_filings.settled_filing_for_month(
        db, firm_id=firm_id, client_id=client_id, wage_month=month)
        if decision.nothing_to_file else None)

    # What has already been recorded for this month, so the screen shows a
    # settled obligation as settled rather than asking for it again.
    recorded = remittances.read(db, firm_id=firm_id, client_id=client_id,
                                wage_month=month)
    esic_recorded = next((r for r in recorded
                          if r.get("scheme") == remittances.ESIC), None)
    epf_paid = next((r for r in recorded if r.get("scheme") == remittances.EPF), None)
    pt_recorded = {(r.get("state") or "").strip().upper(): r for r in recorded
                   if r.get("scheme") == remittances.PROFESSIONAL_TAX}

    # ── professional tax, per state ─────────────────────────────────────────
    # Summed from the SLIPS, not from the run header: payroll_runs.total_pt_paise
    # is one number for the month, and one number cannot be paid when a client
    # has staff in two states. The state comes off the employee, which is where
    # _compute_pt reads it from too.
    pt_by_state: dict[str, int] = {}
    pt_heads: dict[str, int] = {}
    chennai_paise = chennai_heads = 0
    unattributed = 0
    for slip in slips:
        pt = int(slip.get("pt_paise") or 0)
        if pt <= 0:
            continue
        emp = by_id.get(slip.get("employee_id")) or {}
        state = (emp.get("pt_state") or "").strip().upper()
        if not state:
            # _compute_pt cannot withhold without a state, so this should be
            # unreachable — REPORTED rather than dropped, because a deduction
            # nobody can attribute is money withheld from an employee that no
            # authority will be paid.
            unattributed += pt
            continue
        pt_by_state[state] = pt_by_state.get(state, 0) + pt
        pt_heads[state] = pt_heads.get(state, 0) + 1
        if greater_chennai.is_inside(emp):
            chennai_paise, chennai_heads = chennai_paise + pt, chennai_heads + 1

    obligations = [
        handoff_domain.epf_obligation(
            wage_month=month,
            due_date=dates_in_force.epf_deposit(y, m).isoformat(),
            establishment_code=ident.get("epf_establishment_code"),
            identity_gaps=[g.note for g in identity_domain.ecr_gaps(ident)],
            file_totals=ecr.totals(),
            edli_paise=int(run.get("total_edli_paise") or 0),
            admin_paise=int(run.get("total_pf_admin_paise") or 0),
            problems=list(ecr.problems),
            filable=bool(ecr.is_filable),
            filename=ecr_file_name(month),
            blocking_months=list(sequence.blocking),
            sequence_note=sequence.note,
            required_returns=list(decision.required_returns),
            return_type_reason=decision.reason,
            interest_note=ecr_sequence.INTEREST_AND_DAMAGES_NOTE,
            recorded=epf_recorded,
            # The rate the payslips (and so the file) were built at, for the upload form's rate box (POST-A-520).
            employee_rate_bps=contribution_rate.rates(
                payroll_scope._fy_for_month(month), int(month[5:7]), contributions._client_pf(db, firm_id, client_id).reduced).employee_rate_bps,
            one_time_pf_wages=ecr.one_time_pf_wages(),
            payment_recorded=epf_paid,
        ),
        handoff_domain.esic_obligation(
            wage_month=month,
            contribution_period=esi_contribution_period(month),
            due_date=dates_in_force.esi_deposit(y, m).isoformat(),
            employer_code=ident.get("esic_employer_code"),
            identity_gaps=[g.note for g in identity_domain.esic_gaps(ident)],
            file_totals=esic.totals(),
            employee_share_paise=sum(int(s.get("esi_employee_paise") or 0)
                                     for s in slips),
            employer_share_paise=sum(int(s.get("esi_employer_paise") or 0)
                                     for s in slips),
            problems=list(esic.problems),
            filable=bool(esic.is_filable),
            filename=f"ESIC_{month.replace('-', '')}.csv",
            recorded=esic_recorded,
        ),
    ] + handoff_domain.professional_tax_obligations(
        wage_month=month,
        by_state=pt_by_state,
        headcount_by_state=pt_heads,
        registrations=pt_registrations,
        recorded_by_state=pt_recorded,
        greater_chennai=(chennai_heads, chennai_paise),
    ) + _fund_obligations(db, firm_id, client_id, month, slips, by_id, recorded)

    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="export", what="the hand-off pack of a run",
                                route="/api/payroll/runs/{run_id}/handoff", client_id=run_client)
    return {
        "run_id": run_id,
        "client_id": client_id,
        "month": month,
        "obligations": [o.to_dict() for o in obligations],
        "unattributed_pt_paise": unattributed,
        "disclaimer": "CA REVIEW REQUIRED — every filing below is made by you, "
                      "on the portal. Nothing here is transmitted, and nothing "
                      "here asks for a password or an OTP.",
    }


def esic_mapped_ip_check(*, run_id: str, body: MappedIPsIn, current_user: dict):
    """Who ESIC has mapped, against who is in this month's contribution file.

    THE RULE THIS ENFORCES IS ESIC'S OWN, and it is the reason the check is
    worth more than a nicety. The manual: "successful transaction only when all
    the Employees' (who are currently mapped in the system) details are entered
    perfectly". A file missing ONE insured person is not partially imported —
    the whole upload is rejected, after the CA has assembled it and waited.

    Nothing is transmitted and nothing is stored: the pasted list is compared
    and discarded. It is the portal's data about the client's own staff, and
    keeping a copy would make this product the second place it lives for no
    reason — the answer is wanted now, not next month.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reaches no portal.
    """
    db = _db()
    payroll_scope._assert_run_scope(db, current_user, run_id)
    _run, month, esic = _build_run_esic(db, current_user, run_id)
    return {
        "run_id": run_id,
        "month": month,
        "reconciliation": esic_mapped_ips.reconcile(
            mapped_raw=body.mapped_ips,
            file_ip_numbers=[m.ip_number for m in esic.members],
        ).to_dict(),
    }
