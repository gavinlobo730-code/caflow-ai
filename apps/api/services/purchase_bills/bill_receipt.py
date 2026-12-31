"""A purchase bill received with its ledger entry, or cancelled with the entry reversed."""

import logging
from datetime import datetime, timezone
from fastapi import HTTPException
from domain.inventory import stock_effect as stock_effects
from core.observability import capture_soft_failure
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from services.audit_service import log_event
from services.document_header_writer import update_header
from domain.accounting import draft_integrity
from services import draft_integrity_service, note_kinds
from services import gst_tds_service, isd_service
from services import landed_cost_service
from services.period_validation_service import period_validation_service
from services import period_lock_service
from services.timeline_service import timeline_service
from core.ist_clock import ist_fy_label, ist_today
from domain.money_sentence import rupee_whole_text
from services.purchase_bills import bill_dates, bill_scope, bill_tds

_logger = logging.getLogger("caflow.purchase_bills")


def receive_purchase_bill(*, bill_id: str, current_user: dict):
    """
    Transition purchase bill draft → received.
    Auto-creates journal entry via Phase2JournalService.
    IT Act §194C/194I/194J: Journal records TDS payable.
    """
    bill_scope._assert_bill_scope(current_user, bill_id)
    try:
        from services.phase2_journal_service import phase2_journal_service

        from core.supabase_client import get_supabase
        db = get_supabase()
        # Tenant isolation (OOS-5): firm-scope the guard read and the write so a
        # foreign-firm bill id cannot be read or mutated under service-role.
        resp = db.table("purchase_bills").select("*").eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        bill = resp.data[0]
        draft_integrity_service.assert_a_draft(bill, not_a_draft="Only draft bills can be received")
        # FY-lock: receiving posts a dated journal — block if the year was locked
        # after the draft was created (deferred-posting gap).
        if bill.get("bill_date"):
            period_validation_service.validate_posting_date(current_user.get("firm_id") or "", bill["bill_date"])
            # ...and the PORTAL's lock, re-checked HERE and not only at create.
            # Receiving is what posts the journal, and it posts with the BILL's
            # date: a draft entered in March and received in June is credit
            # taken in a GSTR-3B filed in April. Checking only at create is
            # checking at the moment nothing was posted.
            period_lock_service.assert_open(
                db, current_user.get("firm_id") or "", bill.get("client_id"),
                bill["bill_date"], only_in_gstr3b=True, and_say=bill_dates._IT_CAN_BE_BOOKED_LATER)

        # POST-A-335: the stored figures are what the journal posts, and a draft is a row a member's own token can still change,
        # so the draft is asked whether it adds up to its own lines (and is not flagged as carried over) before anything is posted.
        draft_integrity_service.assert_draft_adds_up(db, draft_integrity.PURCHASE_BILL, bill)
        waits = landed_cost_service.why_the_receipt_waits(db, firm_id=current_user.get("firm_id") or "", client_id=str(bill.get("client_id") or ""), bill_id=bill_id)
        if waits:
            raise HTTPException(status_code=422, detail=waits)
        now_iso = datetime.now(timezone.utc).isoformat()
        update_header(
            db, "purchase_bills", bill_id, {"status": "received", "received_at": now_iso},
            firm_id=current_user.get("firm_id"), client_id=bill.get("client_id"), actor=current_user,
            before={"status": bill.get("status"), "received_at": bill.get("received_at")})
        # The journal is posted from the row the figures were CHECKED on, with the two columns this write changed, and not from the row
        # the status UPDATE returned: a member's own token can change a draft's header between the check and the write, and the
        # returned row would carry that (the other five issue routes post from the row they checked, as this one now does).
        updated_bill = {**bill, "status": "received", "received_at": now_iso}

        # task #103: the bill above is already flipped to "received" — if the
        # journal fails to post (journal_for_purchase_bill now re-raises
        # unexpected errors instead of swallowing them; a falsy id is also
        # treated as failure), roll the status back so the bill stays a
        # re-tryable draft instead of getting stuck "received" with no GL
        # entry behind it (mirrors credit_notes.py's issue_credit_note rollback).
        try:
            journal_id = phase2_journal_service.journal_for_purchase_bill(
                bill=updated_bill,
                firm_id=current_user.get("firm_id", ""),
                client_id=updated_bill.get("client_id", ""),
                created_by=current_user.get("id"),
            )
            if not journal_id:
                raise RuntimeError("purchase-bill journal posting returned no id")
        except Exception as jerr:
            update_header(
                db, "purchase_bills", bill_id, {"status": "draft", "received_at": None},
                firm_id=current_user.get("firm_id"), client_id=bill.get("client_id"), actor=current_user,
                before={"status": "received", "received_at": now_iso},
                reason="the bill's journal could not be posted")
            # A deliberate business-rule rejection (e.g. period_validation_service's
            # locked-FY check inside the journal kernel) carries a real, actionable
            # status+message the CA needs — collapsing it into "Please try again" is
            # actively misleading, since retrying identical input will never succeed.
            # Only a genuinely unexpected failure gets the safe generic message.
            if isinstance(jerr, HTTPException):
                # A refusal (below 500) is said to the CA in its own words and is not a fault (POST-A-671).
                _logger.log(logging.WARNING if jerr.status_code < 500 else logging.ERROR,
                            "receive_purchase_bill: journal posting failed (HTTP %s); receipt rolled back: %s",
                            jerr.status_code, jerr.detail)
                raise
            log_door_failure(_logger, jerr, "receive_purchase_bill: journal posting failed; receipt rolled back")
            capture_soft_failure(jerr, operation="receive_purchase_bill")
            raise HTTPException(status_code=document_failure_status(jerr), detail=document_failure_detail(jerr, action="receive the purchase bill")) from jerr

        # Persist the journal link so cancellation can reverse it directly.
        update_header(
            db, "purchase_bills", bill_id, {"journal_entry_id": journal_id},
            firm_id=current_user.get("firm_id"), client_id=bill.get("client_id"), actor=current_user,
            before={"journal_entry_id": bill.get("journal_entry_id")})

        # The TDS register follows the CREDIT, which is what receiving the bill
        # is: s.194C(3) and its neighbours all say deduct at credit to the
        # payee's account or at payment, whichever is EARLIER, and a draft
        # credits nothing. Without this the deduction sat on the bill and never
        # reached the register, so there was no challan to pay by the 7th and
        # nothing to assemble 26Q from.
        _tds_sync = bill_tds._sync_tds_register(db, current_user.get("firm_id", ""), updated_bill)

        log_event(
            current_user.get("firm_id", ""), "purchase_bill", bill_id,
            "status_change", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "received", "journal_entry_id": journal_id},
        )
        # Record timeline event for received/posted bill
        timeline_service.log_timeline_event(
            client_id=updated_bill.get("client_id", ""),
            firm_id=current_user.get("firm_id", ""),
            financial_year=ist_fy_label(updated_bill.get("bill_date")),
            category="accounting",
            event_type="bill_posted",
            title=f"Purchase Bill {updated_bill.get('bill_no', bill_id)} posted",
            description=f"Vendor bill for {rupee_whole_text(updated_bill.get('total_paise', 0))} received.",
            severity="success",
            entity_type="purchase_bill",
            entity_id=bill_id,
            amount_paise=updated_bill.get("total_paise"),
            actor_id=current_user.get("auth_user_id"),
            actor_name=current_user.get("email"),
        )

        # Inventory: stock-in + moving-average recompute for any goods lines
        # linked to a stock-tracked catalogue item, plus a reclassification
        # journal entry moving that value from the expense account it landed
        # on into Inventory. Runs AFTER the bill is committed received — a
        # failure here must never affect an already-received bill.
        # apply_purchase_to_inventory itself never raises; this try/except is
        # belt-and-suspenders.
        # What it did comes back and rides on the response (POST-A-092).
        from services.inventory_service import apply_purchase_to_inventory
        stock = stock_effects.guarded(
            "purchase_bill", updated_bill.get("bill_no"),
            lambda: apply_purchase_to_inventory(
                db, firm_id=current_user.get("firm_id", ""), client_id=updated_bill.get("client_id", ""),
                # journal_entries.created_by FK references users(id), not auth_user_id.
                bill=updated_bill, created_by=current_user.get("id"),
            ),
            lambda e: _logger.error("receive_purchase_bill: inventory posting failed for %s: %s", bill_id, e, exc_info=True),
        )

        updated_bill["journal_entry_id"] = journal_id
        stock_effects.attach(updated_bill, stock)
        # The register's own account of what it wrote, and what it could not
        # establish. Carried on the receive response because THIS is the moment
        # the deduction becomes real — the credit under s.194C(3)/s.195 — and
        # the moment a CA can still act on a missing declaration or a missing
        # Form 15CA without unwinding anything.
        return {**updated_bill, "tds_register": _tds_sync}
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "receive_purchase_bill")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="receive the purchase bill")) from e


def cancel_purchase_bill(*, bill_id: str, current_user: dict):
    """Cancel a purchase bill. Requires accounting.approve (Partner only)."""
    bill_scope._assert_bill_scope(current_user, bill_id)
    try:

        from core.supabase_client import get_supabase
        from services.phase2_journal_service import phase2_journal_service, purchase_bill_journal_ref
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        # Tenant isolation (OOS-5): firm-scope the guard read and the write so a
        # foreign-firm bill id cannot be read or mutated under service-role.
        resp = (db.table("purchase_bills")
                .select("status, journal_entry_id, bill_no, our_reference, client_id, paid_paise, debited_paise, credit_note_paise")
                .eq("id", bill_id).eq("firm_id", firm_id).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        bill = resp.data[0]
        status = bill.get("status")
        if status == "cancelled":
            raise HTTPException(status_code=422, detail="Bill already cancelled")
        if status == "draft":
            raise HTTPException(status_code=422, detail="Draft bills are deleted, not cancelled.")
        # Accounting guard: never cancel a bill that has payments or debit/credit
        # notes applied — those journals (and, for a debit/credit note, its
        # allocation) would be stranded. Reverse/withdraw those first.
        gst_tds_service.refuse_if_gst_was_deducted(db, firm_id or "", bill.get("client_id"), bill_id)
        if (int(bill.get("paid_paise") or 0) > 0 or int(bill.get("debited_paise") or 0) > 0
                or int(bill.get("credit_note_paise") or 0) > 0):
            raise HTTPException(status_code=409, detail="This bill has payments, debit notes or credit notes applied and cannot be cancelled. Reverse those first.")
        note_kinds.refuse_if_an_issued_note_names_it(db, bill_id, is_bill=True, firm_id=firm_id or "", client_id=bill.get("client_id") or "")
        # task #102: this used to block on ANY purchase_payments row, live or
        # reversed — reverse_purchase_payment (services/reversal_service)
        # never deletes the row (audit trail), so a bill with only reversed
        # payments could never be cancelled even after every payment on it
        # was correctly undone. Filtered in Python (not .eq("is_reversed",
        # False)) so a row lacking the key — impossible on the real NOT NULL
        # DEFAULT false column, but common in older test doubles — is
        # correctly treated as live, not excluded.
        pay = (db.table("purchase_payments").select("id, is_reversed")
               .eq("firm_id", firm_id).eq("purchase_bill_id", bill_id).execute().data or [])
        if any(not p.get("is_reversed") for p in pay):
            raise HTTPException(status_code=409, detail="This bill has payments allocated and cannot be cancelled. Reverse the payment(s) first.")
        isd_service.refuse_if_isd_credit_went_out(db, firm_id or "", bill.get("client_id"), "bill", bill_id)

        # A cancellation reversal is a NEW posting dated today — open FY required.
        reversal_date = ist_today().isoformat()
        period_validation_service.validate_posting_date(firm_id or "", reversal_date)

        # Locate the bill's posted receive-journal and reverse it THROUGH the kernel
        # (append-only; original untouched). Idempotent on retry.
        jrnl_id = bill.get("journal_entry_id")
        if not jrnl_id:
            # New bills post under the system-unique PB-{id} reference
            # (phase2_journal_service.purchase_bill_journal_ref); bills
            # received before that fix posted under the vendor's bill_no —
            # try both so legacy bills stay cancellable.
            for ref in (purchase_bill_journal_ref(bill_id), bill.get("bill_no")):
                if not ref:
                    continue
                jr = (db.table("journal_entries").select("id")
                      .eq("firm_id", firm_id).eq("client_id", bill.get("client_id"))
                      .eq("reference_no", ref).eq("entry_type", "Purchase").eq("is_posted", True)
                      .limit(1).execute().data)
                if jr:
                    jrnl_id = jr[0]["id"]
                    break
        if not jrnl_id:
            raise HTTPException(status_code=422, detail="No posted journal found for this bill to reverse.")
        already = (db.table("journal_entries").select("id")
                   .eq("firm_id", firm_id).eq("reversal_of", jrnl_id).limit(1).execute().data)
        if not already:
            phase2_journal_service.reverse_entry(
                db, firm_id, jrnl_id, reversal_date,
                narration=f"Cancellation of purchase bill {bill.get('bill_no') or bill_id}",
                created_by=current_user.get("id"),
            )

        upd = update_header(
            db, "purchase_bills", bill_id,
            {"status": "cancelled", "cancelled_at": datetime.now(timezone.utc).isoformat()},
            firm_id=firm_id, client_id=bill.get("client_id"), actor=current_user,
            before={"status": status})
        updated = upd.data[0] if upd.data else {}

        # The credit is undone, so the deduction never happened. Leaving the
        # register row would file 26Q on tax the books no longer say was
        # withheld — and would leave a challan to pay for a bill that does not
        # exist.
        bill_tds._sync_tds_register(db, firm_id or "", {**bill, "id": bill_id,
                                               "status": "cancelled"})

        # Inventory: undo the stock-in + Inventory-reclass journal
        # apply_purchase_to_inventory posted at receive time, for any goods
        # lines on this bill. Runs AFTER cancellation is committed — never
        # blocks it.
        try:
            from services.inventory_service import reverse_purchase_stock
            reverse_purchase_stock(
                db, firm_id=firm_id or "", client_id=bill.get("client_id", ""), bill_id=bill_id,
                bill_reference=bill.get("bill_no") or bill.get("our_reference") or bill_id,
                # journal_entries.created_by FK references users(id), not auth_user_id.
                created_by=current_user.get("id"),
            )
        except Exception as e:
            _logger.error("cancel_purchase_bill: inventory reversal failed for %s: %s", bill_id, e, exc_info=True)

        log_event(
            firm_id or "", "purchase_bill", bill_id,
            "cancel", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "cancelled", "reversed_journal": jrnl_id},
        )
        return updated
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "cancel_purchase_bill")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="cancel the purchase bill")) from e
