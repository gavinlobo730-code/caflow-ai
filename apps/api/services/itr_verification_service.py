"""The thirty days after an income-tax return is filed: the line on the calendar, the reminders, and the record that ends them (POST-A-908).

`domain/income_tax/return_verification` is the rule. This keeps the two records in step: the filing (`itr_filings.verified_how` and
`verified_on`, migration 917), which says the return was verified, and an obligation on the compliance calendar, which counts down to the
last day so that the Deadlines screen, the client's calendar and the staff's own reminders carry it with no second reminder job.

* THE LINE IS ADDED WHEN THE ACKNOWLEDGEMENT IS RECORDED, one per return (its period is the day of filing, so an original and a revised
  return each have their own), and only while days are left: a return filed long ago and typed in today is asked about on its own screen,
  and is not put on the list as overdue. A return under the 2025 Act has no limit held and gets no line.
* IT IS CLOSED BY RECORDING THE VERIFICATION, never by ticking the line (`return_verification.refusal_to_close`, asked by the calendar's
  own door whichever screen it was reached from).
* TAKING A VERIFICATION BACK reopens the line, with the reason kept on it.

Nothing here fails the recording it follows: what the calendar did or did not do comes back as a sentence.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this records what the client did on the portal. It transmits nothing, and it asks for no
Aadhaar OTP and no portal password.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from domain.day_text import day_text
from domain.income_tax import itr_workflow, return_verification as rule
from repositories.compliance_records_repository import compliance_records_repo
from services.obligation_closure import (
    ALREADY_FILED, FROM_COMPLIANCE, NOT_ALLOWED, NOT_CLOSED, NOT_ON_THE_CALENDAR, answer, mark_filed_and_answer,
)

COMPLIANCE_TYPE = "Income Tax"
OBLIGATION_TYPE = rule.OBLIGATION_TYPE


def _label(filing: dict) -> str:
    kind = str(filing.get("return_type") or "original")
    return f"Verify the {'' if kind == 'original' else kind + ' '}income-tax return, FY {filing.get('financial_year')}"


def _line_of(firm_id: str, client_id: str, filing_date: str) -> Optional[dict]:
    """This return's line on the calendar, or None. Read through the firm-and-client listing, never by id alone."""
    return next((r for r in compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id, compliance_type=COMPLIANCE_TYPE,
                                                             include_practice=True)
                 if r.get("obligation_type") == OBLIGATION_TYPE and str(r.get("period_start") or "")[:10] == filing_date), None)


def start(filing: dict, actor: Optional[dict], *, today: Optional[date] = None) -> dict[str, Any]:
    """Put the countdown for a return just recorded as filed on the calendar. Returns `{added, message}`."""
    firm_id, client_id = str(filing.get("firm_id") or ""), str(filing.get("client_id") or "")
    try:
        filed, limit = str(filing.get("filing_date") or "")[:10], rule.last_day(filing)
        where = rule.position(filing, today or ist_today())
        if limit is None or where is None or where["state"] != rule.WAITING:
            return {"added": False, "message": (where or {}).get("sentence")}
        if _line_of(firm_id, client_id, filed) is None:
            from services.compliance_obligation_service import _audit_timeline_generate
            row = compliance_records_repo.create({
                "firm_id": firm_id, "client_id": client_id, "engagement_id": None, "compliance_type": COMPLIANCE_TYPE,
                "obligation_type": OBLIGATION_TYPE, "period_label": _label(filing), "period_start": filed, "period_end": filed,
                "due_date": limit.isoformat(), "status": "Not Started", "priority": "high", "notes": None})
            _audit_timeline_generate(firm_id, row, actor, source="income_tax_return_filed")
    except Exception as exc:                                    # noqa: BLE001 - the return is recorded; this is a reminder of what is left
        capture_soft_failure(exc, operation="itr_verification.start", firm_id=firm_id, client_id=client_id)
        return {"added": False, "message": "The return is recorded as filed, but its verification deadline could not be put on the calendar "
                                           "just now. Note it: the client has thirty days from filing to verify a return under the 1961 Act."}
    return {"added": True, "message": f"{where['sentence']} It is on the client's deadlines until you record it as verified."}


def record(filing: dict, how: str, on: str, actor: dict, *, may_write_compliance: bool) -> dict[str, Any]:
    """Record how and when a filed return was verified, and close its line. Raises ValueError with a sentence when it may not be."""
    problem = rule.problem_with(filing, how, on)
    if problem:
        raise ValueError(problem)
    saved = itr_workflow.set_verification(str(filing["firm_id"]), str(filing["id"]), how, on)
    return {**saved, "verification": rule.position(saved, ist_today()), "compliance_obligation": _close(saved, actor, may_write_compliance)}


def _close(filing: dict, actor: dict, may_write_compliance: bool) -> dict[str, Any]:
    firm_id, client_id, filed = str(filing["firm_id"]), str(filing["client_id"]), str(filing["filing_date"])[:10]
    try:
        line = _line_of(firm_id, client_id, filed)
        if line is None:
            return answer(NOT_ON_THE_CALENDAR, "No countdown was on the calendar for this return, so there was none to close.")
        from domain.practice.compliance_overdue import is_settled
        if is_settled(line.get("status")):
            return answer(ALREADY_FILED, "The countdown was already closed.", line.get("id"))
        if not may_write_compliance:
            return answer(NOT_ALLOWED, "Your access does not include Compliance, so the countdown was left on the calendar. Someone with "
                                       "Compliance access can close it there now that the verification is recorded.")
        return mark_filed_and_answer(
            line, what=f"verification deadline for FY {filing.get('financial_year')}", operation="itr_verification.close", firm_id=firm_id,
            client_id=client_id, compliance_type=COMPLIANCE_TYPE, filed_date=str(filing["verified_on"])[:10],
            arn=filing.get("acknowledgement_number"), actor=actor)
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="itr_verification.close", firm_id=firm_id, client_id=client_id)
        return answer(NOT_CLOSED, f"The verification is recorded, but the calendar could not be updated just now. {FROM_COMPLIANCE}")


def take_back(filing: dict, reason: str, actor: dict, *, may_write_compliance: bool) -> dict[str, Any]:
    """Clear a verification recorded in error and put its line back, with the reason. Raises ValueError with a sentence when it cannot."""
    why = (reason or "").strip()
    if not why:
        raise ValueError("Say why the verification is being taken back. The reason is kept in the audit log.")
    if not filing.get("verified_on"):
        raise ValueError("No verification is recorded on this return, so there is nothing to take back.")
    saved = itr_workflow.set_verification(str(filing["firm_id"]), str(filing["id"]), None, None)
    firm_id, client_id, filed = str(filing["firm_id"]), str(filing["client_id"]), str(filing["filing_date"])[:10]
    said = answer(NOT_ON_THE_CALENDAR, "No countdown was on the calendar for this return.")
    try:
        line = _line_of(firm_id, client_id, filed)
        from domain.practice.compliance_overdue import is_filed
        if line is not None and is_filed(line.get("status")):
            if may_write_compliance:
                from services.compliance_record_service import ComplianceRecordService
                ComplianceRecordService().reopen_record(line["id"], why, firm_id=firm_id, actor=actor, its_record_was_taken_back=True)
                said = {"state": "reopened", "closed": False, "obligation_id": line.get("id"),
                        "message": f"The countdown is back on the calendar, due {day_text(line.get('due_date'))}."}
            else:
                said = answer(NOT_ALLOWED, "Your access does not include Compliance, so the calendar still shows this return as verified. "
                                           "Someone with Compliance access can take it back here again.", line.get("id"))
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="itr_verification.take_back", firm_id=firm_id, client_id=client_id)
        said = answer(NOT_CLOSED, "The verification was taken back, but the calendar could not be updated just now.")
    if saved.get("status") == "filed" and said["state"] == NOT_ON_THE_CALENDAR:
        started = start(saved, actor)
        said = answer("added" if started["added"] else NOT_ON_THE_CALENDAR, started["message"] or said["message"])
    return {**saved, "verification": rule.position(saved, ist_today()), "compliance_obligation": said}
