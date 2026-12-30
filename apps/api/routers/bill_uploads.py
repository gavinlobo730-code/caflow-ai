"""The batch bill upload and its review queue (POST-B-083). See `services/bill_upload_service.py` for the whole design.

Every bill is a DRAFT a person reviews and receives; nothing here posts.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from core.authz import assert_client_access
from core.exceptions import refusal_sentence
from core.permissions import rbac
from core.uploads import AcceptedUpload, UploadRejected, accept_upload, display_name, split_extension
from middleware.rate_limit import ai_limit
from models.common import api_response
from services.audit_service import audited
from services.internal_client_service import assert_partner_for_internal_id

router = APIRouter(prefix="/api/purchase-bills/uploads", tags=["Purchase bill uploads"])

#: What a supplier's bill arrives as: a PDF or a picture of it.
BILL_KINDS = ("pdf", "png", "jpg", "jpeg", "webp", "heif", "heic", "tiff")


def _shown(rows: list[dict]) -> list[dict]:
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]


@router.post("")
@audited("bill_upload", "queue", id_in=("batch_id",))
def upload_bills(
    background: BackgroundTasks,
    client_id: str = Form(...),
    files: List[UploadFile] = File(...),
    current_user: dict = Depends(rbac("accounting", "write")),
    _limit: None = Depends(ai_limit("extract")),
):
    """Queue up to twenty supplier bills for one client; each is read in the background and becomes a draft bill."""
    from services import bill_upload_service as svc
    # A multipart form's client_id bypasses the central JSON guard, so the client is asked about here.
    assert_partner_for_internal_id(client_id, current_user)
    assert_client_access(current_user, client_id)
    if not files:
        raise HTTPException(status_code=422, detail="Choose at least one bill to upload.")
    if len(files) > svc.MAX_FILES:
        raise HTTPException(status_code=422, detail=f"Upload at most {svc.MAX_FILES} bills at a time.")
    accepted: list[tuple[str, AcceptedUpload | str]] = []
    for f in files:
        raw = f.filename or "upload"
        try:
            up = accept_upload(f, allowed=BILL_KINDS, message="A bill may be at most 10 MB.")
            accepted.append((up.display_name, up))
        except UploadRejected as exc:
            accepted.append((display_name(raw, split_extension(raw)[1] or "pdf"), refusal_sentence(exc)))
    batch_id, rows = svc.queue(current_user, client_id, accepted)
    background.add_task(svc.read_all, current_user, rows)
    return api_response(True, {"batch_id": batch_id, "items": _shown(rows)})


@router.get("")
def list_uploads(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The client's most recent uploaded bills and what became of each."""
    from services import bill_upload_service as svc
    assert_client_access(current_user, client_id)
    firm_id = current_user["firm_id"]
    return api_response(True, {"items": svc.list_items(firm_id, client_id), "waiting": svc.waiting_counts(firm_id, client_id)})


def _item_for(current_user: dict, item_id: str) -> dict:
    """The queued file within the caller's firm; each route then asks its client itself."""
    from services import bill_upload_service as svc
    item = svc.get_item(current_user["firm_id"], item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Uploaded bill not found")
    return item


class PickVendorIn(BaseModel):
    vendor_id: str = Field(..., min_length=1, max_length=64)


@router.post("/{item_id}/vendor")
@audited("bill_upload", "pick_vendor", id_in=("id",))
def pick_vendor(item_id: str, body: PickVendorIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Make the draft of a bill no vendor matched, with the supplier a person chose (one of the client's vendors)."""
    from services import bill_upload_service as svc
    item = _item_for(current_user, item_id)
    assert_client_access(current_user, item.get("client_id"), detail="Uploaded bill not found")
    if item.get("status") != "needs_vendor" or not svc.claim(item):
        raise HTTPException(status_code=409, detail="This bill is not waiting for a supplier.")
    row = svc.pick_vendor(current_user, item, body.vendor_id)
    return api_response(True, row)


@router.post("/{item_id}/different-bill")
@audited("bill_upload", "different_bill", id_in=("id",))
def different_bill(item_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """A person says a bill that looks already entered is another one: make its draft. A file set aside can be taken up this way too."""
    from services import bill_upload_service as svc
    item = _item_for(current_user, item_id)
    assert_client_access(current_user, item.get("client_id"), detail="Uploaded bill not found")
    if item.get("status") not in ("looks_entered", "set_aside") or not svc.claim(item):
        raise HTTPException(status_code=409, detail="This bill is not waiting for that answer.")
    return api_response(True, svc.it_is_different(current_user, item))


@router.post("/{item_id}/same-bill")
@audited("bill_upload", "same_bill", id_in=("id",))
def same_bill(item_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """A person says it is the bill already entered: no draft is made, and the file and its reading are kept."""
    from services import bill_upload_service as svc
    item = _item_for(current_user, item_id)
    assert_client_access(current_user, item.get("client_id"), detail="Uploaded bill not found")
    if item.get("status") != "looks_entered" or not svc.claim(item, to="set_aside"):
        raise HTTPException(status_code=409, detail="This bill is not waiting for that answer.")
    return api_response(True, svc.get_item(current_user["firm_id"], item_id) or item)


@router.post("/{item_id}/read-again")
@audited("bill_upload", "read_again", id_in=("id",))
def read_again(
    item_id: str,
    background: BackgroundTasks,
    current_user: dict = Depends(rbac("accounting", "write")),
    _limit: None = Depends(ai_limit("extract")),
):
    """Read a failed bill again, or one the server stopped reading."""
    from services import bill_upload_service as svc
    item = _item_for(current_user, item_id)
    assert_client_access(current_user, item.get("client_id"), detail="Uploaded bill not found")
    if not svc.may_read_again(item, batch=svc.batch_of(item)) or not svc.claim(item):
        raise HTTPException(status_code=409, detail="This bill is still being read or has been read.")
    background.add_task(svc.read_one, current_user, item)
    return api_response(True, {**item, "status": "reading", "error": None})
