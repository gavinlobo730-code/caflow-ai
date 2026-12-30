"""
Compliance Record Engine.
Manages compliance records lifecycle: Not Started → Filed.
Risk scoring and client health scores.
"""
from datetime import date, timedelta
from typing import Optional

from core.exceptions import ValidationError, NotFoundError
from core.ist_clock import ist_date_of, ist_now, ist_today
from core.observability import capture_soft_failure
from domain import compliance_engine as ce
from domain.day_text import day_text
from repositories.compliance_records_repository import compliance_records_repo
from repositories.client_repository import client_repo
from core import db_provider
from domain.practice.compliance_overdue import FILED, NOT_REQUIRED, is_filed, is_overdue, is_settled

# Valid status transitions. Phase 4.4 adds the terminal Filed -> Completed step
# (Module D progression: ... -> Ready To File -> Filed -> Completed).
VALID_TRANSITIONS: dict[str, list[str]] = {
    "Not Started": ["Awaiting Documents", "In Progress", "Overdue"],
    "Awaiting Documents": ["In Progress", "Overdue"],
    "In Progress": ["Ready For Review", "Awaiting Documents", "Overdue"],
    "Ready For Review": ["Ready To File", "In Progress"],
    "Ready To File": ["Filed"],
    "Filed": ["Completed"],
    "Completed": [],
    "Overdue": ["In Progress", "Awaiting Documents"],
    # Reached and left only through `mark_not_required` / `mark_required_again`, each with a written reason (POST-A-267, item 4): no
    # ordinary move goes to it or from it, so it is in no list above and leads nowhere here.
    "Not Required": [],
}


#: The obligations that can be reopened after they were recorded as filed (POST-A-267, item 3): the statutory DEPOSITS, and the
#: professional tax returns, ESI's Form 8B and the labour annual return, which leave no filing record either (POST-B-152, POST-A-905). A deposit
#: closes no period and has no filing record behind it (a payment register entry at most, and that entry stays where it is), so
#: taking the calendar line back contradicts nothing. Every other obligation that can reach Filed has a record behind it (a GST
#: return's `filings` row is what locks the period, an ITR's acknowledgement, a TDS statement, an MCA filing), and reopening only
#: the calendar line would leave the two disagreeing, so those are refused in words.
REOPENABLE_OBLIGATION_TYPES = frozenset({
    "ESI_DEPOSIT", "EPF_DEPOSIT", "TDS_SALARY_DEPOSIT", "TDS_NON_SALARY_DEPOSIT", "ADVANCE_TAX",
    "PT_MH_DEPOSIT", "PT_MH_YEARLY_DEPOSIT", "PT_KA_DEPOSIT", "PT_KA_RETURN", "PT_WB_DEPOSIT", "PT_WB_RETURN", "PT_TN_CHENNAI_DEPOSIT",
    "PT_JH_DEPOSIT", "PT_MP_DEPOSIT", "PT_MP_RETURN", "PT_PB_RETURN", "PT_TR_DEPOSIT",
    "ESI_FORM_8B",
    "LABOUR_ANNUAL_RETURN",
    *ce.LWF_OBLIGATION_TYPES.values(),
})

#: A reopened obligation goes back to the step before Filed, from which the ordinary mark-filed move records it again.
REOPENED_STATUS = "Ready To File"

MAX_REOPEN_REASON_CHARS = 500

#: The obligations a CA may record as NOT REQUIRED of the client (POST-A-267, item 4). Advance tax alone: the calendar generates all four
#: instalments for every client with the engagement, and whether a client owes an instalment turns on facts the calendar does not hold
#: (a §44AD or §44ADA assessee pays the whole amount by 15 March, §211(1)(b)). Every other generated obligation follows from a
#: registration or an engagement the client has, and one that does not apply is corrected there, not hidden here. The product holds
#: no threshold and decides nothing: the CA states the reason.
#:
#: And the two monthly TDS deposits, for a month in which NO TAX WAS DEDUCTED (POST-A-674): Rule 30(2) has "all sums deducted" paid by
#: the seventh, so such a month owes nothing, while the engagement that generates it is right. The door asks the books first
#: (`services/tds_month_books`) and refuses a month in which they hold tax, a month not yet over and a draft payroll run; what it
#: records is the CA's statement that nothing was deducted, and never whether anything should have been.
#:
#: And the quarterly TDS statements 24Q, 26Q and 27Q, for a quarter in which NO TAX WAS DEDUCTED (POST-A-673): section 200(3) of the
#: 1961 Act asks the statement of a person "deducting any sum", after paying the tax deducted, and section 397(3)(b) of the 2025 Act
#: likewise, with no words like Rule 29C(5)'s "irrespective of the fact that no tax has been deducted". The same door asks the books
#: for the quarter (`services/tds_month_books`). 27EQ is not here: the product computes no TCS, so its books cannot answer.
#:
#: And GSTR-8 and GSTR-5 (POST-A-852): section 52(4) asks the first of an operator "who collects the amount", so a month in which nothing was
#: collected owes none; and the second is listed for the longest a non-resident's registration can last (section 27(1)), so a month after it
#: ended owes none. Neither fact is in the books, so there is no door to ask: the CA states it.
#:
#: And the labour annual return (POST-C-143): it is listed where the client's records show ten or more staff and more than one State, and the
#: Central rules ask it of an establishment "having departments or branches in more than one State", which only the CA can confirm.
NOT_REQUIRABLE_OBLIGATION_TYPES = frozenset({"ADVANCE_TAX", "TDS_SALARY_DEPOSIT", "TDS_NON_SALARY_DEPOSIT",
                                             "TDS24Q", "TDS26Q", "TDS27Q", "GSTR5", "GSTR8", "LABOUR_ANNUAL_RETURN"})

#: The monthly TDS deposits among them, whose door reads the books before it records.
NO_TAX_DEDUCTED_OBLIGATION_TYPES = frozenset({"TDS_SALARY_DEPOSIT", "TDS_NON_SALARY_DEPOSIT", "TDS24Q", "TDS26Q", "TDS27Q"})

#: Where an obligation goes when a "not required" record is taken back: the start, from which its due date says whether it is late.
REQUIRED_AGAIN_STATUS = "Not Started"


def _reason_or_refuse(reason: Optional[str], empty: str) -> str:
    why = (reason or "").strip()
    if not why:
        raise ValidationError("reason", empty)
    if len(why) > MAX_REOPEN_REASON_CHARS:
        raise ValidationError("reason", f"The reason is too long: keep it to {MAX_REOPEN_REASON_CHARS} characters.")
    return why

#: What a person is told after a reopen about the payment record that closed the obligation, which a reopen never touches. Per type,
#: because the truth differs: some closers re-close from a record that still stands, and a TDS challan recorded in error is retracted
#: on the Challans tab (POST-A-362) before the month is reopened.
#: A type without an entry here cannot be added to `REOPENABLE_OBLIGATION_TYPES` (a test).
_PT_AFTERMATH = "Nothing closes it again by itself: record it as filed when it is."
REOPEN_AFTERMATH: dict[str, str] = {
    "PT_MH_DEPOSIT": _PT_AFTERMATH, "PT_MH_YEARLY_DEPOSIT": _PT_AFTERMATH, "PT_KA_DEPOSIT": _PT_AFTERMATH,
    "PT_KA_RETURN": _PT_AFTERMATH, "PT_WB_DEPOSIT": _PT_AFTERMATH, "PT_WB_RETURN": _PT_AFTERMATH,
    "PT_TN_CHENNAI_DEPOSIT": _PT_AFTERMATH,
    **dict.fromkeys(("PT_JH_DEPOSIT", "PT_MP_DEPOSIT", "PT_MP_RETURN", "PT_PB_RETURN", "PT_TR_DEPOSIT"), _PT_AFTERMATH),
    **dict.fromkeys(ce.LWF_OBLIGATION_TYPES.values(), _PT_AFTERMATH),
    "ESI_DEPOSIT": "A payment record that closed it, if there was one, is still there: retract it on the payroll hand-off if it was "
                   "wrong. Nothing closes it again by itself.",
    "EPF_DEPOSIT": "A payment record that closed it, if there was one, is still there: retract it on the payroll hand-off if it was "
                   "wrong. Nothing closes it again by itself.",
    "ESI_FORM_8B": "Nothing closes it again by itself: record it as filed when it is.",
    "LABOUR_ANNUAL_RETURN": "Nothing closes it again by itself: record it as filed when it is.",
    "TDS_SALARY_DEPOSIT": "The salary challans that closed it are remembered on the month, so while only those same challans name "
                          "it, recording another salary challan for the month does not close it again; a different one that pays "
                          "it on time does, or you can mark it filed from Compliance with the date it really went. If a challan "
                          "was recorded in error, retract it on the Challans tab first (someone who may write TDS records can): that reopens "
                          "the month it closed.",
    "TDS_NON_SALARY_DEPOSIT": "The challans that closed it are remembered on the month, so while only those same challans cover it, "
                              "recording another challan for the quarter does not close it again; a different challan covering it "
                              "does, or you can mark it filed from Compliance with the date it really went. If a challan was "
                              "recorded in error, retract it on the Challans tab first (someone who may write TDS records can): that reopens "
                              "exactly the months it closed.",
    "ADVANCE_TAX": "The tax that closed it is still in the advance-tax register, and the next save of that register closes the "
                   "instalment again if the tax recorded there still covers it, so correct the register entry first.",
}


def _assert_return_period_has_ended(record: dict) -> None:
    """apex-overview-practice-02: a RETURN cannot be marked Filed before its
    own period has ended — a June GSTR-3B filed in May is nonsensical however
    the button was reached. `RETURN_OBLIGATION_TYPES` (services/
    compliance_obligation_service.py, the obligation-type vocabulary's home)
    is the one list of which obligation types this reaches; PMT-06, the
    monthly TDS deposit and advance tax are deliberately not in it, because
    those are lawfully paid mid-period.

    A manual record (no `obligation_type` — Module D's own create_record
    never sets one) is never a return by this test, so a CA's own free-form
    compliance_type entries are untouched."""
    # Lazy import: services/compliance_obligation_service.py already imports
    # this module (lazily, inside its own functions, for exactly this
    # reason), so this mirrors the existing services-from-domain pattern
    # `_audit_transition` uses two functions below for audit_service/
    # timeline_service rather than adding a new module-level cross-import.
    from services.compliance_obligation_service import RETURN_OBLIGATION_TYPES
    obligation_type = record.get("obligation_type")
    if obligation_type not in RETURN_OBLIGATION_TYPES:
        return
    period_end = record.get("period_end")
    if not period_end:
        return  # compliance_records.period_end is DATE NOT NULL; nothing to check if a row somehow lacks one
    period_end_d = date.fromisoformat(str(period_end)[:10])
    if ist_today() < period_end_d and ist_today().isoformat() < _earliest_filing_day(record):
        raise ValidationError(
            "status",
            f"Cannot mark this {obligation_type} record Filed before its own "
            f"period ends on {day_text(period_end_d)}. A return declares a "
            f"period that has not closed yet."
        )


def _assert_its_verification_is_recorded(record: dict) -> None:
    """The thirty days to verify an income-tax return end when the verification is recorded on the return, not when the line is ticked
    (POST-A-908): the return's own record says how and on which day, and that decides the day it counts as filed."""
    from domain.income_tax import itr_workflow, return_verification
    if record.get("obligation_type") != return_verification.OBLIGATION_TYPE:
        return
    refusal = return_verification.refusal_to_close(
        record, itr_workflow.list_itr_filings(str(record.get("firm_id") or ""), str(record.get("client_id") or "")))
    if refusal:
        raise ValidationError("status", refusal)


def _gst_filings():
    """The service that owns the GST filing rows: its map of which obligation closes which return, its earliest day and its writer."""
    from services import gst_filing_record_service
    return gst_filing_record_service


def _earliest_filing_day(record: dict) -> str:
    """The first day this obligation's return could have been filed: its period's end, or earlier for a GSTR-1 or GSTR-3B
    where the client's registrations show one of GSTN's exceptions (a casual taxable person, a registration that ended
    inside the period). `gst_filing_record_service.earliest_filing_day` is the rule and says what was read; asked only
    once the period's end has already refused, so an ordinary filing reads no registration."""
    filings = _gst_filings()
    end = str(record.get("period_end") or "")[:10]
    start = str(record.get("period_start") or "")[:10]
    filing_type = filings.FILING_TYPE_FOR_RETURN.get(str(record.get("obligation_type") or ""))
    if not filing_type or len(start) != 10 or len(end) != 10:
        return end
    held = filings.registrations_of(_filing_db(), record.get("firm_id") or "", record.get("client_id") or "")
    return filings.earliest_filing_day(filing_type, start, end, held)


def clean_filed_date(v: object, what: str = "The date filed") -> str:
    """YYYY-MM-DD, a real date, and not in the future (IST).

    The shape check keeps a typo out of `filings.filed_date`, which is a DATE
    column — without it a malformed value is a 500 from Postgres rather than a
    422 the CA can act on. The future check is the same reasoning as the value
    itself: a return cannot have been filed tomorrow, and this is the field the
    audit reads to say when it went. IST, because a filing date is an Indian
    calendar date. Raises ValueError with the sentence, so a Pydantic validator
    and the service can both use it — the two doors that take a date.

    THE SENTENCE NAMES THE DATE IN WORDS, NOT A COLUMN (POST-A-392). It said "filed_date cannot be in the future", and the doors that
    reuse it patched the column they take into it ("filing_date", "original_filing_date"). `what` is the date's name as a person reads
    it ("The filing date", "The earlier return's filing date"), and a day after today names both days and says the day is India's, so
    a CA who gets past a screen's own box (or a caller that is not a screen) is told what to correct."""
    try:
        when = date.fromisoformat(str(v or "").strip())
    except ValueError as _cause:
        raise ValueError(f"{what} is not a date: write it as YYYY-MM-DD.") from _cause
    today = ist_today()
    if when > today:
        raise ValueError(f"{what}, {when:%d %b %Y}, is after today's date in India, {today:%d %b %Y}: a return cannot have been "
                         f"filed on a day that has not come.")
    return when.isoformat()


def year_end_not_yet_reached_on(financial_year: Optional[str], filed_on: str) -> Optional[str]:
    """The last day of `financial_year` when `filed_on` is EARLIER than it (so the return cannot have been filed on that date), else None.

    A return for a financial year cannot have been filed before the year ended (the same rule `_filed_date_for` applies to the period
    end of an obligation, and `mark_filed` to the date it is given). This is the rule asked of the date a CA types into a filing
    BEFORE it is stored, by the two screens that store one themselves (the ITR acknowledgement and the MCA filing), so the filing and
    the compliance calendar cannot disagree about it. A label that is not a year is not judged (None): nothing is known to compare."""
    from core.ist_clock import fy_bounds, normalise_fy_label
    try:
        # Normalised first: `fy_bounds` reads the first four characters and ignores the rest, so "2025-99" would be judged as FY 2025-26.
        year_end = fy_bounds(normalise_fy_label(str(financial_year or "")))[1]
    except ValueError:
        # A label that is not a financial year is not judged (docstring): there is nothing to compare the date with.
        return None
    return year_end if str(filed_on)[:10] < year_end else None


def _closes_a_gst_period(record: dict) -> bool:
    """Whether recording this obligation as filed closes a GST period — the
    two returns of supplies, GSTR-1 and GSTR-3B. Asked of the service that owns
    the map, never restated here."""
    return str(record.get("obligation_type") or "") in _gst_filings().FILING_TYPE_FOR_RETURN


def _sent_back(record: dict, new_status: str) -> dict:
    """The count on the row where this move sends work back from its reviewer, the one that goes from Ready For Review to In Progress, so the preparer's
    year can say it (POST-B-344, migration 926)."""
    if record["status"] == "Ready For Review" and new_status == "In Progress":
        return {"review_returns": int(record.get("review_returns") or 0) + 1}
    return {}


def _filed_date_for(record: dict, data: dict) -> Optional[str]:
    """The date this obligation was filed on, as the CA said it.

    For a GSTR-1 or GSTR-3B the date is REQUIRED and is never defaulted. The
    filing is what `journal_period_lock_reason` reads, and the lock message
    tells the CA "this return was filed on <date>" — a date the software made up
    because nobody typed one is a fact about the portal it does not hold. The
    calendar path (`PATCH /calendar/{id}/filed`) has always required it; this
    path used to stamp today and lock nothing. Every other obligation keeps the
    old behaviour (the caller may omit it and today is recorded), because it
    closes no period and the date is a convenience there.

    A return cannot be filed before the period it declares has ended, so a date
    earlier than `period_end` is refused for every return type — the same rule
    `_assert_return_period_has_ended` applies to the clock, applied to the date
    somebody typed."""
    given = data.get("filed_date")
    filed: Optional[str]
    if given:
        try:
            filed = clean_filed_date(given)
        except ValueError as e:
            raise ValidationError("filed_date", str(e)) from e
    else:
        filed = record.get("filed_date") or None
    if filed is None:
        if _closes_a_gst_period(record):
            raise ValidationError(
                "filed_date",
                f"Say the date this {record.get('obligation_type')} was filed on the "
                f"portal. Recording it closes the period for new entries, and the "
                f"lock message quotes the date — so it is asked for, not assumed.")
        return None
    from services.compliance_obligation_service import RETURN_OBLIGATION_TYPES
    period_end = record.get("period_end")
    if (record.get("obligation_type") in RETURN_OBLIGATION_TYPES and period_end
            and str(filed)[:10] < str(period_end)[:10]
            and str(filed)[:10] < _earliest_filing_day(record)):
        raise ValidationError(
            "filed_date",
            f"A return cannot have been filed on {day_text(filed)}, before the "
            f"period it declares ended on {day_text(period_end)}.{_earlier_only_for(record)}")
    return str(filed)[:10]


def _earlier_only_for(record: dict) -> str:
    """GSTN's exceptions beside the refusal of a GST return's date, in the workspace door's words; nothing for any other return."""
    gst = _gst_filings()
    filing_type = gst.FILING_TYPE_FOR_RETURN.get(str(record.get("obligation_type") or ""))
    return gst.earlier_only_for(filing_type, str(record.get("period_start") or "")[:10], str(record.get("period_end") or "")[:10]) if filing_type else ""


# The handle the `filings` row is written through, or None where there is
# no database (mock mode). One function so a test can hand in a double.
_filing_db = db_provider.request_db_or_none


def _close_the_period(record: dict, filed_date: Optional[str], arn: Optional[str]) -> dict:
    """Record the filing this obligation stands for, so the books inside its
    period stop moving — and say what happened either way.

    WHAT WAS WRONG (gst-27, practice_management-15, frontend_ux-26)
        Mark Filed on /deadlines and on the client's Compliance tab walked a
        `compliance_records` row to Filed and wrote nothing else. The only
        table `journal_period_lock_reason` reads is `public.filings`, so a
        return the CA had just told the product was filed did NOT lock its
        period — the books could still move under a return already at the
        government. GST-14 fixed that for the `/gst` tracker
        (`compliance_calendar`) and left these two doors, which are the ones a
        CA uses, open. Two trackers, one return, opposite answers.

    It is asked from `update_record`, the ONE place an obligation becomes
    Filed, so `mark-filed`, `transition` and `PATCH /compliance-records` all
    record the filing rather than each remembering to.

    The result is ALWAYS a dict with the same four keys, `recorded` false where
    nothing was written and `reason` saying why — a tick that closed nothing has
    to be visible, per type, exactly as on the calendar path. Nothing is
    swallowed: a failure to write the row propagates and the obligation stays
    where it was, because "Filed but unlocked" is the defect and an open
    obligation the CA can retry is not.
    """
    filings = _gst_filings()
    otype = str(record.get("obligation_type") or "")
    if not _closes_a_gst_period(record):
        return {"recorded": False, "reason": filings.not_recorded_reason(otype),
                "locked_from": None, "locked_to": None}
    db = _filing_db()
    if db is None:
        return {"recorded": False,
                "reason": "Recording a filing needs the database, so no period was locked.",
                "locked_from": None, "locked_to": None}
    row = filings.record_obligation_filing(db, record=record, filed_date=filed_date or "", arn=arn)
    if not row:
        return {"recorded": False,
                "reason": "This obligation carries no period dates, so there is no period to lock.",
                "locked_from": None, "locked_to": None}
    return {"recorded": True, "reason": None,
            "locked_from": row["period_start"], "locked_to": row["period_end"]}


def _compute_risk_score(record: dict) -> int:
    """Compute risk score (0-100) integer. Never float."""
    status = record["status"]
    due = record["due_date"]
    updated = record.get("updated_at", record["created_at"])

    # Settled owes nothing: "Completed" is the terminal step after Filed and a past date does not make it late.
    if is_settled(status):
        return 0

    today_d = ist_today()
    due_d = date.fromisoformat(due[:10])
    days_until_due = (due_d - today_d).days

    # Before the "Ready To File" answer: a return that is prepared and has missed its date is the most urgent thing to file, and the
    # health score already counts it as late (`is_overdue`), so its risk cannot be the lowest one in the module.
    if is_overdue(record, today_d):
        return 90  # CRITICAL
    if status == "Ready To File":
        return 20

    if days_until_due <= 7:
        return 75  # HIGH

    if status == "Awaiting Documents":
        # The Indian day the row was last updated. `updated[:10]` is the UTC day, a day early for an update made between 00:00 and 05:30
        # IST, which made a record untouched for 13 days read as 14 and tip to AT RISK a day early (POST-A-251: the stamp was copied into
        # `updated` first, which is why the rule that reads the name at the slice did not see it). `updated_at` moves on EVERY edit of the
        # row and not only on a status change, so this is "days since the record was last touched"; a true days-in-this-status rule would
        # need a status-change column that does not exist.
        updated_d = ist_date_of(updated)
        if updated_d is not None and (today_d - updated_d).days >= 14:
            return 60  # AT RISK

    if status in ("Not Started", "In Progress"):
        if days_until_due <= 14:
            return 50
        return 25

    return 30


def _audit_transition(record: dict, old_status: str, new_status: str,
                      firm_id: Optional[str], actor: Optional[dict]) -> None:
    """Record a compliance status transition in the firm audit log + client timeline.
    Best-effort: never raises (compliance work must not be blocked by logging)."""
    actor = actor or {}
    try:
        from services.audit_service import log_event
        log_event(firm_id or record.get("firm_id") or "", "compliance_record", record["id"],
                  "status_change", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
                  old_data={"status": old_status}, new_data={"status": new_status},
                  metadata={"compliance_type": record.get("compliance_type"),
                            "obligation_type": record.get("obligation_type")})
    except Exception as exc:  # pragma: no cover - audit is non-fatal
        capture_soft_failure(exc, operation="compliance.status_change.audit", record_id=record["id"])
    try:
        from services.timeline_service import timeline_service
        timeline_service.log(record.get("client_id", ""), "compliance",
                             f"Compliance {new_status}",
                             f"{record.get('period_label') or record.get('compliance_type') or 'An obligation'}: {old_status} → {new_status}",
                             "success" if is_filed(new_status) else "info",
                             firm_id=firm_id or record.get("firm_id", ""),
                             entity_type="compliance_record", entity_id=record["id"])
    except Exception as exc:  # pragma: no cover
        capture_soft_failure(exc, operation="compliance.status_change.timeline", record_id=record["id"])


class ComplianceRecordService:

    def list_records(
        self,
        firm_id: Optional[str] = None,
        client_id: Optional[str] = None,
        status: Optional[str] = None,
        compliance_type: Optional[str] = None,
        exclude_statuses: Optional[list[str]] = None,
        due_from: Optional[str] = None,
        due_to: Optional[str] = None,
    ) -> list[dict]:
        records = compliance_records_repo.find_all(
            firm_id=firm_id,
            client_id=client_id,
            status=status,
            compliance_type=compliance_type,
            exclude_statuses=exclude_statuses,
            due_from=due_from,
            due_to=due_to,
        )
        return [{**r, "risk_score": _compute_risk_score(r)} for r in records]

    def get_record(self, record_id: str, firm_id: Optional[str] = None) -> dict:
        r = compliance_records_repo.find_by_id(record_id, firm_id=firm_id)
        if not r:
            raise NotFoundError("ComplianceRecord", record_id)
        # Tenant isolation: reject cross-firm access
        if firm_id and r.get("firm_id") and r["firm_id"] != firm_id:
            raise NotFoundError("ComplianceRecord", record_id)
        return {**r, "risk_score": _compute_risk_score(r)}

    def create_record(self, data: dict, firm_id: str) -> dict:
        client_id = data["client_id"]
        compliance_type = data["compliance_type"]
        period_start = data.get("period_start") or ""
        # App-level dedup for the manual-create path: the generator's
        # (obligation_type, period_start) uniqueness (migration 108) doesn't
        # apply here since manual records never set obligation_type — without
        # this check a CA could freely create duplicate periods for the same
        # client/compliance_type. Only enforced when a real period is supplied
        # (an empty period carries no dedup meaning). DB-backed by migration
        # 168's partial index.
        if period_start:
            existing = compliance_records_repo.find_all(
                firm_id=firm_id, client_id=client_id, compliance_type=compliance_type)
            if any(str(r.get("period_start") or "")[:10] == str(period_start)[:10] for r in existing):
                raise ValidationError(
                    "period_start",
                    f"A {compliance_type} compliance record for this client and period already exists.")
        # compliance_records.period_start and period_end are DATE NOT NULL
        # (migration 003). This wrote "" for a missing period, which Postgres
        # answers with 22007 invalid_input_syntax_for_type_date and rejects the
        # WHOLE insert — and None would fail the same insert with 23502. So a
        # manual record with no period has never been creatable against the
        # real database, in either direction; the mock suite asserted that it
        # was because an in-memory dict takes any value. Refusing here is what
        # production has always enforced, said out loud.
        period_end = data.get("period_end") or ""
        due_date = data.get("due_date") or ""
        # due_date is DATE NOT NULL with no default as well (migration 003), and the route's model carries it as
        # Optional, so an omitted one reached the insert as None and came back as a 500 (23502). Said in words, here.
        missing = [n for n, v in (("period_start", period_start),
                                  ("period_end", period_end),
                                  ("due_date", due_date)) if not v]
        if missing:
            raise ValidationError(
                missing[0],
                "A compliance record needs a period and a due date: give period_start, "
                "period_end and due_date as dates (YYYY-MM-DD). The obligation generator "
                "derives them from the financial year; a record created by hand "
                "has to state them, because the table requires them."
            )
        # A record is not BORN filed. `update_record` is the one place an
        # obligation becomes Filed, because that is where the filing is recorded
        # and the period closed; creating a record already in a terminal status
        # would be a second way to "Filed" that writes no filing and locks
        # nothing — the defect this service's Filed path was rewritten to end.
        if is_settled(data.get("status")):
            raise ValidationError(
                "status",
                f"A compliance record cannot be created as {data['status']}. Create it "
                f"open and mark it filed, which records the filing date and closes the "
                f"period, or record it as not required, which keeps the reason.")
        payload = {
            "firm_id": firm_id,  # Always from current_user, never from request body
            "client_id": client_id,
            # client_name is deliberately NOT written: production's
            # compliance_records has no such column, and PostgREST answers
            # PGRST204 to the whole insert rather than ignoring the key. It only
            # ever reached here as None — which the repository's None-filter
            # dropped — so it was one caller away from breaking every create.
            "compliance_type": compliance_type,
            # NOT NULL too: the key is PRESENT with None when the request omitted it, so a `.get(key, "")` default never
            # applied and the insert came back 23502.
            "period_label": data.get("period_label") or "",
            "period_start": period_start,
            "period_end": period_end,
            "status": data.get("status", "Not Started"),
            "due_date": due_date,
            "assigned_to": data.get("assigned_to"),
            "priority": data.get("priority", "medium"),
            "notes": data.get("notes"),
            "filed_date": None,
            "acknowledgement_no": None,
        }
        record = compliance_records_repo.create(payload)
        return {**record, "risk_score": _compute_risk_score(record)}

    def update_record(self, record_id: str, data: dict, firm_id: Optional[str] = None,
                      actor: Optional[dict] = None) -> dict:
        record = self.get_record(record_id, firm_id=firm_id)
        updates: dict = {}
        old_status = record["status"]
        new_status = None
        filing_date: Optional[str] = None

        if "status" in data:
            new_status = data["status"]
            allowed = VALID_TRANSITIONS.get(old_status, [])
            if new_status not in allowed:
                raise ValidationError(
                    "status",
                    f"Cannot transition from '{old_status}' to '{new_status}'. Allowed: {allowed}"
                )
            if new_status == "Filed":
                _assert_return_period_has_ended(record)
                _assert_its_verification_is_recorded(record)
                filing_date = _filed_date_for(record, data)
            updates["status"] = new_status
            updates.update(_sent_back(record, new_status))
            if new_status == "Filed":
                if filing_date:
                    updates["filed_date"] = filing_date
                elif not record.get("filed_date"):
                    # filed_date IS a date column, and a filing date is a date —
                    # a return is filed on a day, not at an instant. Reached
                    # only by an obligation that closes no GST period: for
                    # GSTR-1 and GSTR-3B the date was required above.
                    updates["filed_date"] = ist_today().isoformat()
            if new_status == "Completed" and not record.get("completed_at"):
                # completed_at is timestamptz, and this wrote a bare date.
                # Postgres accepts that — it parses '2026-09-08' as midnight in
                # the session's timezone — so nothing failed and the column
                # quietly recorded 00:00 UTC instead of when the work was
                # actually finished. Not a rejected write; a fabricated one,
                # which is harder to notice. ist_now() carries a real instant,
                # and its offset, so the stored UTC value is right and the
                # presentation rule (CLAUDE.md: report in IST) still applies at
                # the point of display.
                updates["completed_at"] = ist_now().isoformat()

        for field in ("notes", "assigned_to", "priority", "acknowledgement_no"):
            if field in data:
                updates[field] = data[field]

        # The filing is recorded BEFORE the obligation moves, so a failure
        # leaves the obligation open for a retry rather than Filed with its
        # period unlocked. record_filing is idempotent on the period, so the
        # retry writes the same row.
        filing_lock = None
        if new_status == "Filed":
            filing_lock = _close_the_period(
                record, updates.get("filed_date") or record.get("filed_date"),
                (updates.get("acknowledgement_no") or record.get("acknowledgement_no") or None))

        # RECORDING AN OBLIGATION FILED MAKES THE RECORD OF WHAT CLOSED IT UNTRUE (POST-A-362): the TDS closer remembers the challans it
        # closed a month on (`closing_tds_challan_ids`) and a person's reopen keeps that on purpose, but a person who then marks the month
        # filed from Compliance has closed it on a payment of their own, and the closer closing it AGAIN writes its new challans after
        # this. Left in place the old ids would let a later retraction reopen a month it did not close, and a failed write of the new ones
        # would leave the old as if they were current. Cleared in the same write as the filing, so there is no gap; only the move INTO
        # Filed clears it (Filed to Completed is the same closure).
        if new_status == "Filed" and record.get("closing_tds_challan_ids") is not None:
            updated = compliance_records_repo.update_clearing(
                record_id, firm_id or record.get("firm_id") or "", updates, clear=compliance_records_repo.CLEARABLE_RECORD,
                client_id=record.get("client_id"))
        else:
            updated = compliance_records_repo.update(record_id, updates, firm_id=firm_id or record.get("firm_id"),
                                                     client_id=record.get("client_id"))
        if not updated:
            raise NotFoundError("ComplianceRecord", record_id)

        # Module D/H: every status transition is audited + timelined (best-effort,
        # never blocks the mutation). Reuses the firm-wide audit_log + client timeline.
        if new_status and new_status != old_status:
            _audit_transition(record, old_status, new_status, firm_id, actor)
        out = {**updated, "risk_score": _compute_risk_score(updated)}
        if filing_lock is not None:
            # A RESPONSE-only key, never a column: what the caller must be able
            # to see about whether the period closed.
            out["filing_lock"] = filing_lock
        return out

    def reopen_record(self, record_id: str, reason: str, firm_id: Optional[str] = None,
                      actor: Optional[dict] = None, forget_what_closed_it: bool = False,
                      its_record_was_taken_back: bool = False) -> dict:
        """Take back a recorded filing on a DEPOSIT obligation (POST-A-267, item 3).

        Filed went only to Completed and Completed nowhere, so a closure made from a wrong payment record, or by a person who
        picked the wrong month, could never be corrected: the calendar kept saying a deposit was made that was not. This moves
        a Filed or Completed deposit obligation back to `REOPENED_STATUS`, clears the filing date, the acknowledgement number
        and the completion time, keeps the reason on the row's notes and in the audit log, and leaves everything else alone:
        a payment register entry that closed it is still there, and the answer says so, because reopening the calendar line
        does not retract a payment record and must not be mistaken for it. Refused in words for an obligation that is not
        filed, for a reason that is empty, and for a type with a filing record behind it (`REOPENABLE_OBLIGATION_TYPES`).

        A PERSON'S reopen keeps `closing_tds_challan_ids` (the TDS closer's "the same challans do not close it again" rule reads it);
        the retraction of a challan the month was closed on passes `forget_what_closed_it` so the month goes back to having no
        record, because the challans that remain are the register's to judge afresh and not a person's correction.

        `its_record_was_taken_back` is the one caller that reopens a line with a record behind it: a verification taken back on the
        income-tax return itself (`services/itr_verification_service`), which cleared that record first."""
        record = self.get_record(record_id, firm_id=firm_id)
        why = (reason or "").strip()
        if not why:
            raise ValidationError("reason", "Say why this obligation is being reopened. The reason is kept on the obligation "
                                            "and in the audit log.")
        if len(why) > MAX_REOPEN_REASON_CHARS:
            raise ValidationError("reason", f"The reason is too long: keep it to {MAX_REOPEN_REASON_CHARS} characters.")
        if not is_filed(record["status"]):
            raise ValidationError("status", f"This obligation is {record['status']}, not filed, so there is nothing to reopen.")
        otype = str(record.get("obligation_type") or "")
        if otype not in REOPENABLE_OBLIGATION_TYPES and not its_record_was_taken_back:
            raise ValidationError(
                "obligation_type",
                f"{record.get('period_label') or otype or 'This obligation'} cannot be reopened from here. Only the statutory "
                "deposits (PF, ESI, tax deducted at source and advance tax) can be: a return or a filing is kept as it was "
                "recorded, because reopening only the calendar line would leave it saying something else.")
        old = {"status": record["status"], "filed_date": record.get("filed_date"),
               "acknowledgement_no": record.get("acknowledgement_no"), "completed_at": record.get("completed_at"),
               "last_escalated_tier": record.get("last_escalated_tier"), "last_escalated_on": record.get("last_escalated_on")}
        actor = actor or {}
        note = f"Reopened on {day_text(ist_today())} by {actor.get('email') or 'a team member'}: {why}"
        notes = f"{record['notes']}\n{note}" if record.get("notes") else note
        updated = compliance_records_repo.update_clearing(
            record_id, firm_id or record["firm_id"], {"status": REOPENED_STATUS, "notes": notes},
            clear=compliance_records_repo.CLEARABLE + (compliance_records_repo.CLEARABLE_RECORD if forget_what_closed_it else ()),
            only_if_status=FILED, client_id=record.get("client_id"))
        if not updated:
            # The row was read as filed a moment ago, so it is gone, or somebody changed it in between (reopened it, or recorded
            # it as filed again with a new date). Writing over that would erase their change.
            if not compliance_records_repo.find_by_id(record_id, firm_id=firm_id or record["firm_id"]):
                raise NotFoundError("ComplianceRecord", record_id)
            raise ValidationError("status", "This obligation is no longer recorded as filed: somebody changed it just now. "
                                            "Look at it again before reopening.")
        try:
            from services.audit_service import log_event
            log_event(firm_id or record.get("firm_id") or "", "compliance_record", record["id"], "reopened",
                      actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
                      old_data=old, new_data={"status": REOPENED_STATUS, "reason": why},
                      metadata={"compliance_type": record.get("compliance_type"), "obligation_type": otype})
        except Exception as exc:  # audit is non-fatal and the note on the row is the durable copy, but a lost entry is reported
            capture_soft_failure(exc, operation="compliance.reopen.audit", record_id=record_id)
        try:
            from services.timeline_service import timeline_service
            timeline_service.log(record.get("client_id", ""), "compliance", "Compliance reopened",
                                 f"{record.get('period_label', '')}: {old['status']} → {REOPENED_STATUS} ({why})", "warning",
                                 firm_id=firm_id or record.get("firm_id", ""), entity_type="compliance_record",
                                 entity_id=record["id"])
        except Exception as exc:
            capture_soft_failure(exc, operation="compliance.reopen.timeline", record_id=record_id)
        return {**updated, "risk_score": _compute_risk_score(updated)}

    def mark_not_required(self, record_id: str, reason: str, firm_id: Optional[str] = None,
                          actor: Optional[dict] = None, books=None) -> dict:
        """Record that an obligation the calendar carries is not owed by this client (POST-A-267, item 4; migration 670).

        The calendar generates the four advance-tax instalments for every client with the engagement, while a §44AD or §44ADA
        assessee pays the whole amount by 15 March under §211(1)(b), so three of the four stood open and turned overdue
        with nothing that could take them off: "Filed" would claim a payment that was never made, and the only other way off the
        calendar was deleting a row the generator puts back. This is that third state. It is the CA's statement, not the
        product's: the product decides nothing about who owes what, holds no threshold, and asks for a written REASON, kept on the
        row's notes and in the audit log. It is offered only on the types in `NOT_REQUIRABLE_OBLIGATION_TYPES`, only on an open
        obligation (a filed one is reopened first, by its own door), and a person takes it back with `mark_required_again`.

        Written with the status it was read at as a condition, so a change made in between (somebody filed it) is not overwritten.

        A monthly TDS deposit (`NO_TAX_DEDUCTED_OBLIGATION_TYPES`, POST-A-674) is recorded only where the books hold no tax for its
        month: `books(record)` answers `(no_tax, sentence)` and is handed in by the caller (the route passes
        `services/tds_month_books`, which this layer may not import), and with no answer to ask the door refuses."""
        record = self.get_record(record_id, firm_id=firm_id)
        why = _reason_or_refuse(reason, "Say why this obligation is not required of the client. The reason is kept on the "
                                        "obligation and in the audit log.")
        otype = str(record.get("obligation_type") or "")
        if otype not in NOT_REQUIRABLE_OBLIGATION_TYPES:
            raise ValidationError(
                "obligation_type",
                f"{record.get('period_label') or otype or 'This obligation'} cannot be recorded as not required from here. Only an "
                "advance-tax instalment, a monthly TDS deposit or quarterly TDS statement in which no tax was deducted, a GSTR-8 for a month in which "
                "nothing was collected, a GSTR-5 for a month after the registration ended, or a labour annual return its State's rules ask for "
                "instead can be: every other obligation the "
                "calendar generates follows from the client's own registrations and engagements, so one that does not apply is "
                "corrected there.")
        if record["status"] == NOT_REQUIRED:
            raise ValidationError("status", "This obligation is already recorded as not required.")
        if is_filed(record["status"]):
            raise ValidationError("status", f"This obligation is {record['status']}: a recorded filing is not taken back by this. "
                                            "Reopen it first if the filing was recorded in error.")
        if otype in NO_TAX_DEDUCTED_OBLIGATION_TYPES:
            # The books first: a month whose books hold tax owes it, and a month not over, or with a draft run, may yet.
            if books is None:
                raise ValidationError("status", "What the books hold for this month could not be asked, so nothing can be recorded "
                                                "about it yet.")
            no_tax, sentence = books(record)
            if not no_tax:
                raise ValidationError("status", sentence)
        return self._move_with_reason(record, firm_id, actor, why, to_status=NOT_REQUIRED, verb="Recorded as not required",
                                      event="not_required", tone="info")

    def mark_required_again(self, record_id: str, reason: str, firm_id: Optional[str] = None,
                            actor: Optional[dict] = None) -> dict:
        """Take back a "not required" record: the obligation is owed after all, and goes back to Not Started, where its due date says
        whether it is late. The reason is kept beside the first one."""
        record = self.get_record(record_id, firm_id=firm_id)
        why = _reason_or_refuse(reason, "Say why this obligation is required after all. The reason is kept on the obligation and in "
                                        "the audit log.")
        if record["status"] != NOT_REQUIRED:
            raise ValidationError("status", f"This obligation is {record['status']}, not recorded as not required, so there is "
                                            "nothing to take back.")
        return self._move_with_reason(record, firm_id, actor, why, to_status=REQUIRED_AGAIN_STATUS, verb="Required again",
                                      event="required_again", tone="warning")

    def _move_with_reason(self, record: dict, firm_id: Optional[str], actor: Optional[dict], why: str, *, to_status: str,
                          verb: str, event: str, tone: str) -> dict:
        actor = actor or {}
        old_status = record["status"]
        note = f"{verb} on {day_text(ist_today())} by {actor.get('email') or 'a team member'}: {why}"
        notes = f"{record['notes']}\n{note}" if record.get("notes") else note
        updated = compliance_records_repo.update_clearing(
            record["id"], firm_id or record["firm_id"], {"status": to_status, "notes": notes}, clear=(),
            only_if_status=(old_status,), client_id=record.get("client_id"))
        if not updated:
            if not compliance_records_repo.find_by_id(record["id"], firm_id=firm_id or record["firm_id"]):
                raise NotFoundError("ComplianceRecord", record["id"])
            raise ValidationError("status", "Somebody changed this obligation just now. Look at it again before changing it.")
        try:
            from services.audit_service import log_event
            log_event(firm_id or record.get("firm_id") or "", "compliance_record", record["id"], event,
                      actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
                      old_data={"status": old_status}, new_data={"status": to_status, "reason": why},
                      metadata={"compliance_type": record.get("compliance_type"),
                                "obligation_type": record.get("obligation_type")})
        except Exception as exc:  # audit is non-fatal and the note on the row is the durable copy, but a lost entry is reported
            capture_soft_failure(exc, operation=f"compliance.{event}.audit", record_id=record["id"])
        try:
            from services.timeline_service import timeline_service
            timeline_service.log(record.get("client_id", ""), "compliance", f"Compliance {verb.lower()}",
                                 f"{record.get('period_label', '')}: {old_status} → {to_status} ({why})", tone,
                                 firm_id=firm_id or record.get("firm_id", ""), entity_type="compliance_record",
                                 entity_id=record["id"])
        except Exception as exc:
            capture_soft_failure(exc, operation=f"compliance.{event}.timeline", record_id=record["id"])
        return {**updated, "risk_score": _compute_risk_score(updated)}

    # Deterministic path from any open status to Filed, skipping the
    # documents-waiting branch (not applicable when a CA is asserting the
    # simple, terminal fact "this was filed").
    _FAST_FORWARD_PATH = ["In Progress", "Ready For Review", "Ready To File", "Filed"]

    def mark_filed(self, record_id: str, firm_id: Optional[str] = None,
                   actor: Optional[dict] = None, acknowledgement_no: Optional[str] = None,
                   filed_date: Optional[str] = None) -> dict:
        """R3.13e: one-click "mark as filed" for callers migrating off
        compliance_calendar's simple pending/filed model — walks the real
        multi-step workflow (VALID_TRANSITIONS) via its shortest path rather
        than bypassing it, so every intermediate step is still individually
        valid and still audited/timelined. A no-op if already Filed/Completed.

        Everything that can refuse the LAST step is asked BEFORE the first, so a
        refusal never leaves the obligation half-walked at "Ready To File". The
        date and the ARN ride on that last step — one update, one filings row —
        rather than the ARN being written afterwards, which is too late for the
        filing record that carries it."""
        record = self.get_record(record_id, firm_id=firm_id)
        if record["status"] == NOT_REQUIRED:
            raise ValidationError(
                "status", "This obligation is recorded as not required of the client, so it cannot be marked filed. If it is "
                          "owed after all, mark it required again first; that keeps both reasons on the obligation.")
        if is_filed(record["status"]):
            updated = {**record, "filing_lock": {
                "recorded": False, "locked_from": None, "locked_to": None,
                "reason": "This obligation was already recorded as filed, so nothing "
                          "was recorded this time."}}
            if acknowledgement_no:
                updated = {**self.update_record(record_id, {"acknowledgement_no": acknowledgement_no},
                                                firm_id=firm_id, actor=actor),
                           "filing_lock": updated["filing_lock"]}
        else:
            _assert_return_period_has_ended(record)
            _assert_its_verification_is_recorded(record)
            _filed_date_for(record, {"filed_date": filed_date})
            start = self._FAST_FORWARD_PATH.index(record["status"]) \
                if record["status"] in self._FAST_FORWARD_PATH else -1
            updated = record
            for step in self._FAST_FORWARD_PATH[start + 1:]:
                step_data: dict = {"status": step}
                if step == "Filed":
                    if filed_date:
                        step_data["filed_date"] = filed_date
                    if acknowledgement_no:
                        step_data["acknowledgement_no"] = acknowledgement_no
                updated = self.update_record(record_id, step_data, firm_id=firm_id, actor=actor)
        return updated

    @staticmethod
    def score_from_records(records: list[dict], today: Optional[date] = None) -> tuple[int, list[dict]]:
        """Pure health-score math over an already-fetched record set (100,
        minus deductions). Factored out so callers who already have the
        firm's full compliance_records in memory (e.g. a dashboard summing
        risk across many clients) can score every client without an extra
        DB round trip per client — see domain/task_service.py.

        OVERDUE IS DERIVED (`domain/practice/compliance_overdue`): this asked for the stored word "Overdue", which nothing writes
        when a date passes, so a client whose every filing was months late lost nothing and scored 100. `today` is the CA's day."""
        today = today or ist_today()
        overdue_records = [r for r in records if is_overdue(r, today)]
        high_risk_records = [r for r in records if r["risk_score"] >= 70 and not is_overdue(r, today)]
        missing_docs = len([r for r in records if r["status"] == "Awaiting Documents"])

        score: int = 100
        breakdown = []

        for _ in overdue_records:
            score -= 20
            breakdown.append({"label": "Overdue compliance record", "deduction": 20})

        for _ in high_risk_records:
            score -= 10
            breakdown.append({"label": "High-risk compliance record", "deduction": 10})

        for _ in range(missing_docs):
            score -= 5
            breakdown.append({"label": "Missing/awaited document", "deduction": 5})

        return max(0, score), breakdown

    def get_client_health_score(self, client_id: str, firm_id: Optional[str] = None) -> dict:
        """Client health score 0-100. Start at 100, subtract for risks. Integer arithmetic only."""
        client = client_repo.find_by_id(client_id)
        if not client:
            raise NotFoundError("Client", client_id)
        # Tenant isolation
        if firm_id and client.get("firm_id") and client["firm_id"] != firm_id:
            raise NotFoundError("Client", client_id)

        records = self.list_records(client_id=client_id, firm_id=firm_id)
        today = ist_today()
        overdue_records = [r for r in records if is_overdue(r, today)]
        missing_docs = len([r for r in records if r["status"] == "Awaiting Documents"])
        score, breakdown = self.score_from_records(records, today)
        risk_level = (
            "critical" if score < 40 else
            "high" if score < 60 else
            "medium" if score < 80 else
            "low"
        )

        return {
            "client_id": client_id,
            "client_name": client["client_name"],
            "health_score": score,
            "risk_level": risk_level,
            "overdue_records": len(overdue_records),
            "missing_documents": missing_docs,
            "breakdown": breakdown,
        }

    def get_firm_summary(self, firm_id: Optional[str] = None, allowed_client_ids: Optional[set] = None) -> dict:
        """Firm-wide compliance summary. F2: when allowed_client_ids is provided
        (a non firm-wide caller), aggregate only over those assigned clients;
        None ⇒ firm-wide (unscoped). Default None preserves existing callers."""
        all_records = self.list_records(firm_id=firm_id)
        if allowed_client_ids is not None:
            all_records = [r for r in all_records if str(r.get("client_id")) in allowed_client_ids]
        today_d = ist_today()
        week_end = (today_d + timedelta(days=7)).isoformat()
        today_str = today_d.isoformat()
        this_month_start = today_d.replace(day=1).isoformat()

        due_this_week = len([
            r for r in all_records
            if not is_settled(r["status"]) and today_str <= r["due_date"] <= week_end
        ])
        # Derived by date: nothing writes the stored word "Overdue" when a due date passes (domain/practice/compliance_overdue).
        overdue = len([r for r in all_records if is_overdue(r, today_d)])
        ready_for_review = len([r for r in all_records if r["status"] == "Ready For Review"])
        ready_to_file = len([r for r in all_records if r["status"] == "Ready To File"])
        filed_this_month = len([
            r for r in all_records
            if is_settled(r["status"]) and (r.get("filed_date") or "") >= this_month_start
        ])

        clients = client_repo.find_all(firm_id=firm_id)
        if allowed_client_ids is not None:
            clients = [c for c in clients if str(c.get("id")) in allowed_client_ids]
        high_risk_clients = sum(
            1 for c in clients
            if self.get_client_health_score(c["id"], firm_id=firm_id)["health_score"] < 50
        )

        return {
            "due_this_week": due_this_week,
            "overdue": overdue,
            "ready_for_review": ready_for_review,
            "ready_to_file": ready_to_file,
            "filed_this_month": filed_this_month,
            "high_risk_clients": high_risk_clients,
        }


compliance_record_service = ComplianceRecordService()
