"""A draft bill made from a document that was read, or from GSTR-2B. A person confirms it; nothing is posted here."""

import logging
from typing import Optional
from fastapi import HTTPException
from models.iso_date import a_real_date_text
from domain.gst import draft_bill_from_2b, gstr2b_intake
from domain.gst.gstr2b import parse_gstr2b
from domain.extraction_lines import LABELS, UNIT, read_line
from models.common import api_response
from models.invoices import BillFromDocumentIn
from core.authz import assert_client_access
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from services.audit_service import log_event
from models.purchase_bill_requests import BillFrom2BIn
from services.purchase_bills import bill_creation, bill_dates, bill_figures

_logger = logging.getLogger("caflow.purchase_bills")


def _own_document_path(path: object, firm_id: str, client_id: str) -> Optional[str]:
    """A stored file's path if it is in this firm's and client's own folder, else None."""
    p = str(path or "")
    return p if firm_id and client_id and p.startswith(f"{firm_id}/{client_id}/") and ".." not in p else None


def _chosen_vendor(firm_id: str, client_id: str, vendor_id: str) -> Optional[str]:
    """The vendor a person chose for an extracted bill, if it is this client's (POST-B-083), else None. Firm- and client-scoped:
    a vendor of another client carries the wrong TDS section, PAN and state code."""
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("vendors").select("id")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", vendor_id)
            .limit(1).execute().data) or []
    return rows[0]["id"] if rows else None


def _match_extracted_vendor(db, firm_id: str, client_id: str, extracted: dict):
    """The vendor an extracted invoice names, by GSTIN and then by name.

    GSTIN first because it identifies a registration; the name is a fallback
    for an unregistered supplier and is deliberately an `ilike` contains — a
    scanned bill rarely reproduces a legal name exactly. Firm- AND
    client-scoped: the service-role key bypasses RLS, and a vendor belonging
    to another client of the same firm carries the wrong TDS section, PAN and
    state code.

    Returns None when neither matches. The caller REFUSES on that; it used to
    carry the None through to the insert, against a NOT NULL column.
    """
    gstin = (extracted.get("gstin") or extracted.get("vendor_gstin") or "").strip()
    name = (extracted.get("vendor_name") or "").strip()
    if gstin:
        rows = (db.table("vendors").select("id")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("gstin", gstin).limit(1).execute().data) or []
        if rows:
            return rows[0]["id"]
    if name:
        rows = (db.table("vendors").select("id")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .ilike("name", f"%{name}%").limit(1).execute().data) or []
        if rows:
            return rows[0]["id"]
    return None


def _lines_from_extraction(extracted: dict) -> list[dict]:
    """The extracted line items in `PurchaseBillLineIn`'s shape.

    The rate and the quantity are what carry over; the AMOUNTS do not, because
    `_compute_bill_lines_and_totals` derives them and is the one place that may
    (CLAUDE.md: computation lives in apps/api, once). An extracted taxable
    amount that disagrees with rate x quantity is a fact about the extraction,
    and it survives in `ai_extraction_data` for the CA to compare against.

    `gst_rate_bps` is the model's own reading of the rate; the core takes a
    percentage, so it is divided rather than re-derived from the tax heads —
    deriving it would turn two extracted figures into a third that neither the
    document nor the model ever stated.

    A QUANTITY, A RATE OR A GST RATE NOBODY READ IS REFUSED, NOT DEFAULTED
    (AI-01). This used to read `int(x or 0)` for the rate — so a line whose rate
    the model could not read became a nil-rated one, and a missing quantity
    became 1 — while the editor's own extraction path defaulted the same
    missing rate to 18%: two doors disagreeing about one unknown. Only an
    ABSENT value is unknown (`domain/extraction_lines.unread_fields`); a real
    `0` is a reading and passes. The unit is the one field left alone: it is
    optional here and this function invents none.
    """
    out: list[dict] = []
    problems: list[str] = []
    for i, ln in enumerate(extracted.get("line_items") or [], start=1):
        # `read_line` on a COPY: it is the one coercion (a string "2", a
        # "1,000", a float 1800.0), and the caller's dict is the audit copy kept
        # in `ai_extraction_data`, which must stay exactly what was posted.
        read = read_line(dict(ln))
        missing = [f for f in read["not_read"] if f != UNIT]
        if missing:
            problems.append(
                f"line {i} ({str(ln.get('description') or 'no description').strip()[:40]}): "
                + ", ".join(LABELS[f] for f in missing))
            continue
        out.append({
            "description": str(ln.get("description") or "").strip() or "As per supplier invoice",
            "hsn_sac": ln.get("hsn_sac") or None,
            "quantity": float(read["quantity"]),
            "unit": ln.get("unit") or None,
            "rate_paise": int(read["rate_paise"]),
            "gst_rate_percent": float(int(read["gst_rate_bps"])) / 100.0,
            # No product-catalogue awareness in an extraction, and none
            # invented: the CA links a Product/Service in the draft's editor.
            "service_catalogue_id": None,
        })
    if problems:
        raise HTTPException(status_code=422, detail=(
            "The document did not state everything a bill line needs, and a "
            "figure nobody read is not filled in: " + "; ".join(problems)
            + ". Enter the bill directly, or re-upload a clearer scan."))
    return out


def create_bill_from_document(data: BillFromDocumentIn, current_user: dict) -> dict:
    """Create a DRAFT purchase bill from AI-extracted document data. The batch of uploaded bills asks it (`services/bill_upload_service`),
    whose own routes ask for `accounting:write`. It had an address of its own that no screen called, removed with POST-A-162.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Always 'draft' whatever the extraction confidence. A human calls /receive
    to post it; nothing here reaches the general ledger.

    ONE CREATE PATH (PUR-17). This used to build the bill row and its lines by
    hand and insert them itself, and it had drifted a long way from
    `_create_purchase_bill_core`:

      * a failed vendor match left `vendor_id = None` and inserted it against
        a NOT NULL column (migration 050), so the CA got
        "Unable to complete purchase bill operation" and no reason;
      * the lines went in with all three GST heads hard ZERO while the header
        carried the extracted tax, so the bill did not foot to its own lines;
      * `is_interstate`, `total_gst_paise` and the s.17(5) `ineligible_itc_*`
        columns were never set, so the bill classified wrongly in GSTR-3B and
        its blocked credit read as claimable;
      * TDS was a hard zero under a comment saying it "requires CA review",
        which the ordinary create path does not do and CLAUDE.md forbids —
        the rate is the engine's, and the bill is a draft either way; and
      * neither the financial-year lock nor the filed-return lock was checked,
        so an extraction could book a bill into a period a return had closed.

    Now it resolves the vendor, maps the extraction into the core's own input
    shape and calls the core. What the extraction cannot supply is REFUSED and
    named rather than filled in: no vendor match and no line items are both
    422s that say what to do.

    ONE DIVERGENCE SURVIVES, DELIBERATELY. The core is handed plain dicts, not
    `PurchaseBillLineIn`, so the model's "Product/Service is required on every
    line" validator does not run — an extraction has no product-catalogue
    awareness and inventing a link would be worse than leaving it. A line with
    no `service_catalogue_id` simply moves no stock
    (`inventory_service.apply_purchase_to_inventory` skips it and returns), and
    the CA links the item in the draft's line editor before /receive. Do not
    "tidy" these into the model: it would refuse every extracted bill.
    """
    assert_client_access(current_user, data.client_id)
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    try:
        client_id      = data.client_id
        extracted_data = data.extracted_data
        firm_id        = current_user.get("firm_id")

        if not client_id:
            raise HTTPException(status_code=422, detail="client_id is required")
        if not extracted_data:
            raise HTTPException(status_code=422, detail="extracted_data is required")
        # The date inside a free body is outside the request-model types (POST-A-380): a reading is a proposal, so a date that is not a day is a 422 with the sentence
        # and not a bill dated "soon". A blank stays what it was, a missing bill date, which the core refuses in its own words.
        if extracted_data.get("invoice_date"):
            try:
                extracted_data = {**extracted_data, "invoice_date": a_real_date_text(extracted_data.get("invoice_date"), "invoice_date")}
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        if data.vendor_id:
            # A supplier a person chose in the review queue (POST-B-083): it must be one of this client's vendors.
            vendor_id = _chosen_vendor(firm_id or "", client_id, data.vendor_id)
            if not vendor_id:
                raise HTTPException(status_code=422, detail="That supplier is not one of this client's vendors.")
        else:
            from core.supabase_client import get_supabase
            vendor_id = _match_extracted_vendor(
                get_supabase(), firm_id or "", client_id, extracted_data)

        if not vendor_id:
            raise HTTPException(status_code=422, detail=(
                "No vendor on this client's books matches the supplier on this "
                "document. Add the supplier as a vendor and upload again, or "
                "enter the bill directly. A bill cannot be booked without one: "
                "the vendor carries the TDS section, PAN and state code the "
                "bill is computed from."))

        lines = _lines_from_extraction(extracted_data)
        if not lines:
            raise HTTPException(status_code=422, detail=(
                "No line items were read from this document. A purchase bill "
                "needs at least one line — GST is charged per line at the "
                "line's own rate. Enter the bill directly, or re-upload a "
                "clearer scan."))

        bill = bill_creation._create_purchase_bill_core({
            "client_id":          client_id,
            "vendor_id":          vendor_id,
            "bill_no":            extracted_data.get("invoice_no", ""),
            **bill_dates._dated_for_the_books(firm_id or "", client_id, extracted_data.get("invoice_date", "")),
            "lines":              lines,
            "is_ai_extracted":    True,
            "ai_extraction_data": extracted_data,
            # The stored original, where the reading came from a file kept in this client's own folder (POST-B-083); a path
            # outside it is not attached.
            "document_url":       _own_document_path(extracted_data.get("document_url"), firm_id or "", client_id),
        }, current_user)

        # Separate audit event for document_extraction — tracks AI extraction
        # usage. The core writes the ordinary "create" event already.
        log_event(
            firm_id or "", "purchase_bill", bill.get("id"),
            "document_extraction", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            metadata={
                "vendor_gstin": extracted_data.get("vendor_gstin"),
                "invoice_no":   extracted_data.get("invoice_no"),
                "requires_review": True,
            },
        )
        return api_response(True, {**bill, "requires_review": True})
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "create_bill_from_document")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="create the bill from the document")) from e


def _vendor_for_supplier_gstin(db, firm_id: str, client_id: str, gstin: str) -> str:
    """The client's ONE vendor carrying this GSTIN, or a 422 saying what to do.

    Firm- AND client-scoped, for `_match_extracted_vendor`'s reason: a vendor of
    another client carries the wrong TDS section, PAN and State. Stricter than
    that function in one way — more than one live vendor with the GSTIN is
    REFUSED rather than taking the first, because the bill would carry one
    vendor's TDS section on the strength of a coin toss.
    """
    rows = (db.table("vendors").select("id, name, is_active")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("gstin", gstin).execute().data) or []
    live = [r for r in rows if r.get("is_active") is not False]
    if len(live) > 1:
        raise HTTPException(status_code=422, detail=(
            f"More than one supplier on this client's books carries GSTIN "
            f"{gstin} ({', '.join(str(r.get('name') or r.get('id')) for r in live)}), "
            f"so the bill cannot be drafted against either. Merge or correct "
            f"them first — the vendor carries the TDS section the bill is "
            f"computed from."))
    chosen = live[0] if live else (rows[0] if rows else None)
    if chosen is None:
        raise HTTPException(status_code=422, detail=(
            f"No supplier on this client's books carries GSTIN {gstin}. Add the "
            f"supplier as a vendor and create the draft again — a bill cannot be "
            f"booked without one, because the vendor carries the TDS section, "
            f"PAN and State it is computed from. If the supplier IS on the "
            f"books under a different GSTIN, correct that record instead: "
            f"that is what the probable-match list is for."))
    return chosen["id"]


def create_bill_from_2b(*, data: BillFrom2BIn, current_user: dict):
    """Create a DRAFT purchase bill from a GSTR-2B document with no bill in the
    books — the supplier filed it and the client never entered it (gst-13).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Always 'draft'. Nothing reaches the general ledger and no credit is claimed:
    that happens when a CA calls /receive, exactly as for a typed bill. Nothing
    is sent to any portal.

    ONE CREATE PATH, as `from-document` has been since PUR-17. This resolves the
    vendor, takes the lines from `domain/gst/draft_bill_from_2b` and calls
    `_create_purchase_bill_core`, which computes the totals, withholds the TDS
    and asks the financial-year and filed-return locks. What the file cannot
    supply is REFUSED and named — see that module for the list.

    THE VENDOR'S NUMBER IS THEIRS: `bill_no` is the supplier's invoice number
    exactly as 2B carries it. And there is no stored link to the 2B row: the
    draft carries the supplier's number under the supplier's GSTIN, so once it
    is received the next reconciliation matches it by key. A link written now
    would make a bill nobody has received read as matched.

    The answer says whether the engine's arithmetic REPRODUCES the supplier's
    figures (`agrees_with_2b`) and names every head where it does not. A tax
    within a rupee of ours is recorded as the supplier filed it (POST-A-948);
    a bigger difference is named and never adjusted.
    """
    assert_client_access(current_user, data.client_id)
    try:
        firm_id = current_user.get("firm_id") or ""
        from core.supabase_client import get_supabase
        from services import gst_2b_reconciliation_service as recon
        db = get_supabase()

        # Already a real MMYYYY: `BillFrom2BIn.period` is a `PeriodMMYYYY`, so a malformed one never reaches here.
        period = data.period
        section = (data.section or "").strip()
        dtype = (data.document_type or "").strip()
        gstin = (data.supplier_gstin or "").strip().upper()
        number = (data.document_number or "").strip()

        why = draft_bill_from_2b.refusal_for_kind(section, dtype)
        if why:
            raise HTTPException(status_code=422, detail=why)

        rows = recon.find_records(
            db, firm_id=firm_id, client_id=data.client_id, period=period,
            section=section, document_type=dtype, supplier_gstin=gstin,
            document_number=number)
        if not rows:
            raise HTTPException(status_code=404, detail=(
                f"No such document on this client's GSTR-2B reconciliation for "
                f"{gstr2b_intake.label_of(period)}. Upload the file again and "
                f"choose the document from the result."))
        if len(rows) > 1:
            raise HTTPException(status_code=409, detail=(
                "More than one stored document matches that address, so none was "
                "chosen. Upload the file again."))
        row = rows[0]
        if row.get("purchase_bill_id"):
            raise HTTPException(status_code=409, detail=(
                f"This document is already matched to bill "
                f"{row['purchase_bill_id']} — there is nothing to draft."))

        kept = recon.read_kept_file(db, firm_id=firm_id, client_id=data.client_id,
                                    period=period)
        if kept is None:
            raise HTTPException(status_code=422, detail=(
                "No copy of the GSTR-2B file is kept for this month, and the "
                "rates the supplier charged are only in the file. Upload it "
                "again, then create the draft."))
        parsed = parse_gstr2b(kept)
        doc = next((d for d in parsed.documents
                    if d.section == section and d.document_type == dtype
                    and d.supplier_gstin == gstin
                    and d.document_number == number), None)
        if doc is None:
            raise HTTPException(status_code=422, detail=(
                "The copy of the GSTR-2B file kept for this month does not "
                "contain this document, so it cannot be the file the stored "
                "row came from. Upload the file again."))

        plan = draft_bill_from_2b.plan(
            doc, row, period_label=gstr2b_intake.label_of(period))
        if not plan.ok:
            raise HTTPException(status_code=422, detail=plan.refusal)

        vendor_id = _vendor_for_supplier_gstin(db, firm_id, data.client_id, gstin)

        payload = {
            "client_id": data.client_id,
            "vendor_id": vendor_id,
            # The supplier's own number, as filed. Never folded or replaced.
            "bill_no":   doc.document_number,
            **bill_dates._dated_for_the_books(firm_id, data.client_id, str(doc.document_date)),
            "lines":     list(plan.lines),
            "notes":     plan.notes,
        }
        try:
            # The tax as the supplier filed it, where it is within a rupee of the lines' (POST-A-948): a few paise of rounding is no difference to
            # chase, and the next reconciliation must not call it one. A rupee or more is drafted at our working and named below.
            bill = bill_creation._create_purchase_bill_core({**payload, "printed": draft_bill_from_2b.tax_as_filed(doc)}, current_user)
        except bill_figures._MoreThanRounding:
            bill = bill_creation._create_purchase_bill_core(payload, current_user)

        agrees, differences = draft_bill_from_2b.describe_agreement(bill, doc)

        log_event(
            firm_id, "purchase_bill", bill.get("id"),
            "created_from_gstr2b", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            metadata={"period": period, "section": section,
                      "supplier_gstin": gstin, "document_number": number,
                      "agrees_with_2b": agrees},
        )
        return {
            "bill": bill,
            "status": bill.get("status"),
            "agrees_with_2b": agrees,
            "differences": differences,
            "caveats": [*([bill["late_note"]] if bill.get("late_note") else []), *plan.caveats],
        }
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "create_bill_from_2b")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="create the bill from GSTR-2B")) from e
