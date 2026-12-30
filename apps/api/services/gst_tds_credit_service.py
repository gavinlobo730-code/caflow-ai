"""GST that somebody else took out of what a client is paid (POST-B-102): tax a customer deducted (CGST Act section 51) and tax a marketplace collected (section 52).

It is money the client has: section 51(5) and section 52(7) credit it to the client's electronic CASH ledger, once the client accepts it on the portal ("TDS and TCS Credit Received"). It is
no input tax credit and is in no box of GSTR-3B's Table 4. In the books the customer owes less by it and a ledger of its own holds it, until it pays tax or is refunded.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Optional

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import ist_fy_label, ist_today
from core.observability import capture_posting_failure
from domain.accounting import control_accounts as CA
from domain.day_text import day_text
from domain.gst import gst_tds as rule, registrations as reg
from domain.money_sentence import rupee_text
from services import client_gst_registration_service as registrations, period_lock_service
from services.gst_tds_service import refused
from services.numbering import is_unique_violation, next_sequence
from services.period_validation_service import period_validation_service
from services.phase2_journal_service import phase2_journal_service

TDS, TCS = "tds", "tcs"
WHO = {TDS: "deducted by", TCS: "collected by"}


def _receiver(db, firm_id: str, client_id: str, gstin: Optional[str]) -> reg.Registration:
    registration = registrations.resolve(db, firm_id, client_id, gstin)
    if registration.registration_type not in reg.FILES_GSTR1_AND_3B | {reg.COMPOSITION}:
        raise refused(f"{registration.gstin} makes no sales, so nobody deducts tax from what it is paid. Choose the registration that made the sale.")
    return registration


def _invoice(db, firm_id: str, client_id: str, customer_id: str, invoice_id: Optional[str]) -> Optional[dict]:
    if not invoice_id:
        return None
    found = (db.table("client_sales_invoices").select("id, invoice_no, invoice_date, outstanding_paise, txn_currency, status").eq("id", invoice_id).eq("firm_id", firm_id).eq("client_id", client_id)
             .eq("customer_id", customer_id).is_("deleted_at", "null").limit(1).execute().data or [])
    if not found or found[0].get("status") in ("draft", "cancelled"):
        raise refused("Invoice not found", 404)
    return found[0]


def _under_the_next_number(server, firm_id: str, client_id: str, on: str, put: Callable[[str], dict]) -> dict:
    """The row `put` writes, under the next number of its year. Two people recording at one moment read the same next number, and the second takes the one after it."""
    lead = f"GTC/{ist_fy_label(on)[2:]}/"
    for last in (False, False, False, False, True):
        try:
            return put(f"{lead}{next_sequence(server, 'gst_tds_credits', lead, firm_id=firm_id, client_id=client_id):04d}")
        except Exception as exc:
            if last or not is_unique_violation(exc):
                raise
    raise AssertionError("the last attempt returns or raises")


def record_tax_taken(db, firm_id: str, client_id: str, gstin: Optional[str], *, kind: str, customer_id: str, invoice_id: Optional[str], taken_by_gstin: Optional[str], taken_on: str,
                     liable_paise: int, igst_paise: int, cgst_paise: int, sgst_paise: int, accepted_on: Optional[str], by: Optional[str]) -> dict[str, Any]:
    """Record what a customer deducted or an operator collected. The figures are the certificate's: the client did not work them out."""
    receiver = _receiver(db, firm_id, client_id, gstin)
    customer = db.table("customers").select("id, name").eq("id", customer_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or []
    if not customer:
        raise refused("Customer not found", 404)
    invoice = _invoice(db, firm_id, client_id, customer_id, invoice_id)
    tax = igst_paise + cgst_paise + sgst_paise
    _refuse_wrong_figures(kind, taken_on, accepted_on, liable_paise, cgst_paise, sgst_paise, tax)
    if taken_by_gstin:
        wrong = reg.number_problem(reg.TDS_DEDUCTOR if kind == TDS else reg.TCS_COLLECTOR, taken_by_gstin)
        if wrong:
            raise refused(f"Their GSTIN: {wrong}")
    if invoice and taken_on < str(invoice["invoice_date"])[:10] and kind == TCS:
        raise refused(f"Taken on: invoice {invoice['invoice_no']} is dated {day_text(str(invoice['invoice_date']))}.")
    period_validation_service.validate_posting_date(firm_id, taken_on)
    period_lock_service.assert_not_closed(db, firm_id, client_id, taken_on)
    server, name = privileged_for(db), str(customer[0].get("name") or "")


    def under(number: str) -> dict:
        return (server.table("gst_tds_credits").insert({
            "firm_id": firm_id, "client_id": client_id, "gstin": receiver.gstin, "kind": kind, "customer_id": customer_id, "sales_invoice_id": invoice_id, "taken_by_gstin": taken_by_gstin,
            "taken_on": taken_on, "liable_paise": liable_paise, "igst_paise": igst_paise, "cgst_paise": cgst_paise, "sgst_paise": sgst_paise, "accepted_on": accepted_on, "created_by": by,
            "voucher_no": number}).execute().data or [])[0]
    row = _under_the_next_number(server, firm_id, client_id, taken_on, under)
    narration = f"GST {WHO[kind]} {name}" + (f" on invoice {invoice['invoice_no']}" if invoice else "")
    try:
        entry = phase2_journal_service.journal_for_gst_tds(row["id"], row["voucher_no"], taken_on, _ledger_lines(db, firm_id, client_id, customer_id, invoice, tax, narration), narration,
                                                           firm_id, client_id, created_by=by)
        server.table("gst_tds_credits").update({"journal_entry_id": entry}).eq("id", row["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    except Exception:
        server.table("gst_tds_credits").delete().eq("id", row["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
        raise
    return {"id": row["id"], "voucher_no": row["voucher_no"], "client_id": client_id, "customer": name, "tax_paise": tax}


def _refuse_wrong_figures(kind: str, taken_on: str, accepted_on: Optional[str], liable: int, cgst: int, sgst: int, tax: int) -> None:
    today = ist_today().isoformat()
    if taken_on > today:
        raise refused("Taken on: that day has not come yet.")
    if kind == TDS and taken_on < rule.SECTION_51_FROM.isoformat():
        raise refused(f"Taken on: nobody deducted GST before {day_text(rule.SECTION_51_FROM.isoformat())}.")
    if accepted_on and (accepted_on > today or accepted_on < taken_on):
        raise refused("Accepted on: enter the day it was accepted on the portal, after the tax was taken and not later than today.")
    if not tax:
        raise refused("Enter the tax that was taken.")
    if cgst != sgst:
        raise refused("Central tax and State tax are the same amount. Read both off the certificate.")
    if tax > liable:
        raise refused(f"The tax ({rupee_text(tax)}) is more than the amount it was taken from ({rupee_text(liable)}).")


def _ledger_lines(db, firm_id: str, client_id: str, customer_id: str, invoice: Optional[dict], tax: int, narration: str) -> list[dict]:
    owed = phase2_journal_service._find_account(db, firm_id, client_id, CA.AR.pattern, system_key=CA.AR.key)
    held = phase2_journal_service._find_account(db, firm_id, client_id, CA.GST_DEDUCTED_BY_CUSTOMERS.pattern, system_key=CA.GST_DEDUCTED_BY_CUSTOMERS.key)
    in_rupees = invoice is not None and str(invoice.get("txn_currency") or "INR").upper() == "INR"
    on_the_invoice = min(tax, max(int(invoice.get("outstanding_paise") or 0), 0)) if invoice is not None and in_rupees else 0
    lines = [{"account_id": held, "debit_paise": tax, "credit_paise": 0, "narration": narration}]
    if on_the_invoice and invoice is not None:
        lines.append({"account_id": owed, "debit_paise": 0, "credit_paise": on_the_invoice, "narration": narration, "customer_id": customer_id, "settles_invoice_id": str(invoice["id"])})
    if tax > on_the_invoice:
        lines.append({"account_id": owed, "debit_paise": 0, "credit_paise": tax - on_the_invoice, "narration": narration, "customer_id": customer_id})
    return lines


def _one(db, firm_id: str, client_id: str, credit_id: str) -> dict:
    found = (privileged_for(db).table("gst_tds_credits").select("id, voucher_no, kind, taken_on, accepted_on, journal_entry_id, cancelled_at").eq("id", credit_id).eq("firm_id", firm_id)
             .eq("client_id", client_id).limit(1).execute().data or [])
    if not found or found[0].get("cancelled_at"):
        raise refused("Entry not found.", 404)
    return found[0]


def refuse_if_a_customer_deducted(db, firm_id: str, client_id: Optional[str], invoice_id: str) -> None:
    """An invoice somebody took GST out of is not cancelled while that is on record: the customer's account would keep it with no invoice behind it."""
    standing = (privileged_for(db).table("gst_tds_credits").select("id, voucher_no").eq("firm_id", firm_id).eq("client_id", client_id).eq("sales_invoice_id", invoice_id)
                .is_("cancelled_at", "null").order("voucher_no").execute().data or []) if client_id else []
    if standing:
        raise refused(f"GST the customer deducted from this invoice is on record ({', '.join(str(r['voucher_no']) for r in standing)}), so it cannot be cancelled. Take that entry back first, "
                      "on the client's GST screen under Tax customers deducted.", 409)


def record_it_accepted(db, firm_id: str, client_id: str, credit_id: str, accepted_on: Optional[str]) -> dict[str, Any]:
    """The day the client accepted it on the portal, from when it is in the cash ledger; or none, where that was recorded by mistake."""
    row = _one(db, firm_id, client_id, credit_id)
    if accepted_on and (accepted_on > ist_today().isoformat() or accepted_on < str(row["taken_on"])[:10]):
        raise refused("Accepted on: enter the day it was accepted on the portal, after the tax was taken and not later than today.")
    privileged_for(db).table("gst_tds_credits").update({"accepted_on": accepted_on}).eq("id", credit_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    return {"id": credit_id, "voucher_no": row["voucher_no"], "client_id": client_id, "accepted_on": accepted_on}


def take_back_tax_taken(db, firm_id: str, client_id: str, credit_id: str, by: Optional[str]) -> dict[str, Any]:
    """Take one recorded by mistake off the record and reverse its entry, or neither."""
    row = _one(db, firm_id, client_id, credit_id)
    server = privileged_for(db)

    def mark(at: Optional[str], who: Optional[str]) -> None:
        server.table("gst_tds_credits").update({"cancelled_at": at, "cancelled_by": who}).eq("id", credit_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    mark(datetime.now(timezone.utc).isoformat(), by)
    if row.get("journal_entry_id"):
        try:
            phase2_journal_service.reverse_entry(db, firm_id, str(row["journal_entry_id"]), str(row["taken_on"])[:10], narration=f"{row['voucher_no']} taken back", created_by=by)
        except Exception as exc:
            try:
                mark(None, None)
            except Exception as again:
                capture_posting_failure(again, operation="gst_tds_credits.put_on_again", firm_id=firm_id, client_id=client_id, credit_id=credit_id)
                raise refused(f"{row['voucher_no']} was taken back and its ledger entry could not be reversed. Reverse that journal from the ledger.", 502) from exc
            raise
    return {"id": credit_id, "voucher_no": row["voucher_no"], "client_id": client_id}


def tax_taken_from(db, firm_id: str, client_id: str) -> dict[str, Any]:
    """Everything customers deducted and operators collected, the latest first, and what of it is in the cash ledger."""
    rows = fetch_all(lambda: privileged_for(db).table("gst_tds_credits").select(
        "id, voucher_no, gstin, kind, customer_id, sales_invoice_id, taken_by_gstin, taken_on, liable_paise, igst_paise, cgst_paise, sgst_paise, accepted_on, journal_entry_id")
        .eq("firm_id", firm_id).eq("client_id", client_id).is_("cancelled_at", "null"), label="gst_tds_credits.of_a_client")
    names = {str(c["id"]): str(c.get("name") or "") for c in fetch_all_in(lambda: db.table("customers").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                                                                         sorted({str(r["customer_id"]) for r in rows}), label="gst_tds.customers")}
    numbers = {str(i["id"]): i.get("invoice_no") for i in fetch_all_in(lambda: db.table("client_sales_invoices").select("id, invoice_no").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                                                                      sorted({str(r["sales_invoice_id"]) for r in rows if r.get("sales_invoice_id")}), label="gst_tds.invoices")}
    out = [{"id": str(r["id"]), "voucher_no": r["voucher_no"], "gstin": r["gstin"], "kind": r["kind"], "customer": names.get(str(r["customer_id"]), ""), "invoice_no": numbers.get(str(r.get("sales_invoice_id"))),
            "taken_by_gstin": r.get("taken_by_gstin"), "taken_on": str(r["taken_on"])[:10], "liable_paise": int(r["liable_paise"]), "igst_paise": int(r["igst_paise"]), "cgst_paise": int(r["cgst_paise"]),
            "sgst_paise": int(r["sgst_paise"]), "tax_paise": int(r["igst_paise"]) + int(r["cgst_paise"]) + int(r["sgst_paise"]),
            "accepted_on": str(r["accepted_on"])[:10] if r.get("accepted_on") else None, "journal_entry_id": r.get("journal_entry_id")} for r in rows]
    out.sort(key=lambda r: (r["taken_on"], r["voucher_no"]), reverse=True)
    return {"rows": out, "accepted_paise": sum(r["tax_paise"] for r in out if r["accepted_on"]), "waiting_paise": sum(r["tax_paise"] for r in out if not r["accepted_on"])}
