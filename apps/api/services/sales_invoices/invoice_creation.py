"""A sales invoice made as a draft, one or many in a request."""

import uuid
import logging
from datetime import datetime, timezone
from typing import Any, Optional
from fastapi import HTTPException
from pydantic import ValidationError as PydanticValidationError
from models.common import api_response
from models.invoices import SalesInvoiceIn
from domain.sales import inclusive_price
from domain.currency.document_currency import DocumentCurrency
from core.authz import assert_client_access
from core.db_provider import privileged_for
from services.audit_service import log_event
from services import named_row_ownership
from services import document_registration
from services import tax_heads_service
from domain.gst import place_of_supply
from domain.gst import inter_state as _inter_state
from services.period_validation_service import period_validation_service
from services import period_lock_service
from services.timeline_service import timeline_service
from core.exceptions import validation_sentence
from services import sales_numbering_service
from services.credit_terms import resolve_credit_terms
from services.line_item_ownership import assert_items_are_the_clients
from domain.money_sentence import rupee_whole_text
from services import idempotency
from models.sales_invoice_requests import _BulkInvoicesIn
from services.sales_invoices import invoice_numbers, invoice_pricing, invoice_scope, line_memory, supply_treatment, tcs_on_invoice

_logger = logging.getLogger("caflow.sales_invoices")


def create_invoice(*, data: SalesInvoiceIn, current_user: dict, idempotency_key: Optional[str] = None):
    """The same save sent again with the same key returns the first answer and makes no second document (POST-B-279,
    `services/idempotency.run_once`); without a key it runs as before. The client's scope is asked before the key is claimed."""
    assert_client_access(current_user, data.client_id)
    return idempotency.run_once(idempotency.store(), key=idempotency_key, current_user=current_user, operation="sales_invoice.create",
                                body=data.model_dump(), make=lambda: _create_invoice(data, current_user))


def _create_invoice(data: SalesInvoiceIn, current_user: dict):
    """
    Create a sales invoice with GST auto-computation.
    CGST Act §31: Tax invoice. IGST §§7 and 8: CGST+SGST (intra), IGST (inter).
    CGST Rule 46: Mandatory fields — invoice_no, date, GSTIN, HSN, tax amounts.
    All monetary values in integer paise.
    """
    assert_client_access(current_user, data.client_id)
    try:
        if data.attachments:
            from core.supabase_client import get_supabase
            named_row_ownership.attachments_are_the_clients(get_supabase(), current_user.get("firm_id") or "", data.client_id, data.attachments)
        invoice = _create_invoice_core(data.model_dump(), current_user)
        return api_response(True, invoice)
    except HTTPException:
        raise
    except Exception as e:
        # Full exception + traceback go to server logs only; client sees a generic message.
        _logger.error("create_invoice failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to create invoice. Please try again.") from e


def _invoices_customer(*, data: dict, bulk_cache: dict | None, client_id: Any, db: Any, firm_id: Any) -> tuple[Any | dict, dict]:
    """The customer the invoice names and the client's own row, refused where either is not there or the customer is switched off."""
    if bulk_cache is not None:
        customer = bulk_cache["customer"]
        client_rec = bulk_cache["client_rec"]
    else:
        # Fetch customer state code (firm- AND client-scoped -- never read
        # another firm's master, and never silently pull in a customer
        # belonging to a DIFFERENT client of the same firm, which would
        # invoice this client using another client's customer's
        # state_code/gstin/credit_days).
        cust_resp = (
            db.table("customers")
            .select(f"{place_of_supply.CUSTOMER_COLUMNS}, pan, credit_days, is_active, credit_limit_paise")
            .eq("id", data["customer_id"])
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .limit(1)
            .execute()
        )
        customer = cust_resp.data[0] if cust_resp.data else {}
        # Fetch client state code from GSTIN (firm-scoped)
        client_resp = (
            db.table("clients")
            # BOTH columns, because `supplier_state_code` reads both and a
            # narrow projection would make its second link a silent no-op —
            # the trap `domain/accounting/opening_documents` records for
            # `is_opening` and `domain/firm/identity` for `gst_number`.
            .select("gstin, state_code")
            .eq("id", client_id)
            .eq("firm_id", firm_id)
            .limit(1)
            .execute()
        )
        client_rec = client_resp.data[0] if client_resp.data else {}
    if not customer:
        raise HTTPException(status_code=422, detail="Customer not found for this client.")
    # Business guard: never raise an invoice against a deactivated customer.
    if customer.get("is_active") is False:
        raise HTTPException(status_code=422, detail="This customer is inactive. Reactivate the customer before invoicing.")
    return client_rec, customer


def _invoice_row(
        *, data: dict, current_user: dict, _ccy_cols: dict[str, object], client_id: Any, dc: DocumentCurrency, eff_credit_days: int | None,
        eff_due_date: str | None, effective_supply_state: str, firm_id: Any, invoice_no: Any, is_interstate: bool,
        registration: document_registration.DocumentRegistration | Any, round_off_enabled: bool, round_off_paise: int, tax_as_printed: bool,
        total_cess_paise: int, total_cgst_paise: int, total_discount_paise: Any, total_igst_paise: int, total_paise: int, total_sgst_paise: int,
        total_taxable_paise: int) -> dict:
    """The header as `client_sales_invoices` holds it."""
    return {
        "firm_id":               firm_id,
        "client_id":             client_id,
        "customer_id":           data["customer_id"],
        "registration_gstin":    registration.stored,
        "invoice_no":            invoice_no,
        "invoice_date":          data["invoice_date"],
        "due_date":              eff_due_date,
        "credit_days":           eff_credit_days,
        "supply_state_code":     effective_supply_state,
        "is_interstate":         is_interstate,
        # GSTR-1 classification (migration 268). Omitted means an
        # ordinary domestic taxable sale — the column defaults say so,
        # and that is what every invoice was treated as before.
        "supply_type":           data.get("supply_type") or "taxable",
        "invoice_type":          data.get("invoice_type") or "Regular",
        "is_reverse_charge":     bool(data.get("is_reverse_charge") or False),
        # Whether an e-commerce operator stands between the client and the customer, and who pays the tax (migration 920).
        "ecommerce_supply":      data.get("ecommerce_supply"),
        "ecommerce_gstin":       data.get("ecommerce_gstin"),
        # Where the goods go (migration 930).
        "delivery_address":      data.get("delivery_address"),
        "destination_country":   data.get("destination_country"),
        # Table 6A's shipping bill (migration 349). Written for every invoice,
        # not only an export: reclassifying a domestic sale to an export later
        # must not have to remember to bring these with it, and NULL is the
        # accurate value on a sale that has none.
        "shipping_bill_no":      data.get("shipping_bill_no") or None,
        "shipping_bill_date":    data.get("shipping_bill_date") or None,
        "port_code":             data.get("port_code") or None,
        "reference_no":          data.get("reference_no"),
        # See above — summed from the lines, never taken from the request, and in rupees like every other column of the header.
        "discount_paise":        dc.to_base(total_discount_paise),
        "discount_percent_bps":  data.get("discount_percent_bps"),
        "taxable_amount_paise":  total_taxable_paise,
        "cgst_paise":            total_cgst_paise,
        "sgst_paise":            total_sgst_paise,
        "igst_paise":            total_igst_paise,
        "cess_paise":            total_cess_paise,
        "total_paise":           total_paise,
        "total_gst_paise":       total_cgst_paise + total_sgst_paise + total_igst_paise,
        "round_off_paise":       round_off_paise, "tax_as_printed": tax_as_printed,
        # The id it had in the books it is imported from (POST-B-175). No request carries one, nor `printed`.
        "source_key":            data.get("source_key"),
        "source_bills":          data.get("source_bills"),
        "round_off_enabled":     round_off_enabled,
        "paid_paise":            0,
        "status":                "draft",
        "notes":                 data.get("notes", ""),
        "attachments":           data.get("attachments") or [],
        "created_by":            current_user.get("auth_user_id"),
        "created_at":            datetime.now(timezone.utc).isoformat(),
        **_ccy_cols,
    }


def _write_the_invoices_lines(*, client_id: Any, computed_lines: list[dict], db: Any, firm_id: Any, invoice: Any) -> Any:
    """The lines under a header just written; if they are refused, the header is taken away again."""
    invoice_id = invoice.get("id", str(uuid.uuid4()))

    # Insert lines
    line_payloads = []
    for ln in computed_lines:
        line_payloads.append({
            # FK column per migration 050 is sales_invoice_id (not invoice_id)
            "sales_invoice_id":      invoice_id,
            "description":           ln["description"],
            "hsn_sac":               ln["hsn_sac"],
            "quantity":              ln["quantity"],
            "unit":                  ln["unit"],
            "rate_paise":            ln["rate_paise"],
            "gst_rate_bps":          ln["gst_rate_bps"],
            "discount_paise":        ln["discount_paise"],
            "discount_percent_bps":  ln["discount_percent_bps"],
            "taxable_amount_paise":  ln["taxable_amount_paise"],
            "cgst_paise":            ln["cgst_paise"],
            "sgst_paise":            ln["sgst_paise"],
            "igst_paise":            ln["igst_paise"],
            "cess_rate_bps":         ln["cess_rate_bps"],
            "cess_specific_paise_per_unit": ln["cess_specific_paise_per_unit"],
            "cess_paise":            ln["cess_paise"],
            "line_total_paise":      ln["line_total_paise"],
            "service_catalogue_id":  ln["service_catalogue_id"],
            "income_account_id":     ln["income_account_id"],
            "is_service":            ln["is_service"],
            "sales_order_line_id":   ln["sales_order_line_id"],
            "charge_kind":           ln["charge_kind"],
            "cost_centre_id":        ln["cost_centre_id"],
        })
    # Atomicity: PostgREST exposes no multi-statement transaction here, so if
    # the line insert fails we compensate by deleting the just-created header.
    # This guarantees we never leave an orphan invoice (header with no lines).
    try:
        lines_resp = privileged_for(db).table("client_sales_invoice_lines").insert(line_payloads).execute()
    except Exception:
        privileged_for(db).table("client_sales_invoices").delete().eq("id", invoice_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
        raise
    invoice["lines"] = lines_resp.data or computed_lines
    return invoice_id


def _create_invoice_core(data: dict, current_user: dict, bulk_cache: Optional[dict] = None) -> dict:
    """Shared invoice-creation logic used by both create_invoice and the bulk
    import endpoint below — extracted verbatim (no behavior change for a
    single create: bulk_cache is always None there) so the CSV importer can
    create many invoices in ONE request instead of firing one POST per
    invoice. Raises HTTPException on failure; returns the created invoice
    dict (with lines) on success.

    bulk_cache (bulk import only — see bulk_create_invoices, which pre-fetches
    it once per request instead of once per invoice):
      "customer": this invoice's customer row (already resolved by the caller,
        scoped to BOTH firm_id and this invoice's own client_id)
      "client_rec": the selling client's row (shared across the whole batch)
      "existing_invoice_nos": mutable set of invoice_nos already taken for
        this client — checked and updated here instead of a per-invoice query,
        which also catches an intra-batch duplicate the CSV mapper missed.
    Skips the per-invoice HSN-preference/audit/timeline writes in bulk mode —
    all three are documented non-fatal, best-effort UX/audit metadata (never
    read by GST/journal/report code); bulk_create_invoices writes one summary
    audit + timeline entry for the whole batch afterward instead."""
    lines_data = data.get("lines", [])
    if not lines_data:
        raise HTTPException(status_code=422, detail="At least one line item is required")

    firm_id    = current_user.get("firm_id")
    client_id  = data["client_id"]
    invoice_no = data["invoice_no"]  # shape already validated by SalesInvoiceIn
    # ONE STATED PLACE OF SUPPLY, from either spelling of the field.
    # `SalesInvoiceIn` declares `supply_state_code` AND `place_of_supply` and
    # refuses a request whose two disagree, so the `or` here cannot silently
    # pick a side. Until SALES-31 the real branch read only the first and the
    # mock branch read both, which is a divergence a test suite structurally
    # cannot see.
    supply_state_code = (data.get("supply_state_code")
                         or data.get("place_of_supply") or "")

    customer: dict = {}
    from core.supabase_client import get_supabase
    db = get_supabase()

    client_rec, customer = _invoices_customer(data=data, bulk_cache=bulk_cache, client_id=client_id, db=db, firm_id=firm_id)
    # THE CLIENT'S OWN STATE HAS TWO SOURCES AND THIS READ ONLY ONE.
    # `_get_state_code_from_gstin` alone answers "" for an UNREGISTERED
    # client — who has no GSTIN by definition and may well have
    # `clients.state_code` recorded — and an empty supplier state makes
    # every sale intra-State whatever the customer's state is.
    # `place_of_supply.supplier_state_code` is the authority and has
    # carried the chain since it was written: the GSTIN first, because
    # CGST §25 makes its first two characters the registration's state,
    # then the recorded column.
    # WHICH OF THE CLIENT'S REGISTRATIONS ISSUES IT (POST-B-091): an invoice under an additional registration is supplied from
    # that registration's state, so the supplier's state, and with it IGST against CGST and SGST, is the registration's. None
    # chosen is the main registration and reads nothing.
    registration, client_state_code = supply_treatment._supplier_registration(db, firm_id, client_id, data, client_rec)

    if bulk_cache is not None:
        # Rule 46(b) applies to an imported number exactly as it does to a typed
        # one. DEFENCE IN DEPTH, honestly labelled: `SalesInvoiceIn`'s field
        # validator has already refused an illegal number on both routes into
        # this function today, and delegates to the same module this does. What
        # this adds is that bulk deliberately does NOT call
        # `_assert_invoice_no_available` — so without it the two paths would
        # differ in which guards they name, and the next hand-built caller of
        # `_create_invoice_core` (there is precedent: the recurring generator
        # builds its own row) would inherit the shorter list.
        invoice_numbers._assert_invoice_no_legal(invoice_no)
        if invoice_no in bulk_cache["existing_invoice_nos"]:
            raise HTTPException(status_code=409, detail=f"Invoice number '{invoice_no}' already exists for this client.")
        bulk_cache["existing_invoice_nos"].add(invoice_no)
    else:
        invoice_numbers._assert_invoice_no_available(db, firm_id, client_id, invoice_no)

    # EVERY LINE NAMES AN ITEM OF THIS CLIENT (POST-A-246). The posting paths look an item up under the firm AND the client, so
    # a line naming a sibling's item would otherwise issue, post revenue and GST, and move no stock. In a bulk import the
    # batch keeps the set it has already found, so it costs one read per distinct item and not one per invoice.
    # And a line that bills an order line bills one of this client's, with that much left unbilled (POST-A-104): asked by the same call.
    assert_items_are_the_clients(
        db, firm_id or "", client_id, lines_data,
        known=None if bulk_cache is None else bulk_cache.setdefault("owned_items", {}).setdefault(client_id, set()),
        customer_id=data.get("customer_id"))

    # RULE 46(b)'s CONSECUTIVE LIMB, SAID ONCE, AT THE MOMENT THE NUMBER IS
    # CHOSEN. A warning and not a refusal — `domain/gst/invoice_series.py`
    # records why, and the short version is that a gap has legitimate causes (a
    # series carried over mid-year, a cancelled invoice, a second series Rule
    # 46(b) expressly allows) and refusing would make the product wrong about
    # practices that are right.
    #
    # Computed BEFORE the insert, because afterwards this invoice's own number
    # is the highest in the series and there is no longer a gap to see.
    #
    # NOT in bulk mode, and that is the same call the HSN/audit/timeline writes
    # below make: it would be one query per imported row, and an import is
    # precisely the case where a gap is expected — warning on every line of a
    # CSV is noise that teaches a CA to ignore the warning that matters.
    numbering_warning = None
    if bulk_cache is None:
        numbering_warning = sales_numbering_service.gap_notice(
            db, firm_id or "", client_id, invoice_no,
            invoice_date=data.get("invoice_date"),
        )

    # Effective place of supply. THE CUSTOMER'S GSTIN IS A THIRD SOURCE, and it
    # is the best one where the state code is blank: CGST §25 makes the first
    # two characters of a GSTIN the registration's state, so a registered
    # customer always carries their own place of supply whether or not anyone
    # filled the field in. Falling straight to "" was how an invoice reached
    # issue with no place of supply at all (SALES-29) — and Rule 46(n) requires
    # it on the document.
    # FOUR SOURCES, IN THE ORDER THE STATUTE PUTS THEM, and the last is the one
    # that makes this answerable rather than merely checked:
    #
    #   1. what the CA typed on the invoice;
    #   2. the customer's recorded state;
    #   3. the customer's GSTIN — CGST §25 makes its first two characters the
    #      registration's state, so a REGISTERED customer always carries their
    #      own place of supply whether or not anybody filled the field in;
    #   4. THE CLIENT'S OWN STATE. IGST §12(2)(b)(ii) and §10(1)(ca): where the recipient is
    #      unregistered and no address is on record, the place of supply is the
    #      location of the SUPPLIER. That is the ordinary over-the-counter B2C
    #      sale, and it is a rule rather than a guess — without it, requiring a
    #      place of supply at issue would block billing an unregistered walk-in
    #      customer, which is most of a retail client's day.
    #
    # The chain is `domain/gst/place_of_supply.recipient_place_of_supply` and
    # BOTH branches call it — it used to be this expression inline, with the
    # mock branch answering the same question its own way six lines earlier.
    effective_supply_state, _pos_source = place_of_supply.recipient_place_of_supply(
        stated=supply_state_code,
        customer=customer,
        supplier_state=client_state_code,
    )

    # WHETHER THIS IS INTER-STATE IS NOT ONLY A QUESTION ABOUT STATES.
    # This was `client_state_code != effective_supply_state` with the request's
    # own flag OR-ed in front — IGST §§7 and 8, right for an ordinary domestic
    # supply and wrong for the two classes IGST §7(5) makes inter-State by
    # statute whatever the geography. A supply to an SEZ unit inside the
    # supplier's own state compared EQUAL and booked CGST + SGST; an export to
    # a buyer with no GSTIN and no state fell through `recipient_place_of_supply`
    # to the SUPPLIER's state, compared equal, and did the same.
    # `domain/gst/inter_state` asks the treatment first and the states second,
    # and carries the sentence saying which rule decided.
    _supply_treatment = supply_treatment._gst_treatment_for(data)
    inter, why = _inter_state.is_inter_state(
        gst_treatment=_supply_treatment,
        supplier_state_code=client_state_code,
        place_of_supply=effective_supply_state,
        stated=data.get("is_inter_state"),
    )
    # A State nobody recorded splits no tax (POST-A-998): refused, naming whose State to record.
    is_interstate = tax_heads_service.settled(inter, why, taxed=tax_heads_service.bears_tax(lines_data))

    # ── Multi-Currency (Phase 3): resolve + freeze the document currency ──────
    # INR / feature-off → identity (behaviour unchanged). For a foreign currency
    # this validates policy + master + rate and freezes the booking rate; the
    # line rate_paise below are then that currency's minor units.
    from domain.currency.document_currency import resolve_document_currency, identity_currency
    req_ccy = (data.get("currency") or "INR").strip().upper()
    if req_ccy == "INR":
        dc = identity_currency(data["invoice_date"])
    else:
        _firm_row = (db.table("firms").select("multi_currency_entitled").eq("id", firm_id).limit(1).execute().data or [None])[0]
        _client_mc = (db.table("clients").select("functional_currency, multi_currency_enabled").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0]
        dc = resolve_document_currency(
            db, _firm_row, _client_mc, currency=req_ccy,
            exchange_rate=data.get("exchange_rate"), rate_date=data["invoice_date"],
            rate_selected_by=current_user.get("id"))

    computed_lines, tax_as_printed = invoice_pricing._invoices_priced_lines(data=data, is_interstate=is_interstate, lines_data=lines_data)
    _ccy_cols, round_off_enabled, round_off_paise, total_cess_paise, total_cgst_paise, total_discount_paise, total_igst_paise, total_paise, total_sgst_paise, total_taxable_paise = invoice_pricing._invoices_totals_in_rupees(
        data=data, bulk_cache=bulk_cache, client_id=client_id, computed_lines=computed_lines, db=db, dc=dc, firm_id=firm_id, lines_data=lines_data)
    # Income tax collected from the buyer (POST-A-590): owed by them with the price, so it is in the total and rounded with it, and in no figure of the supply.
    tcs_columns = tcs_on_invoice.columns_for(
        data.get("tcs"), invoice={**data, "supply_state_code": effective_supply_state, "igst_paise": total_igst_paise}, customer=customer,
        taxable_paise=total_taxable_paise, payable_paise=total_paise - round_off_paise, currency=dc.currency)
    if tcs_columns["tcs_paise"]:
        total_paise, round_off_paise = invoice_pricing.with_tax_collected(total_paise - round_off_paise, tcs_columns["tcs_paise"], rounded=round_off_enabled)
        _ccy_cols["txn_total"] = total_paise

    # Snapshot credit terms onto the invoice. The customer's credit_days is the
    # DEFAULT; an explicit due_date or credit_days on the request overrides it.
    # Storing the resolved values here means later edits to the customer's
    # Credit Days never change this (or any existing) invoice.
    eff_due_date, eff_credit_days = resolve_credit_terms(
        data["invoice_date"], data.get("due_date"), data.get("credit_days"),
        customer.get("credit_days"),
    )

    # Validate posting date is not in a locked financial year (migration 020).
    # Memoized per FY within a bulk batch (bulk_cache carries the cache dict)
    # — see validate_posting_date_cached's docstring.
    period_validation_service.validate_posting_date_cached(
        firm_id or "", data["invoice_date"],
        bulk_cache.get("locked_fy_cache") if bulk_cache is not None else None,
    )
    # ...and not inside a period whose return has already been filed. The FY
    # lock above is the CA's own switch; this is the portal's. A new invoice
    # dated inside a filed GSTR-1 belongs to a return that can no longer accept
    # it (CGST §37 — corrections go in a later period's amendment tables).
    # Memoized per (client, date) within a bulk batch, which is a DIFFERENT
    # cache from the FY one above: that key is the firm's year, and a filed
    # return is a fact about one client and one month.
    from core.supabase_client import get_supabase
    period_lock_service.assert_open(
        get_supabase(), firm_id or "", data.get("client_id"), data.get("invoice_date"),
        bulk_cache.get("period_lock_cache") if bulk_cache is not None else None, outward=True)

    # WHAT THE INVOICE DECLARES HAS TO MATCH THE TAX IT CARRIES (SALES-16).
    # `supply_type` and `is_reverse_charge` were stored and never consulted, so
    # a CA could tick "Exempt" — or "Reverse charge" — and leave the lines at
    # 18%: the ledger charged the tax, and GSTR-1 declared a value-only nil
    # supply or an rchrg=Y row telling the portal the CUSTOMER owes it. See
    # domain/gst/supply_classification for the two statutes and why zero-rated
    # is deliberately not among them.
    supply_treatment._refuse_a_contradiction({**data, "cgst_paise": total_cgst_paise, "sgst_paise": total_sgst_paise, "igst_paise": total_igst_paise})

    # ── The customer's credit position (SALES-25 b, migration 414) ──────────
    #
    # ASSESSED BEFORE THE INSERT and never after: a block has to happen while
    # there is still nothing to undo. It is a COMMERCIAL term and not a
    # statutory one — it changes no figure on this invoice, its tax or its
    # journal — so it is computed here, attached to the response, and refuses
    # only where the firm asked for a refusal.
    #
    # An OPENING document is never refused whatever the switch says: it records
    # a balance the client arrived with, and refusing it would make a migration
    # impossible for the clients who most need one (ACC-14's reasoning), on the
    # very documents that push a customer past a limit somebody just typed in.
    from services import customer_credit_service as _credit
    credit_assessment = _credit.assess_invoice(
        db, firm_id, client_id, data["customer_id"], total_paise,
        customer=customer, is_opening=bool(data.get("is_opening")))
    if credit_assessment.blocks:
        raise HTTPException(status_code=422, detail=credit_assessment.message)

    invoice_payload = _invoice_row(
        data=data, current_user=current_user, _ccy_cols=_ccy_cols, client_id=client_id, dc=dc, eff_credit_days=eff_credit_days,
        eff_due_date=eff_due_date, effective_supply_state=effective_supply_state, firm_id=firm_id, invoice_no=invoice_no, is_interstate=is_interstate,
        registration=registration, round_off_enabled=round_off_enabled, round_off_paise=round_off_paise, tax_as_printed=tax_as_printed,
        total_cess_paise=total_cess_paise, total_cgst_paise=total_cgst_paise, total_discount_paise=total_discount_paise,
        total_igst_paise=total_igst_paise, total_paise=total_paise, total_sgst_paise=total_sgst_paise, total_taxable_paise=total_taxable_paise)
    invoice_payload.update(tcs_columns)

    # invoice_no is manual (CA-typed) and already duplicate-checked above;
    # the UNIQUE(firm_id, client_id, invoice_no) constraint (migration 151)
    # is still the final backstop for a genuine concurrent race — translate
    # that into the same friendly message rather than a raw 500. Unlike
    # auto-generated document numbers (services.numbering.insert_with_number),
    # retrying with a DIFFERENT number would silently override what the CA typed.
    from services.numbering import is_unique_violation
    try:
        # The header is written as the API, after the checks above, and names its firm and client in the row (the signed-in role
        # holds no write on it once the grant is taken away, POST-A-335).
        ins_resp = privileged_for(db).table("client_sales_invoices").insert(invoice_payload).execute()
        invoice = (ins_resp.data or [invoice_payload])[0]
    except HTTPException:
        raise
    except Exception as e:
        if is_unique_violation(e):
            raise HTTPException(status_code=409, detail=f"Invoice number '{invoice_no}' already exists for this client.") from e
        raise
    invoice_id = _write_the_invoices_lines(client_id=client_id, computed_lines=computed_lines, db=db, firm_id=firm_id, invoice=invoice)

    # Per-invoice HSN-preference/audit/timeline writes — skipped in bulk mode
    # (see the bulk_cache docstring above): bulk_create_invoices writes one
    # summary audit + timeline entry for the whole batch instead of firm_id/
    # client_id-identical rows repeated once per imported invoice.
    if bulk_cache is None:
        # Learn HSN/SAC choices for smart suggestions (UX only; non-fatal).
        line_memory._record_hsn_preferences(db, firm_id or "", client_id, computed_lines)

        log_event(
            firm_id, "sales_invoice", invoice_id,
            "create", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"), new_data=invoice,
        )
        timeline_service.log(
            client_id, "accounting", "Sales Invoice Created",
            f"Invoice {invoice.get('invoice_no', '')} for {rupee_whole_text(invoice.get('total_paise', 0))} created (draft)",
            "info", firm_id=firm_id or "",
            entity_type="sales_invoice", entity_id=invoice_id,
            amount_paise=invoice.get("total_paise"), actor_id=current_user.get("auth_user_id"),
        )
    # Advisory only, and never stored — see the mock branch above.
    invoice["numbering_warning"] = numbering_warning
    # ALWAYS PRESENT, even when nobody recorded a limit. A key that appears
    # only on a breach is a key a screen has to guess the meaning of, and
    # `state: "not_set"` is a different answer from "there is no problem".
    invoice["credit_limit"] = credit_assessment.as_dict()
    return invoice


def bulk_create_invoices(*, payload: _BulkInvoicesIn, current_user: dict):
    """Create many sales invoices in ONE request.

    The CSV importer used to fire one POST /api/sales-invoices/ per invoice —
    for a 100-row import that's 100 sequential network round-trips, and it
    multiplies badly when many firms import concurrently. This endpoint loops
    the exact same _create_invoice_core logic server-side, so N round-trips
    collapse to roughly 1 for the WHOLE batch: the customer/client rows and
    the set of already-used invoice numbers are pre-fetched ONCE here
    (bulk_cache) instead of once per invoice inside _create_invoice_core —
    at a few thousand rows, that per-invoice version is the difference
    between a few seconds and tens of minutes (almost certainly past any
    request timeout, and with no way to tell how much of the batch actually
    landed if it does). A bad row is reported per-item and does not abort the
    rest of the batch — matches the existing CSV-import UX (partial success
    with a per-row error list).
    """
    invoice_scope._assert_batch_scope(current_user, [r.get("client_id") if isinstance(r, dict) else None for r in payload.invoices])
    items = payload.invoices
    created: list[dict] = []
    errors: list[dict] = []
    firm_id = current_user.get("firm_id")

    # Parse/validate every row up front so the pre-fetch below only has to
    # cover rows that will actually reach _create_invoice_core.
    parsed: list[tuple[int, str, SalesInvoiceIn]] = []
    # Each rate worked back to the rate before GST by the editors' own rule, before the row is read, when the file's rates
    # include GST (POST-A-587); otherwise every row passes through as before. Read with a default, so a caller that builds
    # its own payload object and says nothing (a direct call) means before GST.
    rows, errors, notes = inclusive_price.prepare_imported_rows(
        items, rates_include_gst=getattr(payload, "rates_include_gst", False), number_key="invoice_no", label_word="Invoice")
    for i, invoice_no, raw in rows:
        try:
            parsed.append((i, invoice_no, SalesInvoiceIn(**raw)))
        except PydanticValidationError as e:
            errors.append({"index": i, "invoice_no": invoice_no, "error": validation_sentence(e, "Invalid invoice data")})

    customers_by_id: dict = {}
    clients_by_id: dict = {}
    # client_id -> set(invoice_no already taken) — scoped per client to match
    # the real UNIQUE(firm_id, client_id, invoice_no) constraint (migration
    # 151); shared/mutated across the loop below so an intra-batch duplicate
    # (two rows with the same invoice_no the CSV mapper somehow let through)
    # is caught the same way a pre-existing one is.
    existing_invoice_nos_by_client: dict = {}
    if parsed:
        from core.supabase_client import get_supabase
        db = get_supabase()
        client_ids = list({p[2].client_id for p in parsed})
        customer_ids = list({p[2].customer_id for p in parsed})
        CHUNK = 200  # stay well under any PostgREST IN-list/URL-length limit
        for i in range(0, len(customer_ids), CHUNK):
            chunk = customer_ids[i:i + CHUNK]
            # Scoped by client_id (not just firm_id) so a batch row can never
            # resolve a customer belonging to a DIFFERENT client of the same
            # firm — keyed by (client_id, customer_id), the same compound key
            # _create_invoice_core now requires for the single-invoice path.
            resp = (db.table("customers")
                    .select("id, client_id, state_code, gstin, pan, credit_days, is_active, credit_limit_paise")
                    .eq("firm_id", firm_id).in_("id", chunk).in_("client_id", client_ids).execute())
            for r in (resp.data or []):
                customers_by_id[(r["client_id"], r["id"])] = r
        for i in range(0, len(client_ids), CHUNK):
            chunk = client_ids[i:i + CHUNK]
            # BOTH columns — the bulk path places the client through the same
            # `supplier_state_code` chain the single path does, and a narrow
            # projection would make its second link a silent no-op for
            # IMPORTED invoices only. A cache that drops a column is a
            # divergence between one invoice and a hundred, which is the kind
            # of defect a suite structurally cannot see: both paths pass their
            # own tests.
            resp = db.table("clients").select("id, gstin, state_code").eq("firm_id", firm_id).in_("id", chunk).execute()
            for r in (resp.data or []):
                clients_by_id[r["id"]] = r
        for cid in client_ids:
            # deleted_at filter — same reasoning as _assert_invoice_no_available:
            # a deleted invoice's number is free to reuse, including via import.
            resp = (db.table("client_sales_invoices").select("invoice_no")
                    .eq("firm_id", firm_id).eq("client_id", cid).is_("deleted_at", "null").execute())
            existing_invoice_nos_by_client[cid] = {r["invoice_no"] for r in (resp.data or [])}

    # Locked-FY status is firm-wide and cannot change mid-request — shared and
    # mutated across the whole loop (see validate_posting_date_cached) so a
    # batch spanning 2 financial years costs 2 RPC calls, not one per invoice.
    locked_fy_cache: dict = {}
    # The client lock is the same question at a finer grain — one answer per
    # (client, date) rather than per FY, since a filed GSTR-1 closes a month.
    # An import is usually one client and a handful of dates, so this turns a
    # round trip per row into a round trip per distinct date.
    period_lock_cache: dict = {}
    # The items each client's catalogue has already been found to hold, shared across the loop (POST-A-246): a batch costs
    # one read per distinct item, not one per invoice.
    owned_items: dict = {}
    # The same for the sales ledger each item carries and the ledgers already found usable (POST-B-177).
    income_ledgers: dict = {}

    for i, invoice_no, data in parsed:
        try:
            bulk_cache = {
                "customer": customers_by_id.get((data.client_id, data.customer_id), {}),
                "client_rec": clients_by_id.get(data.client_id, {}),
                "existing_invoice_nos": existing_invoice_nos_by_client.setdefault(data.client_id, set()),
                "locked_fy_cache": locked_fy_cache,
                "period_lock_cache": period_lock_cache,
                "owned_items": owned_items,
                "income_ledgers": income_ledgers,
            }
            invoice = _create_invoice_core(data.model_dump(), current_user, bulk_cache=bulk_cache)
            created.append(invoice)
        except HTTPException as e:
            errors.append({"index": i, "invoice_no": invoice_no, "error": e.detail})
        except Exception as e:
            _logger.error("bulk_create_invoices item %d failed: %s", i, e, exc_info=True)
            errors.append({"index": i, "invoice_no": invoice_no, "error": "Unable to create this invoice. Please try again."})

    # One summary audit + timeline entry for the whole batch instead of one
    # per invoice (skipped inside _create_invoice_core for bulk_cache calls
    # — see its docstring): a bulk import's real audit-trail question is
    # "who imported N invoices and when", not N near-identical entries.
    if created:
        log_event(
            firm_id, "sales_invoice", "bulk_import", "create",
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
            new_data={"count": len(created), "invoice_nos": [c.get("invoice_no") for c in created][:100]},
        )
        by_client: dict[str, list[dict]] = {}
        for c in created:
            by_client.setdefault(c.get("client_id", ""), []).append(c)
        for cid, invs in by_client.items():
            if not cid:
                continue
            total = sum(inv.get("total_paise", 0) for inv in invs)
            timeline_service.log(
                cid, "accounting", "Sales Invoices Imported",
                f"{len(invs)} invoice(s) imported via bulk upload, totaling {rupee_whole_text(total)}.",
                "info", firm_id=firm_id or "",
                entity_type="sales_invoice", amount_paise=total,
                actor_id=current_user.get("auth_user_id"),
            )
    return {"created": created, "errors": errors, "notes": notes}
