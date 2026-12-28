"""A firm's automatic reminders to its clients of coming filing deadlines (POST-B-322, the deadline half; migration 962).

The rule is on the same row as the documents' (`client_reminder_settings`) and under the same ONE switch, `automatic_on`: off, nothing goes to a client by itself.
Which deadlines and how long before each is `domain/practice/deadline_reminder`; the rule holds none until a firm chooses.

ONE MAIL A CLIENT A DAY, listing every deadline of theirs whose reminder is due that day: a client with TDS, PF and ESI due on one day is not mailed three times. The
mail log keeps a row for each deadline in it (event `deadline_reminder`), which is what says how often and when a deadline was reminded, and what the firm reads back.

WHO IS LEFT OUT: the firm's own practice, a client who was deleted, an obligation that is filed, completed or not required, and a deadline that has passed. A client
with no active portal contact is reached by nobody and is counted as that.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Optional

from core import db_provider
from core.db_paging import fetch_all, fetch_all_in
from core.ist_clock import ist_today
from domain.compliance_names import name_of
from domain.practice import deadline_reminder as rule_of
from services import portal_notice_service

_db = db_provider.service_db_or_none

EVENT = "deadline_reminder"
#: How far ahead the screen lists, so a CA sees what the rule is about to say.
SHOWN_AHEAD_DAYS = 45
_CLOSED = ("Filed", "Completed", "Not Required")


def _coming(db: Any, firm_id: str, kinds: list[str], today: date, until: date) -> list[dict]:
    """The open obligations of these kinds due from today to a day, of the clients a firm reminds."""
    rows = fetch_all(lambda: db.table("compliance_records").select("id, client_id, obligation_type, period_label, due_date, status")
                     .eq("firm_id", firm_id).is_("deleted_at", "null").in_("obligation_type", kinds)
                     .gte("due_date", today.isoformat()).lte("due_date", until.isoformat()), "id", label="deadline_reminders.obligations")
    rows = [r for r in rows if r.get("status") not in _CLOSED and r.get("client_id")]
    clients = {c["id"]: c for c in fetch_all_in(lambda: db.table("clients").select("id, client_name, is_internal, deleted_at").eq("firm_id", firm_id), "id",
                                                sorted({r["client_id"] for r in rows}), label="deadline_reminders.clients")}
    kept = []
    for r in rows:
        client = clients.get(r["client_id"])
        if client and not client.get("is_internal") and not client.get("deleted_at"):
            kept.append({**r, "client_name": client.get("client_name")})
    return kept


def _reminded(db: Any, firm_id: str, ids: list[str]) -> dict[str, list[date]]:
    """obligation id -> the Indian days its client was reminded of it."""
    found: dict[str, list[date]] = defaultdict(list)
    for r in fetch_all_in(lambda: db.table("practice_email_log").select("id, ref_id, sent_for_date").eq("firm_id", firm_id).eq("event_type", EVENT).eq("status", "sent"),
                          "ref_id", ids, label="deadline_reminders.sent"):
        found[str(r["ref_id"])].append(date.fromisoformat(str(r["sent_for_date"])[:10]))
    return found


def deadline_standing(firm_id: str, rule: dict, today: Optional[date] = None, client_ids: Optional[set[str]] = None, ahead_days: int = SHOWN_AHEAD_DAYS) -> list[dict]:
    """Every coming deadline the rule names, with the reminders sent and the next one. The run sends the ones due today; the screen shows them all."""
    kinds, days = list(rule.get("deadline_kinds") or []), list(rule.get("deadline_days_before") or rule_of.DEFAULT_DAYS_BEFORE)
    db = _db()
    if not kinds or db is None:
        return []
    today = today or ist_today()
    rows = [r for r in _coming(db, firm_id, kinds, today, today + timedelta(days=ahead_days)) if client_ids is None or str(r["client_id"]) in client_ids]
    sent = _reminded(db, firm_id, sorted(str(r["id"]) for r in rows))
    out = []
    for r in rows:
        st = rule_of.state(date.fromisoformat(str(r["due_date"])[:10]), sent.get(str(r["id"]), []), today, days)
        out.append({"id": str(r["id"]), "client_id": str(r["client_id"]), "client_name": r["client_name"], "what": r.get("period_label") or name_of(r["obligation_type"]),
                    "due_date": str(r["due_date"])[:10], "reminders_sent": st.reminders_sent,
                    "last_reminded_on": st.last_reminded_on.isoformat() if st.last_reminded_on else None,
                    "next_on": st.next_on.isoformat() if st.next_on else None, "due_today": st.due_today})
    return sorted(out, key=lambda x: (x["due_date"], x["client_name"] or "", x["what"], x["id"]))


def run_deadline_reminders(firm_id: str, rule: dict, today: Optional[date] = None) -> dict:
    """The daily run's second half. The caller has asked the one switch and the deployment's mail switch."""
    days = list(rule.get("deadline_days_before") or rule_of.DEFAULT_DAYS_BEFORE)
    by_client: dict[str, list[dict]] = defaultdict(list)
    for s in deadline_standing(firm_id, rule, today, ahead_days=max(days)):
        if s["due_today"]:
            by_client[s["client_id"]].append(s)
    clients = emailed = nobody = 0
    for client_id, deadlines in by_client.items():
        outcome = portal_notice_service.deadlines_coming(firm_id, client_id, deadlines, rule.get("deadline_message"))
        clients += 1 if outcome.get("emailed") else 0
        emailed += int(outcome.get("emailed") or 0)
        nobody += 0 if outcome.get("emailed") else 1
    return {"deadlines_due": sum(len(d) for d in by_client.values()), "clients_reminded": clients, "emailed": emailed, "reached_nobody": nobody}


def deadline_reminder_log(firm_id: str, client_ids: Optional[set[str]] = None, limit: int = 200) -> list[dict]:
    """What was sent about deadlines, newest first, in the shape the documents' log has."""
    db = _db()
    if db is None:
        return []
    rows = (db.table("practice_email_log").select("id, ref_id, recipient_email, status, detail, sent_for_date, created_at").eq("firm_id", firm_id)
            .eq("event_type", EVENT).order("created_at", desc=True).order("id", desc=True).limit(limit).execute().data or [])
    ids = sorted({str(r["ref_id"]) for r in rows if r.get("ref_id")})
    about = {str(r["id"]): r for r in fetch_all_in(lambda: db.table("compliance_records").select("id, client_id, obligation_type, period_label").eq("firm_id", firm_id),
                                                   "id", ids, label="deadline_reminders.log_obligations")}
    names = {c["id"]: c.get("client_name") for c in fetch_all_in(lambda: db.table("clients").select("id, client_name").eq("firm_id", firm_id).eq("is_internal", False), "id",
                                                                 sorted({r["client_id"] for r in about.values()}), label="deadline_reminders.log_clients")}
    out = []
    for r in rows:
        record = about.get(str(r.get("ref_id"))) or {}
        client_id = record.get("client_id")
        if client_ids is not None and str(client_id or "") not in client_ids:
            continue
        out.append({"id": r.get("id"), "request_id": None, "request_title": record.get("period_label") or (name_of(record["obligation_type"]) if record else None),
                    "client_id": client_id, "client_name": names.get(client_id), "to": r.get("recipient_email"), "status": r.get("status"), "detail": r.get("detail"),
                    "sent_for_date": r.get("sent_for_date"), "created_at": r.get("created_at")})
    return out
