"""A purchase bill made as a draft, one or many in a request."""

import uuid
import logging
from datetime import datetime, timezone
from typing import Any, Optional
from fastapi import HTTPException
from pydantic import ValidationError as PydanticValidationError
from domain.purchases import supplier_date
from domain.gst.uqc import recorded as unit_recorded
from domain.sales import inclusive_price
from models.common import api_response
from models.invoices import PurchaseBillIn
from core.authz import assert_client_access
from core.db_provider import privileged_for
from core.observability import capture_soft_failure
from core.exceptions import document_failure_detail, document_failure_status, validation_sentence, log_door_failure
from services.audit_service import log_event
from services import idempotency
from services.credit_terms import resolve_credit_terms
from services.period_validation_service import period_validation_service
from services import period_lock_service
from services.purchase_order_billing import order_a_bill_is_for
from services.line_item_ownership import ItemOwner
from services.timeline_service import timeline_service
from domain.money_sentence import rupee_whole_text
from models.purchase_bill_requests import _BulkPurchaseBillsIn
from services.purchase_bills import bill_dates, bill_figures, bill_likeness, bill_scope, bill_tds
from services.tax_heads_service import bears_tax, settled

_logger = logging.getLogger("caflow.purchase_bills")


def create_purchase_bill_keyed(*, data: PurchaseBillIn, current_user: dict, idempotency_key: Optional[str] = None):
    """The same save sent again with the same key returns the first answer and makes no second document (POST-A-620, the rule
    of POST-B-279: `services/idempotency.run_once`); without a key it runs as before. The client's scope is asked before the key
    is claimed."""
    assert_client_access(current_user, data.client_id)
    return idempotency.run_once(idempotency.store(), key=idempotency_key, current_user=current_user, operation="purchase_bill.create",
                                body=data.model_dump(), make=lambda: create_purchase_bill(data, current_user))


def create_purchase_bill(data: PurchaseBillIn, current_user: dict):
    """
    Create a purchase bill with automatic GST computation and TDS deduction.
    IT Act §194C/194I/194J: TDS rates sourced from vendor master.
    All monetary values in integer paise. Status: 'draft'.
    """
    assert_client_access(current_user, data.client_id)
    try:
        bill = _create_purchase_bill_core(data.model_dump(), current_user)
        return api_response(True, bill)
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "create_purchase_bill")
        capture_soft_failure(e, operation="create_purchase_bill")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="create the purchase bill")) from e


def _bill_lines_to_write(*, bill_id: Any, computed_lines: Any) -> list[dict]:
    """The lines as `purchase_bill_lines` holds them."""
    return [
        {
            "bill_id":               bill_id,
            "description":           ln["description"],
            "hsn_sac":               ln["hsn_sac"],
            "expense_account_id":    ln.get("expense_account_id"),
            "quantity":              ln["quantity"],
            "unit":                  unit_recorded(ln.get("unit")),
            "rate_paise":            ln["rate_paise"],
            "gst_rate_bps":          ln["gst_rate_bps"],
            "taxable_amount_paise":  ln["taxable_amount_paise"],
            "cgst_paise":            ln["cgst_paise"],
            "sgst_paise":            ln["sgst_paise"],
            "igst_paise":            ln["igst_paise"],
            "cess_rate_bps":         ln["cess_rate_bps"],
            "cess_specific_paise_per_unit": ln["cess_specific_paise_per_unit"],
            "cess_paise":            ln["cess_paise"],
            "line_total_paise":      ln["line_total_paise"],
            # BUG FIX (audit): this key was missing entirely, so a product
            # picked via ServiceCataloguePicker on a Purchase Bill line never
            # actually persisted — apply_purchase_to_inventory's later SELECT
            # of this column always saw NULL, silently skipping stock-in for
            # every bill ever created through this path.
            "service_catalogue_id":  ln.get("service_catalogue_id"),
            # CGST Act §17(5) — see migration 240.
            "itc_eligible":          ln.get("itc_eligible", True),
            "blocked_credit_reason": ln.get("blocked_credit_reason"),
            # GSTR-3B Table 5 (POST-A-059, migration 859).
            "untaxed_kind":          ln.get("untaxed_kind"),
            "purchase_order_line_id": ln.get("purchase_order_line_id"),
            "cost_centre_id": ln.get("cost_centre_id"),
        }
        for ln in computed_lines
    ]


def _create_purchase_bill_core(data: dict, current_user: dict, bulk_cache: Optional[dict] = None) -> dict:
    """Shared purchase-bill-creation logic used by both create_purchase_bill
    and the bulk import endpoint below — extracted verbatim (no behavior
    change for a single create: bulk_cache is always None there) so the CSV
    importer can create many bills in ONE request instead of firing one POST
    per bill. Raises HTTPException on failure; returns the created bill dict
    (with lines) on success.

    bulk_cache (bulk import only — see bulk_create_purchase_bills, which
    pre-fetches it once per request instead of once per bill):
      "vendor": this bill's vendor row (already resolved by the caller)
      "client_gstin": the buying client's GSTIN (for the interstate check)
      "client_state_code": the buying client's recorded state, the second link
          of `supplier_state_code`'s chain — an unregistered client has no
          GSTIN and this is the only thing that can place them
        — shared across the whole batch per client_id.
    Skips the per-bill audit/timeline writes in bulk mode — both are
    documented non-fatal, best-effort UX/audit metadata (never read by
    GST/TDS/journal code); bulk_create_purchase_bills writes one summary
    audit + timeline entry for the whole batch afterward instead."""
    required = ["client_id", "vendor_id", "bill_date", "lines"]
    for field in required:
        if not data.get(field):
            raise HTTPException(status_code=422, detail=f"{field} is required")

    firm_id   = current_user.get("firm_id")
    client_id = data["client_id"]
    vendor_id = data["vendor_id"]
    lines_data = data.get("lines", [])
    if not lines_data:
        raise HTTPException(status_code=422, detail="At least one line item is required")

    data = {**data, "supplier_invoice_date": bill_dates._supplier_day(data.get("supplier_invoice_date"), data["bill_date"])}
    registration = bill_figures._bill_registration(firm_id or "", client_id, data)
    vendor, heads, db = bill_figures._resolve_vendor_and_interstate(
        firm_id or "", client_id, vendor_id, bulk_cache, registration_state=registration.state_code)
    is_interstate = settled(heads.inter_state, heads.said, taxed=bears_tax(lines_data))

    # Snapshot credit terms onto the bill. The vendor's credit_days is the
    # DEFAULT; an explicit due_date or credit_days on the request overrides
    # it. Mirrors services/sales_invoices's identical snapshot for customers.
    # The supplier's days run from their own invoice, on a bill that came late too (POST-A-964).
    eff_due_date, eff_credit_days = resolve_credit_terms(
        supplier_date.document_day(data) or data["bill_date"], data.get("due_date"), data.get("credit_days"),
        vendor.get("credit_days"),
    )

    dc = bill_figures._resolve_bill_currency(db, firm_id or "", data, current_user)

    is_reverse_charge = bool(data.get("is_reverse_charge", False))
    computed = bill_figures._compute_bill_lines_and_totals(
        lines_data, is_interstate, vendor, data["bill_date"], firm_id or "", dc,
        db=(db),
        is_reverse_charge=is_reverse_charge,
        **bill_tds._own_month_of_a_late_rent_bill(data, vendor, {k: data.get(k) for k in ("rent_month_from", "rent_month_count")}),
        tds_exchange_rate=data.get("tds_exchange_rate"), tds_exchange_rate_date=data.get("tds_exchange_rate_date"),
        printed=data.get("printed"),
        payee_cache=None if bulk_cache is None else bulk_cache.setdefault("payee", {}),
        # In a bulk import the batch keeps the items it has already found, so it costs one read per distinct item.
        owner=ItemOwner(db, firm_id or "", client_id,
                        None if bulk_cache is None else bulk_cache.setdefault("owned_items", {}).setdefault(client_id, set())),
    )
    computed_lines    = computed["computed_lines"]
    total_taxable     = computed["taxable_amount_paise"]
    total_cgst        = computed["cgst_paise"]
    total_sgst        = computed["sgst_paise"]
    total_igst        = computed["igst_paise"]
    total_cess        = computed["cess_paise"]
    total_paise       = computed["total_paise"]
    if total_paise <= 0:
        raise HTTPException(status_code=422, detail="Purchase bill total must be positive.")
    total_gst_paise   = computed["total_gst_paise"]
    ineligible_itc_cgst_paise = computed["ineligible_itc_cgst_paise"]
    ineligible_itc_sgst_paise = computed["ineligible_itc_sgst_paise"]
    ineligible_itc_igst_paise = computed["ineligible_itc_igst_paise"]
    ineligible_itc_cess_paise = computed["ineligible_itc_cess_paise"]
    tds_paise         = computed["tds_paise"]
    tds_rate_bps      = computed["tds_rate_bps"]
    tds_section       = computed["tds_section"]
    tds_surcharge_paise = computed["tds_surcharge_paise"]
    tds_cess_paise      = computed["tds_cess_paise"]
    tds_nature_of_income = computed["tds_nature_of_income"]
    tds_basis            = computed["tds_basis"]
    tds_advance_adjusted_paise = computed["tds_advance_adjusted_paise"]
    tds_certificate_no = computed["tds_certificate_no"]
    net_payable_paise = computed["net_payable_paise"]
    rent_cols = {k: computed[k] for k in bill_figures._COMPUTED_COLUMNS}

    # Currency columns (INR identity leaves them inert). Foreign net payable is
    # the foreign total less TDS expressed in the txn currency at the frozen rate.
    _ccy_cols = bill_figures._the_bills_own_currency(computed=computed, dc=dc)

    # Validate posting date is not in a locked financial year (migration 020).
    # Memoized per FY within a bulk batch (bulk_cache carries the cache dict)
    # — see validate_posting_date_cached's docstring.
    period_validation_service.validate_posting_date_cached(
        firm_id or "", data["bill_date"],
        bulk_cache.get("locked_fy_cache") if bulk_cache is not None else None,
    )
    # ...and not inside a period whose GSTR-3B has already been filed. The FY
    # lock above is the CA's own switch; this is the portal's. A late March bill
    # booked in June carries ITC the filed March 3B never claimed, and §16(4)
    # says where that credit actually goes: the CURRENT return, not the closed
    # one. The sales side has refused this on create since SALES-15; the
    # purchase side is the half that matters most, because a bill is a CLAIM.
    # A filed GSTR-1 does not shut it out (POST-A-963): that return reports what
    # was sold, and this month's bills are still being entered against GSTR-2B
    # (made available on the 14th) until the GSTR-3B of the 20th.
    # Memoized on its OWN cache, not the FY one above: that key is the FIRM's
    # year, and a filed return is a fact about one client and one month, so a
    # year-keyed entry would report March's filed 3B over an open February.
    from core.supabase_client import get_supabase
    period_lock_service.assert_open(
        get_supabase(), firm_id or "", client_id, data["bill_date"],
        bulk_cache.get("period_lock_cache") if bulk_cache is not None else None, only_in_gstr3b=True, and_say=bill_dates._IT_CAN_BE_BOOKED_LATER)
    late_window = bill_dates._late_credit_window(db, firm_id or "", client_id, data["supplier_invoice_date"], data["bill_date"], credit_paise=bill_dates._claimable(computed))

    order_id = order_a_bill_is_for(db, firm_id or "", client_id, vendor_id, computed_lines)      # POST-B-210
    bill_payload = {
        "firm_id":               firm_id,
        "client_id":             client_id,
        "vendor_id":             vendor_id,
        "registration_gstin":    registration.stored,
        "bill_no":               data.get("bill_no", ""),
        "our_reference":         data.get("our_reference"),
        # The id it had in the books it is imported from (POST-B-175). No request carries one.
        "source_key":            data.get("source_key"),
        "source_bills":          data.get("source_bills"),
        "bill_date":             data["bill_date"],
        "supplier_invoice_date": data["supplier_invoice_date"],
        "due_date":              eff_due_date,
        "credit_days":           eff_credit_days,
        "is_interstate":         is_interstate,
        "taxable_amount_paise":  total_taxable,
        "cgst_paise":            total_cgst,
        "sgst_paise":            total_sgst,
        "igst_paise":            total_igst,
        "cess_paise":            total_cess,
        "total_paise":           total_paise,
        "total_gst_paise":       total_gst_paise,
        "ineligible_itc_cgst_paise": ineligible_itc_cgst_paise,
        "ineligible_itc_sgst_paise": ineligible_itc_sgst_paise,
        "ineligible_itc_igst_paise": ineligible_itc_igst_paise,
        "ineligible_itc_cess_paise": ineligible_itc_cess_paise,
        "tds_paise":             tds_paise,
        "tds_rate_bps":          tds_rate_bps,
        "tds_section":           tds_section,
        "tds_surcharge_paise":   tds_surcharge_paise,
        "tds_cess_paise":        tds_cess_paise,
        "tds_nature_of_income":  tds_nature_of_income,
        "tds_basis":             tds_basis,
        "tds_advance_adjusted_paise": tds_advance_adjusted_paise,
        "tds_certificate_no": tds_certificate_no,
        **rent_cols,
        "is_reverse_charge":     is_reverse_charge,
        "net_payable_paise":     net_payable_paise,
        "purchase_order_id":     order_id,
        "status":                "draft",
        "is_ai_extracted":       bool(data.get("is_ai_extracted", False)),
        "ai_extraction_data":    data.get("ai_extraction_data"),
        "notes":                 data.get("notes", ""),
        "document_url":          data.get("document_url"),
        # Rule 37BB paperwork, recorded not filed — see PurchaseBillIn.
        "form_15ca_ack_no":      data.get("form_15ca_ack_no"),
        "form_15ca_filed_on":    data.get("form_15ca_filed_on"),
        "form_15cb_udin":        data.get("form_15cb_udin"),
        "created_at":            datetime.now(timezone.utc).isoformat(),
        **_ccy_cols,
    }

    # One supplier invoice, one bill. The unique index of migration 313 is the
    # real guard — it closes the bulk path and the direct PostgREST writes too
    # — but a CA meeting a raw 23505 learns nothing, so the wording happens
    # here. Walking a client with foreign suppliers through a year booked the
    # same invoice twice and got two posted journals and two Form 27Q rows.
    _dup = bill_likeness._duplicate_bill_id(db, bill_payload.get("client_id"),
                              bill_payload.get("vendor_id"),
                              bill_payload.get("bill_no"))
    if _dup:
        raise HTTPException(
            status_code=409,
            detail=bill_likeness._duplicate_bill_message(bill_payload.get("bill_no") or "", _dup))

    # The number is DIFFERENT but the bill may not be (PUR-32). Read before
    # the insert so the new row cannot report itself, and warn rather than
    # refuse — two identical bills from one supplier on one day are lawful.
    # Not in bulk: an import of 400 bills would be 400 extra reads to produce
    # a warning nobody is looking at while a CSV uploads. The exact guard
    # above (and the batch's own pre-fetch) still refuses a true duplicate.
    _near = [] if bulk_cache is not None else bill_likeness._near_duplicates(
        db, bill_payload.get("client_id"), bill_payload.get("vendor_id"),
        bill_no=bill_payload.get("bill_no"),
        bill_date=supplier_date.document_day(bill_payload),
        total_paise=bill_payload.get("total_paise") or 0)

    # Written as the API, after the checks above; the row names its firm and client (the signed-in role holds no write on the header
    # once the grant is taken away, POST-A-335).
    bill_resp = privileged_for(db).table("purchase_bills").insert(bill_payload).execute()
    bill      = bill_resp.data[0] if bill_resp.data else bill_payload
    bill_id   = bill.get("id", str(uuid.uuid4()))

    line_payloads = _bill_lines_to_write(bill_id=bill_id, computed_lines=computed_lines)
    lines_resp = privileged_for(db).table("purchase_bill_lines").insert(line_payloads).execute()
    bill["lines"] = lines_resp.data or computed_lines

    # Per-bill audit/timeline writes — skipped in bulk mode (see the
    # bulk_cache docstring above): bulk_create_purchase_bills writes one
    # summary audit + timeline entry for the whole batch instead of firm_id/
    # client_id-identical rows repeated once per imported bill.
    if bulk_cache is None:
        log_event(
            firm_id or "", "purchase_bill", bill_id,
            "create", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"), new_data=bill,
        )
        timeline_service.log(
            client_id, "accounting", "Purchase Bill Created",
            f"Bill {bill.get('bill_no', '')} for {rupee_whole_text(bill.get('total_paise', 0))} created (draft)",
            "info", firm_id=firm_id or "",
            entity_type="purchase_bill", entity_id=bill_id,
            amount_paise=bill.get("total_paise"), actor_id=current_user.get("auth_user_id"),
        )
    # Carried on the bill rather than raised: the CA has just saved it, and the
    # answer to "is this the same bill twice" is a comparison only they can
    # make. Absent (rather than []) with no database, where there is nothing to
    # compare against and an empty list would read as "checked, and clean".
    if _near:
        bill["near_duplicates"] = _near
    late = supplier_date.late_note(data["supplier_invoice_date"], data["bill_date"], late_window)
    if late:
        bill["late_note"] = late
    return bill


def bulk_create_purchase_bills(*, payload: _BulkPurchaseBillsIn, current_user: dict):
    """Create many purchase bills in ONE request.

    The CSV importer used to fire one POST /api/purchase-bills/ per bill — for
    a 100-row import that's 100 sequential network round-trips, and it
    multiplies badly when many firms import concurrently. This endpoint loops
    the exact same _create_purchase_bill_core logic server-side (no behavior
    change, no duplicated GST/TDS business rules), collapsing N round-trips
    to roughly 1 for the WHOLE batch: the vendor and client rows are
    pre-fetched ONCE here (bulk_cache), mirroring bulk_create_invoices —
    without it, every bill re-fetches the SAME vendor/client rows a bulk
    import naturally repeats many times (several bills per vendor). A bad
    row is reported per-item and does not abort the rest of the batch —
    matches the existing CSV-import UX (partial success with a per-row
    error list).
    """
    bill_scope._assert_batch_scope(current_user, [r.get("client_id") if isinstance(r, dict) else None for r in payload.bills])
    items = payload.bills
    created: list[dict] = []
    errors: list[dict] = []
    firm_id = current_user.get("firm_id")

    parsed: list[tuple[int, str, PurchaseBillIn]] = []
    # Each rate worked back to the rate before GST by the editors' own rule, before the row is read, when the file's rates
    # include GST (POST-A-587); otherwise every row passes through as before. Read with a default, so a caller that builds
    # its own payload object and says nothing (a direct call) means before GST.
    rows, errors, notes = inclusive_price.prepare_imported_rows(
        items, rates_include_gst=getattr(payload, "rates_include_gst", False), number_key="bill_no", label_word="Bill")
    for i, bill_no, raw in rows:
        try:
            parsed.append((i, bill_no, PurchaseBillIn(**raw)))
        except PydanticValidationError as e:
            errors.append({"index": i, "bill_no": bill_no, "error": validation_sentence(e, "Invalid bill data")})

    # ── Duplicate guard (financial-record integrity) ────────────────────────
    # A large CSV import can legitimately take long enough that the browser's
    # own fetch times out or drops the connection while the backend is still
    # (or has already finished) writing the batch — CsvImportModal.handleImport
    # tells the user their rows "may have already been created" for exactly
    # this reason. Without a check here, retrying/re-uploading the same file
    # silently doubles (or triples) every bill: same vendor, same bill_no, same
    # amounts, each with its own status and, once received, its own posted
    # journal — double-counted purchases and input GST credit. Mirrors the
    # existing GSTIN/PAN dedup guard on Customers bulk-create (routers/
    # customers.py bulk_create_customers): one pre-fetch of existing
    # (client_id, vendor_id, bill_no) keys, checked before insert, duplicates
    # reported back as `skipped` instead of silently re-created.
    existing_keys: set[tuple[str, str, str]] = set()
    if parsed:
        from core.supabase_client import get_supabase
        db = get_supabase()
        client_ids_for_dedup = list({p[2].client_id for p in parsed})
        CHUNK = 200
        for i in range(0, len(client_ids_for_dedup), CHUNK):
            chunk = client_ids_for_dedup[i:i + CHUNK]
            # neq("status","cancelled") added to agree with migration 313's
            # index: cancelling is a credit undone, so a CA who cancels INV-001
            # because the amount was wrong and re-uploads it corrected is doing
            # the right thing. Without this the corrected row was reported as a
            # duplicate and silently SKIPPED — the guard refusing the fix.
            resp = (db.table("purchase_bills").select("client_id, vendor_id, bill_no")
                    .eq("firm_id", firm_id).in_("client_id", chunk)
                    .neq("status", "cancelled").is_("deleted_at", None).execute())
            for r in (resp.data or []):
                existing_keys.add((r.get("client_id"), r.get("vendor_id"), (r.get("bill_no") or "").strip().lower()))

    skipped: list[dict] = []
    deduped: list[tuple[int, str, PurchaseBillIn]] = []
    for i, bill_no, data in parsed:
        key = (data.client_id, data.vendor_id, (bill_no or "").strip().lower())
        if bill_no and key in existing_keys:
            skipped.append({"index": i, "bill_no": bill_no, "reason": "A bill with this vendor and bill number already exists"})
            continue
        existing_keys.add(key)  # also catches the same bill_no repeated within this same batch
        deduped.append((i, bill_no, data))
    parsed = deduped

    vendors_by_id: dict = {}
    client_gstin_by_id: dict = {}
    if parsed:
        from core.supabase_client import get_supabase
        db = get_supabase()
        vendor_ids = list({p[2].vendor_id for p in parsed})
        client_ids = list({p[2].client_id for p in parsed})
        CHUNK = 200  # stay well under any PostgREST IN-list/URL-length limit
        for i in range(0, len(vendor_ids), CHUNK):
            chunk = vendor_ids[i:i + CHUNK]
            # Scoped by client_id (not just firm_id) so a batch row can never
            # resolve a vendor belonging to a DIFFERENT client of the same
            # firm — keyed by (client_id, vendor_id), the same compound key
            # _create_purchase_bill_core now requires for the single-bill path.
            resp = (db.table("vendors").select("*")
                    .eq("firm_id", firm_id).in_("id", chunk).in_("client_id", client_ids).execute())
            for r in (resp.data or []):
                vendors_by_id[(r["client_id"], r["id"])] = r
        for i in range(0, len(client_ids), CHUNK):
            chunk = client_ids[i:i + CHUNK]
            # BOTH columns — the bulk path resolves the client's state through
            # the same `supplier_state_code` chain the single path does, and a
            # narrow projection here would make its second link a silent no-op
            # for imported bills only.
            resp = db.table("clients").select("id, gstin, state_code").eq("firm_id", firm_id).in_("id", chunk).execute()
            for r in (resp.data or []):
                client_gstin_by_id[r["id"]] = {"gstin": r.get("gstin"),
                                               "state_code": r.get("state_code")}

    # Locked-FY status is firm-wide and cannot change mid-request — shared and
    # mutated across the whole loop (see validate_posting_date_cached) so a
    # batch spanning 2 financial years costs 2 RPC calls, not one per bill.
    locked_fy_cache: dict = {}
    # The client lock is the same question at a finer grain — one answer per
    # (client, date) rather than per FY, since a filed GSTR-3B closes a month.
    period_lock_cache: dict = {}
    # The items each client's catalogue has already been found to hold, shared across the loop (POST-A-246): a batch costs
    # one read per distinct item, not one per bill.
    owned_items: dict = {}
    # The supplier records holding each PAN (POST-A-444), read once per PAN for the batch and not once per bill.
    payee: dict = {}

    for i, bill_no, data in parsed:
        try:
            bulk_cache = None
            bulk_cache = {
                "vendor": vendors_by_id.get((data.client_id, data.vendor_id)),
                "client_gstin": (client_gstin_by_id.get(data.client_id) or {}).get("gstin"),
                "client_state_code": (client_gstin_by_id.get(data.client_id) or {}).get("state_code"),
                "locked_fy_cache": locked_fy_cache,
                "period_lock_cache": period_lock_cache,
                "owned_items": owned_items,
                "payee": payee,
            }
            bill = _create_purchase_bill_core(data.model_dump(), current_user, bulk_cache=bulk_cache)
            created.append(bill)
        except HTTPException as e:
            errors.append({"index": i, "bill_no": bill_no, "error": e.detail})
        except Exception as e:
            log_door_failure(_logger, e, "bulk_create_purchase_bills item %d failed", i)
            errors.append({"index": i, "bill_no": bill_no,
                           "error": document_failure_detail(e, action="create this bill")})

    # One summary audit + timeline entry for the whole batch instead of one
    # per bill (skipped inside _create_purchase_bill_core for bulk_cache
    # calls — see its docstring): a bulk import's real audit-trail question
    # is "who imported N bills and when", not N near-identical entries.
    if created:
        log_event(
            firm_id or "", "purchase_bill", "bulk_import", "create",
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
            new_data={"count": len(created), "bill_nos": [c.get("bill_no") for c in created][:100]},
        )
        by_client: dict[str, list[dict]] = {}
        for c in created:
            by_client.setdefault(c.get("client_id", ""), []).append(c)
        for cid, bills in by_client.items():
            if not cid:
                continue
            total = sum(b.get("total_paise", 0) for b in bills)
            timeline_service.log(
                cid, "accounting", "Purchase Bills Imported",
                f"{len(bills)} bill(s) imported via bulk upload, totaling {rupee_whole_text(total)}.",
                "info", firm_id=firm_id or "",
                entity_type="purchase_bill", amount_paise=total,
                actor_id=current_user.get("auth_user_id"),
            )
    return {"created": created, "errors": errors, "skipped": skipped, "notes": notes}
