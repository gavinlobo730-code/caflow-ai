"""
Tally Migration System — Import Tally data into CAflow.
Firm-level Migration Center.

Workflow: Upload → Parse → Mapping → Validation → Preview → Import
Dry-run required before actual import. Rollback supported.
Never imports without explicit CA confirmation.
"""
from __future__ import annotations
import logging
from typing import Any, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from core.db_provider import privileged_for
from core.permissions import rbac
from services.audit_service import audited
from core.ist_clock import fy_bounds
from core.authz import assert_client_access, can_access_client, filter_by_client
from models.common import api_response
from services.timeline_service import timeline_service
from models.fy import FYLabel

router = APIRouter(prefix="/api/tally-migration", tags=["tally_migration"])
_logger = logging.getLogger("caflow.tally.router")


def _assert_job_scope(current_user: dict, job_id: str) -> dict:
    """Fetch the job (firm-scoped) and 404 unless the caller may also access
    its client — an older job may name no client (everything written now needs
    one), and
    can_access_client(user, None) is always True, so a client-less job is
    unaffected. ONE fixed message for both the missing-row and
    hidden-client branches.

    # M2 audit finding: get_job/parse_xml/preview_import/execute_import/
    # rollback_import resolved the job by firm_id alone and never checked
    # its optional client_id against the caller's assignment — an
    # Executive/Reviewer/Manager could reach, parse, preview, actually
    # IMPORT (writing real customers/vendors into the target client's
    # books) or roll back another staff member's assigned client's Tally
    # migration.
    """
    from domain.tally.migration_service import get_migration_job
    job = get_migration_job(current_user["firm_id"], job_id)
    if not job or not can_access_client(current_user, job.get("client_id")):
        raise HTTPException(404, detail="Migration job not found")
    return job


class CreateJobRequest(BaseModel):
    name: str
    source_file_name: str
    target_financial_year: FYLabel
    import_types: list[str] = Field(
        default=["customers", "vendors", "party_balances", "unpaid_bills", "ledgers", "opening_balances", "stock_items", "journals"],
        # The year's sales and purchases as invoices and bills are asked for by name (POST-B-175): they go on the client's returns.
        description="ledgers|journals|customers|vendors|party_balances|unpaid_bills|stock_items|opening_balances|sales_invoices|purchase_bills",
    )
    description: Optional[str] = None
    source_file_size_bytes: Optional[int] = None
    # Target client whose books these are. Required for everything the importer
    # writes, which is everything it reads.
    client_id: Optional[str] = None


class ParseXMLRequest(BaseModel):
    xml_content: str


class ExecuteImportRequest(BaseModel):
    is_dry_run: bool = True  # Default to dry-run for safety


@router.post("/jobs")
@audited("tally_migration_job", "create")
def create_job(
    req: CreateJobRequest,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Create a Tally migration job."""
    from domain.tally.migration_service import create_migration_job

    # A supplied client_id must belong to the caller's firm AND the caller's
    # own assignment (never trust a request-body id — same guard pattern as
    # every client-scoped router). assert_client_access(user, None) is a
    # no-op, so a firm-level (no client_id) job is unaffected.
    assert_client_access(current_user, req.client_id)

    # Customers and vendors are a CLIENT's own masters (client_id is NOT NULL
    # on both tables), so a job that imports them without naming the client
    # can only fail — and it used to fail item by item, at the very end, after
    # the CA had pasted the export, parsed it, reviewed the preview and run the
    # dry run, with a sentence telling them to do something the screen offered
    # no way to do. Refused here, at the one door where it can still be fixed.
    from domain.tally.migration_service import client_required_for
    needing = client_required_for(req.import_types)
    if needing and not req.client_id:
        raise HTTPException(422, detail=(
            f"Choose the client whose books these are: {' and '.join(t.replace('_', ' ') for t in needing)} "
            "belong to one client, so an import that includes them must "
            "name the client."
        ))

    try:
        job = create_migration_job(
            firm_id=current_user["firm_id"],
            name=req.name,
            source_file_name=req.source_file_name,
            target_financial_year=req.target_financial_year,
            created_by=current_user["id"],
            import_types=req.import_types,
            description=req.description,
            source_file_size_bytes=req.source_file_size_bytes,
            client_id=req.client_id,
        )
        return api_response(True, job)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.get("/jobs")
def list_jobs(
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """M2 audit finding: this returned every job in the firm, unfiltered —
    an Executive/Reviewer/Manager could see which OTHER clients had a Tally
    migration in progress (file names, status) outside their own assigned
    book. filter_by_client keeps client-less (firm-level) jobs unconditionally."""
    from domain.tally.migration_service import list_migration_jobs
    jobs = list_migration_jobs(current_user["firm_id"])
    return api_response(True, filter_by_client(current_user, jobs))


@router.get("/jobs/{job_id}")
def get_job(
    job_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    job = _assert_job_scope(current_user, job_id)
    return api_response(True, job)


def _year_of(job: dict) -> Optional[tuple[str, str]]:
    label = job.get("target_financial_year")
    return fy_bounds(label) if label else None


def _not_in_the_books(firm_id: str, job: dict, parsed: dict[str, list[dict]]) -> list[str]:
    """The ledgers, customers, suppliers and stock items the vouchers use that the client has not got and this job does not bring in, said while the CA can
    still do something about it."""
    from domain.tally import migration_service
    from services import tally_documents_service, tally_vouchers_service
    if not job.get("client_id") or migration_service._USE_MOCK:
        return []
    types = job.get("import_types", [])
    coming = {kind: [row["name"] for row in parsed[kind]] for kind in ("customers", "vendors", "ledgers", "stock_items") if kind in types}
    said = []
    if "journals" in types and parsed["journals"]:
        said.append(tally_vouchers_service.not_in_the_books(migration_service._supabase(), firm_id, job["client_id"], parsed["journals"],
                                                            [n for kind, names in coming.items() if kind != "stock_items" for n in names]))
    if parsed["sales_invoices"] or parsed["purchase_bills"]:
        said.append(tally_documents_service.not_in_the_books(migration_service._supabase(), firm_id, job["client_id"], parsed["sales_invoices"],
                                                             parsed["purchase_bills"], coming))
    return [s for s in said if s]


def _charges_tax(firm_id: str, client_id: Optional[str]) -> bool:
    """Whether this client's own sales bear GST, so that one with no tax on it has to say why. A composition dealer's and an unregistered client's do not."""
    from domain.gst import registrations
    from domain.tally import migration_service
    if not client_id or migration_service._USE_MOCK:
        return True
    rows = (migration_service._supabase().table("clients").select("id, gstin, gst_registration_type").eq("id", client_id).eq("firm_id", firm_id).limit(1)
            .execute().data or [{}])
    return bool(rows[0].get("gstin")) and (rows[0].get("gst_registration_type") or "").strip().lower() != registrations.COMPOSITION


@router.post("/jobs/{job_id}/parse")
@audited("tally_migration_job", "parse")
def parse_xml(
    job_id: str,
    req: ParseXMLRequest,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Parse uploaded Tally XML export."""
    from domain.tally import export_reader
    from domain.tally.migration_service import (
        keep_for_a_day_book, known_from_masters, make_documents_ready, reading_notes, save_migration_items, validate_migration_data, vars_of,
    )
    job = _assert_job_scope(current_user, job_id)
    firm_id, types = current_user["firm_id"], job.get("import_types", [])

    try:
        voucher_types, tax_ledgers = known_from_masters(firm_id, job.get("client_id"))
        export = export_reader.read(req.xml_content, voucher_types=voucher_types, year=_year_of(job))
    except export_reader.UnreadableExport as e:
        # Before anything is saved: an export that cannot be read is refused in words, never answered with nought rows (POST-A-930).
        raise HTTPException(422, detail=str(e)) from e
    try:
        make_documents_ready(export, types, tax_ledgers, charges_tax=_charges_tax(firm_id, job.get("client_id")))
        parsed = vars_of(export)
        items, errors = validate_migration_data(parsed, types, job.get("target_financial_year"))
        save_migration_items(firm_id, job_id, items)
        keep_for_a_day_book(firm_id, job_id, export)
        return api_response(True, {
            "job_id": job_id,
            "parsed_counts": {k: len(v) for k, v in parsed.items()},
            "total_items": len(items),
            "validation_errors": errors,
            "notes": reading_notes(export, types, items) + _not_in_the_books(firm_id, job, parsed),
            "can_proceed": bool(items) and not errors,
        })
    except Exception as e:
        _logger.exception("Parse failed for job %s", job_id)
        raise HTTPException(500, detail=str(e)) from e


@router.get("/jobs/{job_id}/preview")
def preview_import(
    job_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Preview all items to be imported, grouped by type."""
    from domain.tally.migration_service import get_migration_preview
    _assert_job_scope(current_user, job_id)
    try:
        preview = get_migration_preview(current_user["firm_id"], job_id)
        return api_response(True, preview)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


def _doors() -> Any:
    """What the sales and the purchase screens make, post and delete a document with, for the import's service, which may not import a router."""
    from routers import purchase_bills, sales_invoices
    from services.tally_documents_service import Doors
    return Doors(sales_invoices._create_invoice_core, purchase_bills._create_purchase_bill_core, sales_invoices.issue_invoice, purchase_bills.receive_purchase_bill,
                 sales_invoices.delete_invoice, purchase_bills.delete_purchase_bill)


def _openings_writer(current_user: dict):
    """How the import brings in balances, unpaid bills and stock, as this person: the ledger entry names the internal id and a document the
    sign-in id."""
    from services import tally_import_writer
    return lambda db, client_id, year, items: tally_import_writer.write(
        db, firm_id=current_user["firm_id"], client_id=client_id, financial_year=year, items=items, actor=current_user, doors=_doors())


@router.post("/jobs/{job_id}/import")
@audited("tally_migration_job", "execute", wrote=lambda d: isinstance(d, dict) and d.get("status") == "importing")
def execute_import(
    job_id: str,
    req: ExecuteImportRequest,
    background: BackgroundTasks,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """
    Execute Tally import. Defaults to dry-run.
    Set is_dry_run=false only after reviewing the preview.
    Never imports without explicit CA confirmation.

    A DRY RUN IS SYNCHRONOUS, A REAL IMPORT IS NOT.

    The dry run writes nothing and returns the report the CA has to read before
    approving, so it stays inline — an answer that arrives later is no use to
    someone deciding whether to proceed.

    The real import is handed to a background task and this returns immediately
    with `status: "importing"`. Poll GET /jobs/{job_id} for progress:
    `imported_items` / `failed_items` / `total_items` advance as it runs, and
    `status` settles on `completed` or `error`.

    Inline, it could not survive real data. gunicorn runs `--timeout 120` and the
    import costs two round trips per item, so the worker was killed somewhere
    past ~1,200 items — mid-write, with no report. It also occupied the single
    worker throughout, freezing the app for every other user. See
    domain/tally/migration_service.run_import_detached.
    """
    from domain.tally.migration_service import (
        execute_import as _execute, run_import_detached,
    )
    job = _assert_job_scope(current_user, job_id)

    if not req.is_dry_run:
        # Queued AFTER the scope check above, so an unauthorized caller never
        # starts one. FastAPI runs a sync background task in its threadpool, so
        # this does not block the event loop while it runs.
        background.add_task(
            run_import_detached,
            firm_id=current_user["firm_id"],
            job_id=job_id,
            actor_id=current_user["id"],
            openings=_openings_writer(current_user),
        )
        # ⚠️ NOTHING BETWEEN add_task AND return MAY RAISE. A background task
        # is attached to the RESPONSE, so an exception here means the task is
        # never run at all: the caller gets a 500 and the job sits at
        # `previewing` for ever. That is exactly what shipped — this call was
        # written `action=..., metadata=...` against a function whose
        # parameters are `title` and no metadata, so every live import raised
        # TypeError here while every dry run (which never reaches this line)
        # returned 200.
        #
        # The timeline is a CLIENT's (client_timeline_events.client_id and
        # firm_id are both NOT NULL uuid), so a firm-level job has nowhere to
        # record the note and is not given one. The note is bookkeeping about
        # the import, never a precondition of it, hence the guard.
        if job.get("client_id"):
            try:
                timeline_service.log(
                    client_id=job["client_id"],
                    firm_id=current_user["firm_id"],
                    category="accounting",
                    title="Tally import started",
                    description=f"Tally migration '{job.get('name') or 'without a name'}' started",
                    severity="info",
                    entity_type="tally_migration_job",
                    entity_id=job_id,
                )
            except Exception:                                   # noqa: BLE001
                _logger.exception("Timeline note for Tally import %s failed", job_id)
        return api_response(True, {
            "job_id": job_id,
            "status": "importing",
            "is_dry_run": False,
            "ca_review_required": True,
            "poll": f"/api/tally-migration/jobs/{job_id}",
            "message": (
                "Import started. It runs in the background — poll the job for "
                "progress. Safe to re-run if it stops partway: items already "
                "imported are skipped, not duplicated."
            ),
        })

    try:
        result = _execute(
            firm_id=current_user["firm_id"],
            job_id=job_id,
            actor_id=current_user["id"],
            is_dry_run=True,
        )
        return api_response(True, {
            **result,
            "ca_review_required": True,
            "warning": "Review all items in preview before setting is_dry_run=false",
        })
    except ValueError as e:
        # Job not found for THIS firm — cross-firm ids must 404, not 500.
        raise HTTPException(404, detail=str(e)) from e
    except Exception as e:
        _logger.exception("Dry run failed for job %s", job_id)
        raise HTTPException(500, detail=str(e)) from e


# A job in either status has written something a discard must not silently
# orphan: 'completed' already created real customer/vendor rows (the CA's
# remedy there is /rollback, not discard), and 'importing' is a background
# task (run_import_detached) writing to this very row and to
# tally_migration_items right now — deleting under it races that write.
_NOT_DISCARDABLE = ("completed", "importing")


@router.delete("/jobs/{job_id}")
@audited("tally_migration_job", "discard")
def discard_job(
    job_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Discard a migration job that has not (yet) imported anything real.

    Refused once the job is 'completed' (real customer/vendor rows already
    exist — rollback is the way to undo those, not discard) or 'importing'
    (a background task is writing to this row and to its items right now).
    Every other status (uploaded/parsing/parsed/mapping/validating/
    previewing/error/rolled_back) has written nothing outside
    tally_migration_items, so this deletes the job's staged items and the
    job row — a clean discard, nothing else to undo.
    """
    from domain.tally.migration_service import _USE_MOCK, _MOCK_JOBS, _MOCK_ITEMS, _supabase
    job = _assert_job_scope(current_user, job_id)
    if job.get("status") in _NOT_DISCARDABLE:
        raise HTTPException(409, detail=(
            f"A job that is {job['status']} cannot be discarded — "
            "roll it back instead."))

    if _USE_MOCK:
        _MOCK_JOBS.pop(job_id, None)
        _MOCK_ITEMS.pop(job_id, None)
        return api_response(True, {"deleted": True})

    sb = _supabase()
    privileged_for(sb).table("tally_migration_items").delete().eq("job_id", job_id).eq(
        "firm_id", current_user["firm_id"]
    ).execute()
    privileged_for(sb).table("tally_migration_jobs").delete().eq("id", job_id).eq(
        "firm_id", current_user["firm_id"]
    ).execute()
    return api_response(True, {"deleted": True})


@router.post("/jobs/{job_id}/post-documents")
@audited("tally_migration_job", "post_documents")
def post_documents(
    job_id: str,
    background: BackgroundTasks,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Put the sales and purchases this job brought in as drafts in the books: issue each invoice and receive each bill, by the functions their own screens
    use, in the order of their days, then record what was received and paid against them (POST-B-175). In the background, as the import is; poll the job.
    Safe to call again: what is in the books is not a draft and is passed over."""
    from domain.tally import migration_service
    from domain.tally.migration_service import post_documents_detached, waiting_documents
    from services import tally_documents_service, tally_import_writer
    job = _assert_job_scope(current_user, job_id)
    if not job.get("client_id"):
        raise HTTPException(422, detail="This job names no client, so it holds no sales or purchases to put in the books.")

    def drafts(db, items):
        return tally_documents_service.drafts(db, firm_id=current_user["firm_id"], client_id=job["client_id"], items=items)

    waiting = waiting_documents(current_user["firm_id"], job_id, drafts)
    if not waiting:
        raise HTTPException(422, detail="None of the invoices and bills this job brought in is a draft, and no receipt or payment waits for them, so there is "
                                        "nothing to put in the books.")
    background.add_task(post_documents_detached, current_user["firm_id"], job_id, waiting,
                        lambda rows, told: tally_import_writer.put_all_in_the_books(migration_service._supabase(), firm_id=current_user["firm_id"], client_id=job["client_id"],
                                                                    waiting=rows, actor=current_user, doors=_doors(), told=told))
    return api_response(True, {"job_id": job_id, "status": "importing", "drafts": len(waiting), "poll": f"/api/tally-migration/jobs/{job_id}"})


@router.get("/jobs/{job_id}/drafts")
def job_drafts(job_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """How many invoices and bills of this job are still drafts, and receipts and payments wait for them, for the button that puts them in the books."""
    from domain.tally.migration_service import waiting_documents
    from services import tally_documents_service
    job = _assert_job_scope(current_user, job_id)
    waiting = [] if not job.get("client_id") else waiting_documents(current_user["firm_id"], job_id, lambda db, items: tally_documents_service.drafts(
        db, firm_id=current_user["firm_id"], client_id=job["client_id"], items=items))
    count = {t: sum(1 for i in waiting if i["item_type"] == t) for t in ("sales_invoice", "purchase_bill")}
    return api_response(True, {"invoices": count["sales_invoice"], "bills": count["purchase_bill"], "money": len(waiting) - sum(count.values())})


@router.post("/jobs/{job_id}/rollback")
@audited("tally_migration_job", "rollback")
def rollback_import(
    job_id: str,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Rollback: delete the records this import job created, keeping and naming any that something was recorded against since (POST-A-942)."""
    from domain.tally.migration_service import rollback_migration
    from services.party_dependencies import imported_parties_with_records
    from services import tally_import_writer
    _assert_job_scope(current_user, job_id)
    try:
        result = rollback_migration(
            current_user["firm_id"], job_id, current_user["id"],
            lambda db, table, ids: imported_parties_with_records(db, current_user["firm_id"], table, ids),
            lambda db, client_id, items: tally_import_writer.take_back(
                db, firm_id=current_user["firm_id"], client_id=str(client_id), items=items, actor=current_user, doors=_doors()))
        return api_response(True, result)
    except HTTPException:
        raise                       # a closed opening day, in its own words
    except ValueError as e:
        # Job not found for THIS firm — cross-firm ids must 404, not 500.
        raise HTTPException(404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e
