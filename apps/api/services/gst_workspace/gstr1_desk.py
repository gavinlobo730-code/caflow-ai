"""GSTR-1 (CGST Act s.37): kept as a draft, built from the books, approved, and recorded as filed with its amendments and exceptions."""

from __future__ import annotations


import uuid
import logging
from datetime import datetime
from typing import Optional
from fastapi import HTTPException
from models.gst_period import PeriodMMYYYY
from core.authz import assert_client_access
from core.permissions import can_user
from domain.validators import validate_gstin
from services.audit_service import log_event
from services.timeline_service import timeline_service
from services.period_validation_service import period_validation_service
from services.gst_filing_record_service import FILING_TYPE_GSTR1, record_filing, return_status_patch
from models.gst_from_books import GSTR1FromBooksRequest
from services.gst_from_books import books_returns
from models.gst_workspace_requests import SaveGSTR1Request, UpdateStatusRequest
from services.gst_workspace import return_desk

_logger = logging.getLogger("caflow.gst_workspace")


def _write_gstr1_status(firm_id: str, return_id: str, patch: dict) -> Optional[dict]:
    """The GSTR-1 row after the status UPDATE, or None when the database changed nothing (a refused UPDATE affects zero
    rows without an error, and reading that as success would tell the CA a return was approved or filed when it
    declined to move). Written out per table, not `.table(name)`: a dynamic table name is invisible to
    tests/test_backend_columns_exist_pg.py."""
    rows = return_desk._return_writer().table("gstr1_returns").update(patch).eq("id", return_id).eq("firm_id", firm_id).execute().data
    return rows[0] if rows else None


def save_gstr1(*, body: SaveGSTR1Request, current_user: dict):
    """Save GSTR-1 return as draft. CGST Act §37."""
    try:
        firm_id = current_user["firm_id"]
        # task #231 audit finding: client_id was never checked against the
        # caller's firm — unlike save_gstr9's existing "F4 fix" (which only
        # scoped the update-if-exists lookup by firm_id), this endpoint had
        # no ownership check at all, letting a caller plant a GSTR-1 draft
        # cross-referencing another firm's real client_id and tax figures.
        assert_client_access(current_user, body.client_id)
        gstin = body.gstin.strip().upper()
        err = validate_gstin(gstin)
        if err:
            raise HTTPException(status_code=422, detail=err)
        # Validate period date
        period_date = f"{body.period[2:]}-{body.period[:2]}-01"
        period_validation_service.validate_posting_date(firm_id, period_date)

        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            "period": body.period,
            "gstin": gstin,
            "payload_json": body.payload_json,
            "summary_json": body.summary_json,
            "total_taxable_paise": body.total_taxable_paise,
            "total_igst_paise": body.total_igst_paise,
            "total_cgst_paise": body.total_cgst_paise,
            "total_sgst_paise": body.total_sgst_paise,
            "total_cess_paise": body.total_cess_paise,
            "status": "draft",
            "created_at": datetime.utcnow().isoformat(),
        }

        # One return per (client, period, REGISTRATION) — the unique index says
        # so (migration 390, narrowing migration 036's (client_id, period)), and
        # so does the law: there is one GSTR-1 per registration for a month. So a
        # second save is a REVISION of that draft, not a new return, and the
        # insert that used to happen here failed the unique constraint and
        # surfaced as "Unable to complete GST operation. Please try again."
        #
        # Once submitted it freezes. A GST return cannot be revised (CGST §37);
        # corrections are declared in a later period's amendment tables. A
        # payload that could still change after filing would also make the
        # exception report compare the books against a moving target.
        existing = return_desk._existing_return(current_user, "gstr1_returns", 
                                    body.client_id, body.period, gstin)
        if existing:
            if existing.get("status") == "submitted":
                raise HTTPException(
                    status_code=422,
                    detail=f"GSTR-1 for {body.period} has already been filed and cannot be "
                           "changed. Corrections are declared as an amendment in a later return.")
            return_desk._revise_in_place(current_user, existing, record)

        sb = return_desk._return_writer()
        if existing:
            sb.table("gstr1_returns").update(record).eq("id", record["id"]).eq("firm_id", firm_id).execute()
        else:
            sb.table("gstr1_returns").insert(record).execute()

        log_event(firm_id, "gstr1_return", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=record)
        timeline_service.log_timeline_event(
            client_id=body.client_id, firm_id=firm_id,
            financial_year="", category="gst", event_type="gstr1_draft_saved",
            title=f"GSTR-1 draft saved for {body.period}",
        )
        return record
    except HTTPException:
        # period_validation_service's locked-FY rejection (CGST §37) carries a real,
        # actionable message the CA needs — collapsing it into "Please try again" is
        # actively misleading, since retrying identical input will never succeed.
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def update_gstr1_status(*, return_id: str, body: UpdateStatusRequest, current_user: dict):
    """
    Update GSTR-1 status: draft → validated → ca_approved.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to GSTN.
    """
    try:
        firm_id = current_user["firm_id"]
        allowed = {"draft", "validated", "ca_approved", "submitted"}
        if body.status not in allowed:
            raise HTTPException(status_code=422, detail=f"Invalid status. Allowed: {allowed}")

        # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        if body.status in ("ca_approved", "submitted") and not body.ca_approved:
            raise HTTPException(status_code=422, detail="Explicit ca_approved=true required for ca_approved/submitted status. CA must confirm.")

        # CGST Act §37: only Manager+ can approve/submit a GSTR-1 return —
        # ca_approved=true alone is a caller-supplied flag, not proof of role.
        # PER PERSON (`can_user`), not per role: migration 491 asks the database the same pair through
        # `my_permission`, so a Partner's grid decision has to be the answer in both places.
        if body.status in ("ca_approved", "submitted"):
            if not can_user(current_user, "gst", "approve"):
                raise HTTPException(status_code=403, detail="Only someone who may approve GST returns can approve or submit a GST return.")

        # Read first. Moving a return to "submitted" is the write this router
        # exists to gate (CGST §37/§39) — a check that happens after it has
        # already moved is not a check.
        existing = return_desk._load_return_or_none(current_user, "gstr1_returns", return_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Not found")
        # Moving an approved or filed return to ANY status, draft included, is a reopening.
        refusal = return_desk._approval_needed_to_change(current_user, existing)
        if refusal:
            raise HTTPException(status_code=403, detail=refusal)

        # PRE-A-007: the date it was filed on the portal is the CA's to state
        # and is refused before anything moves. Asked after the read, so a
        # return the caller may not see is "Not found" and nothing else.
        filed_date, refusal, _reg = return_desk._filed_date_or_refusal(
            body.status, firm_id, FILING_TYPE_GSTR1, body.filed_date, existing)
        if refusal:
            raise HTTPException(status_code=422, detail=refusal)

        # Record WHAT was filed, not merely that the status moved. submitted_at,
        # the approver and the ARN are columns migration 036 created and nothing
        # had ever written; the exception report and the period lock both read
        # what lands here.
        patch = return_status_patch(
            body.status, actor_id=current_user.get("id"), arn=body.arn,
            now_iso=datetime.utcnow().isoformat(),
        )
        rec = _write_gstr1_status(firm_id, return_id, patch)
        if rec is None:
            raise HTTPException(status_code=409, detail=return_desk._NOT_CHANGED)

        # The filings row. This is what journal_period_lock_reason (migration
        # 266) reads to refuse an edit inside a filed period — and until now
        # nothing anywhere wrote that table, so the lock could never fire.
        if body.status == "submitted":
            from core.supabase_client import get_supabase
            try:
                _db = get_supabase()
                # THE REGISTRATION'S OWN REGIME DECIDES WHAT IS LOCKED
                # (GST-11). A QRMP return (Rule 61A) really covered three
                # months, so a `filings` row derived as ONE would leave the
                # other two editable after a return declaring them was filed —
                # and journal_period_lock_reason reads nothing but this row.
                # (`_reg` was resolved above, with the filed date it judges.)
                record_filing(
                    _db, firm_id=firm_id,
                    client_id=rec.get("client_id") or "",
                    filing_type=FILING_TYPE_GSTR1, period=rec.get("period") or "",
                    filed_date=filed_date, arn=body.arn,
                    tax_payable_paise=rec.get("total_taxable_paise"),
                    summary=rec.get("summary_json"),
                    frequency=(_reg.filing_frequency if _reg else None),
                    registrations=((_reg,) if _reg else ()),
                )
            except Exception:
                # The return IS filed; the CA marked it so. Failing the request
                # now would leave them unable to record reality. Log loudly —
                # the missing row means the period lock will not bite for this
                # return until it is written.
                _logger.exception(
                    "filings row not written for %s %s/%s — the period lock will "
                    "not cover this return", FILING_TYPE_GSTR1, rec.get("client_id"), rec.get("period"))

        log_event(firm_id, "gstr1_return", return_id, "status_change",
                  actor_id=current_user.get("auth_user_id"), new_data={"status": body.status})
        if body.status == "submitted":
            timeline_service.log_timeline_event(
                client_id=rec.get("client_id", ""), firm_id=firm_id,
                financial_year="", category="gst", event_type="gstr1_filed",
                title=f"GSTR-1 filed for {rec.get('period', '')}",
            )
        return return_desk._answered_with_the_obligation(
            current_user, "GSTR1", rec, body.status, filed_date, body.arn, _reg)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def build_and_keep_gstr1(*, req: GSTR1FromBooksRequest, current_user: dict):
    """Build GSTR-1 from the books and keep it as the period's draft, in one request (POST-A-619). A build with no
    validation error and no payload gap is kept as validated, as the browser's save did; any other as a draft.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    # Asked here as well as inside the build, so this door states its own client scope (the build asks it again).
    assert_client_access(current_user, req.client_id)
    data = books_returns.gstr1_from_books_endpoint(req=req, current_user=current_user)
    errors = list(data.get("validation_errors") or [])
    ready = not errors and not (data.get("payload_gaps") or [])
    now = datetime.utcnow().isoformat()
    record = {
        "id": str(uuid.uuid4()),
        "firm_id": current_user["firm_id"],
        "client_id": req.client_id,
        "period": data.get("period") or req.period,
        "gstin": (data.get("gstin") or "").strip().upper(),
        "payload_json": data.get("payload"),
        "summary_json": data.get("summary"),
        "validation_errors": errors + list(data.get("validation_warnings") or []),
        "status": "validated" if ready else "draft",
        "validated_at": now if ready else None,
        "ca_approved_by": None,
        "ca_approved_at": None,
        "created_at": now,
        "updated_at": now,
    }
    saved = return_desk._keep_built_return(current_user, "gstr1_returns", "GSTR-1", req.client_id, record)
    return {**data, "saved": saved}


# `GET /gstr2b/{upload_id}` (read one GSTR-2B upload) was deleted on 21-11-2026 (POST-A-547): no screen opened it. The reconciliation a CA
# reads is `GET /gstr2b/reconciliation`, kept per client and period; an upload answers with its own result when it is made.
def gstr1_outstanding_amendments(*, client_id: str, period: PeriodMMYYYY, gstin: Optional[str] = None, current_user: dict):
    """What this period's GSTR-1 must carry from earlier periods already filed, for one registration (each files its own).

    CGST Act §37: a filed GSTR-1 cannot be revised, so a correction to it is
    declared in a LATER return's amendment tables — 9A for invoices, 9C for
    credit and debit notes, 10 for B2C-others. Every amended entry names the
    original document (or, for B2C-others, the original month) so GSTN knows
    which entry it supersedes.

    Two things here are deliberately NOT amendments. An invoice raised after its
    period was filed was never declared, so there is nothing to supersede — it
    belongs in this period's ordinary table, and it is listed separately because
    the date-range read would otherwise miss it entirely. A document cancelled
    after filing has no single right answer (amend to nil, or raise a credit
    note) and is surfaced for the CA rather than resolved.

    The 30 November window (§37(3), Finance Act 2022) is not applied here —
    dropping an out-of-time amendment silently would hide exactly what the CA
    most needs to see.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This proposes; nothing reaches a
    # return until the CA confirms it.
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services.gst_amendment_service import outstanding_amendments
    return outstanding_amendments(
        get_supabase(), current_user["firm_id"], client_id, period, gstin=gstin)


def gstr1_exception_report(*, client_id: str, period: PeriodMMYYYY, gstin: Optional[str], current_user: dict):
    """What the books say now, against what the GSTR-1 actually said.

    A filed GSTR-1 can never be revised (CGST Act §37). If an invoice in a filed
    period is edited, raised late or cancelled, the books move and the return
    cannot — and nothing connected the two until this. Each finding names the
    amendment table the correction has to be declared in: 9A for an invoice, 9C
    for a credit or debit note, 10 for B2C-others.

    B2C-others is compared as totals rather than per invoice because that is all
    GSTR-1 declares for it — no invoice number appears in table 7, and amendment
    table 10 corrects it at the same aggregate grain.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reports drift; it drafts no
    # amendment, touches no invoice and alters no return.
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services.gst_exception_service import gstr1_exceptions
    return gstr1_exceptions(
        get_supabase(), current_user["firm_id"], client_id, period, gstin)


def gstr1_advances(*, client_id: str, period: PeriodMMYYYY, current_user: dict):
    """Advances received against no invoice — GSTR-1 Table 11.

    The LIST of receipts still unadjusted at the period end, so a CA preparing
    the return can see what is sitting there. The declared Table 11A/11B rows
    are a different question and a different function
    (`gst_advance_service.table_11_sections`, merged into the GSTR-1 payload
    and paid by GSTR-3B Table 3.1(a)); this endpoint reads no rate at all.

    Whether Table 11 applies is a fact about the client's business: CGST Act
    §13(2) makes an advance for SERVICES taxable on receipt, and Notification
    66/2017-Central Tax removed the charge for GOODS, where the liability
    arises at the invoice instead. So the payload's `table_11_computed`
    carries the client's own setting rather than a constant — an empty Table
    11 means "no advances" for one client and "not switched on" for another.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reports; it writes nothing
    # and files nothing.
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services.gst_advance_service import advances_report
    return advances_report(
        get_supabase(), current_user["firm_id"], client_id, period)
