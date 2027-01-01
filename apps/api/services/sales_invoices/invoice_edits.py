"""A sales invoice changed or deleted: a draft in full, an issued one in its soft fields only."""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional
from fastapi import HTTPException
from models.clearable import draft_only_clears, patch_dict, put_back_on_a_draft, without
from models.invoices import SalesInvoiceUpdateIn
from domain.gst import discount as gst_discount
from domain.gst.uqc import recorded as unit_recorded
from domain.accounting import journal_figures, journal_source as JS
from domain.gst import compensation_cess, printed_figures
from core.db_provider import privileged_for
from services.audit_service import log_document_edit, log_event
from services import draft_document_lines
from services import named_row_ownership
from services import document_registration
from services import tax_heads_service
from services import income_ledger
from domain.gst import place_of_supply
from domain.gst import inter_state as _inter_state
from services.period_validation_service import period_validation_service
from services import period_lock_service
from core.exceptions import unexpected_failure
from services.line_item_ownership import assert_items_are_the_clients
from services.sales_invoices import credit_terms, invoice_numbers, invoice_pricing, invoice_scope, line_memory, supply_treatment, tcs_on_invoice

_logger = logging.getLogger("caflow.sales_invoices")


# Once an invoice is issued, only these fields may still change — none of
# them affect amount or tax, so a correction doesn't need a Credit Note.
# (line_units is handled separately below; it's popped out of `data` before
# this set is checked, since it's always allowed regardless of status.)
# Editable after issue. The first four are commercial, not statutory.
#
# The shipping-bill three are here for a reason worth stating: CUSTOMS ISSUES
# THE SHIPPING BILL AFTER THE INVOICE, often days later when the goods actually
# ship. Locked with the rest of the Rule 46 content, there would be no moment
# at which a CA could ever record them and GSTR-1 Table 6A would carry three
# empty strings for a new reason. None of the three is a Rule 46 particular of
# the tax invoice — they are customs's reference for the consignment — so
# recording one changes nothing about what was supplied, to whom, or the tax on
# it, and CGST s.34 is untouched.
_SOFT_UPDATE_FIELDS = {"reference_no", "notes", "due_date", "credit_days",
                       "shipping_bill_no", "shipping_bill_date", "port_code"}


def _reject_locked_invoice_fields(data: dict) -> None:
    """Everything outside _SOFT_UPDATE_FIELDS is CGST Rule 46 tax-invoice
    content (invoice_no, dates, customer, line qty/rate/HSN/GST,
    is_interstate) — CGST Act §34 requires a Credit Note to correct any of
    that once issued, never a silent edit."""
    locked = sorted(set(data.keys()) - _SOFT_UPDATE_FIELDS)
    if locked:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Cannot change {', '.join(locked)} on an issued invoice — only "
                "reference/PO number, notes and due date can still be edited. "
                "Issue a Credit Note to correct anything else (CGST Act §34)."
            ),
        )


def _reject_an_edit_the_invoice_cannot_take(status: str, data: dict, *, db=None, firm_id: str = "", inv: Optional[dict] = None) -> None:
    """The refusals an edit of an existing invoice can meet before it is applied, as one call (the route sits at the lint
    ratchet's statement baseline): an issued invoice's locked fields, a draft's document discount sent without its lines, and (with
    the stored invoice in hand) the registration a draft is moved to (`_registration_on_a_draft_edit`, POST-B-091).

    A document discount is spread across the lines and the tax is charged on what is left (CGST s.15(3)(a)), so it is worked out
    from the lines. Written to the header alone it would show a discount that reduced no tax, and `domain/accounting/draft_integrity`
    would refuse the draft at issue with advice (save it again) that does nothing; refuse it here, where the cause is."""
    if status != "draft":
        _reject_locked_invoice_fields(data)
    elif "lines" not in data and ("discount_paise" in data or "discount_percent_bps" in data):
        raise HTTPException(
            status_code=422,
            detail=("A document discount is spread over the invoice's lines and the tax is charged on what is left, so send the "
                    "lines with it and the totals are worked out again."))
    if inv is not None:
        _registration_on_a_draft_edit(db, firm_id, inv, data)
        named_row_ownership.attachments_are_the_clients(db, firm_id, inv.get("client_id") or "", data.get("attachments"))


def _what_the_edit_sent(model: SalesInvoiceUpdateIn) -> tuple[dict, dict, Optional[dict]]:
    """What an invoice edit writes, what only a draft may take away, and the per-line units, read off the request once.

    A reference or a note SENT AS NULL is cleared (POST-A-399); every other null (the due date and the credit days included) still reads as
    "not sent". What only a DRAFT may take away (its place of supply) is held aside until the stored invoice is read: on an issued invoice
    it is frozen and a null for it reads "not sent", as it always did.
    """
    draft_clears = draft_only_clears(model)
    data = without(patch_dict(model), draft_clears)
    # The request model field is is_inter_state; the DB column is is_interstate.
    # Map it so the flag (the form's IGST checkbox) both drives the GST recompute
    # below and persists correctly — without this the column write would 400.
    if "is_inter_state" in data:
        data["is_interstate"] = data.pop("is_inter_state")
    # Always allowed regardless of status — unit alone never touches
    # rate/quantity/amount/GST, unlike a full `lines` replace.
    return data, draft_clears, data.pop("line_units", None)


def _registration_on_a_draft_edit(db, firm_id: str, inv: dict, data: dict) -> None:
    """The registration a draft is issued under, on an edit (POST-B-091). Asked only when the edit names a registration, or moves the
    date of a draft under an additional one (which may not have been in force on the new day). An issued invoice never reaches here
    with one: `_reject_an_edit_the_invoice_cannot_take` refuses it as Rule 46 content.

    Another registration is another state the invoice is supplied from, so the tax on every line changes with it: the lines must come
    with the change (as a document discount must), and whether the supply is inter-State is worked out again from the new state and
    the place of supply, by the rule the create path uses."""
    sent = "registration_gstin" in data
    if not sent and not (data.get("invoice_date") and inv.get("registration_gstin")):
        return
    chosen = data.get("registration_gstin") if sent else inv.get("registration_gstin")
    reg = document_registration.choose(db, firm_id, inv["client_id"], chosen, on=data.get("invoice_date") or inv.get("invoice_date"))
    if not sent:
        return
    if reg.stored == (inv.get("registration_gstin") or None):
        data.pop("registration_gstin")
        return
    if "lines" not in data:
        raise HTTPException(
            status_code=422,
            detail=("Choosing another registration changes the state the invoice is supplied from, and with it the tax on every "
                    "line, so send the lines with it and the tax is worked out again."))
    data["registration_gstin"] = reg.stored
    supplier = reg.state_code
    if supplier is None:
        client = (db.table("clients").select("gstin, state_code").eq("id", inv["client_id"]).eq("firm_id", firm_id)
                  .limit(1).execute().data or [{}])[0]
        supplier = place_of_supply.supplier_state_code(client) or ""
    merged = {**inv, **data}
    inter, why = _inter_state.is_inter_state(
        gst_treatment=supply_treatment._gst_treatment_for(merged), supplier_state_code=supplier,
        place_of_supply=merged.get("supply_state_code") or "", stated=data.get("is_interstate"))
    data["is_interstate"] = tax_heads_service.settled(inter, why, taxed=tax_heads_service.bears_tax(data["lines"] or []))


def _reprice_the_edited_lines(*, invoice_id: str, data: dict, current_user: dict, db: Any, tcs_asked: Any) -> None:
    """The lines as edited, each priced and taxed again, and the header's figures that follow from them written onto the edit."""
    # Fetch current invoice for the is_interstate flag. An edit may change
    # it (the IGST checkbox) — honour the new value, else keep the stored
    # one. The GST math (_compute_line_gst) itself is unchanged.
    inv_resp = db.table("client_sales_invoices").select("*").eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
    inv = inv_resp.data[0]
    # The order lines the edited lines bill are checked against what every OTHER invoice bills (POST-A-104): this draft's own
    # lines are the ones being replaced.
    assert_items_are_the_clients(db, current_user.get("firm_id") or "", inv.get("client_id") or "", data["lines"],
                                 customer_id=data.get("customer_id") or inv.get("customer_id"), exclude_invoice_id=invoice_id)
    is_interstate = data.get("is_interstate", inv.get("is_interstate", False))
    # task #103: currency/exchange_rate can never change on edit (no such
    # fields on SalesInvoiceUpdateIn) — reconstruct the FROZEN DocumentCurrency
    # from the already-stored row (never re-resolve/re-validate a new rate).
    from domain.currency.document_currency import document_currency_from_row
    dc = document_currency_from_row(db, inv)

    computed_lines = []

    # §15(3)(a), identically to the create path and through the same
    # module — two implementations of a value-of-supply rule is how an
    # edited invoice comes to disagree with the one that was issued.
    # A document discount ABSENT from the patch keeps the stored one:
    # a PATCH that only re-sends the lines is not a request to drop the
    # footer discount the customer was shown.
    _doc_pct = (data.get("discount_percent_bps")
                if "discount_percent_bps" in data else None)
    _doc_amt = (data.get("discount_paise") if "discount_paise" in data
                else (None if _doc_pct is not None
                      else int(inv.get("discount_paise") or 0) or None))
    _gross = [int(Decimal(str(l.get("quantity", 1))) * int(l.get("rate_paise", 0)))
              for l in data["lines"]]
    try:
        _discounts = gst_discount.apply_to_lines(
            [{"gross_paise": g,
              "discount_percent_bps": l.get("discount_percent_bps"),
              "discount_paise": l.get("discount_paise")}
             for g, l in zip(_gross, data["lines"], strict=False)],
            document_percent_bps=_doc_pct,
            document_amount_paise=_doc_amt,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    for ln, _d in zip(data["lines"], _discounts, strict=False):
        qty          = ln.get("quantity", 1)
        rate_paise   = int(ln.get("rate_paise", 0))
        gst_rate_percent = float(ln.get("gst_rate_percent", 0) or ln.get("gst_rate_bps", 0) / 100)
        gst_rate_bps = int(round(gst_rate_percent * 100))
        line_discount = int(_d["discount_paise"])
        taxable      = int(_d["taxable_paise"])
        cgst, sgst, igst = invoice_pricing._compute_line_gst(taxable, gst_rate_bps, is_interstate)
        # Compensation cess, through the same module the create path
        # uses. Two implementations of a levy is how an edited invoice
        # comes to disagree with the one that was issued.
        _cess = compensation_cess.line_cess(
            taxable_paise=taxable,
            quantity=qty,
            cess_rate_bps=int(ln.get("cess_rate_bps") or 0),
            cess_specific_paise_per_unit=int(ln.get("cess_specific_paise_per_unit") or 0),
        )
        cess = _cess.cess_paise

        computed_lines.append({
            # FK column per migration 050 is sales_invoice_id (not invoice_id)
            "sales_invoice_id":     invoice_id,
            "description":          ln.get("description", ""),
            "hsn_sac":              ln.get("hsn_sac", ""),
            "quantity":             qty,
            # A line given no unit stores none (POST-B-208), as in create_invoice.
            "unit":                 unit_recorded(ln.get("unit")),
            "rate_paise":           rate_paise,
            "gst_rate_bps":         gst_rate_bps,
            "discount_paise":       line_discount,
            "discount_percent_bps": _d.get("discount_percent_bps"),
            "taxable_amount_paise": taxable,
            "cgst_paise":           cgst,
            "sgst_paise":           sgst,
            "igst_paise":           igst,
            "cess_rate_bps":        int(ln.get("cess_rate_bps") or 0),
            "cess_specific_paise_per_unit": int(ln.get("cess_specific_paise_per_unit") or 0),
            "cess_paise":           cess,
            "line_total_paise":     taxable + cgst + sgst + igst + cess,
            # Pure traceability (migration 184) — see InvoiceLineIn.service_catalogue_id.
            # Must be carried through here too: this is a delete-then-
            # reinsert, so any line the frontend re-sends without it
            # would silently drop the link on save, wrongly making an
            # in-use preset look deletable again.
            "service_catalogue_id": ln.get("service_catalogue_id"),
            # Carried through the delete-then-reinsert for the service_catalogue_id reason above: a line re-sent without it
            # would silently stop billing its order line (POST-A-104).
            "sales_order_line_id": ln.get("sales_order_line_id"),
            "charge_kind": ln.get("charge_kind"),
            "cost_centre_id": ln.get("cost_centre_id"),
        })

    # An invoice issued elsewhere keeps the tax it was issued with while its lines still come to it (POST-B-175).
    data["tax_as_printed"] = printed_figures.on_an_invoice(computed_lines, inv if inv.get("tax_as_printed") else None, may_differ=True)
    total_taxable, total_cgst, total_sgst, total_igst, total_cess = printed_figures.added_up(computed_lines)
    total_discount = sum(ln["discount_paise"] for ln in computed_lines)
    # The income tax collected from the buyer is on what these lines come to (POST-A-590). Asked BEFORE the lines are replaced, because it can refuse.
    edited = {k: v for k, v in data.items() if k != "lines"}
    data.update(tcs_on_invoice.after_an_edit(
        db, current_user.get("firm_id") or "", tcs_asked, stored=inv, sent={**edited, "igst_paise": total_igst}, taxable_paise=total_taxable,
        payable_paise=total_taxable + total_cgst + total_sgst + total_igst + total_cess))
    # Replace the lines in ONE transaction that locks the header first and refuses if the invoice was issued meanwhile
    # (POST-A-332): a delete and then an insert, two requests, left an issued invoice with no lines.
    income_ledger.put_on(db, current_user.get("firm_id") or "", inv.get("client_id") or "", computed_lines, data["lines"])
    draft_document_lines.replace_draft_lines(
        db, "sales_invoice", invoice_id, current_user.get("firm_id") or "", computed_lines, edited_by=current_user)

    # Learn HSN/SAC choices (incl. overrides) for smart suggestions.
    line_memory._record_hsn_preferences(
        db, current_user.get("firm_id", ""), inv.get("client_id", ""), computed_lines
    )

    # Update aggregate totals in invoice
    data.pop("lines")
    # task #103: the per-line totals above are in the document's TXN currency
    # minor units (same as _create_invoice_core's pre-conversion sums) — they
    # must be converted to base (INR) paise via dc.to_base before being written
    # to the base *_paise columns, exactly like create does (and like
    # update_purchase_bill already does via _compute_bill_lines_and_totals).
    # Previously this wrote the raw txn-currency sums straight into the base
    # columns (a $1,000 line at rate 83.5 wrote ₹1,000, not ₹83,500 — a ~83x
    # understatement) and never refreshed txn_taxable/txn_total_gst/txn_total,
    # leaving them stale from creation.
    txn_taxable, txn_total_gst = total_taxable, total_cgst + total_sgst + total_igst
    txn_total      = txn_taxable + txn_total_gst + total_cess
    base_taxable   = dc.to_base(total_taxable)
    base_cgst      = dc.to_base(total_cgst)
    base_sgst      = dc.to_base(total_sgst)
    base_igst      = dc.to_base(total_igst)
    base_cess      = dc.to_base(total_cess)
    base_total_gst = base_cgst + base_sgst + base_igst
    # Cess is in the payable total and NOT in total_gst_paise — the
    # three s.9 heads are what Table 6 sets off, and s.11(2)'s proviso
    # ring-fences cess credit out of that ladder.
    base_total     = base_taxable + base_total_gst + base_cess
    # Invoice-level round-off (nearest ₹1), mirroring the create path:
    # opt-in per invoice (migration 247) and INR only. Honour a toggle in
    # this request, else keep whatever the invoice already had — without
    # this, re-saving an un-rounded invoice would silently re-round it.
    round_off_on_edit = bool(
        data.get("round_off_enabled", inv.get("round_off_enabled", False))
    )
    # The income tax collected is in the payable total and in no figure of the supply; it is nil on an invoice in a foreign currency.
    payable, round_off_edit = invoice_pricing.with_tax_collected(base_total, data["tcs_paise"], rounded=round_off_on_edit and dc.currency == "INR")
    # The footer line the customer was shown. Summed from the lines, so
    # the header can never disagree with the figures the tax was charged
    # on — and converted to base like every other money column, because
    # a discount on a USD invoice is USD.
    data["discount_paise"] = dc.to_base(total_discount)
    if _doc_pct is not None:
        data["discount_percent_bps"] = _doc_pct
    data["taxable_amount_paise"] = base_taxable
    data["cgst_paise"]           = base_cgst
    data["sgst_paise"]           = base_sgst
    data["igst_paise"]           = base_igst
    data["cess_paise"]           = base_cess
    data["total_gst_paise"]      = base_total_gst
    data["round_off_paise"]      = round_off_edit
    data["total_paise"]          = payable
    data["txn_taxable"]          = txn_taxable
    data["txn_total_gst"]        = txn_total_gst
    data["txn_total"]            = txn_total + data["tcs_paise"] + round_off_edit


def update_invoice(*, invoice_id: str, data: SalesInvoiceUpdateIn, current_user: dict):
    """Update an invoice. DRAFT: full edit, recomputes GST if lines change.
    ISSUED/PARTIALLY_PAID/PAID: only reference_no, notes, due_date/
    credit_days and per-line unit (line_units) may change — see
    _reject_locked_invoice_fields. CANCELLED: cannot be updated at all."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    try:
        data, draft_clears, line_units = _what_the_edit_sent(data)

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id") or ""

        # Check current status
        # The whole row, once: the guards below read three columns off it and the edit record (POST-A-424) keeps what each column held
        # before the write replaced it.
        resp = db.table("client_sales_invoices").select("*").eq("id", invoice_id).eq("firm_id", firm_id).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        status = resp.data[0]["status"]
        if status == "cancelled":
            raise HTTPException(status_code=422, detail="Cancelled invoices cannot be updated")
        put_back_on_a_draft(data, draft_clears, status)
        _reject_an_edit_the_invoice_cannot_take(status, data, db=db, firm_id=firm_id, inv=resp.data[0])
        tcs_asked = data.pop("tcs", tcs_on_invoice.NOT_SENT)
        if "invoice_no" in data:
            invoice_numbers._assert_invoice_no_available(
                db, firm_id, resp.data[0]["client_id"], data["invoice_no"], exclude_id=invoice_id,
            )
        # FY-lock: block editing an invoice dated in a locked year, and block moving
        # it INTO a locked year. (Create already validates; edits were the gap.)
        existing_date = resp.data[0].get("invoice_date")
        for _posting_date in (existing_date, data.get("invoice_date")):
            if _posting_date:
                period_validation_service.validate_posting_date(firm_id, _posting_date)
        # Both dates again, against filed returns. Moving an invoice INTO a
        # filed period changes that period's numbers as surely as editing one
        # already there, which is why the new date is checked too.
        _client_id = resp.data[0].get("client_id")
        # A DRAFT CANNOT BE RE-POINTED AT A SIBLING CLIENT'S CUSTOMER (POST-A-338): create reads the customer under the client
        # and this door wrote `customer_id` wholesale.
        named_row_ownership.customer_is_the_clients(db, firm_id, _client_id, data.get("customer_id"))
        period_lock_service.assert_open(db, firm_id, _client_id, existing_date, outward=True)
        if data.get("invoice_date"):
            period_lock_service.assert_open(db, firm_id, _client_id, data["invoice_date"], outward=True)

        # Keep due_date and credit_days in sync whichever one was edited directly
        # (credit_days -> due_date, or due_date -> credit_days), so the derived
        # "Terms" label never goes stale relative to the actual due date. Snapshot
        # stays on the invoice only.
        if data.get("credit_days") is not None or data.get("due_date"):
            base_date = data.get("invoice_date")
            if not base_date:
                d2 = (db.table("client_sales_invoices").select("invoice_date")
                      .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute())
                base_date = d2.data[0].get("invoice_date") if d2.data else None
            credit_terms._apply_credit_days_due_date(data, base_date)
            credit_terms._apply_due_date_credit_days(data, base_date)

        # If lines are provided, recompute GST
        if "lines" in data:
            _reprice_the_edited_lines(invoice_id=invoice_id, data=data, current_user=current_user, db=db, tcs_asked=tcs_asked)

        elif "round_off_enabled" in data or tcs_on_invoice.an_edit_moves_it(tcs_asked, draft=status == "draft", stored=resp.data[0], sent=data):
            # Rounding toggled on a draft without touching the lines, or the
            # income tax collected on it moved. The tax
            # heads don't move (CGST Act §15 — round-off never changes the value
            # of supply or the tax on it), but the payable total does, so it must
            # be recomputed from the stored components or it would go stale.
            inv_resp = (db.table("client_sales_invoices").select("*")
                        .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id"))
                        .limit(1).execute())
            inv = inv_resp.data[0]
            base_total = (
                int(inv.get("taxable_amount_paise") or 0)
                + int(inv.get("cgst_paise") or 0)
                + int(inv.get("sgst_paise") or 0)
                + int(inv.get("igst_paise") or 0)
                # Compensation cess is part of what the customer owes, so it is
                # part of the figure being rounded. Omitting it here would drop
                # the cess out of total_paise the moment a CA toggled rounding
                # on a cess invoice, without touching a single line.
                + int(inv.get("cess_paise") or 0)
            )
            is_inr = (inv.get("txn_currency") or "INR") == "INR"
            data.update(tcs_on_invoice.after_an_edit(
                db, firm_id, tcs_asked, stored=inv, sent=data, taxable_paise=int(inv.get("taxable_amount_paise") or 0), payable_paise=base_total))
            data["total_paise"], data["round_off_paise"] = invoice_pricing.with_tax_collected(
                base_total, data["tcs_paise"], rounded=bool(data.get("round_off_enabled", inv.get("round_off_enabled"))) and is_inr)
            if is_inr:
                # INR: txn mirrors base byte-for-byte. Foreign currency is never
                # rupee-rounded, so its txn_total is left exactly as stored.
                data["txn_total"] = data["total_paise"]

        # Per-line unit correction — independent of the full lines-replace
        # block above (draft-only), safe on any non-cancelled status since
        # unit never affects rate/quantity/amount/GST.
        # (`invoice_id` was read under the firm and the client above, and a line is confined to it.) Each unit that changed is recorded
        # with the one it replaced (POST-A-424): a unit-only save used to leave nothing at all.
        draft_document_lines.set_line_units(
            db, "sales_invoice", invoice_id, current_user.get("firm_id") or "", line_units, edited_by=current_user)

        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        # THE SAME CHECK AS CREATE, ON WHAT THE INVOICE WILL HOLD (SALES-16).
        # An edit can reach the conflict from either side — reclassify a taxable
        # invoice as exempt, or put taxed lines on one already exempt — so the
        # merged values are what is tested, not the request alone.
        # Read the stored row EXPLICITLY. `inv` above is bound only inside two
        # conditional branches — a lines-replace and a round-off toggle — so
        # referring to it here raises NameError on every other edit, which the
        # handler's broad `except` would then report as a generic failure.
        _cur = (db.table("client_sales_invoices")
                .select("supply_type, invoice_type, is_reverse_charge, cgst_paise, sgst_paise, igst_paise, ecommerce_supply, ecommerce_gstin")
                .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id"))
                .limit(1).execute().data or [{}])[0]
        supply_treatment._refuse_a_contradiction({**_cur, **data})

        upd_resp = (privileged_for(db).table("client_sales_invoices").update(data)
                    .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).eq("client_id", _client_id).execute())
        updated = upd_resp.data[0] if upd_resp.data else data
        # WHAT THE EDIT REPLACED IS RECORDED (POST-A-424), by the application whatever the database captures: this route used to log
        # only the row AFTER the change, with no old value. An UPDATE that matched no row records nothing.
        log_document_edit(
            current_user.get("firm_id", ""), "sales_invoice", invoice_id, resp.data[0], data,
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), updated=updated, matched=bool(upd_resp.data),
        )
        return updated
    except HTTPException:
        raise
    except Exception as e:
        # Full exception + traceback go to server logs only; client sees a generic message.
        raise unexpected_failure("Unable to complete invoice operation. Please try again.", e, logger=_logger, where="update_invoice failed") from e


# Human-readable phrasing for statuses that block deletion.
_DELETE_BLOCKED = {
    "issued":         "an issued",
    "partially_paid": "a partially-paid",
    "paid":           "a paid",
    "cancelled":      "a cancelled",
}


def delete_invoice(*, invoice_id: str, current_user: dict):
    """Hard-delete a DRAFT sales invoice.

    Only drafts may be deleted. Issued / partially-paid / paid / cancelled
    invoices are protected — they are legal records (CGST Act §31) with a posted
    journal and must never be removed. A draft never appears in any accounting
    report, so removing it has zero effect on the Trial Balance / P&L / Balance
    Sheet. The row is genuinely removed (not soft-deleted): the create/delete
    audit_log events already capture the full document and a status summary
    respectively, independent of whether the row itself still exists.
    """
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    try:

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = (
            db.table("client_sales_invoices").select("*")
            .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).is_("deleted_at", None).limit(1).execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        inv = resp.data[0]
        st = inv.get("status")
        if st != "draft":
            raise HTTPException(
                status_code=422,
                detail=f"Cannot delete {_DELETE_BLOCKED.get(st, st)} invoice — only drafts can be deleted",
            )

        # A draft whose first issue posted its entry and then failed to mark the invoice issued has a LIVE entry behind it. Deleting the
        # draft would leave that entry with nothing behind it, and the next draft to take the same number on another date would post a
        # second live entry beside it: the sale counted twice in the ledger, the output tax and the customer's balance. The entry has to
        # be reversed first (a Partner's step, in the ledger), and a ledger that cannot be asked refuses as the issue does.
        from services.phase2_journal_service import phase2_journal_service
        try:
            left_behind = phase2_journal_service.live_entry_of_source(
                db, firm_id=current_user.get("firm_id"), client_id=inv.get("client_id"), source_type=JS.SALES_INVOICE,
                source_id=invoice_id, entry_type="Sales")
        except journal_figures.EntryCannotBeReused as refusal:
            raise HTTPException(status_code=409, detail=str(refusal)) from refusal
        if left_behind:
            raise HTTPException(status_code=409, detail=journal_figures.kept_by_delete(
                what=f"invoice {inv.get('invoice_no')}", number=str(left_behind.get("reference_no") or ""),
                date=str(left_behind.get("entry_date") or "")))

        # Hard delete — draft-only, so client_sales_invoice_lines cascades
        # automatically (FK ON DELETE CASCADE); nothing else can reference a
        # still-draft invoice (credit notes / debit notes / payments / e-way
        # bills only attach to issued invoices). The audit_log 'delete' event
        # below (and the 'create' event's full snapshot) survive
        # independently — audit_log.entity_id is a bare text column, not an FK.
        privileged_for(db).table("client_sales_invoices").delete().eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).eq("client_id", inv.get("client_id")).execute()

        log_event(
            current_user.get("firm_id", ""), "sales_invoice", invoice_id,
            "delete", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            old_data={
                "invoice_no":  inv.get("invoice_no"),
                "status":      st,
                "total_paise": inv.get("total_paise"),
            },
        )
        return {"id": invoice_id, "deleted": True}
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("delete_invoice: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e
