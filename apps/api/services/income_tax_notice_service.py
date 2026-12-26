"""A client's income-tax notices are read, recorded, moved on and removed through the API, in the one register of notices (POST-B-123).

WHAT WAS WRONG
    There were two registers. A notice a CA typed on the income-tax notices screen went straight from the browser into `it_notices`, which nothing else in
    the product read: it never lowered the client's health score, made no task, told no partner, and its response date was on no list. A notice the AI
    read went into `government_notices`, which all of those read. The owner chose one register (14-12-2026), and it is `government_notices`.

WHAT THIS MODULE DOES
    * `list_notices`: the firm's income-tax notices the caller reaches, those a CA typed and those the AI read, newest received first.
    * `record_notice`: one row, standing at once, because the person who typed it read the notice itself: `ca_approved` by them. Where it still wants an
      answer its response task is made and the other partners are told, exactly as an approved reading's are (`services/government_notice_service`).
    * `set_status` and `remove_notice`. A reading nobody has checked cannot be moved on (it is not yet a notice the firm stands behind), and neither
      function touches the response task: a task has its own person, status and history. Both say when that task is still open.

WHAT IT DOES NOT DO
    It judges no section and no amount. An amount that was not typed is not recorded, which is not nil. Nothing is sent to the department.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Mapping, Optional

from core.authz import within_client_scope
from core.db_paging import fetch_all
from core.ist_clock import ist_day_iso, ist_today
from core.observability import capture_soft_failure
from core.storage_door import storage_folder
from domain import notices
from domain.ai.extraction_schemas import MAX_PAST_YEARS, MAX_RESPONSE_WINDOW_DAYS
from domain.day_text import day_text
from services import government_notice_service as follow
from services.audit_service import log_event
from services.timeline_service import timeline_service

NOT_FOUND = "Notice not found"
BUCKET = "Documents"


class NoticeRefused(Exception):
    """A notice, or a change to one, that is refused, with the HTTP status and the sentence the screen shows."""

    def __init__(self, status_code: int, sentence: str):
        super().__init__(sentence)
        self.status_code = status_code
        self.sentence = sentence


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _shown(row: Mapping) -> dict:
    """The row as the screen reads it: whether each document is there and never its place in the store."""
    out = {k: v for k, v in row.items() if k not in ("notice_storage_path", "response_storage_path", "firm_id")}
    out["has_notice_document"] = bool(row.get("notice_storage_path"))
    out["has_response_document"] = bool(row.get("response_storage_path"))
    out["label"] = notices.label(row)
    return out


def list_notices(db, firm_id: str, *, allowed_client_ids: Optional[set[str]], client_id: Optional[str] = None) -> list[dict]:
    def query():
        q = (db.table("government_notices").select(
            "id, client_id, notice_type, section, assessment_year, received_on, issue_date, response_due_date, amount_demanded_paise, status, reference_no, "
            "description, ca_approved, task_id, notice_storage_path, response_storage_path, created_at")
            .eq("firm_id", firm_id).in_("notice_type", list(notices.INCOME_TAX_TYPES)))
        return q.eq("client_id", client_id) if client_id else q
    rows = within_client_scope(fetch_all(query, label="income_tax_notices"), allowed_client_ids)
    # A reading has the day the notice was issued and not the day it arrived; either one places it in the list.
    newest = sorted(rows, key=lambda r: (str(r.get("received_on") or r.get("issue_date") or ist_day_iso(r.get("created_at"))), str(r["id"])), reverse=True)
    return [_shown(r) for r in newest]


def find(db, firm_id: str, notice_id: str) -> Optional[dict]:
    rows = (db.table("government_notices").select("*").eq("id", notice_id).eq("firm_id", firm_id)
            .in_("notice_type", list(notices.INCOME_TAX_TYPES)).execute().data or [])
    return rows[0] if rows else None


def _judge_dates(received: date, due: Optional[date], today: date) -> None:
    """The bounds a reading is held to (`extraction_schemas`), said about what a person typed. A response date BEFORE the day the notice was received is
    let through: a notice is often found on the portal after its date has passed."""
    if received > today:
        raise NoticeRefused(422, f"The date received, {day_text(received)}, has not come yet.")
    oldest = today - timedelta(days=MAX_PAST_YEARS * 366)
    for what, day in (("date received", received), ("response due date", due)):
        if day is not None and day < oldest:
            raise NoticeRefused(422, f"The {what}, {day_text(day)}, is more than {MAX_PAST_YEARS} years ago. Check it against the notice.")
    if due is not None and due > today + timedelta(days=MAX_RESPONSE_WINDOW_DAYS):
        raise NoticeRefused(422, f"The response due date, {day_text(due)}, is more than two years away. Check it against the notice.")


def record_notice(reader, writer, user: Mapping, typed: Mapping) -> dict:
    """Record a notice a CA has in front of them. `typed` is the route's checked body."""
    firm_id, client_id = user["firm_id"], str(typed["client_id"])
    _judge_dates(typed["received_on"], typed.get("response_due_date"), ist_today())
    reference = (typed.get("reference_no") or "").strip() or None
    if reference:
        same = (reader.table("government_notices").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("reference_no", reference).limit(1).execute().data or [])
        if same:
            raise NoticeRefused(409, f"This client already has a notice with the reference {reference}. It is one notice on one register, so it was not added again.")
    stamp, notice_id, status = _now(), str(uuid.uuid4()), typed["status"]
    due = typed.get("response_due_date")
    row = {
        "id": notice_id,
        "firm_id": firm_id,
        "client_id": client_id,
        "notice_type": "income_tax_notice",
        "authority": notices.INCOME_TAX_AUTHORITY,
        "reference_no": reference,
        "section": (typed.get("section") or "").strip() or None,
        "assessment_year": typed.get("assessment_year"),
        "received_on": typed["received_on"].isoformat(),
        "response_due_date": due.isoformat() if due else None,
        "amount_demanded_paise": typed.get("amount_demanded_paise"),
        "description": (typed.get("notes") or "").strip(),
        "status": status,
        "ca_approved": True,
        "ca_approved_by": user.get("id"),
        "ca_approved_at": stamp,
        "created_at": stamp,
        "updated_at": stamp,
    }
    writer.table("government_notices").insert(row).execute()
    log_event(firm_id, "government_notice", notice_id, "create", actor_id=user.get("auth_user_id"), actor_email=user.get("email"), new_data=row)

    task_id = None
    if notices.wants_an_answer(status):
        task_id = follow.create_response_task(writer, firm_id, client_id, row, source="Income Tax")
        if task_id:
            (writer.table("government_notices").update({"task_id": task_id}).eq("id", notice_id).eq("firm_id", firm_id).execute())
        follow.tell_partners(writer, firm_id, notice_id, row, headline="Income tax notice recorded", except_user_id=user.get("id"))
    timeline_service.log_timeline_event(
        client_id=client_id, firm_id=firm_id, financial_year="", category="compliance", event_type="notice_recorded",
        title=f"{notices.label(row)} recorded",
        description=f"Received {day_text(row['received_on'])}." + (f" Response due {day_text(due)}." if due else ""),
        severity="warning" if notices.wants_an_answer(status) else "info",
        entity_type="government_notice", entity_id=notice_id, actor_id=user.get("auth_user_id"), actor_name=user.get("email"),
    )
    return {**_shown({**row, "task_id": task_id}), "task_created": bool(task_id), "task_wanted": notices.wants_an_answer(status)}


def _task_is_open(reader, firm_id: str, task_id: Optional[str]) -> bool:
    if not task_id:
        return False
    rows = reader.table("tasks").select("id, status, deleted_at").eq("id", task_id).eq("firm_id", firm_id).execute().data or []
    return bool(rows) and rows[0].get("status") != "completed" and not rows[0].get("deleted_at")


def set_status(reader, writer, user: Mapping, notice: Mapping, status: str) -> dict:
    """Move a notice on. The change is asked of the row as it was read, so two people moving it at once do not overwrite each other in silence."""
    if not notice.get("ca_approved"):
        raise NoticeRefused(409, "This notice was read by the AI and nobody has checked it yet. Check it on the client's Compliance page first.")
    firm_id, notice_id = user["firm_id"], notice["id"]
    changed = (writer.table("government_notices").update({"status": status, "updated_at": _now()})
               .eq("id", notice_id).eq("firm_id", firm_id).eq("status", notice["status"]).execute().data or [])
    if not changed:
        raise NoticeRefused(409, "Somebody changed this notice while you had it open. Read the list again and look at its status.")
    log_event(firm_id, "government_notice", notice_id, "status_change", actor_id=user.get("auth_user_id"), actor_email=user.get("email"),
              old_data={"status": notice["status"]}, new_data={"status": status})
    return {**_shown(changed[0]), "response_task_open": not notices.wants_an_answer(status) and _task_is_open(reader, firm_id, notice.get("task_id"))}


def remove_notice(reader, writer, user: Mapping, notice: Mapping) -> dict:
    """Delete a notice and the documents filed on it. The whole row goes to the audit log first; a document that could not be removed is reported."""
    firm_id, notice_id, client_id = user["firm_id"], str(notice["id"]), str(notice["client_id"])
    gone = writer.table("government_notices").delete().eq("id", notice_id).eq("firm_id", firm_id).execute().data or []
    if not gone:
        raise NoticeRefused(404, NOT_FOUND)
    log_event(firm_id, "government_notice", notice_id, "delete", actor_id=user.get("auth_user_id"), actor_email=user.get("email"), old_data=dict(notice))
    kept = 0
    for path in (notice.get("notice_storage_path"), notice.get("response_storage_path")):
        if not path:
            continue
        try:
            removed = storage_folder(BUCKET, firm_id, client_id, "notices", notice_id).remove([path])
        except Exception as exc:  # noqa: BLE001 - the notice is gone; the file left behind is said
            capture_soft_failure(exc, operation="income_tax_notice.remove_document", firm_id=firm_id)
            removed = None
        kept += 0 if removed else 1
    return {"deleted": True, "documents_left_behind": kept, "response_task_open": _task_is_open(reader, firm_id, notice.get("task_id"))}
