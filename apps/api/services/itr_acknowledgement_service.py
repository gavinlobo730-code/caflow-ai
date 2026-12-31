"""An income-tax return recorded as filed, and everything its acknowledgement settles."""
from __future__ import annotations

from typing import Optional
from fastapi import HTTPException
from core.permissions import can_user
from core.authz import can_access_client
from domain.day_text import day_text
from services.timeline_service import timeline_service
from models.itr_acknowledgement import AcknowledgementRequest


def _assert_filing_scope(current_user: dict, filing_id: str) -> dict:
    """Resolve an itr_filings row and 404 unless the caller may access its
    client. Shared by every endpoint addressed by filing_id (transition,
    save_version, acknowledge) — they all act on the same row."""
    from domain.income_tax.itr_workflow import get_filing
    filing = get_filing(current_user["firm_id"], filing_id)
    if not filing or not can_access_client(current_user, filing.get("client_id")):
        raise HTTPException(status_code=404, detail="Filing not found")
    return filing


def _filed_after_the_year_it_declares(financial_year: Optional[str], filing_date: str) -> None:
    """A return cannot have been filed before the year it declares has ended: the same rule `mark_filed` applies to the
    date it is given (`compliance_record_service._filed_date_for` refuses a date earlier than the obligation's period end),
    applied to the date the CA typed BEFORE it is stored, so the acknowledgement and the calendar cannot disagree about it.
    A label that is not a year is not judged here."""
    from domain.compliance.filed_day import year_end_not_yet_reached_on
    year_end = year_end_not_yet_reached_on(financial_year, filing_date)
    if year_end:
        raise HTTPException(400, detail=(
            f"A return for FY {financial_year} cannot have been filed before the year ended on {day_text(year_end)}. "
            "Check the date on the acknowledgement."))


def _close_the_obligation(current_user: dict, filing: dict, req: AcknowledgementRequest) -> dict:
    """Close the calendar's ITR obligation for the return whose acknowledgement was just recorded, and say what became
    of it. NEVER FAILS THE RECORDING: the acknowledgement is stored and the CA has said the return is filed. Whatever
    stops the obligation closing comes back in the answer for the screen to show and goes to the error reporter."""
    from core.observability import capture_soft_failure
    from services import itr_return_closes_obligation as closes
    firm_id = current_user["firm_id"]
    try:
        return closes.close_for_filed_return(
            firm_id=firm_id, client_id=filing.get("client_id") or "",
            financial_year=str(filing.get("financial_year") or ""), return_type=filing.get("return_type"),
            filed_date=req.filing_date, acknowledgement_number=req.acknowledgement_number, actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"))
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="itr_workspace.close_the_obligation",
                             firm_id=firm_id, client_id=filing.get("client_id"))
        return {"state": "not_closed", "closed": False, "obligation_id": None,
                "message": "The acknowledgement is recorded, but the compliance calendar could not be updated just now. "
                           "Mark the obligation filed from Compliance."}


def record_an_acknowledgement(*, filing_id: str, req: AcknowledgementRequest, current_user: dict) -> dict:
    """The return a person says is filed, recorded as filed: its number and day, the calendar's obligation, the losses it used and the days left to
    verify it. The route asks who may; the filing walk-through records through here too, with its own honest reference."""
    # M2 audit finding: row-addressed by filing_id, no client check at all.
    filing = _assert_filing_scope(current_user, filing_id)
    _filed_after_the_year_it_declares(filing.get("financial_year"), req.filing_date)
    from domain.income_tax.itr_workflow import record_filing_acknowledgement
    try:
        result = record_filing_acknowledgement(
            firm_id=current_user["firm_id"],
            filing_id=filing_id,
            acknowledgement_number=req.acknowledgement_number,
            filing_date=req.filing_date,
            actor_id=current_user["id"],
        )
        timeline_service.log(
            client_id=result.get("client_id", ""),
            category="tax",
            title="ITR filed",
            description=f"ITR filed — Ack: {req.acknowledgement_number}",
            severity="success",
            firm_id=current_user["firm_id"],
            entity_type="itr_filing", entity_id=filing_id,
        )
        # The year, the client and the kind of return come from the filing the scope check loaded, not from `result`: an
        # update that returns no row (the database's own answer is an empty list when it matched none) must not turn
        # into "the return names no client".
        # What the filed return used of each brought-forward loss is written back to the loss records (POST-A-073). It never fails the
        # recording; whatever it did not write comes back, loss by loss, with the reason.
        from services import bf_loss_service
        loss_records = bf_loss_service.write_back_filing(current_user, filing)
        _audit_the_loss_records(current_user, filing, loss_records)
        # The thirty days to verify it start now (POST-A-908): a line on the calendar, or a sentence saying why there is none.
        from services import itr_verification_service
        countdown = itr_verification_service.start({**filing, **result}, current_user)
        return {
            **result, "compliance_obligation": _close_the_obligation(current_user, filing, req),
            "brought_forward_losses": loss_records, "verification": countdown}
    except ValueError as e:
        # The state-machine refusal (IT-23): a draft cannot be marked filed,
        # and an already-filed return cannot be silently re-acknowledged. Both
        # are the CA's to see, not a 500.
        raise HTTPException(400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


def _audit_the_loss_records(current_user: dict, filing: dict, loss_records: dict) -> None:
    """One audit event per loss record this acknowledgement changed. The row-level edit log records WHAT moved on a loss when the write is
    made under the person's own token; this is the intent-level record, written whatever client made the write, saying which return moved it
    and by how much. Non-fatal by construction (`log_event` never raises), and the acknowledgement does not wait on it."""
    from services.audit_service import log_event
    for r in loss_records.get("losses") or []:
        if r.get("state") != "written":
            continue
        log_event(current_user.get("firm_id") or "", "brought_forward_loss", str(r.get("loss_id") or ""), "update",
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  new_data={"itr_filing_id": filing.get("id"), "financial_year": filing.get("financial_year"),
                            "return_type": filing.get("return_type") or "original", "used_paise": r.get("used_paise"),
                            "requested_paise": r.get("requested_paise"),
                            # A use a person recorded by hand for the year, which this write replaced (absent when there was none).
                            **({"replaced_by_hand_paise": r["replaced_by_hand_paise"]} if r.get("replaced_by_hand_paise") else {})},
                  metadata={"reason": "an ITR acknowledgement was recorded; the loss record now shows what the return used"})
