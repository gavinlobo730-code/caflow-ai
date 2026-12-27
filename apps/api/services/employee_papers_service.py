"""The papers kept with an employee's record, stored and opened for the payroll tier alone (POST-A-736; the rules are `domain/payroll/employee_papers`).

THE FILE AND THE ROW ARE NEVER LEFT APART
    The file is stored first and taken out again if the row could not be written, so nothing sits in storage that no record names. Taking a paper off
    removes the FILE first: an identity proof that somebody asked to be rid of must not outlive the record of it, and a row that still names a file that
    is gone can be taken off again, where a file nobody names could not. A list changed by somebody else since it was read is refused, never written over.

WHERE THE FILE IS
    `{firm}/{client}/employee-papers/{employee}/…` in the private bucket, through `core/storage_door` bound to that very folder. It has no row in
    `client_documents`, so the Documents screen, the client portal and the exports, which read that table, do not know it exists. A firm's permanent
    delete finds stored files by the firm's folder (migration 817), so it takes these too.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException

from core import db_provider
from core.authz import can_access_client
from core.observability import capture_soft_failure
from core.storage_door import StoragePathRefused, storage_folder
from core.uploads import AcceptedUpload, safe_path_segment
from domain.payroll import employee_papers as papers
from services import named_row_ownership
from services.audit_service import log_event
from services.internal_client_service import assert_practice_payroll_is_the_partners

BUCKET, FOLDER = "Documents", "employee-papers"
LINK_SECONDS = 300
MISSING = "That employee was not found."
NO_PAPER = "That paper is not kept with this employee any more."
CHANGED = "Somebody changed this employee's record at the same moment. Open the papers again and try once more."
NOT_STORED = "The file could not be stored. Nothing was saved; try again."
NOT_REMOVED = "The file could not be removed, so the paper is still kept. Try again in a minute."


def employee(db, user: dict, employee_id: str) -> dict:
    """The employee, if they are the caller's firm's and the caller reaches the client; one answer for a missing one and for somebody else's."""
    rows = named_row_ownership.rows_of(db_provider.privileged_for(db).table("payroll_employees").select("id, client_id, attachments, attachments_changed_at")
                                       .eq("id", employee_id).eq("firm_id", user["firm_id"]).limit(1))
    if not rows or not can_access_client(user, rows[0]["client_id"]):
        raise HTTPException(status_code=404, detail=MISSING)
    assert_practice_payroll_is_the_partners(rows[0]["client_id"], user)
    return rows[0]


def listed(row: dict) -> dict:
    return {"papers": [papers.shown(p) for p in papers.stored(row.get("attachments"))], "kinds": [{"key": k, "words": w} for k, w in papers.KINDS.items()]}


def _folder(user: dict, row: dict):
    return storage_folder(BUCKET, user["firm_id"], row["client_id"], FOLDER, row["id"])


def _save(db, user: dict, row: dict, after: list, *, action: str, paper: dict) -> dict:
    stamp = datetime.now(timezone.utc).isoformat()
    q = (db_provider.privileged_for(db).table("payroll_employees").update({"attachments": after, "attachments_changed_at": stamp})
         .eq("id", row["id"]).eq("firm_id", user["firm_id"]).eq("client_id", row["client_id"]))
    # The stamp the list was read under (migration 925): two people adding at once must not lose one of the papers.
    q = q.eq("attachments_changed_at", row["attachments_changed_at"]) if row.get("attachments_changed_at") else q.is_("attachments_changed_at", "null")
    if not (q.execute().data or []):
        raise HTTPException(status_code=409, detail=CHANGED)
    # What was done to which paper, and never its name: a file's name is often the person's.
    log_event(user["firm_id"], "payroll_employee", row["id"], "update", actor_id=user.get("auth_user_id"), actor_email=user.get("email"),
              metadata={"source": action, "paper_id": paper["id"], "kind": paper.get("kind")})
    return listed({**row, "attachments": after})


def keep(db, user: dict, employee_id: str, *, kind: str, name: str, file: AcceptedUpload) -> dict:
    row = employee(db, user, employee_id)
    before = row.get("attachments") or []
    called = (name or "").strip() or file.display_name
    wrong = papers.problem(before, kind, called)
    if wrong:
        raise HTTPException(status_code=422, detail=wrong)
    entry = {"id": str(uuid4()), "kind": kind, "name": called, "size": len(file.content), "added_by": user.get("id"),
             "added_at": datetime.now(timezone.utc).isoformat()}
    entry["path"] = "/".join([str(user["firm_id"]), safe_path_segment(str(row["client_id"]), field="client_id"), FOLDER,
                              safe_path_segment(str(row["id"]), field="employee_id"), f"{entry['id']}_{file.storage_name}"])
    store = _folder(user, row)
    if getattr(store.upload(entry["path"], file.content, file.content_type), "error", None):
        raise HTTPException(status_code=502, detail=NOT_STORED)
    try:
        return _save(db, user, row, [*before, entry], action="employee_paper_added", paper=entry)
    except Exception:
        try:
            store.remove([entry["path"]])
        except Exception as left:  # noqa: BLE001 - the first failure is the one the person is told
            capture_soft_failure(left, operation="employee_papers.take_out_again", firm_id=user["firm_id"], employee_id=row["id"])
        raise


def link(db, user: dict, employee_id: str, paper_id: str) -> tuple[dict, dict, str]:
    """(employee, paper, a link that opens it for five minutes)."""
    row = employee(db, user, employee_id)
    entry = papers.one(row.get("attachments"), paper_id)
    if not entry:
        raise HTTPException(status_code=404, detail=NO_PAPER)
    try:
        signed = _folder(user, row).create_signed_url(entry["path"], LINK_SECONDS)
    except StoragePathRefused as refused:
        raise HTTPException(status_code=404, detail=NO_PAPER) from refused
    url = (signed.get("signedURL") or signed.get("signedUrl")) if isinstance(signed, dict) else None
    if not url:
        raise HTTPException(status_code=502, detail="The file could not be opened. Try again in a minute.")
    return row, entry, url


def take_off(db, user: dict, employee_id: str, paper_id: str) -> dict:
    row = employee(db, user, employee_id)
    entry = papers.one(row.get("attachments"), paper_id)
    if not entry:
        return listed(row)   # gone already is what was asked for
    try:
        _folder(user, row).remove([entry["path"]])
    except StoragePathRefused as refused:
        # The entry names a file outside this employee's folder, which is not this employee's to remove. The entry goes, and it is reported.
        capture_soft_failure(refused, operation="employee_papers.names_a_file_elsewhere", firm_id=user["firm_id"], employee_id=row["id"])
    except Exception as failed:
        capture_soft_failure(failed, operation="employee_papers.remove", firm_id=user["firm_id"], employee_id=row["id"])
        raise HTTPException(status_code=502, detail=NOT_REMOVED) from failed
    return _save(db, user, row, papers.without(row.get("attachments") or [], paper_id), action="employee_paper_removed", paper=entry)
