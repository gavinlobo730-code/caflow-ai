"""A purchase bill changed or deleted: a draft in full, a received one in its soft fields only."""

import logging
from datetime import datetime, timezone
from fastapi import HTTPException
from domain.purchases import supplier_date
from domain.gst.uqc import recorded as unit_recorded
from models.clearable import patch_dict
from models.invoices import PurchaseBillUpdateIn
from core.db_provider import privileged_for
from core.exceptions import document_failure_detail, document_failure_status, unexpected_failure, log_door_failure
from services.audit_service import log_document_edit, log_event
from services import draft_document_lines
from services import document_registration
from services.line_item_ownership import ItemOwner
from domain.gst import place_of_supply as _pos
from services.purchase_bills import bill_dates, bill_figures, bill_scope, bill_tds

_logger = logging.getLogger("caflow.purchase_bills")


# Human-readable phrasing for statuses that block deletion.
_BILL_DELETE_BLOCKED = {
    "received":         "a received",
    "partially_paid":   "a partially-paid",
    "paid":             "a paid",
    "cancelled":        "a cancelled",
}


def delete_purchase_bill(*, bill_id: str, current_user: dict):
    """Hard-delete a DRAFT purchase bill. Mirrors services/sales_invoices's
    delete_invoice exactly.

    Only drafts may be deleted. Received / partially-paid / paid / cancelled
    bills are protected — they have a posted journal (and, for received
    bills, possible ITC/inventory effects) and must never be removed. A
    draft never appears in any accounting report or ITC computation, so
    removing it has zero effect on the Trial Balance / P&L / Balance Sheet.
    The row is genuinely removed (not soft-deleted): the create/delete
    audit_log events already capture the full document and a status summary
    respectively, independent of whether the row itself still exists.
    """
    bill_scope._assert_bill_scope(current_user, bill_id)
    try:

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = (
            db.table("purchase_bills").select("*")
            .eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).is_("deleted_at", None).limit(1).execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        bill = resp.data[0]
        st = bill.get("status")
        if st != "draft":
            raise HTTPException(
                status_code=422,
                detail=f"Cannot delete {_BILL_DELETE_BLOCKED.get(st, st)} bill — only drafts can be deleted",
            )

        # Hard delete — draft-only, so purchase_bill_lines cascades automatically
        # (FK ON DELETE CASCADE) and nothing else can reference a still-draft
        # bill (debit notes / purchase credit notes / payments only attach to
        # received bills). The audit_log 'delete' event below (and the 'create'
        # event's full snapshot, logged when the bill was made) survive
        # independently — audit_log.entity_id is a bare text column, not an FK.
        privileged_for(db).table("purchase_bills").delete().eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).eq("client_id", bill.get("client_id")).execute()

        log_event(
            current_user.get("firm_id", ""), "purchase_bill", bill_id,
            "delete", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            old_data={
                "bill_no":     bill.get("bill_no"),
                "status":      st,
                "total_paise": bill.get("total_paise"),
            },
        )
        return {"id": bill_id, "deleted": True}
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "delete_purchase_bill")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="delete the purchase bill")) from e


# Once a bill is received, only these fields may still change — mirrors the
# same rule on sales invoices (services/sales_invoices/invoice_edits.py:_SOFT_UPDATE_FIELDS).
# line_units is handled separately, always allowed regardless of status.
# The last three are the Form 15CA / 15CB references, and they are here for the
# same reason the shipping bill is on a sales invoice: they come into existence
# AFTER the document. Form 15CB's UDIN is generated when the CA signs the
# certificate; Form 15CA's acknowledgement number only exists once the
# declaration has been filed on the income-tax portal; the remittance itself
# follows the bill. None of the three is a particular of the supplier's
# invoice — they are this client's own compliance references for the payment —
# so CGST s.34 is untouched.
_SOFT_BILL_UPDATE_FIELDS = {"notes", "due_date", "credit_days", "our_reference",
                            "document_url", "form_15ca_ack_no",
                            "form_15ca_filed_on", "form_15cb_udin"}


def _refuse_a_reverse_charge_change_that_leaves_the_total_behind(data: dict, row: dict) -> None:
    """What a bill owes its supplier depends on the reverse-charge flag (CGST s.9(3)/(4): the supplier charged no tax, so the total is
    the taxable value alone), and the total is worked out from the lines. A draft edited to change the flag WITHOUT its lines would
    keep the old total under the new flag, and the issue-time check (`domain/accounting/draft_integrity`) would refuse it with advice
    to save again; say so here, where the cause is."""
    if "lines" not in data and data.get("is_reverse_charge") is not None \
            and bool(data["is_reverse_charge"]) != bool(row.get("is_reverse_charge")):
        raise HTTPException(
            status_code=422,
            detail=("Changing reverse charge changes what the supplier is owed, so send the bill's lines with it and the "
                    "totals are worked out again."))


def _reject_an_edit_the_bill_cannot_take(status: str, data: dict, row: dict, *, db=None, firm_id: str = "") -> None:
    """The refusals an edit of an existing bill can meet before it is applied, as one call (the route sits at the lint ratchet's
    statement baseline): a received bill's locked fields, a draft's reverse-charge change without its lines, and (with the database in
    hand) the registration a draft is moved to (`_registration_on_a_draft_bill_edit`, POST-B-091)."""
    if status != "draft":
        _reject_locked_bill_fields(data)
    else:
        _refuse_a_reverse_charge_change_that_leaves_the_total_behind(data, row)
        if "lines" not in data and "printed" in data:
            raise HTTPException(status_code=422, detail="The tax and the total as printed are checked against the bill's lines, so send the lines with them.")
        if "lines" not in data and ("rent_month_from" in data or "rent_month_count" in data):
            raise HTTPException(status_code=422, detail=(
                "Changing the months a bill's rent is for changes its TDS (s.194-I is tested on each month's rent), so send the bill's "
                "lines with it and the TDS is worked out again."))
        if "lines" not in data and ("tds_exchange_rate" in data or "tds_exchange_rate_date" in data
                                    or (data.get("bill_date") and str(row.get("tds_exchange_rate_date") or "")[:10] > data["bill_date"])):
            raise HTTPException(status_code=422, detail=(
                "Changing the exchange rate the TDS is worked at changes the TDS, so send the bill's lines with it and it is worked out again."))
        bill_dates._supplier_day_after_the_edit(data, row)
        if "lines" not in data:
            bill_dates._late_credit_after_the_edit(db, firm_id, row, data, row)
    _registration_on_a_draft_bill_edit(db, firm_id, row, data)


def _registration_on_a_draft_bill_edit(db, firm_id: str, row: dict, data: dict) -> None:
    """The registration a draft bill is received under, on an edit (POST-B-091). Asked only when the edit names one, or moves the
    date of a draft under an additional one. A received bill never reaches here with one: it is refused as locked content.

    Another registration is another state the bill is received in, so whether it is inter-State changes, and with it the tax on every
    line: the lines must come with the change, and inter-State is worked out again from the supplier's state and the new one, by the
    rule the create path uses (`_resolve_vendor_and_interstate`)."""
    sent = "registration_gstin" in data
    if not sent and not ((data.get("bill_date") or "supplier_invoice_date" in data) and row.get("registration_gstin")):
        return
    chosen = data.get("registration_gstin") if sent else row.get("registration_gstin")
    reg = document_registration.choose(db, firm_id, row["client_id"], chosen, on=str(supplier_date.document_day({**row, **data})), receiving=True)
    if not sent:
        return
    if reg.stored == (row.get("registration_gstin") or None):
        data.pop("registration_gstin")
        return
    if "lines" not in data:
        raise HTTPException(
            status_code=422,
            detail=("Choosing another registration changes the state the bill is received in, and with it the tax on every line, "
                    "so send the lines with it and the tax is worked out again."))
    data["registration_gstin"] = reg.stored
    vendor = (db.table("vendors").select("state_code, gstin").eq("id", row.get("vendor_id")).eq("firm_id", firm_id)
              .eq("client_id", row.get("client_id")).limit(1).execute().data or [{}])[0]
    vendor_state = vendor.get("state_code") or bill_figures._get_state_code_from_gstin(vendor.get("gstin")) or ""
    recipient = reg.state_code
    if recipient is None:
        client = (db.table("clients").select("gstin, state_code").eq("id", row.get("client_id")).eq("firm_id", firm_id)
                  .limit(1).execute().data or [{}])[0]
        recipient = _pos.supplier_state_code(client) or ""
    data["is_interstate"] = bool(vendor_state and recipient and vendor_state != recipient)


def _reject_locked_bill_fields(data: dict) -> None:
    """bill_no/bill_date/lines/is_inter_state are locked once a bill is
    received — a correction to any of those needs a Debit Note instead of a
    silent edit (CGST Act §34, same principle as the sales-invoice side)."""
    locked = sorted(set(data.keys()) - _SOFT_BILL_UPDATE_FIELDS)
    if locked:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Cannot change {', '.join(locked)} on a received bill — only "
                "our reference, notes, payment terms, due date and the attached "
                "invoice can still be edited. Issue a Debit Note to correct "
                "anything else (CGST Act §34)."
            ),
        )


def update_purchase_bill(*, bill_id: str, data: PurchaseBillUpdateIn, current_user: dict):
    """Update a purchase bill. DRAFT: full edit. RECEIVED/PARTIALLY_PAID/
    PAID: only our_reference, notes, due_date and line_units may change —
    see _reject_locked_bill_fields. CANCELLED: cannot be updated at all."""
    bill_scope._assert_bill_scope(current_user, bill_id)
    try:
        # Our reference or a note SENT AS NULL is cleared (POST-A-399); every other null still reads as "not sent": the due date and the credit days, and the bill
        # number, the attached copy of the supplier's invoice and the Form 15CA / 15CB references, which are the evidence of the bill.
        data = patch_dict(data)
        # The request model field is is_inter_state; the DB column is
        # is_interstate — same mapping services/sales_invoices/invoice_edits.py's update_invoice
        # applies (without it, sending this field 400s: no such column).
        if "is_inter_state" in data:
            data["is_interstate"] = data.pop("is_inter_state")
        # Always allowed regardless of status — unit alone never touches
        # rate/quantity/amount/GST.
        line_units = data.pop("line_units", None)
        line_untaxed_kinds = data.pop("line_untaxed_kinds", None)

        from core.supabase_client import get_supabase
        db = get_supabase()
        # Tenant isolation (OOS-5): firm-scope the guard read and the write so a
        # foreign-firm bill id cannot be read or mutated under service-role.
        # select("*") — a "lines" edit needs vendor_id/is_interstate/currency
        # columns off this same row, not just status/bill_date.
        resp = db.table("purchase_bills").select("*").eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        bill_row = resp.data[0]
        status = bill_row["status"]
        if status == "cancelled":
            raise HTTPException(status_code=422, detail="Cancelled bills cannot be updated")
        _reject_an_edit_the_bill_cannot_take(status, data, bill_row, db=db, firm_id=current_user.get("firm_id") or "")
        firm_id = current_user.get("firm_id") or ""
        existing_date = bill_row.get("bill_date")
        _client_id = bill_row.get("client_id")
        bill_dates._assert_the_edited_days_are_open(db, firm_id, bill_row, data)

        # Keep due_date and credit_days in sync whichever one was edited
        # directly (credit_days -> due_date, or due_date -> credit_days), so
        # the derived "Terms" label never goes stale relative to the actual
        # due date. Mirrors services/sales_invoices's identical update-time sync.
        bill_dates._keep_the_terms_in_step(data, bill_row)

        # Per-line unit correction — safe on any non-cancelled status since
        # unit never affects rate/quantity/amount/GST.
        # (`bill_id` was read under the firm above, and a line is confined to it.) Each unit that changed is recorded with the one it
        # replaced (POST-A-424): a unit-only save used to leave nothing at all.
        draft_document_lines.set_line_units(db, "purchase_bill", bill_id, current_user.get("firm_id") or "", line_units, edited_by=current_user)
        # Why a 0% line bears no GST (POST-A-059): allowed at any status for the same reason, and recorded the same way.
        draft_document_lines.set_line_untaxed_kinds(db, bill_id, current_user.get("firm_id") or "", line_untaxed_kinds, edited_by=current_user)

        if "lines" in data:
            # Draft-only (guarded above via _reject_locked_bill_fields — "lines"
            # isn't in _SOFT_BILL_UPDATE_FIELDS, so this branch is unreachable
            # for a non-draft bill). Recompute GST + TDS with the exact same
            # engine create uses (_compute_bill_lines_and_totals) so an edited
            # draft can never diverge from a freshly-created one.
            lines_data = data.pop("lines")
            if not lines_data:
                raise HTTPException(status_code=422, detail="At least one line item is required")
            v_resp = (db.table("vendors").select("*")
                      .eq("id", bill_row.get("vendor_id")).eq("firm_id", firm_id)
                      .eq("client_id", bill_row.get("client_id")).limit(1).execute())
            if not v_resp.data:
                raise HTTPException(status_code=404, detail="Vendor not found")
            vendor = v_resp.data[0]
            is_interstate = data.get("is_interstate", bill_row.get("is_interstate", False))
            from domain.currency.document_currency import document_currency_from_row
            dc = document_currency_from_row(db, bill_row)
            computed = bill_figures._compute_bill_lines_and_totals(
                lines_data, is_interstate, vendor, data.get("bill_date") or existing_date,
                firm_id, dc, db=db, exclude_bill_id=bill_id,
                # The flag the bill will HAVE after this edit, not the one it had: a draft edited to reverse charge and saved with
                # its lines was totalled as if the supplier still charged the tax (POST-A-335, found by the issue-time check).
                is_reverse_charge=bool(data.get("is_reverse_charge", bill_row.get("is_reverse_charge"))),
                owner=ItemOwner(db, firm_id or "", bill_row.get("client_id") or ""),
                **bill_tds._own_month_of_a_late_rent_bill({**bill_row, **data}, vendor, bill_tds._rent_months_after_the_edit(data, bill_row)), **bill_tds._tds_rate_after_the_edit(data, bill_row),
                printed=data.pop("printed", None),
            )
            bill_dates._what_the_new_lines_may_claim_and_bill(db, firm_id, bill_row, data, computed)
            line_payloads = [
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
                    "service_catalogue_id":  ln.get("service_catalogue_id"),
                    "itc_eligible":          ln.get("itc_eligible", True),
                    "blocked_credit_reason": ln.get("blocked_credit_reason"),
                    "untaxed_kind":          ln.get("untaxed_kind"),
                    "purchase_order_line_id": ln.get("purchase_order_line_id"),
                    "cost_centre_id": ln.get("cost_centre_id"),
                }
                for ln in computed["computed_lines"]
            ]
            # One transaction, header locked first, refused if the bill was issued meanwhile (POST-A-332).
            draft_document_lines.replace_draft_lines(db, "purchase_bill", bill_id, firm_id, line_payloads, edited_by=current_user)
            data.update({
                "taxable_amount_paise": computed["taxable_amount_paise"],
                "cgst_paise":            computed["cgst_paise"],
                "sgst_paise":            computed["sgst_paise"],
                "igst_paise":            computed["igst_paise"],
                "cess_paise":            computed["cess_paise"],
                "total_paise":           computed["total_paise"],
                "total_gst_paise":       computed["total_gst_paise"],
                "ineligible_itc_cgst_paise": computed["ineligible_itc_cgst_paise"],
                "ineligible_itc_sgst_paise": computed["ineligible_itc_sgst_paise"],
                "ineligible_itc_igst_paise": computed["ineligible_itc_igst_paise"],
                "ineligible_itc_cess_paise": computed["ineligible_itc_cess_paise"],
                "tds_paise":             computed["tds_paise"],
                "tds_rate_bps":          computed["tds_rate_bps"],
                "tds_section":           computed["tds_section"],
                "tds_surcharge_paise":   computed["tds_surcharge_paise"],
                "tds_cess_paise":        computed["tds_cess_paise"],
                "tds_nature_of_income":  computed["tds_nature_of_income"],
                "tds_basis":             computed["tds_basis"],
                "tds_advance_adjusted_paise": computed["tds_advance_adjusted_paise"],
                "tds_certificate_no": computed["tds_certificate_no"],
                **{k: computed[k] for k in bill_figures._COMPUTED_COLUMNS},
                "net_payable_paise":     computed["net_payable_paise"],
                "txn_taxable":           computed["txn_taxable"],
                "txn_total_gst":         computed["txn_total_gst"],
                "txn_total":             computed["txn_total"],
                "txn_net_payable":       computed["txn_net_payable"],
            })

        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        upd = (privileged_for(db).table("purchase_bills").update(data)
               .eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).eq("client_id", _client_id).execute())
        updated = upd.data[0] if upd.data else data
        # WHAT THE EDIT REPLACED IS RECORDED (POST-A-424), as the invoice's is: by the application whatever the database captures, and
        # not for an UPDATE that matched no row.
        log_document_edit(
            current_user.get("firm_id", ""), "purchase_bill", bill_id, bill_row, data,
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), updated=updated, matched=bool(upd.data),
        )
        return updated
    except HTTPException:
        raise
    except Exception as e:
        raise unexpected_failure(document_failure_detail(e, action="save the purchase bill"), e, logger=_logger, where="update_purchase_bill", status=document_failure_status(e)) from e
