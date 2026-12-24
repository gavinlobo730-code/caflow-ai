"""The batch bill upload and its review queue (POST-B-083, decided by the owner on 29-11-2026).

A CA drops up to MAX_FILES supplier bills for one client. Each file is checked (size, kind, its bytes), stored in the client's own
folder where a bill's attachment already lives, and queued (`bill_upload_items`, migration 831). Each is then READ in the
background, one at a time, by the same reading the single-bill editor uses (`document_intelligence_v1._run_extraction`), and
becomes a DRAFT bill through the one door that makes a draft from a reading (`purchase_bills.create_bill_from_document`). Nothing
posts: a person opens each draft, checks it and receives it.

What the queue shows for each file, and why:
  * waiting / reading: the background reading has not finished. Background work can stop with the server (a restart, a sleep on
    the free tier), so a file left waiting can be read again by hand.
  * drafted: the draft bill, the reading's confidence, the totals check (`domain/extraction_totals.check_totals`) and any
    NEAR-DUPLICATE: another bill of the same supplier with the same number, or with the same total within seven days.
  * needs_vendor: no vendor on the client's books matches the supplier on the bill. The reading is kept and a person picks the
    supplier, which makes the draft. It used to be a refusal; a dropped batch cannot stop at every unknown supplier.
  * failed: the reading or the draft was refused, with the sentence that says why (a scan of more than three pages, no line read).
"""
from __future__ import annotations

import logging
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException
from domain.day_text import day_text

_logger = logging.getLogger("caflow.bill_upload")
_USE_MOCK = not os.environ.get("SUPABASE_URL")
_MOCK_ITEMS: list[dict] = []

MAX_FILES = 20
#: A file waiting this long was dropped by the server and may be read again by hand.
STUCK_AFTER = timedelta(minutes=3)
NEAR_DUPLICATE_DAYS = 7


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db():
    from core import db_provider
    return db_provider.service_db()


# ── The queue's rows ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _insert(firm_id: str, client_id: str, batch_id: str, file_name: str, storage_path: Optional[str], content_type: str,
            status: str, error: Optional[str], uploaded_by: Optional[str]) -> dict:
    if _USE_MOCK:
        row = {"id": str(uuid.uuid4()), "firm_id": firm_id, "client_id": client_id, "batch_id": batch_id, "file_name": file_name,
               "storage_path": storage_path, "content_type": content_type, "status": status, "reading": None, "warnings": [],
               "error": error, "bill_id": None, "uploaded_by": uploaded_by, "created_at": _now(), "updated_at": _now()}
        _MOCK_ITEMS.append(row)
        return dict(row)
    res = _db().table("bill_upload_items").insert({
        "firm_id": firm_id, "client_id": client_id, "batch_id": batch_id, "file_name": file_name,
        "storage_path": storage_path, "content_type": content_type, "status": status, "error": error,
        "uploaded_by": uploaded_by,
    }).execute()
    return (res.data or [{}])[0]


def _set_status(firm_id: str, item_id: str, status: str, error: Optional[str]) -> None:
    """A file's status and its error, nothing else (its reading, warnings and draft stay as they are)."""
    now = _now()
    if _USE_MOCK:
        for row in _MOCK_ITEMS:
            if row["id"] == item_id and row["firm_id"] == firm_id:
                row.update({"status": status, "error": error, "updated_at": now})
        return
    _db().table("bill_upload_items").update({
        "status": status, "error": error, "updated_at": now,
    }).eq("id", item_id).eq("firm_id", firm_id).execute()


def _set_reading(firm_id: str, item_id: str, status: str, reading: dict, warnings: list, error: Optional[str],
                 bill_id: Optional[str] = None) -> None:
    """What a read found: the status it ends in, the reading and its warnings, any error, and the draft it made, if any."""
    now = _now()
    if _USE_MOCK:
        for row in _MOCK_ITEMS:
            if row["id"] == item_id and row["firm_id"] == firm_id:
                row.update({"status": status, "reading": reading, "warnings": warnings, "error": error, "bill_id": bill_id,
                            "updated_at": now})
        return
    _db().table("bill_upload_items").update({
        "status": status, "reading": reading, "warnings": warnings, "error": error, "bill_id": bill_id, "updated_at": now,
    }).eq("id", item_id).eq("firm_id", firm_id).execute()


def get_item(firm_id: str, item_id: str) -> Optional[dict]:
    if _USE_MOCK:
        return next((dict(r) for r in _MOCK_ITEMS if r["id"] == item_id and r["firm_id"] == firm_id), None)
    rows = (_db().table("bill_upload_items").select(
                "id, firm_id, client_id, batch_id, file_name, storage_path, content_type, status, reading, warnings, error, "
                "bill_id, uploaded_by, created_at, updated_at")
            .eq("firm_id", firm_id).eq("id", item_id).limit(1).execute().data) or []
    return rows[0] if rows else None


def list_items(firm_id: str, client_id: str, limit: int = 100) -> list[dict]:
    """The client's most recent uploaded files, newest first, each saying whether it may be read again."""
    if _USE_MOCK:
        rows = sorted((dict(r) for r in _MOCK_ITEMS if r["firm_id"] == firm_id and r["client_id"] == client_id),
                      key=lambda r: (r["created_at"], r["id"]), reverse=True)[:limit]
    else:
        rows = (_db().table("bill_upload_items").select(
                "id, firm_id, client_id, batch_id, file_name, storage_path, content_type, status, reading, warnings, error, "
                "bill_id, uploaded_by, created_at, updated_at")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .order("created_at", desc=True).order("id", desc=True).limit(limit).execute().data) or []
    for row in rows:
        row["may_read_again"] = may_read_again(row)
    return rows


def may_read_again(row: dict, now: Optional[datetime] = None) -> bool:
    """A failed file, or one left waiting or reading longer than STUCK_AFTER (the server stopped the background reading)."""
    if row.get("status") == "failed":
        return bool(row.get("storage_path"))
    if row.get("status") not in ("waiting", "reading"):
        return False
    try:
        at = datetime.fromisoformat(str(row.get("updated_at") or row.get("created_at")).replace("Z", "+00:00"))
    except ValueError:
        # a row whose time cannot be read cannot be shown to be still reading, so reading it again is offered
        return True
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return (now or datetime.now(timezone.utc)) - at > STUCK_AFTER


# ── Queueing a batch ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def queue(current_user: dict, client_id: str, accepted: list[tuple[str, object]]) -> tuple[str, list[dict]]:
    """Store each accepted file in the client's folder and queue it. `accepted` is (shown name, AcceptedUpload or the sentence
    that refused it). Returns (batch id, the rows). A file that could not be stored is queued as failed, said so."""
    from routers.document_intelligence_v1 import _upload_bill_document
    firm_id = current_user["firm_id"]
    batch_id = str(uuid.uuid4())
    rows = []
    for name, upload in accepted:
        if isinstance(upload, str):
            rows.append(_insert(firm_id, client_id, batch_id, name[:255] or "upload", None, "", "failed", upload,
                                current_user.get("id")))
            continue
        path = _upload_bill_document(upload.content, upload.content_type, name, firm_id, client_id) if not _USE_MOCK else \
            f"{firm_id}/{client_id}/purchase_bill/mock_{uuid.uuid4()}"
        if not path:
            rows.append(_insert(firm_id, client_id, batch_id, name[:255] or "upload", None, upload.content_type, "failed",
                                "The file could not be stored, so it was not read. Upload it again.", current_user.get("id")))
            continue
        row = _insert(firm_id, client_id, batch_id, name[:255] or "upload", path, upload.content_type, "waiting", None,
                      current_user.get("id"))
        row["_content"] = upload.content
        rows.append(row)
    return batch_id, rows


# ── Reading one file into a draft ─────────────────────────────────────────────────────────────────────────────────────────────

def _fold(number: object) -> str:
    """A bill number as the 2B match folds it: segments without leading zeros, case and separators ignored."""
    parts = re.split(r"[^A-Za-z0-9]+", str(number or "").upper())
    return "/".join(p.lstrip("0") or "0" for p in parts if p)


def near_duplicates(firm_id: str, client_id: str, bill: dict) -> list[str]:
    """Other bills of the same supplier with the same number, or with the same total within NEAR_DUPLICATE_DAYS, as sentences."""
    vendor_id = bill.get("vendor_id")
    if not vendor_id or _USE_MOCK:
        return []
    from core.db_paging import fetch_all
    db = _db()
    rows = fetch_all(lambda: db.table("purchase_bills").select("id, bill_no, bill_date, total_paise, status")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id)
                     .is_("deleted_at", "null").neq("id", bill.get("id")),
                     key="id", label="bill_upload.near_duplicates")
    out = []
    mine_no = _fold(bill.get("bill_no"))
    try:
        mine_day = date.fromisoformat(str(bill.get("bill_date"))[:10])
    except ValueError:
        # a draft with no readable date is compared by its number only; no total is near it in time
        mine_day = None
    for row in rows:
        same_no = mine_no and _fold(row.get("bill_no")) == mine_no
        same_total = False
        if mine_day and int(row.get("total_paise") or 0) == int(bill.get("total_paise") or 0):
            try:
                same_total = abs((date.fromisoformat(str(row.get("bill_date"))[:10]) - mine_day).days) <= NEAR_DUPLICATE_DAYS
            except ValueError:
                # a bill with no readable date cannot be near this one in time; its number is still compared
                same_total = False
        if same_no or same_total:
            why = "the same number" if same_no else f"the same total within {NEAR_DUPLICATE_DAYS} days"
            out.append(f"This supplier already has bill {row.get('bill_no') or '(no number)'} dated "
                       f"{day_text(row.get('bill_date'))} ({row.get('status')}) with {why}. Check it is not entered twice.")
    return out


def _make_draft(current_user: dict, item: dict, extracted: dict, vendor_id: Optional[str] = None) -> dict:
    """The draft, through the one door that makes a draft from a reading. Raises HTTPException as that door does."""
    from models.invoices import BillFromDocumentIn
    from routers.purchase_bills import create_bill_from_document
    body = BillFromDocumentIn(client_id=item["client_id"],
                              extracted_data={**extracted, "document_url": item.get("storage_path")},
                              vendor_id=vendor_id)
    answer = create_bill_from_document(body, current_user)
    return answer.get("data") or {}


def _finish(current_user: dict, item: dict, extracted: dict, reading: dict, vendor_id: Optional[str] = None) -> dict:
    firm_id = current_user["firm_id"]
    warnings = list((reading.get("totals_check") or {}).get("failures") or [])
    warnings += [f["reason"] for f in ((reading.get("supplier_check") or {}).get("failures") or []) if f.get("reason")]
    try:
        bill = _make_draft(current_user, item, extracted, vendor_id)
    except HTTPException as exc:
        detail = str(exc.detail)
        if exc.status_code == 422 and detail.startswith("No vendor on this client's books"):
            _set_reading(firm_id, item["id"], "needs_vendor", reading, warnings, None)
        else:
            _set_reading(firm_id, item["id"], "failed", reading, warnings, detail[:2000])
        return get_item(firm_id, item["id"]) or item
    warnings += near_duplicates(firm_id, item["client_id"], bill)
    _set_reading(firm_id, item["id"], "drafted", reading, warnings, None, bill.get("id"))
    return get_item(firm_id, item["id"]) or item


def read_one(current_user: dict, item: dict, content: Optional[bytes] = None) -> dict:
    """Read one queued file and make its draft. Every outcome is written to the row; nothing raises to the caller."""
    from domain.extraction_checks import check_supplier
    from domain.extraction_totals import check_totals
    from routers.document_intelligence_v1 import _client_for_checks, _estimate_confidence, _run_extraction, _BUCKET

    firm_id = current_user["firm_id"]
    _set_status(firm_id, item["id"], "reading", None)
    try:
        if content is None:
            if _USE_MOCK or not item.get("storage_path"):
                raise LookupError("no stored file")
            from core.storage_door import storage_folder
            content = storage_folder(_BUCKET, firm_id, item["client_id"]).download(item["storage_path"])
    except Exception:                                            # noqa: BLE001
        _logger.exception("bill upload: the stored file %s could not be read back", item.get("id"))
        _set_status(firm_id, item["id"], "failed", "The stored file could not be read back. Upload it again.")
        return get_item(firm_id, item["id"]) or item

    extracted, error, _status = _run_extraction(content, item.get("content_type") or "", item.get("file_name") or "",
                                                firm_id=firm_id, user_id=current_user.get("id"))
    if error:
        _set_status(firm_id, item["id"], "failed", str(error)[:2000])
        return get_item(firm_id, item["id"]) or item
    totals = check_totals(extracted)
    supplier = check_supplier(extracted, _client_for_checks(item["client_id"], firm_id))
    reading = {"extracted": extracted, "confidence": _estimate_confidence(extracted, totals, supplier),
               "totals_check": totals, "supplier_check": supplier}
    try:
        return _finish(current_user, item, extracted, reading)
    except Exception:                                            # noqa: BLE001
        _logger.exception("bill upload: the draft for %s could not be made", item.get("id"))
        _set_reading(firm_id, item["id"], "failed", reading, [],
                     "The draft could not be made. Read it again, or enter the bill by hand.")
        return get_item(firm_id, item["id"]) or item


def read_all(current_user: dict, rows: list[dict]) -> None:
    """The background reading of a batch: one file at a time, so a batch never runs every reading at once."""
    for row in rows:
        if row.get("status") != "waiting":
            continue
        read_one(current_user, row, row.pop("_content", None))


def pick_vendor(current_user: dict, item: dict, vendor_id: str) -> dict:
    """Make the draft of a reading no vendor matched, with the supplier a person chose."""
    reading = item.get("reading") or {}
    extracted = reading.get("extracted") or {}
    return _finish(current_user, item, extracted, reading, vendor_id=vendor_id)
