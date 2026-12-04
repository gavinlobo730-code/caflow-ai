"""Sharing a report to a client's portal, under rbac().

── THE DEFECT ───────────────────────────────────────────────────────────────
`shareToPortal` on the client accounting screen built the workbook, uploaded it
to Supabase Storage FROM THE BROWSER, and inserted into `shared_reports` over
PostgREST. `rbac()` ran on neither write, so the only control on publishing a
client's Profit & Loss, Balance Sheet or Trial Balance to that client's own
portal was RLS.

Both privileged writes move here. The workbook is still built in the browser and
posted, and that is deliberate: `lib/export/xlsx.ts` is FORMATTING of figures
the server already computed, which is not business logic — the reports
themselves come from `/api/accounting/{profit-loss,balance-sheet,trial-balance}`.
What the browser must not hold is the ability to write to somebody's storage
bucket and insert a row saying a client may read it.

The upload follows `routers/branding.py`'s logo path, which has done exactly
this since it was written — service client, explicit content type, mock branch
first.
"""
from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from core.authz import can_access_client
from core.observability import capture_soft_failure
from core.permissions import can_user, rbac
from core.uploads import looks_like, read_limited
from core.storage_door import storage_folder
from domain.reporting.shared_report import BUCKET, MAX_BYTES, ShareRefused, plan_share
from models.common import api_response
from models.fy import FYLabel
from services.audit_service import log_event
from services import personal_data_access

router = APIRouter(prefix="/api/accounting", tags=["accounting"])

_USE_MOCK = not os.environ.get("SUPABASE_URL")


@router.post("/shared-reports")
def share_report_to_portal(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    report_id: str = Form(...),
    report_label: str = Form(...),
    # Annotated[...] rather than `FYLabel = Form(...)`: with `Form()` in the
    # DEFAULT position FastAPI builds the field from it and DISCARDS the
    # Annotated metadata, so the validator never runs and the endpoint merely
    # reads as guarded. `2025-27` would then be stored and mean 2025-26.
    # NOT `Annotated[FYLabel, Form()] = ...`: under the FastAPI this product is
    # locked to that makes the field OPTIONAL and calls the handler with the
    # literal Ellipsis as the year, after the workbook is already in storage.
    # The `*,` is what lets a required field follow the parameters that have
    # defaults. tests/test_a_required_parameter_is_required.py holds it.
    *,
    financial_year: Annotated[FYLabel, Form()],
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Publish one statement to a client's portal.

    `report_id` is the SCREEN's id (pl / bs / trial). The column's vocabulary is
    resolved in the domain module, so the browser cannot write a value the CHECK
    refuses — which is what made the Trial Balance button fail silently for as
    long as it existed.
    """
    firm_id = current_user["firm_id"]

    # Assignment scope, not just tenancy. An Executive who cannot see this
    # client must not be able to publish that client's balance sheet, and the
    # message is the same either way so it cannot be used to probe which
    # clients exist.
    if not can_access_client(current_user, client_id):
        raise HTTPException(status_code=404, detail="Client not found")

    # Bounded: at most MAX_BYTES + 1 are ever read. plan_share checks the size
    # too, but only AFTER the whole file was in memory — a 500 MB body was read
    # and then refused. (SECURITY-PRIVACY-20.)
    content = read_limited(
        file, MAX_BYTES,
        message=f"the workbook is larger than the {MAX_BYTES // (1024 * 1024)} MB limit")
    try:
        plan = plan_share(
            client_id=client_id,
            screen_report_id=report_id,
            file_name=file.filename or "report.xlsx",
            content_type=file.content_type,
            size_bytes=len(content),
        )
    except ShareRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # plan_share trusts the declared type and the name; the bytes are what a
    # client's portal will be handed, so they have to be a workbook too.
    if not looks_like("xlsx", content):
        raise HTTPException(
            status_code=422, detail="only an .xlsx workbook can be shared to the portal")

    # The mock branch's answer, and the shape the live INSERT below writes.
    # They are deliberately two literals — see the note on the insert.
    row = {
        "firm_id": firm_id,
        "client_id": client_id,
        "report_type": plan.report_type,
        "report_label": report_label,
        "financial_year": financial_year,
        "storage_path": plan.storage_path,
        "file_name": plan.file_name,
        "file_size_bytes": len(content),
        "shared_by": current_user.get("id"),
    }

    if _USE_MOCK:
        return api_response(True, {"shared_report": row})

    from core.supabase_client import get_service_supabase

    svc = get_service_supabase()
    # The server's client bound to this client's shared-reports folder (core/storage_door, POST-A-339): `shared_reports/{client}/`.
    store = storage_folder(BUCKET, "shared_reports", client_id)
    try:
        store.upload(plan.storage_path, content, plan.content_type, upsert=True)
    except Exception as exc:  # noqa: BLE001 - surfaced to the CA as one message
        raise HTTPException(status_code=500, detail=f"Upload failed: {exc}") from exc

    # THE ROW IS WRITTEN AFTER THE UPLOAD AND THE FAILURE IS CLEANED UP.
    # The browser did these in the same order and did NOT clean up, so every
    # refused insert — which is every Trial Balance share ever attempted — left
    # a file in storage that no row points at. A row without a file is a broken
    # link on the portal; a file without a row is invisible litter that nothing
    # will ever remove.
    # THE PAYLOAD IS SPELLED OUT RATHER THAN PASSED AS `row`, and the seven
    # duplicated keys are the price of schema coverage rather than an oversight.
    # `tests/test_backend_columns_exist_pg.py` checks every column this codebase
    # names against the real schema BY READING THE SOURCE, so an insert whose
    # payload is a NAME — `insert(row)` — is invisible to it and counts against
    # a budget with no headroom. Raising that budget is what the guard's own
    # message invites and is the wrong fix here: the coverage is recoverable, and
    # this is a door that writes a row saying a client may read their own
    # firm's statements. `test_the_two_payload_literals_do_not_drift` holds the
    # two in step.
    try:
        saved = svc.table("shared_reports").insert({
            "firm_id": firm_id,
            "client_id": client_id,
            "report_type": plan.report_type,
            "report_label": report_label,
            "financial_year": financial_year,
            "storage_path": plan.storage_path,
            "file_name": plan.file_name,
            "file_size_bytes": len(content),
            "shared_by": current_user.get("id"),
        }).execute().data
    except Exception as exc:  # noqa: BLE001
        try:
            store.remove([plan.storage_path])
        except Exception as cleanup:  # noqa: BLE001
            # The insert failure is what the CA is told about; a cleanup that
            # ALSO fails leaves a file in the bucket that nothing points at and
            # nothing will ever remove, which is exactly the quiet kind of
            # failure capture_soft_failure exists for.
            capture_soft_failure(
                cleanup, operation="shared_report.cleanup_orphaned_upload",
                storage_path=plan.storage_path, firm_id=firm_id,
            )
        raise HTTPException(status_code=500, detail=f"Share failed: {exc}") from exc

    log_event(
        firm_id, "shared_report",
        (saved or [{}])[0].get("id") or plan.storage_path, "create",
        actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        new_data=row,
    )
    return api_response(True, {"shared_report": (saved or [row])[0]})


#: How long a shared report's link lives: minted when somebody presses Download and opened at once.
LINK_SECONDS = 300


@router.get("/shared-reports/{shared_report_id}/download-url")
def shared_report_link(
    shared_report_id: str,
    current_user: dict = Depends(rbac("report", "read")),
):
    """A signed link to one report shared to a client's portal, minted now (POST-A-010).

    The two screens that list shared reports signed the link in the browser from the row's `storage_path`. The row is
    read as the caller (row security is the second lock), must be in the caller's firm and the caller must be assigned
    to its client; one fixed 404 covers a missing id, another firm's and an unassigned client's, so the answer is not an
    existence oracle. A link that could not be made is an error and not an empty answer.

    THE FILE IS THE BOOKS, SO THE BOOKS' OWN PAIR IS ASKED TOO (POST-A-467). A shared report is the client's Profit & Loss,
    Balance Sheet or Trial Balance (`domain/reporting/shared_report.REPORT_TYPES`), which the accounting screen and the
    report exports serve under `accounting` read. `report` read alone admitted a member a Partner had blocked from the books
    on the Team screen, and a Reviewer, whose role does not reach them, so the link was a way round the block. It is asked
    before any row is read, so the refusal says nothing about whether the report exists."""
    if not can_user(current_user, "accounting", "read"):
        raise HTTPException(
            status_code=403,
            detail="A report shared with a client is its Profit & Loss, Balance Sheet or Trial Balance, and your access to "
                   "the books (Accounting) is switched off, so no link was made. A Partner can change this on the Team screen.")
    if _USE_MOCK:
        return api_response(True, {"download_url": None})
    from core.supabase_client import get_supabase

    found = (get_supabase().table("shared_reports").select("id, client_id, firm_id, storage_path")
             .eq("id", shared_report_id).eq("firm_id", current_user["firm_id"]).execute().data or [])
    row = found[0] if found else None
    if not row or not can_access_client(current_user, row.get("client_id")):
        raise HTTPException(status_code=404, detail="Report not found")
    path = row.get("storage_path")
    # A shared report is stored at `shared_reports/{client_id}/{name}` by the server's own client (the share route), outside
    # the `{firm}/{client}/` folders the caller's token is allowed to open, so the link is signed by the server's client
    # too, after the checks above, and only for a key under this client's own shared-reports folder.
    if not (isinstance(path, str) and ".." not in path and path.startswith(f"shared_reports/{row['client_id']}/")):
        raise HTTPException(status_code=502, detail="The link to this report could not be made. Please try again.")
    try:
        signed = storage_folder(BUCKET, "shared_reports", row["client_id"]).create_signed_url(path, LINK_SECONDS)
    except Exception as exc:  # noqa: BLE001 - said to the caller as one sentence
        capture_soft_failure(exc, operation="shared_report.sign", firm_id=current_user["firm_id"])
        signed = None
    url = signed.get("signedURL") if isinstance(signed, dict) else None
    if not url:
        raise HTTPException(status_code=502, detail="The link to this report could not be made. Please try again.")
    # Who downloaded which report is kept (POST-B-008): recorded before the link leaves, or the link is not given.
    personal_data_access.record(current_user, kind="export", what="a report shared with the client",
                                route="/api/accounting/shared-reports/{shared_report_id}/download-url",
                                client_id=row["client_id"], record_type="shared_report", record_id=shared_report_id)
    return api_response(True, {"download_url": url, "expires_in_seconds": LINK_SECONDS})
