"""The batch bill upload and its review queue (POST-B-083, decided by the owner on 29-11-2026).

A CA drops up to MAX_FILES supplier bills for one client. Each file is checked (size, kind, its bytes), stored in the client's own
folder where a bill's attachment already lives, and queued (`bill_upload_items`, migration 831). Each is then READ in the
background, one at a time, by the same reading the single-bill editor uses (`document_intelligence_v1._run_extraction`), and
becomes a DRAFT bill through the one door that makes a draft from a reading (`purchase_bills.create_bill_from_document`). Nothing
posts: a person opens each draft, checks it and receives it.

What the queue shows for each file, and why:
  * waiting / reading: the background reading has not finished. Background work can stop with the server (a restart, a sleep on
    the free tier), so a file whose whole batch has gone still is taken up by itself once (`jobs/bill_upload_job.py`), and by hand
    after that.
  * drafted: the draft bill, the reading's confidence and the totals check (`domain/extraction_totals.check_totals`), with whether
    the draft has been received since.
  * looks_entered: another bill of the same supplier has the same number, or the same total within seven days. It is looked for
    BEFORE the draft is made (migration 928), so a second copy never becomes a second draft: a person says it is a different bill,
    which makes the draft, or the same one, which sets the file aside.
  * set_aside: a person said it is the bill already entered. The file and its reading are kept and it can be taken up again.
  * needs_vendor: no vendor on the client's books matches the supplier on the bill. The reading is kept and a person picks the
    supplier, which makes the draft. It used to be a refusal; a dropped batch cannot stop at every unknown supplier.
  * failed: the reading or the draft was refused, with the sentence that says why (a scan of more than three pages, no line read).

TWO PRESSES MAKE ONE DRAFT. Every step that reads a file or makes a draft first CLAIMS the row, by one update that names the state
it was seen in; the second of two presses, or a press beside the server's own run, finds the row taken and does nothing.
"""
from __future__ import annotations

import logging
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Optional

from fastapi import HTTPException
from core.exceptions import refusal_sentence
from domain.day_text import day_text
from domain.purchases import supplier_date

if TYPE_CHECKING:
    from core.uploads import AcceptedUpload

_logger = logging.getLogger("caflow.bill_upload")
_USE_MOCK = not os.environ.get("SUPABASE_URL")
_MOCK_ITEMS: list[dict] = []

MAX_FILES = 20
#: A file whose whole batch has been still this long was dropped by the server. One reading takes well under this.
STUCK_AFTER = timedelta(minutes=3)
NEAR_DUPLICATE_DAYS = 7
#: The states only a person moves a file out of, besides a draft waiting to be checked.
_NEEDS_A_PERSON = ("needs_vendor", "looks_entered", "failed")


DRAFT_NOT_MADE = "The draft could not be made. Read it again, or enter the bill by hand."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db():
    from core import db_provider
    return db_provider.service_db()


# ── The queue's rows ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _insert(firm_id: str, client_id: str, batch_id: str, file_name: str, storage_path: Optional[str], content_type: str,
            status: str, error: Optional[str], uploaded_by: Optional[str]) -> dict:
    if _USE_MOCK:
        row: dict = {"id": str(uuid.uuid4()), "firm_id": firm_id, "client_id": client_id, "batch_id": batch_id, "file_name": file_name,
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


def claim(item: dict, *, to: str = "reading", error: Optional[str] = None) -> bool:
    """Take the row for one piece of work, or answer False where somebody else has. The row must still be as it was seen: the same
    status, and the same moment of its last change."""
    now = _now()
    if _USE_MOCK:
        row = next((r for r in _MOCK_ITEMS if r["id"] == item["id"] and r["firm_id"] == item["firm_id"]), None)
        if not row or row["status"] != item.get("status") or row["updated_at"] != item.get("updated_at"):
            return False
        row.update({"status": to, "error": error, "updated_at": now})
        return True
    return bool(_db().table("bill_upload_items").update({"status": to, "error": error, "updated_at": now})
                .eq("id", item["id"]).eq("firm_id", item["firm_id"]).eq("status", item["status"])
                .eq("updated_at", item["updated_at"]).execute().data)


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
    drafts = _bill_statuses(firm_id, client_id, [r["bill_id"] for r in rows if r.get("bill_id")])
    for row in rows:
        row["may_read_again"] = may_read_again(row, batch=[r for r in rows if r.get("batch_id") == row.get("batch_id")])
        row["bill_status"] = drafts.get(str(row.get("bill_id")))
    return rows


def _bill_statuses(firm_id: str, client_id: str, bill_ids: list[str]) -> dict[str, str]:
    """{bill id: its status now} for the drafts these files made; a deleted one is absent."""
    if _USE_MOCK or not bill_ids:
        return {}
    from core.db_paging import fetch_all_in
    db = _db()
    return {str(b["id"]): b["status"] for b in fetch_all_in(
        lambda: db.table("purchase_bills").select("id, status").eq("firm_id", firm_id).eq("client_id", client_id)
        .is_("deleted_at", "null"), "id", bill_ids, label="bill_upload.bill_statuses")}


def _changed_at(row: dict) -> Optional[datetime]:
    """When the row last changed; None where it cannot be read."""
    try:
        at = datetime.fromisoformat(str(row.get("updated_at") or row.get("created_at")).replace("Z", "+00:00"))
    except ValueError:      # a row with no readable stamp is one whose age is unknown, which each caller asks about
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def is_stopped(batch: list[dict], now: datetime) -> bool:
    """Whether nobody is reading this batch any more. A batch is read one file at a time, so the last file of twenty waits for
    minutes while the others are read: what tells a stopped batch is that NONE of its files has changed for STUCK_AFTER."""
    moments = [_changed_at(r) for r in batch]
    # A row whose time cannot be read cannot be shown to be still reading, so it does not hold the batch.
    known = [m for m in moments if m is not None]
    return not known or now - max(known) > STUCK_AFTER


def may_read_again(row: dict, now: Optional[datetime] = None, batch: Optional[list[dict]] = None) -> bool:
    """A failed file, or one left unread in a batch the server stopped reading."""
    if row.get("status") == "failed":
        return bool(row.get("storage_path"))
    if row.get("status") not in ("waiting", "reading"):
        return False
    return is_stopped(batch or [row], now or datetime.now(timezone.utc))


def batch_of(item: dict) -> list[dict]:
    """The files uploaded together with this one, as far as telling whether the batch is still being read needs them."""
    if _USE_MOCK:
        return [dict(r) for r in _MOCK_ITEMS if r["batch_id"] == item["batch_id"] and r["firm_id"] == item["firm_id"]]
    return (_db().table("bill_upload_items").select("id, updated_at, created_at").eq("firm_id", item["firm_id"])
            .eq("batch_id", item["batch_id"]).limit(MAX_FILES).execute().data) or []


def waiting_counts(firm_id: str, client_id: str) -> dict[str, int]:
    """How many uploaded bills of this client wait for a person, and for what, counted by the database over every upload."""
    if _USE_MOCK:
        mine = [r["status"] for r in _MOCK_ITEMS if r["firm_id"] == firm_id and r["client_id"] == client_id]
        return {"drafts": mine.count("drafted"), **{s: mine.count(s) for s in _NEEDS_A_PERSON}}
    db = _db()
    drafts = (db.table("bill_upload_items").select("id, purchase_bills!inner(status, deleted_at)", count="exact")
              .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "drafted").eq("purchase_bills.status", "draft")
              .is_("purchase_bills.deleted_at", "null").limit(1).execute().count)
    out = {"drafts": int(drafts or 0)}
    for state in _NEEDS_A_PERSON:
        n = (db.table("bill_upload_items").select("id", count="exact").eq("firm_id", firm_id).eq("client_id", client_id)
             .eq("status", state).limit(1).execute().count)
        out[state] = int(n or 0)
    return out


# ── Queueing a batch ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def queue(current_user: dict, client_id: str, accepted: list[tuple[str, AcceptedUpload | str]]) -> tuple[str, list[dict]]:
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


def _paise(value: object) -> int:
    """A stored or a read total as paise; 0 where there is none or what was read is not a number."""
    try:
        return int(float(str(value or 0)))
    except ValueError:      # a total the reading did not give as a number is a total nobody read, and nil is near no bill
        return 0


def near_duplicates(firm_id: str, client_id: str, bill: dict) -> list[str]:
    """Other bills of the same supplier with the same number, or with the same total within NEAR_DUPLICATE_DAYS, as sentences. A
    cancelled bill is not one already entered, and a total nobody read (nil) is near none."""
    vendor_id = bill.get("vendor_id")
    if not vendor_id or _USE_MOCK:
        return []
    from core.db_paging import fetch_all
    db = _db()
    rows = fetch_all(lambda: db.table("purchase_bills").select("id, bill_no, bill_date, supplier_invoice_date, total_paise, status")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id)
                     .is_("deleted_at", "null").neq("status", "cancelled"),
                     key="id", label="bill_upload.near_duplicates")
    out = []
    mine_no, mine_total = _fold(bill.get("bill_no")), _paise(bill.get("total_paise"))
    try:
        mine_day = date.fromisoformat(str(supplier_date.document_day(bill)))
    except ValueError:
        # a draft with no readable date is compared by its number only; no total is near it in time
        mine_day = None
    for row in rows:
        if row["id"] == bill.get("id"):
            continue
        same_no = mine_no and _fold(row.get("bill_no")) == mine_no
        same_total = False
        if mine_day and mine_total and _paise(row.get("total_paise")) == mine_total:
            try:
                same_total = abs((date.fromisoformat(str(supplier_date.document_day(row))) - mine_day).days) <= NEAR_DUPLICATE_DAYS
            except ValueError:
                # a bill with no readable date cannot be near this one in time; its number is still compared
                same_total = False
        if same_no or same_total:
            why = "the same number" if same_no else f"the same total within {NEAR_DUPLICATE_DAYS} days"
            out.append(f"This supplier already has bill {row.get('bill_no') or '(no number)'} dated "
                       f"{day_text(supplier_date.document_day(row))} ({row.get('status')}) with {why}. Check it is not entered twice.")
    return out


def _bill_door():
    """The router whose two functions a reading goes through: the one that finds its supplier and the one that makes the draft."""
    from routers import purchase_bills
    return purchase_bills


def _make_draft(current_user: dict, item: dict, extracted: dict, vendor_id: Optional[str] = None) -> dict:
    """The draft, through the one door that makes a draft from a reading. Raises HTTPException as that door does."""
    from models.invoices import BillFromDocumentIn
    body = BillFromDocumentIn(client_id=item["client_id"],
                              extracted_data={**extracted, "document_url": item.get("storage_path")},
                              vendor_id=vendor_id)
    answer = _bill_door().create_bill_from_document(body, current_user)
    return answer.get("data") or {}


def _supplier_of(firm_id: str, client_id: str, extracted: dict) -> Optional[str]:
    """The client's vendor the draft door would match this reading to, or None. The door's own rule, asked before it."""
    if _USE_MOCK:
        return None
    from core import db_provider
    return _bill_door()._match_extracted_vendor(db_provider.request_db(), firm_id, client_id, extracted)


def _finish(current_user: dict, item: dict, extracted: dict, reading: dict, vendor_id: Optional[str] = None,
            different: bool = False) -> dict:
    """The end of a reading: a draft, or what it waits for. `different` is a person's answer that it is not the bill it looks like."""
    firm_id = current_user["firm_id"]
    warnings = list((reading.get("totals_check") or {}).get("failures") or [])
    warnings += [f["reason"] for f in ((reading.get("supplier_check") or {}).get("failures") or []) if f.get("reason")]
    if not different:
        vendor_id = vendor_id or _supplier_of(firm_id, item["client_id"], extracted)
        looks = near_duplicates(firm_id, item["client_id"], {
            "vendor_id": vendor_id, "bill_no": extracted.get("invoice_no"), "bill_date": extracted.get("invoice_date"),
            "total_paise": extracted.get("total_paise")})
        if looks:
            # The supplier it was compared under is kept: a person may have chosen it, and the draft is then made for the same one.
            _set_reading(firm_id, item["id"], "looks_entered", {**reading, "vendor_id": vendor_id}, looks + warnings, None)
            return get_item(firm_id, item["id"]) or item
    try:
        bill = _make_draft(current_user, item, extracted, vendor_id)
    except HTTPException as exc:
        detail = refusal_sentence(exc)
        if exc.status_code == 422 and detail.startswith("No vendor on this client's books"):
            _set_reading(firm_id, item["id"], "needs_vendor", reading, warnings, None)
        else:
            _set_reading(firm_id, item["id"], "failed", reading, warnings, detail[:2000])
        return get_item(firm_id, item["id"]) or item
    if not different:       # the draft's own total can be near a bill the read one was not
        warnings += near_duplicates(firm_id, item["client_id"], bill)
    _set_reading(firm_id, item["id"], "drafted", reading, warnings, None, bill.get("id"))
    return get_item(firm_id, item["id"]) or item


def read_one(current_user: dict, item: dict, content: Optional[bytes] = None) -> dict:
    """Read one file the caller has CLAIMED and make its draft. Every outcome is written to the row; nothing raises to the caller."""
    from domain.extraction_checks import check_supplier
    from domain.extraction_totals import check_totals
    from routers.document_intelligence_v1 import _client_for_checks, _estimate_confidence, _run_extraction, _BUCKET

    firm_id = current_user["firm_id"]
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
    if error or extracted is None:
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
        _set_reading(firm_id, item["id"], "failed", reading, [], DRAFT_NOT_MADE)
        return get_item(firm_id, item["id"]) or item


def read_all(current_user: dict, rows: list[dict]) -> None:
    """The background reading of a batch: one file at a time, so a batch never runs every reading at once."""
    for row in rows:
        content = row.pop("_content", None)
        if row.get("status") == "waiting" and claim(row):
            read_one(current_user, row, content)


def pick_vendor(current_user: dict, item: dict, vendor_id: str) -> dict:
    """Make the draft of a reading no vendor matched, with the supplier a person chose. The caller has claimed the row."""
    return _made(current_user, item, vendor_id=vendor_id)


def it_is_different(current_user: dict, item: dict) -> dict:
    """Make the draft of a bill that looked like one already entered: a person says it is another. The caller has claimed the row."""
    return _made(current_user, item, vendor_id=(item.get("reading") or {}).get("vendor_id"), different=True)


def _made(current_user: dict, item: dict, *, vendor_id: Optional[str], different: bool = False) -> dict:
    """`_finish` for a file a person answered about. A failure nobody foresaw ends on the row as well: it was claimed, and a row left
    claimed would read as still being read."""
    reading = item.get("reading") or {}
    try:
        return _finish(current_user, item, reading.get("extracted") or {}, reading, vendor_id=vendor_id, different=different)
    except Exception:                                            # noqa: BLE001
        _logger.exception("bill upload: the draft for %s could not be made", item.get("id"))
        _set_reading(current_user["firm_id"], item["id"], "failed", reading, [], DRAFT_NOT_MADE)
        return get_item(current_user["firm_id"], item["id"]) or item
