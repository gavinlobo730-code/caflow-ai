"""The tax audit tracker is read and written through the API, which asks what the database asked and closes the calendar's
Tax Audit obligation when an audit is recorded as filed (POST-B-014, the owner's decision of 1-12-2026).

WHAT WAS WRONG
    The Tax Audit screen read and wrote `tax_audits` straight over PostgREST. The only checks were the table's row policies
    (migration 261's role tier, migration 496's approver rule for an audit completed or filed) and migration 584's trigger on the
    dates, so `rbac()` never ran, the person's own permission grid (migration 403) was never asked, nothing was written to the
    audit log by the API, and an audit recorded as FILED left the calendar's Tax Audit obligation for the same year at Not Started:
    the tracker said filed and Deadlines said overdue.

WHAT THIS MODULE DOES
    * `list_audits` reads one financial year's audits of the firm, narrowed to the clients the caller reaches, newest first.
    * `find_for` reads the one audit of a client and year (the table is UNIQUE(client_id, financial_year), migration 035), so the
      screen can open the audit already recorded instead of a blank form that would be refused.
    * `create` and `update` ask, in order: the approver rule (an audit recorded as completed or filed, or a change to one that
      is, needs `income_tax:approve`, migration 496's line), the dates (migration 584's rule, asked on the same occasions the
      trigger asks: on a new audit, on a status change and when the day itself changes, so a legacy row is not locked by an
      unrelated edit), and for a new audit whether the client and year already have one. Each refusal is a sentence that says
      what to correct, and nothing is written.
    * An audit that becomes FILED closes the client's Tax Audit obligation for its financial year through
      `services/obligation_closure` (the one walk every closer uses), with the filing date and the acknowledgement number the
      CA stated, and its UDIN is written on the obligation's notes. Whatever stops the obligation closing is said in the answer
      and never fails the audit's own save.

WHO, AND WHAT IS RECORDED
    The routes ask `income_tax:read` to read and `income_tax:write` to save (Executive and above, migration 261's tier for the
    table) and whether the caller reaches the client; an audit of a client they do not reach reads as one that does not exist.
    Writes go through the privileged client labelled with the person (`core.db_provider.privileged_for`), so the table's own
    audit trigger records them as that person.

WHAT IT DOES NOT DO
    It files nothing on any portal. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: an audit recorded as filed records a report the CA
    has already furnished on the income-tax portal; nothing is transmitted.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Iterable, Mapping, Optional
from uuid import uuid4

from core.authz import within_client_scope
from core.db_paging import fetch_all
from core.ist_clock import fy_bounds
from domain.practice.compliance_overdue import is_settled
from services.obligation_closure import (
    ALREADY_FILED, FROM_COMPLIANCE, NOT_ALLOWED, NOT_CLOSED, NOT_ON_THE_CALENDAR, answer, mark_filed_and_answer,
)

logger = logging.getLogger("caflow.tax_audits")

#: Every select below spells out the same columns, in the call itself, so the column check (tests/_backend_query_parser) can read
#: them against the real schema: a named constant is a reference it cannot read.

STATUSES = ("not_started", "in_progress", "completed", "filed")
FORM_TYPES = ("3CA-3CD", "3CB-3CD")
#: The two statuses that say the act is done (migration 496 and migration 584 both draw their line here).
FINISHED = frozenset({"completed", "filed"})

NOT_FOUND = "Tax audit not found."
APPROVER_ONLY = ("Only someone who may approve income tax work can record an audit as completed or filed, or change one that "
                 "is.")
ALREADY_RECORDED = ("A tax audit for this client and financial year is already recorded. Open it from the list to change it.")

#: What the calendar files the s.44AB report under (`compliance_obligation_service._tax_audit_obligation`).
COMPLIANCE_TYPE = "Income Tax"
OBLIGATION_TYPE = "TAX_AUDIT"

#: The fields a save carries, in the order the screen shows them.
FIELDS = ("form_type", "status", "auditor_name", "audit_date", "filing_date", "udin", "ack_number", "turnover_paise")


class TaxAuditRefused(Exception):
    """A save that is refused, with the HTTP status and the sentence the screen shows."""

    def __init__(self, status_code: int, sentence: str):
        super().__init__(sentence)
        self.status_code = status_code
        self.sentence = sentence


# ── reading ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _newest_first(rows: Iterable[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: (str(r.get("created_at") or ""), str(r.get("id") or "")), reverse=True)


def list_audits(db, firm_id: str, financial_year: str, *, allowed_client_ids: Optional[set[str]]) -> list[dict]:
    """One financial year's audits of the firm that the caller reaches, newest first."""
    rows = fetch_all(lambda: db.table("tax_audits").select(
        "id, client_id, financial_year, form_type, status, auditor_name, audit_date, filing_date, udin, ack_number, turnover_paise, created_at").eq("firm_id", firm_id)
                     .eq("financial_year", financial_year), label="tax_audits_list")
    return _newest_first(within_client_scope(rows, allowed_client_ids))


def find_for(db, firm_id: str, client_id: str, financial_year: str) -> Optional[dict]:
    """The audit recorded for this client and year, or None. The table holds at most one (UNIQUE(client_id, financial_year))."""
    res = (db.table("tax_audits").select(
        "id, client_id, financial_year, form_type, status, auditor_name, audit_date, filing_date, udin, ack_number, turnover_paise, created_at").eq("firm_id", firm_id).eq("client_id", client_id)
           .eq("financial_year", financial_year).limit(1).execute())
    rows = getattr(res, "data", None) or []
    return dict(rows[0]) if rows else None


def get(db, firm_id: str, audit_id: str) -> Optional[dict]:
    res = db.table("tax_audits").select(
        "id, client_id, financial_year, form_type, status, auditor_name, audit_date, filing_date, udin, ack_number, turnover_paise, created_at").eq("firm_id", firm_id).eq("id", audit_id).limit(1).execute()
    rows = getattr(res, "data", None) or []
    return dict(rows[0]) if rows else None


# ── the rules ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _day(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _say(d: date) -> str:
    return d.strftime("%d %b %Y")


def date_problem(new: Mapping, old: Optional[Mapping], today: date) -> Optional[str]:
    """Migration 584's rule, asked on the occasions its trigger asks: an audit recorded as completed or filed carries an audit
    date that has come, and one recorded as filed a filing date that has come, India's day. A NEW audit is always asked; an
    existing one only when its status or that date changes, so a legacy row is not locked by an unrelated edit. The sentences
    are the trigger's own."""
    status = new.get("status")
    audit_day, filing_day = _day(new.get("audit_date")), _day(new.get("filing_date"))
    changed = (lambda key: old is None or new.get("status") != old.get("status") or _day(new.get(key)) != _day(old.get(key)))
    if status in FINISHED and audit_day and audit_day > today and changed("audit_date"):
        return (f"The audit date of a tax audit recorded as {status.replace('_', ' ')} cannot be {_say(audit_day)}: that day has "
                f"not come (today in India is {_say(today)}). Record the day the audit report was dated.")
    if status == "filed" and filing_day and filing_day > today and changed("filing_date"):
        return (f"The filing date of a tax audit recorded as filed cannot be {_say(filing_day)}: that day has not come (today in "
                f"India is {_say(today)}). Record the day the report was filed on the portal.")
    return None


def _assert_may(new_status: str, old_status: Optional[str], *, may_approve: bool) -> None:
    """Migration 496's line: setting a finished status, or changing an audit that holds one, is an approver's act."""
    if not may_approve and (new_status in FINISHED or (old_status in FINISHED)):
        raise TaxAuditRefused(403, APPROVER_ONLY)


def _payload(fields: Mapping) -> dict:
    out = {k: fields.get(k) for k in FIELDS}
    for k in ("auditor_name", "udin", "ack_number"):
        v = out.get(k)
        out[k] = (v.strip() or None) if isinstance(v, str) else v
    for k in ("audit_date", "filing_date"):
        d = _day(out.get(k))
        out[k] = d.isoformat() if d else None
    out["turnover_paise"] = int(out.get("turnover_paise") or 0)
    return out


# ── writing ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def create(db, writer, firm_id: str, *, client_id: str, financial_year: str, fields: Mapping, may_approve: bool,
           today: date) -> dict:
    """Record a client's tax audit for a year. Refused in words, with nothing written, when the approver rule, the dates or an
    audit already recorded for the client and year says no."""
    row = _payload(fields)
    _assert_may(row["status"], None, may_approve=may_approve)
    problem = date_problem(row, None, today)
    if problem:
        raise TaxAuditRefused(422, problem)
    if find_for(db, firm_id, client_id, financial_year):
        raise TaxAuditRefused(409, ALREADY_RECORDED)
    new = {"id": str(uuid4()), "firm_id": firm_id, "client_id": client_id, "financial_year": financial_year, **row}
    try:
        inserted = (writer.table("tax_audits").insert({
            "id": new["id"], "firm_id": firm_id, "client_id": client_id, "financial_year": financial_year,
            "form_type": row["form_type"], "status": row["status"], "auditor_name": row["auditor_name"],
            "audit_date": row["audit_date"], "filing_date": row["filing_date"], "udin": row["udin"],
            "ack_number": row["ack_number"], "turnover_paise": row["turnover_paise"],
        }).execute().data) or []
    except Exception as exc:                                    # noqa: BLE001 - a race with another save is said in words
        if "23505" in str(exc) or "duplicate key" in str(exc):
            raise TaxAuditRefused(409, ALREADY_RECORDED) from None
        raise
    written = (inserted or [new])[0]
    return {**{k: new.get(k) for k in ("id", "client_id", "financial_year", *FIELDS)}, **dict(written)}


def update(db, writer, firm_id: str, current: Mapping, *, fields: Mapping, may_approve: bool, today: date) -> dict:
    """Change an audit already recorded. The client and year are the audit's own and never change here."""
    row = _payload(fields)
    _assert_may(row["status"], current.get("status"), may_approve=may_approve)
    problem = date_problem(row, current, today)
    if problem:
        raise TaxAuditRefused(422, problem)
    res = (writer.table("tax_audits").update({
        "form_type": row["form_type"], "status": row["status"], "auditor_name": row["auditor_name"],
        "audit_date": row["audit_date"], "filing_date": row["filing_date"], "udin": row["udin"],
        "ack_number": row["ack_number"], "turnover_paise": row["turnover_paise"],
    }).eq("firm_id", firm_id).eq("id", current["id"]).execute())
    reached = getattr(res, "data", None) or []
    if not reached:
        raise TaxAuditRefused(409, "This audit was not changed: it may have been removed a moment ago. Reload the list and look "
                                   "before saving again.")
    return {**dict(current), **row, **dict(reached[0])}


# ── the calendar ─────────────────────────────────────────────────────────────────────────────────────────────────────

def becomes_filed(new_status: Optional[str], old_status: Optional[str]) -> bool:
    return new_status == "filed" and old_status != "filed"


def close_obligation(*, firm_id: str, client_id: str, financial_year: str, filing_date: Optional[str],
                     ack_number: Optional[str], udin: Optional[str], actor: Optional[dict],
                     may_write_compliance: bool) -> dict[str, Any]:
    """Close the client's Tax Audit obligation for `financial_year` now that its audit is recorded as filed, and say what became
    of it. The obligation is the one for the audit's own financial year (same type, first day and last day); nothing is inferred
    from the due date. Ordinary reasons (none on the calendar, already filed, not allowed) are states, not exceptions."""
    if not may_write_compliance:
        return answer(NOT_ALLOWED, "Your access does not include Compliance, so the Tax Audit obligation was left open. Someone "
                                   "with Compliance access can mark it filed there.")
    try:
        start, end = fy_bounds(financial_year)
    except ValueError:
        return answer(NOT_CLOSED, f"The audit's financial year ({financial_year!r}) is not one this can match to the calendar, "
                                  f"so the Tax Audit obligation was left open. {FROM_COMPLIANCE}")
    what = f"Tax Audit obligation for FY {financial_year}"
    from repositories.compliance_records_repository import compliance_records_repo
    matches = [r for r in compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id,
                                                           compliance_type=COMPLIANCE_TYPE)
               if r.get("obligation_type") == OBLIGATION_TYPE
               and str(r.get("period_start") or "")[:10] == start
               and str(r.get("period_end") or "")[:10] == end]
    if not matches:
        return answer(NOT_ON_THE_CALENDAR, f"No {what} is on the compliance calendar, so none was closed.")
    open_ones = [r for r in matches if not is_settled(r.get("status"))]
    if not open_ones:
        outcome = answer(ALREADY_FILED, f"The {what} was already recorded as filed, so it was left as it is.",
                         matches[0].get("id"))
        record = matches[0]
    else:
        record = open_ones[0]
        outcome = mark_filed_and_answer(
            record, what=what, operation="tax_audit_service.close_obligation", firm_id=firm_id, client_id=client_id,
            compliance_type=COMPLIANCE_TYPE, filed_date=filing_date, arn=ack_number, actor=actor)
    if udin and outcome["state"] in ("closed", ALREADY_FILED):
        _note_udin(record, udin, firm_id=firm_id, client_id=client_id, actor=actor)
    return outcome


def _note_udin(record: Mapping, udin: str, *, firm_id: str, client_id: str, actor: Optional[dict]) -> None:
    """Write the audit report's UDIN on the obligation's notes, once. A failure is reported and does not fail the save: the
    UDIN is on the audit itself either way."""
    line = f"UDIN {udin} (from the Tax Audit tracker)"
    notes = str(record.get("notes") or "")
    if udin in notes:
        return
    from core.observability import capture_soft_failure
    from services.compliance_record_service import compliance_record_service
    try:
        compliance_record_service.update_record(record["id"], {"notes": f"{notes}\n{line}".strip()}, firm_id=firm_id,
                                                actor=actor)
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="tax_audit_service.note_udin", firm_id=firm_id, client_id=client_id)
