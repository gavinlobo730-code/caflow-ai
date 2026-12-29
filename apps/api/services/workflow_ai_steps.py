"""What the AI's steps of a workflow read, ask and hand over, and what a person's approval of each does (POST-A-051). `domain/workflow/ai_steps` holds the words.

Registered with the engine when this module is imported, as `services/workflow_actions` is. EVERY FUNCTION HERE THAT ASKS THE AI ONLY PREPARES: it returns what a
person is shown, and writes nothing. The one that sends (`_carry_message`) is reached from an approval and from nowhere else, and sends the words that were approved.

WHAT LEAVES. A message is drafted from the firm's own instruction and the run's return and date; the client is "the client" and no list, book or record goes with it.
Reading a document or the client's messages sends what they say, so those two steps are offered only where the AI may read a client's books at all: for a firm named
in `AI_BOOK_LOOKUP_FIRMS` until counsel's reading is in (the owner's list, S1), and never for one that has turned that reading off. The builder says so before a
workflow is saved.
"""
from __future__ import annotations

import io
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException

import domain.portal_service as portal_store
from core import db_provider
from core.ist_clock import ist_date_of
from core.permission_words import refused_sentence
from core.permissions import can_user, is_at_least
from core.storage_door import storage_folder
from domain import compliance_names
from domain.ai import groq_text, untrusted
from domain.ai.extraction_schemas import ExtractionRefused
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.workflow import ai_steps, outside
from domain.workflow_engine_v2 import WorkflowStepValidationError
from middleware.rate_limit import enforce
from services import ai_book_lookups, ai_books_switch_service, client_document_store, portal_notice_service, workflow_actions

_logger = logging.getLogger("caflow.workflow.ai")

NOT_SET_UP = "The AI is not set up on this server, so this step could not be done and the run stopped here."
NOT_FOR_THIS_FIRM = "The AI does not read clients' documents or messages for this firm, so this step could not be done and the run stopped here."


def may_read_clients(firm_id: Optional[str]) -> bool:
    """Whether the AI may be given a client's document or messages for this firm at all: what the builder offers and what a run asks again."""
    return ai_book_lookups.enabled_for(firm_id) and ai_books_switch_service.may_read(firm_id)


def _ask(firm_id: str, messages: list[dict], schema: Any, max_tokens: int) -> str:
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise WorkflowStepValidationError(NOT_SET_UP)
    _within_the_limit(firm_id)
    try:
        return groq_text.chat_sync(messages, api_key=key, max_tokens=max_tokens, temperature=0.0, reasoning_effort="low", response_schema=schema, feature="workflow_step",
                                   firm_id=firm_id).text
    except groq_text.ProviderFailed as exc:
        raise WorkflowStepValidationError(f"{exc.sentence} The run stopped here.") from exc


def _within_the_limit(firm_id: str) -> None:
    try:
        enforce("intelligence", firm_id)
    except HTTPException as exc:
        raise outside.NotYet() from exc


def _read(reader, reply: str) -> Any:
    try:
        return reader(reply)
    except ExtractionRefused as exc:
        raise WorkflowStepValidationError(f"{exc.sentence} The run stopped here.") from exc


# ── a message to the client ───────────────────────────────────────────────────

def _facts(data: dict) -> list[str]:
    """What the run itself knows that a message may name: the return it is about and the day it is due."""
    if not data.get("obligation_type"):
        return []
    due = str(data.get("due_date") or "")[:10]
    name = f"{compliance_names.name_of(data['obligation_type'])} {data.get('period_label') or ''}".strip()
    return [f"The return or payment it is about: {name}." + (f" It is due on {day_text(due)}." if due else "")]


def draft_message(firm_id: str, _client_id: str, params: dict, run: dict) -> dict:
    data = run["instance"].get("trigger_data") or {}
    about = str(params["about"]).strip()
    for word, value in (("{client}", "the client"), ("{return}", f"{compliance_names.name_of(data.get('obligation_type'))} {data.get('period_label') or ''}".strip()),
                        ("{due date}", day_text(str(data.get("due_date") or "")[:10]) if data.get("due_date") else "")):
        about = about.replace(word, value)
    asked = ai_steps.message_request(params, about, _facts(data))
    subject, message = _read(ai_steps.read_message, _ask(
        firm_id, [{"role": "system", "content": ai_steps.MESSAGE_PROMPT}, {"role": "user", "content": asked}], ai_steps.MESSAGE_SCHEMA, groq_text.NARRATION_MAX_TOKENS))
    return {"kind": "message", "purpose": params["purpose"], "asked_for": str(params.get("title") or "").strip() or None, "subject": subject, "message": message,
            "check": ai_steps.not_given(f"{subject} {message}", asked), "written_from": about}


def _carry_message(firm_id: str, client_id: str, params: dict, run: dict, approved: dict) -> dict:
    """Send what was approved, by the door the same act has by hand: a document request with its own notice, or a mail to the client's portal contacts."""
    if params["purpose"] == "document_request":
        done = workflow_actions.request_document(firm_id, client_id, {**params, "description": approved["message"]}, run)
        return {**done, "sent": done["contacts_told"], "not_sent_because": done["not_told_because"]}
    done = workflow_actions.email_client(firm_id, client_id, {"subject": approved["subject"], "message": approved["message"]}, run)
    return {**done, "sent": done["contacts_mailed"], "not_sent_because": done["not_mailed_because"]}


# ── a document, read or summed up ─────────────────────────────────────────────

def _document(firm_id: str, client_id: str, run: dict) -> tuple[dict, bytes]:
    """The document that started the run, of this client, and what is in it."""
    if not may_read_clients(firm_id):
        raise WorkflowStepValidationError(NOT_FOR_THIS_FIRM)
    row = client_document_store.a_live_document(db_provider.service_db_or_none(), firm_id, client_id, str((run["instance"].get("trigger_data") or {}).get("document_id") or ""))
    if row is None:
        raise WorkflowStepValidationError("The document that started this run is no longer kept for this client, so there was nothing to read and the run stopped here.")
    try:
        return row, _content_of(firm_id, client_id, row)
    except Exception as exc:
        raise WorkflowStepValidationError("The document could not be opened, so it was not read and the run stopped here.") from exc


def _content_of(firm_id: str, client_id: str, row: dict) -> bytes:
    return storage_folder(client_document_store.BUCKET, firm_id, client_id).download(row["file_path"])


def _text_of(row: dict, content: bytes) -> str:
    """The document's own text, whole. A scan or another kind of file has none here, which is said and never guessed at."""
    name, kind = str(row.get("file_name") or "").lower(), str(row.get("mime_type") or "")
    text = ""
    if "pdf" in kind or name.endswith(".pdf"):
        from pdfminer.high_level import extract_text
        try:
            text = extract_text(io.BytesIO(content)) or ""
        except Exception as exc:
            raise WorkflowStepValidationError("The document is not a PDF that can be opened, so it was not read and the run stopped here.") from exc
    elif kind.startswith("text/") or name.endswith(".txt"):
        text = content.decode("utf-8", errors="replace")
    if not text.strip():
        raise WorkflowStepValidationError("The document has no readable text (a photo, a scan or another kind of file), so it was not read and the run stopped here.")
    return text.strip()


def read_document(firm_id: str, client_id: str, params: dict, run: dict) -> dict:
    row, content = _document(firm_id, client_id, run)
    reader = _a_bill if params["read_as"] == "bill" else _a_notice
    fields, check = reader(firm_id, row, content)
    return {"kind": "reading", "read_as": params["read_as"], "document": _named(row), "fields": fields, "check": check,
            "text": ". ".join(f"{label}: {value}" for label, value in fields if value) + "."}


def _named(row: dict) -> dict:
    return {"id": row.get("id"), "file_name": row.get("file_name")}


def _a_bill(firm_id: str, row: dict, content: bytes) -> tuple[list[list[Optional[str]]], list[str]]:
    from routers.document_intelligence_v1 import _run_extraction
    _within_the_limit(firm_id)
    read, why, _status = _run_extraction(content, str(row.get("mime_type") or ""), str(row.get("file_name") or ""), firm_id=firm_id)
    if why or read is None:
        raise WorkflowStepValidationError(f"{why or 'The AI could not read the document.'} The run stopped here.")
    tax = sum(read[k] for k in ("cgst_paise", "sgst_paise", "igst_paise"))
    fields: list[list[Optional[str]]] = [
        ["Supplier", read.get("vendor_name")], ["Supplier's GSTIN", read.get("vendor_gstin")], ["Bill number", read.get("invoice_no")], ["Bill date", _day(read.get("invoice_date"))],
        ["Value before tax", _amount(read["taxable_amount_paise"])], ["GST", _amount(tax)], ["Total", _amount(read["total_paise"])]]
    return fields, []


def _a_notice(firm_id: str, row: dict, content: bytes) -> tuple[list[list[Optional[str]]], list[str]]:
    from routers.document_intelligence_v2 import NOTICE_READ_LIMIT, _run_notice_extraction
    text = _text_of(row, content)
    _within_the_limit(firm_id)
    read, why, _status = _run_notice_extraction(text, firm_id=firm_id)
    if why or read is None:
        raise WorkflowStepValidationError(f"{why or 'The AI could not read the document.'} The run stopped here.")
    fields: list[list[Optional[str]]] = [
        ["From", read.get("authority")], ["Kind of notice", str(read.get("notice_type") or "").replace("_", " ")], ["Reference", read.get("reference_no")],
        ["Dated", _day(read.get("issue_date"))], ["Reply by", _day(read.get("response_due_date"))], ["What it says", read.get("description")]]
    return fields, (["The notice is long and only its first part was read. Look for the dates and amounts further down."] if len(text) > NOTICE_READ_LIMIT else [])


def _day(iso: Optional[str]) -> Optional[str]:
    return day_text(iso) if iso else None


def _amount(paise: int) -> Optional[str]:
    return rupee_text(paise) if paise else None            # the reader gives 0 for a figure that is not on the document


def sum_up(firm_id: str, client_id: str, params: dict, run: dict) -> dict:
    if params["of"] == "document":
        row, content = _document(firm_id, client_id, run)
        text, about = _text_of(row, content), {"document": _named(row)}
    else:
        text, about = _messages(firm_id, client_id)
    if len(text) > ai_steps.DOCUMENT_LIMIT:
        raise WorkflowStepValidationError("The document is too long to be summed up whole, and it is never summed up in part, so the run stopped here.")
    summary = _read(ai_steps.read_summary, _ask(firm_id, untrusted.messages(ai_steps.SUMMARY_PROMPT, text), ai_steps.SUMMARY_SCHEMA, groq_text.NARRATION_MAX_TOKENS))
    return {"kind": "summary", "of": params["of"], **about, "text": summary, "check": ai_steps.not_given(summary, text)}


def _messages(firm_id: str, client_id: str) -> tuple[str, dict]:
    """The client's last messages on the portal and the practice's answers, oldest first."""
    if not may_read_clients(firm_id):
        raise WorkflowStepValidationError(NOT_FOR_THIS_FIRM)
    since = (datetime.now(timezone.utc) - timedelta(days=ai_steps.MESSAGES_DAYS)).isoformat()
    db = db_provider.service_db_or_none()
    if db is None:
        rows = [{"from_ca": m.get("from_ca"), "body": m.get("text"), "created_at": m.get("created_at")} for m in portal_store.list_messages(firm_id, client_id)]
    else:
        rows = [{"from_ca": m.get("sender_type") == "ca", "body": m.get("body"), "created_at": m.get("created_at")}
                for m in (db.table("portal_messages").select("id, body, sender_type, created_at").eq("firm_id", firm_id).eq("client_id", client_id)
                          .gte("created_at", since).order("created_at", desc=True).limit(ai_steps.MESSAGES_LIMIT).execute().data or [])]
    rows = sorted((r for r in rows if str(r["created_at"] or "") >= since), key=lambda r: str(r["created_at"]))[-ai_steps.MESSAGES_LIMIT:]
    if not any(not r["from_ca"] for r in rows):
        raise WorkflowStepValidationError(f"The client has sent no message on the portal in the last {ai_steps.MESSAGES_DAYS} days, so there was nothing to sum up and the run stopped here.")
    lines = [f"{'The practice' if r['from_ca'] else 'The client'}, {_said_on(r['created_at'])}: {r['body']}" for r in rows]
    return "\n".join(lines), {"messages": len(rows)}


def _said_on(stamp: Any) -> str:
    day = ist_date_of(stamp)
    return day_text(day.isoformat()) if day else "undated"


def _carry_words(word: str):
    def carry(_firm_id: str, _client_id: str, _params: dict, run: dict, approved: dict) -> dict:
        """The approved words go to the steps after, and nowhere else."""
        return {"approved_words": {**(run["context"].get("approved_words") or {}), word: approved["text"]}}
    return carry


outside.PREPARES.update(ai_client_message=draft_message, ai_read_document=read_document, ai_summary=sum_up)
outside.CARRIES.update(ai_client_message=_carry_message, ai_read_document=_carry_words("{reading}"), ai_summary=_carry_words("{summary}"))


# ── the approvals list ────────────────────────────────────────────────────────

def why_not_theirs(current_user: dict, approval: dict) -> Optional[str]:
    """Why this person may not answer an approval, or None. The step names who: a Partner, or a Manager (whom a Partner may stand in for). Approving a message to a
    client also asks the permission sending one by hand does."""
    asked = "Manager" if approval.get("approver_role") == "Manager" else "Partner"
    if not is_at_least(str(current_user.get("role") or ""), asked):
        return "This step asks a Manager or a Partner to answer it." if asked == "Manager" else "This step asks a Partner to answer it."
    if _proposal(approval).get("kind") == "message" and not can_user(current_user, "portal", "write"):
        return f"Approving this sends a message to the client. {refused_sentence('portal', 'write')}"
    return None


def _proposal(approval: dict) -> dict:
    return (approval.get("context_data") or {}).get("proposal") or {}


def shown(current_user: dict, approvals: list[dict]) -> list[dict]:
    """The approvals with what the AI prepared beside each, whom a message goes to, and why this person cannot answer one they cannot."""
    waiting = [a for a in approvals if a.get("status") == "pending"]
    goes_to = {str(a["client_id"]): portal_notice_service.who_would_be_mailed(current_user["firm_id"], str(a["client_id"]))
               for a in waiting if _proposal(a).get("kind") == "message" and a.get("client_id")}
    return [{**a, "prepared": _proposal(a) or None, "refused": why_not_theirs(current_user, a) if a.get("status") == "pending" else None,
             "goes_to": goes_to.get(str(a.get("client_id")))} for a in approvals]


def as_approved(approval: dict, answer: Any) -> Optional[dict]:
    """What the approval holds once a message is approved in the person's own words, or None where nothing was changed."""
    if answer.subject is None and answer.message is None:
        return None
    was = _proposal(approval)
    if was.get("kind") != "message" or answer.decision != "approved":
        raise HTTPException(422, "Only a message the AI drafted can be changed as it is approved.")
    now = {**was, "subject": (answer.subject or was["subject"]).strip(), "message": (answer.message or was["message"]).strip()}
    if not now["subject"] or not now["message"]:
        raise HTTPException(422, "A message needs a subject and some words.")
    if (now["subject"], now["message"]) == (was["subject"], was["message"]):
        return None
    return {**approval["context_data"], "proposal": {**now, "changed": True, "drafted": {"subject": was["subject"], "message": was["message"]}}}


def outcome_of(run: Optional[dict]) -> Optional[str]:
    """What an approval came to, in a sentence, where there is something to say: how many were mailed, that nobody was and why, or why the run stopped."""
    if not run:
        return None
    if run.get("status") == "failed":
        return str(run.get("error_message") or "The run stopped here.")
    done = run.get("done") or {}
    if "sent" not in done:
        return None
    sent = done["sent"]
    if not sent:
        return str(done.get("not_sent_because") or "Nobody was mailed.")
    return f"Sent to {sent} contact{'' if sent == 1 else 's'}."
