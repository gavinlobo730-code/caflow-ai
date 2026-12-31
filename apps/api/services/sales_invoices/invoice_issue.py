"""A sales invoice issued with its ledger entry in one transaction, or cancelled with the entry reversed."""

import logging
from datetime import datetime, timezone
from typing import Optional
from fastapi import HTTPException
from domain.accounting import journal_figures
from domain.inventory import stock_effect as stock_effects
from services.audit_service import log_event
from services import gst_tds_credit_service
from services.document_header_writer import update_header
from services import issue_readiness_service
from services import note_kinds
from services.period_validation_service import period_validation_service
from services.timeline_service import timeline_service
from core.ist_clock import ist_fy_label, ist_today
from domain.money_sentence import rupee_whole_text
from services.sales_invoices import invoice_scope

_logger = logging.getLogger("caflow.sales_invoices")


def issue_preflight(*, invoice_id: str, current_user: dict):
    """Everything that would stop `POST /{invoice_id}/issue` right now, listed (POST-A-125). Reads and writes nothing.

    `{ready, blockers: [{code, message, action}]}`, the SAME list the issue route refuses from (its first entry is the refusal), so the
    editor can say what is in the way before the click and offer the action that clears it. It is a reading at one moment: a lock set a
    second later still refuses the issue. In the in-memory mode, which has no database, only the checks that need none are made."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    firm_id = current_user.get("firm_id") or ""
    from core.supabase_client import get_supabase
    db = get_supabase()
    found = db.table("client_sales_invoices").select("*").eq("id", invoice_id).eq("firm_id", firm_id).limit(1).execute().data
    if not found:
        raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
    blockers = issue_readiness_service.blockers_for_sales_invoice(db, firm_id, found[0])
    return {"ready": not blockers, "blockers": [b.as_dict() for b in blockers]}


def _post_and_mark_issued(db, current_user: dict, inv: dict, invoice_id: str):
    """Post the invoice's entry AND mark it issued, linked to the entry, in ONE database transaction (`issue_sales_invoice_atomic`,
    migration 577; POST-A-092). Returns `(the issued row, the entry id)`, or raises the refusal as an error status (POST-A-033).

    A failure anywhere in the function (the lines, a closed year, the status) undoes the entry as well, so a draft with an entry behind it is
    no longer something an issue can leave. If the Chart of Accounts is not set up this refuses and the invoice stays a draft (CGST Act §9)."""
    from services.phase2_journal_service import phase2_journal_service
    now_iso = datetime.now(timezone.utc).isoformat()
    firm_id = current_user.get("firm_id", "")
    client_id = inv.get("client_id", "")
    issued_by_one_transaction = True
    try:
        try:
            journal_id = phase2_journal_service.journal_for_sales_invoice(
                invoice=inv, firm_id=firm_id, client_id=client_id, issue_at=now_iso, created_by=current_user.get("id"))
        except journal_figures.AtomicIssueNotInstalled:
            # The API is live a few minutes before the migration that goes with it. Issue the way it was issued until it is,
            # and say so: this branch has no other reason to exist and is deleted once migration 577 has been in production.
            _logger.error("issue_invoice: migration 577 is not applied to this database; issuing %s in two statements", invoice_id)
            issued_by_one_transaction = False
            journal_id = phase2_journal_service.journal_for_sales_invoice(
                invoice=inv, firm_id=firm_id, client_id=client_id, created_by=current_user.get("id"))
    except journal_figures.InvoiceNoLongerADraft as gone:
        # Another click or session issued, cancelled or removed it between the read and the database's lock. Nothing was posted.
        raise HTTPException(
            status_code=409, detail="Cannot issue — this invoice is no longer a draft (it was issued or changed a moment ago). "
                                    "Reload the invoice to see where it stands.") from gone
    except journal_figures.InvoiceBillsMoreThanItsOrder as over:
        # The database holds what issued invoices bill against an order line (migration 650, POST-A-440): another invoice billing the
        # same line was issued between this route's check and the database's lock. Nothing was posted.
        raise HTTPException(
            status_code=409, detail="Cannot issue — another invoice billing the same sales order line was issued a moment ago, and "
                                    "together they would bill more than was ordered. Nothing was posted and this invoice remains a draft. "
                                    "Reload the order to see what is left to bill.") from over
    except journal_figures.EntryCannotBeReused as ve:
        # An entry from an earlier issue that did not finish is in the ledger and the draft no longer matches it (POST-A-092).
        # The sentence is whole, and the advice to seed the chart of accounts would be wrong here.
        raise HTTPException(status_code=409, detail=f"Cannot issue — {ve}") from ve
    except ValueError as ve:
        raise HTTPException(
            status_code=422, detail=f"Cannot issue — {ve} Invoice remains a draft; seed the Chart of Accounts and retry.") from ve
    if not journal_id:
        raise HTTPException(status_code=500, detail="Cannot issue — journal posting failed. Invoice remains a draft; retry.")

    if issued_by_one_transaction:
        # The invoice IS issued and committed by now, so a read that fails here must not end the request: the stock effect, the
        # timeline and the audit row still have to happen (a retry would be refused as already issued and never record them).
        try:
            reread = (db.table("client_sales_invoices").select("*")
                      .eq("id", invoice_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data)
        except Exception as read_error:
            _logger.error("issue_invoice: the issued row of %s could not be read back: %s", invoice_id, read_error)
            reread = None
        return (reread[0] if reread else {**inv, "status": "issued", "issued_at": now_iso, "journal_entry_id": journal_id}), journal_id
    upd = update_header(
        db, "client_sales_invoices", invoice_id,
        {"status": "issued", "issued_at": now_iso, "journal_entry_id": journal_id},
        firm_id=current_user.get("firm_id"), client_id=inv.get("client_id"), actor=current_user,
        before={"status": inv.get("status"), "issued_at": inv.get("issued_at"), "journal_entry_id": inv.get("journal_entry_id")})
    return (upd.data[0] if upd.data else {**inv, "status": "issued", "journal_entry_id": journal_id}), journal_id


def issue_invoice(*, invoice_id: str, current_user: dict):
    """
    Transition invoice from draft → issued.
    ATOMIC (POST-A-092, migration 577): the posted journal entry and the invoice's
    move to 'issued' (with the link to that entry) are ONE database transaction. A
    posting failure (e.g. missing Chart of Accounts) leaves the invoice a re-tryable
    DRAFT with nothing posted; a failure after the posting undoes the posting too —
    never an issued-but-unposted state and never a posted-but-still-draft one.
    CGST Act §31: Invoice must be issued before GST reporting. §9: GST on supply.
    """
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    try:

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = db.table("client_sales_invoices").select("*").eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        inv = resp.data[0]
        # POST-A-125: everything that can stand between this draft and its issue is asked in ONE place, in the order this route has
        # always refused in (status, the firm's locked year, a filed return, the number's two rules, the place of supply, whether the
        # draft adds up to its own lines, the chart of accounts), and the first blocker is the refusal. `GET /{id}/issue-preflight`
        # answers the same list to a screen BEFORE the click. The reasoning for each check is in `services/issue_readiness_service`.
        # POST-A-335: the stored figures are what the journal posts, and a draft is a row a member's own token can still change.
        blockers = issue_readiness_service.blockers_for_sales_invoice(db, current_user.get("firm_id") or "", inv, first_only=True)
        if blockers:
            issue_readiness_service.refuse(blockers[0])
        updated_inv, journal_id = _post_and_mark_issued(db, current_user, inv, invoice_id)

        log_event(
            current_user.get("firm_id", ""), "sales_invoice", invoice_id,
            "status_change", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "issued", "journal_entry_id": journal_id},
        )

        # Record timeline event for issued invoice
        timeline_service.log_timeline_event(
            client_id=updated_inv.get("client_id", ""),
            firm_id=current_user.get("firm_id", ""),
            financial_year=ist_fy_label(updated_inv.get("invoice_date")),
            category="accounting",
            event_type="invoice_posted",
            title=f"Sales Invoice {updated_inv.get('invoice_no', '')} posted",
            description=f"Invoice for {rupee_whole_text(updated_inv.get('total_paise', 0))} issued.",
            severity="success",
            entity_type="sales_invoice",
            entity_id=invoice_id,
            amount_paise=updated_inv.get("total_paise"),
            actor_id=current_user.get("auth_user_id"),
            actor_name=current_user.get("email"),
        )

        # Inventory: stock-out + COGS journal for any goods lines linked to a
        # stock-tracked catalogue item. Runs AFTER the invoice is committed
        # issued above — a failure here (e.g. Inventory/COGS control accounts
        # not set up yet) must never affect an already-issued invoice.
        # apply_sale_to_inventory itself never raises; this try/except is
        # belt-and-suspenders.
        # What it did comes back and rides on the response (POST-A-092): an invoice whose stock effect was not
        # all recorded is issued all the same, and the CA is told on the same screen that issued it.
        from services.inventory_service import apply_sale_to_inventory
        stock = stock_effects.guarded(
            "sales_invoice", updated_inv.get("invoice_no"),
            lambda: apply_sale_to_inventory(
                db, firm_id=current_user.get("firm_id", ""), client_id=updated_inv.get("client_id", ""),
                # journal_entries.created_by FK references users(id), not the
                # auth_user_id (JWT sub / auth.users.id) — see
                # phase2_journal_service.reverse_entry's created_by a few
                # lines above, which already gets this right.
                invoice=updated_inv, created_by=current_user.get("id"),
            ),
            lambda e: _logger.error("issue_invoice: inventory posting failed for %s: %s", invoice_id, e, exc_info=True),
        )

        updated_inv["journal_entry_id"] = journal_id
        stock_effects.attach(updated_inv, stock)
        return updated_inv
    except HTTPException:
        raise
    except Exception as e:
        # journal_for_sales_invoice now re-raises unexpected errors (Batch 1) — log
        # the full traceback so an operator can diagnose, while the CA sees a safe
        # generic message and the invoice remains a re-tryable draft (nothing posted).
        _logger.error("issue_invoice: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


def _release_billed_time(db, firm_id: str, invoice_id: str, client_id) -> Optional[int]:
    """Unmark the time a cancelled invoice had billed, and answer how many entries (None when it could not be done). The cancellation is
    already committed when this runs and stands whatever happens here; a failure is logged and reported, never raised."""
    try:
        from services.time_billing_service import release_for_invoice
        return release_for_invoice(db, firm_id, invoice_id)
    except Exception as e:  # noqa: BLE001 - reported here; the cancellation stands
        from core.observability import capture_soft_failure
        _logger.error("cancel_invoice: the time billed by %s could not be released: %s", invoice_id, e, exc_info=True)
        capture_soft_failure(e, operation="sales_invoice.cancel.release_time", firm_id=firm_id, client_id=client_id)
        return None


def cancel_invoice(*, invoice_id: str, current_user: dict):
    """Cancel a sales invoice. Requires accounting.approve (Partner only)."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    try:

        from core.supabase_client import get_supabase
        from services.phase2_journal_service import phase2_journal_service
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        resp = (db.table("client_sales_invoices")
                .select("status, journal_entry_id, invoice_no, client_id, paid_paise, credited_paise, debit_note_paise")
                .eq("id", invoice_id).eq("firm_id", firm_id).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        inv = resp.data[0]
        status = inv.get("status")
        if status == "cancelled":
            raise HTTPException(status_code=422, detail="Invoice already cancelled")
        if status == "draft":
            raise HTTPException(status_code=422, detail="Draft invoices are deleted, not cancelled.")
        gst_tds_credit_service.refuse_if_a_customer_deducted(db, firm_id or "", inv.get("client_id"), invoice_id)
        # Accounting guard (prevent cancellation where the rules require): never cancel
        # an invoice that carries settlements — the receipt/credit-note/debit-note
        # journals would be stranded (a debit note's allocation would orphan too).
        # Reverse those or issue a credit/debit note instead (CGST Act §34).
        if (int(inv.get("paid_paise") or 0) > 0 or int(inv.get("credited_paise") or 0) > 0
                or int(inv.get("debit_note_paise") or 0) > 0):
            raise HTTPException(
                status_code=409,
                detail=("This invoice has receipts, credit notes or debit notes applied and cannot be cancelled. "
                        "Reverse the receipt(s) or issue a credit/debit note instead."),
            )
        note_kinds.refuse_if_an_issued_note_names_it(db, invoice_id, is_bill=False, firm_id=firm_id or "", client_id=inv.get("client_id") or "")

        # A cancellation reversal is a NEW posting dated today — it must fall in an
        # open financial year.
        reversal_date = ist_today().isoformat()
        period_validation_service.validate_posting_date(firm_id or "", reversal_date)

        # Locate the invoice's posted issue-journal and reverse it THROUGH the kernel
        # (append-only; the original entry is never modified). Idempotent: if a prior
        # attempt already posted the reversal, skip straight to the status flip.
        jrnl_id = inv.get("journal_entry_id")
        if not jrnl_id:
            # entry_type filter matters: without it, ANY posted journal whose
            # reference matched the invoice number could be picked — e.g. a
            # purchase journal from a vendor bill numbered the same — and this
            # cancellation would reverse the WRONG document's journal. The
            # purchase-bill cancel path already filtered entry_type; this was
            # the one asymmetric lookup.
            jr = (db.table("journal_entries").select("id")
                  .eq("firm_id", firm_id).eq("client_id", inv.get("client_id"))
                  .eq("reference_no", inv.get("invoice_no")).eq("entry_type", "Sales").eq("is_posted", True)
                  .limit(1).execute().data)
            jrnl_id = jr[0]["id"] if jr else None
        if not jrnl_id:
            raise HTTPException(status_code=422, detail="No posted journal found for this invoice to reverse.")
        already = (db.table("journal_entries").select("id")
                   .eq("firm_id", firm_id).eq("reversal_of", jrnl_id).limit(1).execute().data)
        if not already:
            phase2_journal_service.reverse_entry(
                db, firm_id, jrnl_id, reversal_date,
                narration=f"Cancellation of invoice {inv.get('invoice_no') or invoice_id}",
                created_by=current_user.get("id"),
            )

        # No cancelled_at: client_sales_invoices has never had that column, and
        # PostgREST rejects the WHOLE update over one unknown name — so this
        # statement failed every time, AFTER the reversal above had already
        # posted. That left the worst possible state: the reversal on the books
        # and the invoice still showing live, and unrecoverable by retrying,
        # because the `already` check above then skips straight back to this
        # same failing update. The status flip is the fact, updated_at carries
        # the time, and audit_log records who and when.
        upd = update_header(
            db, "client_sales_invoices", invoice_id, {"status": "cancelled"},
            firm_id=firm_id, client_id=inv.get("client_id"), actor=current_user,
            before={"status": status})

        updated = upd.data[0] if upd.data else {}

        # Inventory: undo the stock-out + COGS journal apply_sale_to_inventory
        # posted at issue time, for any goods lines on this invoice. Runs
        # AFTER cancellation is committed — never blocks it.
        try:
            from services.inventory_service import reverse_sale_stock
            reverse_sale_stock(
                db, firm_id=firm_id or "", client_id=inv.get("client_id", ""), invoice_id=invoice_id,
                # journal_entries.created_by FK references users(id), not auth_user_id.
                invoice_no=inv.get("invoice_no", ""), created_by=current_user.get("id"),
            )
        except Exception as e:
            _logger.error("cancel_invoice: inventory reversal failed for %s: %s", invoice_id, e, exc_info=True)

        # Time billed by this invoice is unbilled again (POST-B-194): a cancelled invoice bills nothing, so the entries it
        # carried are released and offered for the next invoice. An invoice that billed no time releases nothing. After
        # the cancellation is committed and never blocking it; a release that fails is reported, because entries left
        # marked against a cancelled invoice would never be billed.
        time_released = _release_billed_time(db, firm_id or "", invoice_id, inv.get("client_id"))

        log_event(
            firm_id or "", "sales_invoice", invoice_id,
            "cancel", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "cancelled", "reversed_journal": jrnl_id, "time_entries_released": time_released},
        )
        return updated
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("cancel_invoice: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e
