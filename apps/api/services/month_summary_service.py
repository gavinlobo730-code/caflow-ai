"""A client's month on one page: read from the books, checked by a person, sent by their click and kept as it was sent (POST-B-181).

What goes on the page and in which words is `domain/practice/month_summary.py`; how it is drawn is `month_summary_pdf_service.py`. This module reads each figure from the
function a screen already reads it from, keeps what the CA chose to say, and sends.

NOTHING RUNS BY ITSELF. No job calls this module. A part that cannot be read is named and the page is not sent with a hole in it.

THE CALLER HAS ASKED whether the person may act on the client and may read the client's books, GST and TDS.
"""
from __future__ import annotations

import html
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_fy_label, ist_today
from core.observability import capture_soft_failure
from core.storage_door import storage_folder
from domain.banking.entry import OPEN_STATES
from domain.practice import month_summary as rule
from domain.practice.compliance_overdue import SETTLED, is_overdue, overdue_filter
from domain.reporting import report_schedule
from domain.reporting.shared_report import BUCKET
from domain.tcs import challans as tcs_challans
from services.audit_service import log_event

_logger = logging.getLogger(__name__)
#: A send mails at most `report_schedule.MAX_RECIPIENTS` people one after another; one still "sending" after this long died part way.
SEND_LEASE = timedelta(minutes=15)


def _client(db: Any, firm_id: str, client_id: str) -> dict:
    rows = (privileged_for(db).table("clients").select("id, legal_name, client_name, is_internal").eq("firm_id", firm_id).eq("id", client_id).limit(1).execute()).data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Client not found")
    if rows[0].get("is_internal"):
        raise HTTPException(status_code=422, detail="This is the practice's own record, so there is no client to send a monthly page to.")
    return rows[0]


def _bounds(month: str) -> tuple[date, date]:
    try:
        return rule.month_bounds(month, ist_today())
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


# ── Each part, from the function its screen reads ────────────────────────────────────────────

def _dates_of(db: Any, firm_id: str, client_id: str, first: date, last: date) -> list[dict]:
    return fetch_all(lambda: privileged_for(db).table("compliance_records").select("id, obligation_type, compliance_type, period_label, due_date, status, filed_date")
                     .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null").gte("due_date", first.isoformat()).lte("due_date", last.isoformat()),
                     label="month_summary.dates")


def _late_today(db: Any, firm_id: str, client_id: str, today: date) -> list[dict]:
    rows = fetch_all(lambda: privileged_for(db).table("compliance_records").select("id, obligation_type, compliance_type, period_label, due_date, status")
                     .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null").not_.in_("status", list(SETTLED)).or_(overdue_filter(today)),
                     label="month_summary.late")
    return [r for r in rows if is_overdue(r, today)]


def _filed_returns(db: Any, firm_id: str, client_id: str, before: date) -> list[dict]:
    return (privileged_for(db).table("gstr3b_returns").select("id, gstin, status, tax_liability_paise, itc_claimed_paise, cash_payable_paise")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("period", f"{before:%m%Y}").execute()).data or []


def _tds(db: Any, firm_id: str, client_id: str, first: date, last: date, before: date) -> dict:
    from services import tds_deposit_worksheet_service as worksheet
    paid = tcs_challans.of_deductions(fetch_all(lambda: privileged_for(db).table("tds_challans").select("id, section, total_paise").eq("firm_id", firm_id).eq("client_id", client_id)
                     .gte("payment_date", first.isoformat()).lte("payment_date", last.isoformat()), label="month_summary.challans"))
    window = worksheet.month_window(before.year, before.month)
    quarter_rows, challans = worksheet.read_register(privileged_for(db), firm_id, client_id, window)
    sections = worksheet.build_sheet(before.year, before.month, window, quarter_rows, challans)[0].as_dict()["sections"]
    return {"paid_paise": sum(int(c.get("total_paise") or 0) for c in paid), "challans": len(paid), "month": rule.month_words(before),
            "deducted_paise": sum(int(s["tax_paise"]) for s in sections), "left_paise": sum(int(s["outstanding_paise"]) for s in sections)}


def _profit_and_loss(current_user: dict, client_id: str, first: date, last: date) -> dict:
    from services.reporting_engine import scoped_reporting_service
    return scoped_reporting_service(current_user).profit_loss(current_user["firm_id"], client_id, first.isoformat(), last.isoformat())


def _ageing(db: Any, firm_id: str, client_id: str) -> dict:
    from services.customer_statement_service import customer_statement_service
    return customer_statement_service.ar_aging(privileged_for(db), firm_id, client_id)


def _unexplained_bank_lines(db: Any, firm_id: str, client_id: str, last: date) -> int:
    counted = (privileged_for(db).table("bank_transactions").select("id", count="exact").eq("firm_id", firm_id).eq("client_id", client_id)
               .in_("entry_state", list(OPEN_STATES)).lte("transaction_date", last.isoformat()).limit(1).execute())
    return int(counted.count or 0)


def _papers_asked_for(db: Any, firm_id: str, client_id: str) -> list[str]:
    from services import portal_data_service
    asked = portal_data_service.list_document_requests(firm_id, client_id, privileged_for(db))
    return [str(r.get("title") or "a paper with no name") for r in asked if r.get("status") == "pending"]


def _credit_waiting(db: Any, firm_id: str, client_id: str, months: tuple[date, date]) -> Optional[dict]:
    """The purchase bills with GST that the newest reconciled month's GSTR-2B does not carry. None where neither month was reconciled: nothing is known, so nothing is said."""
    from services import gst_2b_reconciliation_service as recon
    from services import gst_registration_scope
    server = privileged_for(db)
    for day in months:
        period = f"{day:%m%Y}"
        with gst_registration_scope.for_gstin(server, firm_id, client_id, None):
            held = recon.read_reconciliation(server, firm_id=firm_id, client_id=client_id, period=period)
            if not held["reconciled"]:
                continue
            found = {str(r.get("purchase_bill_id")) for r in held["records"] if r.get("purchase_bill_id")}
            waiting = [b.igst_paise + b.cgst_paise + b.sgst_paise for b in recon.read_book_bills(server, firm_id, client_id, period) if b.bill_id not in found]
        waiting = [w for w in waiting if w > 0]
        return {"count": len(waiting), "paise": sum(waiting), "month": rule.month_words(day)}
    return None


def _chosen(db: Any, firm_id: str, client_id: str, first: date) -> Optional[dict]:
    rows = (privileged_for(db).table("client_month_summaries").select("id, points, note, updated_at").eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("month_start", first.isoformat()).limit(1).execute()).data or []
    return rows[0] if rows else None


def month_page(db: Any, current_user: dict, client_id: str, month: str) -> dict:
    """The page as the books stand now, with what the CA chose to say, what else could be said, and the parts that could not be read."""
    firm_id, (first, last) = str(current_user["firm_id"]), _bounds(month)
    client, today, before = _client(db, firm_id, client_id), ist_today(), rule.month_before(first)
    gaps: list[str] = []

    def part(what: str, read: Callable[[], Any], unread: Any) -> Any:
        try:
            return read()
        except Exception as e:  # noqa: BLE001 - one part that cannot be read is named on the screen, stops the send, and does not hide the others
            capture_soft_failure(e, operation="month_summary.part", firm_id=firm_id, client_id=client_id, part=what)
            gaps.append(f"{what} could not be read just now.")
            return unread

    dates = part("The filing dates of the month", lambda: _dates_of(db, firm_id, client_id, first, last), [])
    returns = part("The GSTR-3B of the month before", lambda: _filed_returns(db, firm_id, client_id, before), [])
    tds = part("The TDS register", lambda: _tds(db, firm_id, client_id, first, last, before), None)
    expenses = part("The month's expenses", lambda: rule.top_expenses(
        _profit_and_loss(current_user, client_id, first, last), _profit_and_loss(current_user, client_id, before, first - timedelta(days=1))), None)
    ageing = part("What customers owe", lambda: _ageing(db, firm_id, client_id), {})
    late = part("The dates that have passed", lambda: _late_today(db, firm_id, client_id, today), [])
    lines = part("The bank lines", lambda: _unexplained_bank_lines(db, firm_id, client_id, last), 0)
    papers = part("The papers asked for", lambda: _papers_asked_for(db, firm_id, client_id), [])
    waiting = part("The comparison with GSTR-2B", lambda: _credit_waiting(db, firm_id, client_id, (first, before)), None)
    said = rule.suggestions(late=late, tds_left_paise=(tds or {}).get("left_paise") or 0, tds_month=(tds or {}).get("month") or "", asked_for=papers, bank_lines=lines,
                            credit_waiting=waiting, ageing=ageing, today=today)
    chosen = _chosen(db, firm_id, client_id, first)
    return {
        "month": f"{first:%Y-%m}", "month_words": rule.month_words(first), "client_name": client.get("legal_name") or client.get("client_name") or "", "made_on": today.isoformat(),
        "gst": {"rows": rule.gst_filings(dates), "figures": rule.gst_figures(returns), "for_month": rule.month_words(before)},
        "tds": {**(tds or {}), "rows": rule.tds_filings(dates)}, "expenses": expenses, "receivables": rule.receivables(ageing, today),
        "points": list(chosen["points"]) if chosen else [s["text"] for s in said[:rule.MOST_POINTS]], "note": (chosen or {}).get("note"), "gaps": gaps,
        "suggestions": said, "chosen_at": (chosen or {}).get("updated_at"),
    }


#: What of the page is printed, and kept with a send. The rest belongs to the screen that prepares it.
_ON_PAPER = ("month", "month_words", "client_name", "made_on", "gst", "tds", "expenses", "receivables", "points", "note")


def _paper(page: dict) -> dict:
    return {k: page[k] for k in _ON_PAPER}


# ── The screen ───────────────────────────────────────────────────────────────────────────────

def _sends_of(db: Any, firm_id: str, client_id: str, first: date) -> list[dict]:
    return (privileged_for(db).table("client_month_summary_sends").select("id, status, sent_to, not_reached, on_portal, created_at, finished_at")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("month_start", first.isoformat()).order("created_at", desc=True).limit(20).execute()).data or []


def _died(send: dict) -> bool:
    return send.get("status") == "sending" and str(send.get("created_at") or "") < (datetime.now(timezone.utc) - SEND_LEASE).isoformat()


def month_for_the_screen(db: Any, current_user: dict, client_id: str, month: str) -> dict:
    from services import practice_mail_service, scheduled_report_send_service
    page, firm_id = month_page(db, current_user, client_id, month), str(current_user["firm_id"])
    sends = [{**s, "status": "failed" if _died(s) else s["status"]} for s in _sends_of(db, firm_id, client_id, _bounds(month)[0])]
    staff, contacts, client_email = scheduled_report_send_service.people_for(privileged_for(db), firm_id, client_id)
    people = report_schedule.allowed_recipients(staff=staff, contacts=contacts, client_email=client_email)
    refused = rule.why_not_sent(page["gaps"], any(s["status"] == "sending" for s in sends))
    return {**page, "sends": sends, "people": [p.as_dict() for p in people], "cannot_send": refused,
            "mail_off": None if practice_mail_service.mail_enabled() else rule.MAIL_OFF,
            "has_portal": any(str(c.get("status") or "") == "active" for c in contacts)}


def keep_month_words(db: Any, current_user: dict, client_id: str, month: str, points: list, note: Optional[str]) -> dict:
    firm_id, (first, _last) = str(current_user["firm_id"]), _bounds(month)
    _client(db, firm_id, client_id)
    kept, words = rule.cleaned(points), (note or "").strip() or None
    problem = rule.points_problem(kept, words)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    was = _chosen(db, firm_id, client_id, first) or {}
    privileged_for(db).table("client_month_summaries").upsert({
        "firm_id": firm_id, "client_id": client_id, "month_start": first.isoformat(), "points": kept, "note": words, "updated_by": current_user.get("id"),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }, on_conflict="client_id,month_start").execute()
    log_event(firm_id, "client_month_summary", client_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"month": month, "points": was.get("points"), "note": was.get("note")}, new_data={"month": month, "points": kept, "note": words})
    return month_for_the_screen(db, current_user, client_id, month)


def month_pdf(db: Any, current_user: dict, client_id: str, month: str) -> tuple[bytes, str]:
    from services import month_summary_pdf_service
    page = month_page(db, current_user, client_id, month)
    if page["gaps"]:
        raise HTTPException(status_code=503, detail=f"{page['gaps'][0]} The page is not made with a part missing. Try again in a minute.")
    return month_summary_pdf_service.draw_month(_paper(page), current_user["firm_id"]), rule.file_name(page["client_name"], _bounds(month)[0])


def sent_month_pdf(db: Any, current_user: dict, client_id: str, send_id: str) -> tuple[bytes, str]:
    """The page as it was sent, drawn from the figures kept with it."""
    from services import month_summary_pdf_service
    rows = (privileged_for(db).table("client_month_summary_sends").select("id, month_start, page").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
            .eq("id", send_id).limit(1).execute()).data or []
    if not rows:
        raise HTTPException(status_code=404, detail="That page was not found.")
    page = rows[0]["page"]
    return month_summary_pdf_service.draw_month(page, current_user["firm_id"]), rule.file_name(page.get("client_name") or "", date.fromisoformat(str(rows[0]["month_start"])))


# ── The send ─────────────────────────────────────────────────────────────────────────────────

def _to_whom(db: Any, firm_id: str, client_id: str, asked: list[str]) -> list[str]:
    from services import email_outbox_service, scheduled_report_send_service
    staff, contacts, client_email = scheduled_report_send_service.people_for(privileged_for(db), firm_id, client_id)
    judged = report_schedule.resolve_recipients(asked, staff=staff, contacts=contacts, client_email=client_email)
    if judged.problems:
        raise HTTPException(status_code=422, detail=" ".join(p.sentence for p in judged.problems))
    bounced = [r.address for r in judged.accepted if email_outbox_service.is_suppressed(r.address)]
    if bounced:
        raise HTTPException(status_code=422, detail=f"The mail service says {', '.join(bounced)} cannot be reached or has asked not to be written to, so nothing was sent.")
    return [r.address for r in judged.accepted]


def _claim_send(db: Any, current_user: dict, client_id: str, first: date, paper: dict, on_portal: bool) -> str:
    server, firm_id = privileged_for(db), str(current_user["firm_id"])
    died = (datetime.now(timezone.utc) - SEND_LEASE).isoformat()
    server.table("client_month_summary_sends").update({"status": "failed", "finished_at": datetime.now(timezone.utc).isoformat()}).eq("firm_id", firm_id) \
        .eq("client_id", client_id).eq("month_start", first.isoformat()).eq("status", "sending").lt("created_at", died).execute()
    if any(s["status"] == "sending" for s in _sends_of(db, firm_id, client_id, first)):
        raise HTTPException(status_code=409, detail=rule.why_not_sent((), True))
    try:
        made = (server.table("client_month_summary_sends").insert({
            "firm_id": firm_id, "client_id": client_id, "month_start": first.isoformat(), "status": "sending", "page": paper, "on_portal": on_portal,
            "sent_by": current_user.get("id"),
        }).execute()).data
    except Exception as e:  # noqa: BLE001 - the one-at-a-time index refused it: another press got there first. Anything else is raised as it is.
        if "uq_client_month_summary_sends_one_at_a_time" in str(e):
            raise HTTPException(status_code=409, detail=rule.why_not_sent((), True)) from e
        raise
    return str(made[0]["id"])


def _put_on_portal(db: Any, current_user: dict, client_id: str, first: date, send_id: str, body: bytes, name: str) -> None:
    server, firm_id = privileged_for(db), str(current_user["firm_id"])
    folder, path = storage_folder(BUCKET, "shared_reports", client_id), f"shared_reports/{client_id}/{send_id}-{name}"
    folder.upload(path, body, "application/pdf", upsert=True)
    try:
        server.table("shared_reports").insert({
            "firm_id": firm_id, "client_id": client_id, "report_type": "month_summary", "report_label": f"{rule.month_words(first)} on one page",
            "financial_year": ist_fy_label(first), "storage_path": path, "file_name": name, "file_size_bytes": len(body), "shared_by": current_user.get("id"),
        }).execute()
    except Exception:
        folder.remove([path])
        raise


def _mail_of(paper: dict, practice_name: Optional[str]) -> tuple[str, str]:
    who, month = html.escape(paper["client_name"]), html.escape(paper["month_words"])
    note = f"<p>{html.escape(paper['note'])}</p>" if paper.get("note") else ""
    return (f"{paper['month_words']} on one page: {paper['client_name']}",
            f"<p>Please find attached one page about <strong>{who}</strong> for {month}: what was filed, what was deposited, where the money went, what your customers owe, "
            f"and what needs doing.</p>{note}<p>Regards,<br/><strong>{html.escape(practice_name or 'Your accountant')}</strong></p>")


def send_month(db: Any, current_user: dict, client_id: str, month: str, asked: list[str], on_portal: bool) -> dict:
    """Send the page as the books stand now to the people named, once, by this click."""
    from services import email_service, month_summary_pdf_service, practice_mail_service
    firm_id, (first, _last) = str(current_user["firm_id"]), _bounds(month)
    page = month_page(db, current_user, client_id, month)
    refused = rule.why_not_sent(page["gaps"], False)
    if refused:
        raise HTTPException(status_code=422, detail=refused)
    if not practice_mail_service.mail_enabled():
        raise HTTPException(status_code=409, detail=rule.MAIL_OFF)
    people = _to_whom(db, firm_id, client_id, asked)
    paper = _paper(page)
    body, name = month_summary_pdf_service.draw_month(paper, firm_id), rule.file_name(page["client_name"], first)
    send_id = _claim_send(db, current_user, client_id, first, paper, on_portal)
    practice_name, practice_email = practice_mail_service.practice_sender(firm_id)
    subject, words = _mail_of(paper, practice_name)
    went: list = []
    missed: list = []
    for address in people:
        ok, _message = email_service.send_with_attachments(address, subject, words, [(body, name)], sender_name=practice_name, reply_to=practice_email,
                                                           idempotency_key=f"month-summary-{send_id}-{address}")
        (went if ok else missed).append(address)
    shown = False
    if on_portal and went:
        try:
            _put_on_portal(db, current_user, client_id, first, send_id, body, name)
            shown = True
        except Exception as e:  # noqa: BLE001 - the mail has gone; that the portal did not get its copy is said on the screen, never swallowed
            capture_soft_failure(e, operation="month_summary.portal", firm_id=firm_id, client_id=client_id)
    status = "sent" if went else "failed"
    privileged_for(db).table("client_month_summary_sends").update({
        "status": status, "sent_to": went, "not_reached": missed, "on_portal": shown, "finished_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", send_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    log_event(firm_id, "client_month_summary", client_id, "send" if went else "send_failed", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              metadata={"month": month, "send_id": send_id, "reached": len(went), "not_reached": len(missed), "on_portal": shown})
    said = [f"Not sent to {', '.join(missed)}: the mail service did not accept it."] if missed else []
    if on_portal and not shown:
        said.append("It was not put on the client's portal. Share it from Export and share, or try again.")
    return {"sent": bool(went), "sent_to": went, "said": " ".join(said) or None}
