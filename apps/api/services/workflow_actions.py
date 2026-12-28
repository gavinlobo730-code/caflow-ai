"""The workflow steps that reach the client, and the live facts a check asks (POST-A-204). Registered with the engine when this module is imported.

Each goes through the door a person's own click uses: a document request is a row of `document_requests` with the client told by the request's own notice, and an
e-mail goes to the client's portal contacts through the practice's mail (`portal_notice_service`), so the mail switch, a suppressed address and the send
log all apply. A client nobody could be told is SAID on the run's step and recorded as skipped where the step was the telling itself.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import domain.portal_service as portal_store
from core import db_provider
from core.ist_clock import ist_today
from domain import compliance_names
from domain.day_text import day_text
from domain.practice.compliance_overdue import SETTLED
from domain.workflow import outside
from repositories.client_repository import client_repo
from services import portal_notice_service

#: How many characters of a client's mail are kept as its subject.
SUBJECT_LIMIT = 200


def request_document(firm_id: str, client_id: str, params: dict, run: dict) -> dict:
    """Ask the client for a document, as the Documents requested screen does, and tell their portal contacts."""
    days = params.get("due_in_days")
    due = run["due_day"] or ((ist_today() + timedelta(days=int(days))).isoformat() if days is not None else None)
    title, description = str(params["title"]).strip(), str(params.get("description") or "").strip() or None
    db = db_provider.service_db_or_none()
    if db is None:
        row = portal_store.create_document_request(firm_id=firm_id, client_id=client_id, title=title, description=description, due_date=due)
    else:
        row = {"id": str(uuid.uuid4()), "firm_id": firm_id, "client_id": client_id, "requested_by": None, "title": title, "description": description, "due_date": due,
               "is_urgent": False, "status": "pending", "fulfilled_at": None, "created_at": datetime.now(timezone.utc).isoformat()}
        row = (db.table("document_requests").insert(row).execute().data or [row])[0]
    told = portal_notice_service.document_requested(firm_id, client_id, row)
    return {"document_request_id": row["id"], "document_request_ids": [*(run["context"].get("document_request_ids") or []), row["id"]],
            "asked_for": title, "contacts_told": told["emailed"], "not_told_because": told["reason"]}


def _filled_in(text: str, firm_id: str, client_id: str, trigger_data: dict) -> str:
    """The firm's words with what this run knows put in. A save refuses a word its trigger cannot fill in (`vocabulary.unfilled_word`)."""
    client = client_repo.find_by_id(client_id, firm_id) or {}
    filing = compliance_names.name_of(trigger_data.get("obligation_type"))
    period = str(trigger_data.get("period_label") or "")
    due = str(trigger_data.get("due_date") or "")[:10]
    for word, value in (("{client}", client.get("client_name") or client.get("legal_name") or "Client"), ("{return}", f"{filing} {period}".strip()),
                        ("{due date}", day_text(due) if due else "")):
        text = text.replace(word, value)
    return text


def email_client(firm_id: str, client_id: str, params: dict, run: dict) -> dict:
    """The firm's own words to the client's portal contacts, in the practice's name."""
    data = run["instance"].get("trigger_data") or {}
    subject = _filled_in(str(params["subject"]).strip(), firm_id, client_id, data)[:SUBJECT_LIMIT]
    message = _filled_in(str(params["message"]).strip(), firm_id, client_id, data)
    told = portal_notice_service.workflow_mail(firm_id, client_id, str(run["instance"]["id"]), subject, message)
    said = {"subject": subject, "contacts_mailed": told["emailed"], "not_mailed_because": told["reason"]}
    return said if told["emailed"] else {**said, "_action_status": "skipped"}


# ── what a check asks ───────────────────────────────────────────────────────────

def _deadline_is_open(firm_id: str, _client_id: Optional[str], run: dict) -> bool:
    """Whether the obligation that started the run is still to be filed. One no longer on the calendar is not: there is nothing left to chase."""
    obligation = (run["instance"].get("trigger_data") or {}).get("obligation_id")
    db = db_provider.service_db_or_none()
    if db is None or not obligation:
        return False
    rows = (db.table("compliance_records").select("status").eq("id", obligation).eq("firm_id", firm_id).is_("deleted_at", "null").limit(1).execute().data) or []
    return bool(rows) and rows[0].get("status") not in SETTLED


def _document_is_awaited(firm_id: str, _client_id: Optional[str], run: dict) -> bool:
    asked = list(run["context"].get("document_request_ids") or [])
    if not asked:
        return False
    db = db_provider.service_db_or_none()
    if db is None:
        return any((portal_store.get_document_request(i) or {}).get("status") == "pending" for i in asked)
    return bool(db.table("document_requests").select("id").eq("firm_id", firm_id).in_("id", asked).eq("status", "pending").limit(1).execute().data)


def _client_has_gst(firm_id: str, client_id: Optional[str], _run: dict) -> bool:
    client: Any = client_repo.find_by_id(client_id, firm_id) if client_id else None
    return bool((client or {}).get("gstin"))


outside.ACTIONS.update(request_document=request_document, email_client=email_client)
outside.CHECKS.update(deadline_is_open=_deadline_is_open, document_is_awaited=_document_is_awaited, client_has_gst=_client_has_gst)
