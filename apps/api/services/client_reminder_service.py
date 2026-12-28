"""A firm's automatic reminders to its clients about documents it has asked for (POST-B-322, slice 1, migration 835). Its reminders of coming
deadlines are `services/client_deadline_reminder_service`, on the same row and under the same switch; `run_reminders` runs both.

THE OWNER'S RULE (9-12-2026, IST): nothing goes to a client by itself until a firm sets its own rule and switches it on. So:

  * a firm with no row in `client_reminder_settings`, or whose `automatic_on` is false, is skipped before anything is read;
  * the rule is the firm's: how long an open request waits before the first reminder and between reminders, how many reminders
    one request may get, and its own words to open the mail (`domain/practice/document_chase` holds the arithmetic);
  * every reminder goes through the practice mail door (`portal_notice_service.document_request_chased` and
    `practice_mail_service.deliver`), so the deployment's mail switch is asked first, a suppressed address is skipped, the mail is
    in the firm's name with a Reply-To that reaches it, and a run made twice in one day reminds once;
  * each one is recorded in `practice_email_log` (event `document_request_chase`), which `log` reads back for the firm.

Only an open request (`status = 'pending'`, the spelling the table's CHECK allows) is reminded; a fulfilled one never is. A
request with no active portal contact is counted as reached nobody and is not forced through any other channel.

Against a database every query is the service role's and names the firm: the daily run has no caller's token. Mock mode keeps the
settings in process and reads the requests from `domain.portal_service`'s store.
"""
from __future__ import annotations

import logging
import os
from datetime import date
from typing import Iterable, Optional

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all
from core.ist_clock import ist_date_of, ist_now, ist_today
from domain.practice import deadline_reminder
from domain.practice import document_chase as chase
from services import client_deadline_reminder_service, portal_notice_service
from services import practice_mail_service as mail

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.client_reminders")
_db = db_provider.service_db

EVENT = "document_request_chase"
MAX_MESSAGE = 1000
_IN_CHUNK = 150

#: Mock mode's rules, by firm.
MOCK_SETTINGS: dict[str, dict] = {}


def reset_mock_stores() -> None:  # test helper
    MOCK_SETTINGS.clear()


def _rule_defaults(firm_id: str) -> dict:
    return {"firm_id": firm_id, "automatic_on": False, "chase_every_days": chase.DEFAULT_EVERY_DAYS,
            "chase_at_most": chase.DEFAULT_AT_MOST, "message": None, "deadline_kinds": [], "deadline_days_before": list(deadline_reminder.DEFAULT_DAYS_BEFORE),
            "deadline_message": None, "updated_by": None, "updated_at": None}


def reminder_rule(firm_id: str) -> dict:
    """The firm's rule, or the defaults (OFF) when it has written none."""
    if _USE_MOCK:
        row = MOCK_SETTINGS.get(firm_id)
    else:
        rows = (_db().table("client_reminder_settings")
                .select("firm_id, automatic_on, chase_every_days, chase_at_most, message, deadline_kinds, deadline_days_before, deadline_message, updated_by, updated_at")
                .eq("firm_id", firm_id).limit(1).execute().data or [])
        row = rows[0] if rows else None
    return {**_rule_defaults(firm_id), **(row or {}), "saved": row is not None}


def _own_words(message: Optional[str]) -> Optional[str]:
    words = (message or "").strip() or None
    if words and len(words) > MAX_MESSAGE:
        raise HTTPException(status_code=422, detail=f"The message can be at most {MAX_MESSAGE} characters.")
    return words


def save_reminder_rule(current_user: dict, *, automatic_on: bool, chase_every_days: int, chase_at_most: int, message: Optional[str],
                       deadline_kinds: Optional[list[str]] = None, deadline_days_before: Optional[list[int]] = None, deadline_message: Optional[str] = None) -> dict:
    """Write the firm's rule. The bounds are refused in words, and the firm's own words are trimmed, with empty meaning none. A caller that names no deadline kinds
    (a screen from before they existed) leaves the deadline half as it is; an empty list chooses none."""
    if deadline_kinds is None:
        held = reminder_rule(current_user["firm_id"])
        deadline_kinds, deadline_days_before, deadline_message = held["deadline_kinds"], held["deadline_days_before"], held["deadline_message"]
    deadline_days_before = list(deadline_days_before or deadline_reminder.DEFAULT_DAYS_BEFORE)
    refused = chase.check_rule(chase_every_days, chase_at_most) or deadline_reminder.check_rule(deadline_kinds, deadline_days_before)
    if refused:
        raise HTTPException(status_code=422, detail=refused)
    words, deadline_words = _own_words(message), _own_words(deadline_message)
    kinds, days = sorted(set(deadline_kinds)), sorted(set(deadline_days_before), reverse=True)
    firm_id = current_user["firm_id"]
    row = {"firm_id": firm_id, "automatic_on": bool(automatic_on), "chase_every_days": chase_every_days,
           "chase_at_most": chase_at_most, "message": words, "deadline_kinds": kinds, "deadline_days_before": days, "deadline_message": deadline_words,
           "updated_by": current_user.get("id"), "updated_at": ist_now().isoformat()}
    if _USE_MOCK:
        MOCK_SETTINGS[firm_id] = row
    else:
        _db().table("client_reminder_settings").upsert({
            "firm_id": firm_id, "automatic_on": bool(automatic_on), "chase_every_days": chase_every_days,
            "chase_at_most": chase_at_most, "message": words, "deadline_kinds": kinds, "deadline_days_before": days, "deadline_message": deadline_words,
            "updated_by": current_user.get("id"), "updated_at": ist_now().isoformat(),
        }, on_conflict="firm_id").execute()
    return {**row, "saved": True}


def _open_document_requests(firm_id: str, client_ids: Optional[set[str]] = None) -> list[dict]:
    """Every open document request of the firm (or of these clients), with the Indian day it was asked for."""
    if _USE_MOCK:
        from domain import portal_service
        rows = [dict(r) for r in portal_service._MOCK_DOC_REQUESTS
                if r.get("firm_id") == firm_id and r.get("status") == "pending"]
    else:
        rows = fetch_all(
            lambda: _db().table("document_requests").select("id, client_id, title, due_date, created_at")
            .eq("firm_id", firm_id).eq("status", "pending"),
            "id", label="document_requests.open")
    out = []
    for r in rows:
        if client_ids is not None and str(r.get("client_id")) not in client_ids:
            continue
        asked = ist_date_of(r.get("created_at"))
        if asked is None:
            # A request whose day cannot be read is not reminded: the rule counts from that day, and a guess could chase early.
            continue
        out.append({**r, "asked_on": asked.isoformat()})
    return out


def _reminder_days(firm_id: str, request_ids: list[str]) -> dict[str, list[date]]:
    """request id -> the Indian days a reminder was SENT for it, from the practice mail log."""
    found: dict[str, list[date]] = {}
    if not request_ids:
        return found
    if _USE_MOCK:
        rows = [r for r in mail.MOCK_LOG if r.get("firm_id") == firm_id and r.get("event_type") == EVENT
                and r.get("ref_type") == "document_request" and r.get("status") == "sent" and r.get("ref_id") in request_ids]
    else:
        rows = []
        for start in range(0, len(request_ids), _IN_CHUNK):
            chunk = request_ids[start:start + _IN_CHUNK]
            rows.extend(fetch_all(
                lambda c=chunk: _db().table("practice_email_log").select("id, ref_id, sent_for_date")
                .eq("firm_id", firm_id).eq("event_type", EVENT).eq("ref_type", "document_request")
                .eq("status", "sent").in_("ref_id", c),
                "id", label="practice_email_log.chases"))
    for r in rows:
        try:
            day = date.fromisoformat(str(r.get("sent_for_date"))[:10])
        except ValueError:
            # A log row whose day cannot be read still counts as a reminder sent: under-counting would chase again.
            day = date.min
        found.setdefault(str(r.get("ref_id")), []).append(day)
    return found


def reminder_standing(firm_id: str, today: Optional[date] = None, client_ids: Optional[set[str]] = None) -> list[dict]:
    """Every open request with where it stands against the firm's rule: reminders sent, the last one and the next one due.
    The screen shows this, and the run sends to the ones due today; both read the same arithmetic."""
    rule = reminder_rule(firm_id)
    today = today or ist_today()
    requests = _open_document_requests(firm_id, client_ids)
    sent = _reminder_days(firm_id, [str(r["id"]) for r in requests])
    out = []
    for r in requests:
        st = chase.state(date.fromisoformat(r["asked_on"]), sent.get(str(r["id"]), []), today,
                         every_days=int(rule["chase_every_days"]), at_most=int(rule["chase_at_most"]))
        out.append({"id": r["id"], "client_id": r.get("client_id"), "title": r.get("title"), "due_date": r.get("due_date"),
                    "asked_on": r["asked_on"], "reminders_sent": st.reminders_sent,
                    "last_reminded_on": st.last_reminded_on.isoformat() if st.last_reminded_on and st.last_reminded_on != date.min else None,
                    "next_due_on": st.next_due_on.isoformat() if st.next_due_on else None, "due_today": st.due_today,
                    "_request": r})
    out.sort(key=lambda x: (x["next_due_on"] or "9999-12-31", str(x["id"])))
    return out


def run_reminders(firm_id: str, today: Optional[date] = None) -> dict:
    """The daily run for one firm. A firm whose rule is off is skipped before any request is read."""
    rule = reminder_rule(firm_id)
    if not rule.get("automatic_on"):
        return {"automatic_on": False, "due": 0, "reminded": 0, "emailed": 0, "reached_nobody": 0}
    if not mail.mail_enabled():
        # The deployment's switch is off: the door would send nothing, so say so instead of counting a run of skips.
        return {"automatic_on": True, "mail_switched_off": True, "due": 0, "reminded": 0, "emailed": 0, "reached_nobody": 0}
    due = [s for s in reminder_standing(firm_id, today) if s["due_today"]]
    reminded = emailed = nobody = 0
    for s in due:
        r = s["_request"]
        outcome = portal_notice_service.document_request_chased(firm_id, str(r.get("client_id")), r, rule.get("message"))
        if outcome.get("emailed"):
            reminded += 1
            emailed += int(outcome["emailed"])
        else:
            nobody += 1
    return {"automatic_on": True, "due": len(due), "reminded": reminded, "emailed": emailed, "reached_nobody": nobody,
            "deadlines": client_deadline_reminder_service.run_deadline_reminders(firm_id, rule, today)}


def reminder_log(firm_id: str, client_ids: Optional[set[str]] = None, limit: int = 200) -> list[dict]:
    """Every automatic reminder the firm's rule sent, newest first, with the request and the client it was about.
    `client_ids` narrows it to the caller's clients (None means every client)."""
    if _USE_MOCK:
        rows = [dict(r) for r in mail.MOCK_LOG if r.get("firm_id") == firm_id and r.get("event_type") == EVENT]
    else:
        rows = (_db().table("practice_email_log")
                .select("id, ref_id, recipient_email, status, detail, sent_for_date, created_at")
                .eq("firm_id", firm_id).eq("event_type", EVENT).order("created_at", desc=True).order("id", desc=True)
                .limit(limit).execute().data or [])
    ids = sorted({str(r.get("ref_id")) for r in rows if r.get("ref_id")})
    requests = _document_requests_by_id(firm_id, ids)
    names = mail.client_names(firm_id, {str(q.get("client_id")) for q in requests.values() if q.get("client_id")})
    out = []
    for r in rows:
        q = requests.get(str(r.get("ref_id"))) or {}
        cid = str(q.get("client_id") or "")
        if client_ids is not None and cid not in client_ids:
            continue
        out.append({"id": r.get("id"), "request_id": r.get("ref_id"), "request_title": q.get("title"),
                    "client_id": cid or None, "client_name": names.get(cid), "to": r.get("recipient_email"),
                    "status": r.get("status"), "detail": r.get("detail"), "sent_for_date": r.get("sent_for_date"),
                    "created_at": r.get("created_at")})
    out.sort(key=lambda x: (str(x.get("created_at") or ""), str(x.get("id") or "")), reverse=True)
    return out[:limit]


def _document_requests_by_id(firm_id: str, ids: Iterable[str]) -> dict[str, dict]:
    ids = list(ids)
    if not ids:
        return {}
    if _USE_MOCK:
        from domain import portal_service
        return {str(r["id"]): r for r in portal_service._MOCK_DOC_REQUESTS if r.get("firm_id") == firm_id and str(r["id"]) in ids}
    found: dict[str, dict] = {}
    for start in range(0, len(ids), _IN_CHUNK):
        chunk = ids[start:start + _IN_CHUNK]
        for r in (_db().table("document_requests").select("id, client_id, title")
                  .eq("firm_id", firm_id).in_("id", chunk).execute().data or []):
            found[str(r["id"])] = r
    return found
