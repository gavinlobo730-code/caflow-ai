"""
GST return service — derives GSTR-1 and GSTR-3B ENTIRELY from posted accounting
data (the sub-ledger of posted invoices/bills that backs the General Ledger), and
reconciles the computed tax to the GL GST control accounts.

Single source of truth (audit H8): returns are NEVER computed from frontend
payloads. The flow is:

    posted invoices / bills   →   domain GST computers   →   GSTR-1 / GSTR-3B
            │
            └── the SAME documents posted the journal entries, so the return's
                output tax must equal the credit movement on gst_cgst/gst_sgst/
                gst_igst and its ITC must equal the debit movement on gst_input.
                gstr3b_from_books returns that reconciliation as proof.

Integer paise throughout. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone, timedelta
from typing import Any, Iterable, Optional, Sequence

from core.ist_clock import ist_fy_label, ist_date_of

import services.carried_over_voucher_service as carried_over_voucher_service
import services.gst_2b_reconciliation_service as gst_2b_reconciliation_service
import services.gst_advance_service as gst_advance_service
import services.table_13_coverage_service as table_13_coverage_service
import services.gst_read_memo as gst_read_memo
import services.inward_untaxed_service as inward_untaxed_service
import services.isd_credit_service as isd_credit_service
import services.itc_register_service as itc_register_service
import services.bill_of_entry_service as bill_of_entry_service
import services.client_gst_turnover_service as client_gst_turnover_service
import services.gst_registration_scope as gst_registration_scope
import services.gstr3b_tie_out_service as gstr3b_tie_out_service
import services.rcm_timing_service as rcm_timing_service
import services.self_invoice_clock_service as self_invoice_clock_service
import services.gst_credit_ledger_service as gst_credit_ledger_service
import services.gst_portal_statement_service as gst_portal_statement_service
import domain.gst.credit_ledger as credit_ledger
from domain.gst.gstr3b_computer import (
    SalesTransaction, PurchaseTransaction, ITCReversal, GSTR2ARecord,
    ImportOfGoods,
    AdvanceTaxOnReceipts, compute_gstr3b, GSTR3BResult,
)
from core.observability import capture_soft_failure
import domain.gst.bank_charge_gst as bank_charge_gst
import domain.gst.section_18_6 as section_18_6
import domain.gst.rule_36_4 as rule_36_4
from domain.gst import gstr1_builder
from domain.gst.gstr1_builder import CancelledDocument, InvoiceForGSTR1, build_gstr1
import domain.gst.return_period as return_period
import domain.gst.iff as iff
from domain.gst.classifier import b2cl_threshold_paise, classify_transaction, EXPORT_PLACE_OF_SUPPLY, TransactionForClassification
from domain.gst.validator import GSTValidator, InvoiceToValidate, ValidationError
from domain.gst import cess_in_force, ecommerce_operator, gstn_offline_rules, gstr3b_utility_rules, other_charges
from domain.currency.lines_in_rupees import in_rupees
from domain.accounting.journal_source import CARRIED_OVER_VOUCHER
from domain.gst.inward_untaxed import Table5
from core.db_provider import privileged_for
from domain.money_sentence import rupee_text

# One instance; GSTValidator holds no state.
_validator = GSTValidator()

# Posted (on-books) document statuses. Drafts are off-books; cancelled documents
# have an equal-and-opposite reversal in the GL, so excluding them here keeps books
# and ledger in step.
#: The vouchers of a client's old books that a GST return would have had a line for.
OLD_BOOKS_SUPPLIES = frozenset({"Sales", "Purchase", "Credit Note", "Debit Note"})
_SALES_POSTED = ("issued", "partially_paid", "paid")
_BILL_POSTED = ("received", "partially_paid", "paid")


def _period_bounds(period: str, frequency: Optional[str] = None) -> tuple[str, str]:
    """'MMYYYY' → (first_iso, last_iso) for the period the return covers.

    A MONTH, exactly as before, unless the registration is on QRMP — Rule 61A
    with the proviso to CGST s.39(1) — in which case it is the whole QUARTER
    the month falls in. The rule is `domain/gst/return_period`, which is also
    where the quarter's own storage key comes from; nothing here restates it.
    Omitting `frequency` means monthly, which is what every caller predating
    QRMP meant (GST-11).
    """
    return return_period.bounds(period, frequency)


def _gl_gst_movements(db, firm_id: str, client_id: str, start: str, end: str) -> dict:
    """Net GST movements in the General Ledger for the period, by control account.

    Output tax = net CREDIT on gst_cgst/gst_sgst/gst_igst (sales credit, credit-note
    reversals debit). ITC = net DEBIT on gst_input. Reads posted journal_lines only.
    """
    # FIRM-WIDE ACCOUNTS COUNT. The GST control accounts are normally firm-wide
    # (client_id NULL) — that is how migration 011 seeds them and how
    # services/coa_seed_service.py creates them — and a client-only filter found
    # NONE of them. out_ids and in_ids came back empty, every line fell through
    # both branches, and this returned zero output tax and zero ITC. The
    # reconciliation below then reported the books as differing from the ledger
    # by their full value, on a return a CA is about to file (CGST Act §39).
    # Observed on a live firm whose entire chart is firm-wide.
    coa = fetch_all(lambda: db.table("chart_of_accounts")
           .select("id, client_id, system_account_key, account_name, account_type")
           .eq("firm_id", firm_id)
           .or_(f"client_id.eq.{client_id},client_id.is.null"))
    key_by_id = {c["id"]: c.get("system_account_key") for c in coa}
    name_by_id = {c["id"]: (c.get("account_name") or "") for c in coa}
    # WHICH ACCOUNTS hold output tax and input credit is one rule, moved to
    # `domain/gst/tax_control_accounts` (POST-A-090) so the nightly books check
    # asks the same question the return does: by `system_account_key` first,
    # and by the name (kept apart by account_type) only for a side the key
    # found nothing on, because a chart built by coa_seed_service leaves the
    # key NULL (observed live: `2002 GST Output Tax Payable`, 6,220 lines).
    out_ids, in_ids = _tax_control_accounts.output_and_input_ids(coa)

    def _head_of(acc: str) -> str:
        """Which tax head a control account reports under.

        From the key where there is one. From the name otherwise — and where a
        single combined account serves all three heads, "output", because it
        genuinely cannot say. by_head is surfaced as `ledger_by_head` for the
        reader and is never compared against anything, so an honest extra
        bucket is better than silently attributing the lot to CGST."""
        key = key_by_id.get(acc)
        if key:
            return key.replace("gst_", "")
        low = name_by_id.get(acc, "").lower()
        for h in ("cgst", "sgst", "igst"):
            if h in low:
                return h
        return "output"

    entries = fetch_all(lambda: db.table("journal_entries").select("id, entry_date, is_posted, entry_type, source_type")
               .eq("firm_id", firm_id).eq("client_id", client_id)
               .gte("entry_date", start).lte("entry_date", end))
    # An opening balance is what the tax ledgers stood at when the books began, not tax of the month it is dated in: counted, a client brought over
    # with GST still to pay read as having charged that much more in April than its return said (POST-C-155).
    # Nor is a voucher of the client's old books: its tax was declared from there, and no document here stands for it (POST-C-154).
    posted_ids = {e["id"] for e in entries if e.get("is_posted", True) and e.get("entry_type") != "Opening"
                  and e.get("source_type") != CARRIED_OVER_VOUCHER}
    if not posted_ids:
        return {"output_paise": 0, "itc_paise": 0, "by_head": {}}

    # Chunked (PostgREST .in_() with a large entry-id list risks the request
    # URL/payload limit) AND paged per chunk — see core.db_paging.fetch_all's docstring.
    posted_id_list = list(posted_ids)
    lines: list[dict] = []
    for i in range(0, len(posted_id_list), 200):
        chunk = posted_id_list[i:i + 200]
        lines.extend(fetch_all(lambda chunk=chunk: db.table("journal_lines")
            .select("id, journal_entry_id, account_id, debit_paise, credit_paise")
            .in_("journal_entry_id", chunk)))

    by_head = {"cgst": 0, "sgst": 0, "igst": 0, "input": 0}
    output_paise = 0
    itc_paise = 0
    for l in lines:
        acc = l.get("account_id")
        dr = int(l.get("debit_paise") or 0)
        cr = int(l.get("credit_paise") or 0)
        if acc in out_ids:
            output_paise += cr - dr                 # liability is a credit balance
            by_head[_head_of(acc)] = by_head.get(_head_of(acc), 0) + (cr - dr)
        elif acc in in_ids:
            itc_paise += dr - cr                     # ITC is a debit balance
            by_head["input"] += dr - cr
    return {"output_paise": output_paise, "itc_paise": itc_paise, "by_head": by_head}


from domain.accounting import opening_documents as _opening
from domain.gst import correction_window
from domain.gst import tax_control_accounts as _tax_control_accounts
from domain.purchases import supplier_date
from core import db_provider
from core.db_paging import fetch_all, fetch_all_in

_service_db = db_provider.service_db_or_none


def _posted_sales_unscoped(db, firm_id, client_id, start, end) -> list[dict]:
    # OPENING DOCUMENTS ARE NOT THIS CLIENT'S SUPPLIES (ACC-14, migration 391).
    # An invoice carried over from the system the client migrated from was
    # raised, taxed and DECLARED there; declaring it again here states an
    # outward supply twice and pays the tax on it twice.
    def read(a, b):
        return fetch_all(
            lambda: db.table("client_sales_invoices").select("*")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .in_("status", list(_SALES_POSTED))
                .gte("invoice_date", a).lte("invoice_date", b))
    return _opening.without_carried_over(
        gst_read_memo.window_rows("sales.posted", firm_id, client_id, start, end, "invoice_date", read))


#: Which of Table 13's three natures this schema can report a CANCELLED
#: document for. `client_sales_invoices.status` admits 'cancelled' (migration
#: 050); `credit_notes.status` is CHECKed to draft/issued/applied and
#: `sales_debit_notes.status` to draft/issued, so neither note can BE
#: cancelled here. That is a fact about the schema, not a gap to paper over —
#: a note recorded in error is discarded while still a draft, and a draft was
#: never issued, so no number was consumed under Rule 46(b).
_CANCELLABLE_NATURES = ("sales_invoice",)


def _cancelled_sales_unscoped(db, firm_id, client_id, start, end) -> list[dict]:
    """Invoices ISSUED and then cancelled in the period — Table 13's `cancel`.

    The number was consumed under CGST Rule 46(b)'s consecutive series and no
    supply was made under it, which is exactly what Table 13 declares. These
    are deliberately NOT fed to any other table: a cancelled invoice has no
    taxable value and no place in Table 4.

    Carried-over opening documents are excluded for `_posted_sales`' reason —
    their numbers belong to the series of the system the client migrated from.
    """
    def read(a, b):
        return fetch_all(
            lambda: db.table("client_sales_invoices").select("*")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("status", "cancelled")
                .gte("invoice_date", a).lte("invoice_date", b))
    return _opening.without_carried_over(
        gst_read_memo.window_rows("sales.cancelled", firm_id, client_id, start, end, "invoice_date", read))


def _issued_credit_notes_unscoped(db, firm_id, client_id, start, end) -> list[dict]:
    def read(a, b):
        return fetch_all(lambda: db.table("credit_notes").select("*")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("status", "issued")
                .gte("credit_note_date", a).lte("credit_note_date", b))
    return gst_read_memo.window_rows("sales.credit_notes", firm_id, client_id, start, end, "credit_note_date", read)


def _bills_cancelled_in_unscoped(db, firm_id, client_id, start, end) -> list[dict]:
    """Bills CANCELLED during the period, whatever period they were raised in.

    Credit taken on a purchase that is later cancelled has to be given back, in
    the period the cancellation happens — and that is very often not the period
    the bill belongs to. Apex cancelled four February bills on 17 July 2026:
    the ledger reversed Rs 88,141.67 of ITC that month, and the return, which
    reads documents DATED in the month, saw nothing at all. It is the books-vs-
    ledger reconciliation that surfaced the difference.

    Keyed on cancelled_at, not bill_date, for exactly that reason.

    A bill RAISED and cancelled inside the same period is excluded, and that is
    not a detail. _posted_bills selects status in ('received','partially_paid',
    'paid'), so a cancelled bill is already absent from Table 4(A). Reversing in
    4(B) a credit that 4(A) never claimed would understate 4(C) by the tax and
    make the books-vs-ledger comparator disagree with a ledger that is correct —
    the cancellation reversal nets the original posting to zero inside the same
    month. Only credit availed in an EARLIER period is given back here.
    """
    # The month a cancellation belongs to is the INDIAN day of `cancelled_at` (a UTC stamp), because the cancellation
    # reversal is dated with the Indian day and the return must put it in the same month as the ledger does. A
    # cancellation at 01:40 IST on 1 August is stored as 31 July 20:10 UTC. So read from one day earlier in UTC
    # (the Indian end of the period is already inside the old upper bound) and place each row by its Indian day.
    lo = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
    hi = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
    rows = _opening.without_carried_over(fetch_all(
        lambda: db.table("purchase_bills").select("*")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("status", "cancelled")
            .gte("cancelled_at", f"{lo}T00:00:00+00:00").lt("cancelled_at", f"{hi}T00:00:00+00:00")))
    return [b for b in rows
            if _in_period(ist_date_of(b.get("cancelled_at")), start, end)
            and str(b.get("bill_date") or "")[:10] < start]


def _ist_day_text(stamp) -> str:
    """The Indian day of a stored stamp as 'YYYY-MM-DD', or '' where it cannot be read."""
    day = ist_date_of(stamp)
    return day.isoformat() if day else ""


def _in_period(day, start: str, end: str) -> bool:
    """An Indian day (a date, or None when the stamp could not be read) inside [start, end]."""
    return day is not None and start <= day.isoformat() <= end


def _posted_bills_unscoped(db, firm_id, client_id, start, end) -> list[dict]:
    """Bills whose credit was availed in this period — as at the END of it.

    The status filter alone answers "is this bill live TODAY", and for a return
    that is the wrong question. A June bill cancelled in July was live for the
    whole of June: the June return claimed its ITC, the June GL still carries
    the debit, and the reversal belongs to July (see _bills_cancelled_in). With
    the status filter alone, re-opening June after the cancellation drops the
    bill from Table 4(A) while the ledger keeps it, and the reconciliation
    reports a difference in a month where nothing is actually wrong — the same
    Rs 88,141.67 of Apex's July gap, showing up a second time in February.

    A cancelled bill with no cancelled_at cannot be placed in time, so it stays
    excluded: that is the behaviour every existing return was computed under.
    """
    # OPENING BILLS CARRY NO CREDIT THIS CLIENT MAY CLAIM (ACC-14, migration
    # 391): the credit on a bill received in the system the client migrated
    # from was availed there, and Table 4(A) claiming it again would double the
    # month's input tax against a GSTR-2B that shows no such document.
    live = _opening.without_carried_over(fetch_all(
        lambda: db.table("purchase_bills").select("*")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(_BILL_POSTED))
            .gte("bill_date", start).lte("bill_date", end)))
    cancelled_later = [
        b for b in _opening.without_carried_over(fetch_all(
            lambda: db.table("purchase_bills").select("*")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("status", "cancelled")
            .gte("bill_date", start).lte("bill_date", end)))
        if (ist_date_of(b.get("cancelled_at")) or date.min).isoformat() > end
    ]
    return live + cancelled_later


def _import_of_services_vendors(db, firm_id, client_id) -> tuple[set, dict]:
    """(vendor ids whose supplies are an IMPORT OF SERVICES when reverse-charged, the names of those nobody has placed by id).

    GSTR-3B Table 4(A) gives an import of services its own line, 4(A)(2), and
    the only thing separating it from a domestic §9(3)/(4) supply on the books
    is WHERE THE SUPPLIER IS. `vendors.residential_status` (migration 308) is
    the one place that is recorded.

    `residency.is_non_resident` rather than `== "non_resident"` because NULL is
    a real third state — "nobody has said" — and that module is where the
    codebase already decides what it means. A GSTIN or a State on the supplier
    says it is in India (IGST Act s.2(11): an import of services has its
    supplier outside). One with none of the three is NAMED on the return
    (`_reverse_charge_from_a_supplier_nobody_placed`, POST-A-998): its credit
    stands on 4(A)(3) and the total does not turn on it, but the row does.

    One read of the client's vendor list per return, not one per bill: this is
    a few dozen rows against a register of thousands, and CLAUDE.md's rule is
    that what crosses the wire is proportional to the ANSWER.
    """
    from domain.tds.residency import is_classified, is_non_resident

    rows = fetch_all(lambda: db.table("vendors").select("id, name, residential_status, gstin, state_code")
            .eq("firm_id", firm_id).eq("client_id", client_id))
    return ({r["id"] for r in (rows or []) if r.get("id") and is_non_resident(r.get("residential_status"))},
            {r["id"]: r.get("name") or "A supplier" for r in (rows or []) if r.get("id") and not is_classified(r.get("residential_status"))
             and not str(r.get("gstin") or "").strip() and not str(r.get("state_code") or "").strip()})


def _issued_debit_notes_unscoped(db, firm_id, client_id, start, end) -> list[dict]:
    return fetch_all(lambda: db.table("debit_notes").select("*")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("status", "issued")
            .gte("debit_note_date", start).lte("debit_note_date", end))


def _issued_sales_debit_notes_unscoped(db, firm_id, client_id, start, end) -> list[dict]:
    def read(a, b):
        return fetch_all(lambda: db.table("sales_debit_notes").select("*")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("status", "issued")
                .gte("debit_note_date", a).lte("debit_note_date", b))
    return gst_read_memo.window_rows("sales.debit_notes", firm_id, client_id, start, end, "debit_note_date", read)


def _document_lines(db, table: str, fk: str, doc_ids: list[str], headers: Sequence[dict] = ()) -> dict[str, list]:
    """{document_id: [InvoiceLine, ...]} for GSTR-1 table 12.

    Serves sales invoices and both note types — client_sales_invoice_lines,
    credit_note_lines and sales_debit_note_lines share a shape, differing only
    in the owning foreign key.

    WHY THIS EXISTS
        gstr1_from_books built every InvoiceForGSTR1 with `lines=[]`, so
        _build_hsn_summary always took its no-lines fallback and filed the
        whole return as ONE row: hsn_sc "OTH", desc "Other", qty 0. No HSN or
        SAC code ever reached the return, while the line rows behind it all
        carried one.

        That is a filing defect above the turnover thresholds in
        `domain/gst/hsn_digits` — Notification 78/2020-Central Tax, 6 digits
        above ₹5 crore and 4 on B2B at or below it. (The builder's own
        threshold table used to say "4 above ₹1.5 crore", which was a hybrid of
        two notifications and is GST-17.)

    CESS IS READ FROM THE LINE. Migration 374 gave `client_sales_invoice_lines`
    a `cess_paise` and migration 615 gave the two s.34 NOTE line tables this
    same function reads (`credit_note_lines`, `sales_debit_note_lines`) one
    too, so a note's cess reaches table 12's `csamt`. A note recorded before
    615 holds 0; `_note_cess_not_carried` in `gstr1_from_books` names a note
    with no cess against a cess-bearing invoice rather than leaving the reader
    to infer it from a nil.

    `headers` are the documents themselves, given where one may be billed in a foreign currency: its lines are then in that currency and
    the return is in rupees (`domain/currency/lines_in_rupees`). A note's lines are in the currency of the document it corrects (POST-A-585)."""
    if not doc_ids:
        return {}
    from domain.gst.gstr1_builder import InvoiceLine

    rows = gst_read_memo.rows_by_id(
        table, "", doc_ids, lambda doc_ids: fetch_all(lambda: db.table(table).select("*").in_(fk, list(doc_ids))), id_field=fk)
    by_doc: dict[str, list] = {}
    held: dict[str, list] = {}
    for r in sorted(rows or [], key=lambda x: (x.get(fk) or "", x.get("sort_order") or 0)):
        if r.get(fk):
            held.setdefault(r[fk], []).append(r)
    for header in headers:
        if header.get("id") in held:
            held[header["id"]] = in_rupees(header, held[header["id"]])
    # A charge for freight or packing is value in its goods' row and not a quantity of anything (POST-B-199).
    for doc_id, r in ((d, ln) for d, lns in held.items() for ln in other_charges.for_a_quantity_summary(lns)):
        by_doc.setdefault(doc_id, []).append(InvoiceLine(
            hsn_sac_code=(r.get("hsn_sac") or "").strip(),
            description=r.get("description") or "",
            quantity=float(r.get("quantity") or 0),
            # PASSED THROUGH, NEVER SUBSTITUTED. This used to read
            # `or "OTH"`, which is a valid UQC — so a line whose unit nobody
            # recorded arrived at the builder indistinguishable from one
            # recorded as OTHERS, and `uqc.GAP_UQC_NOT_RECORDED` could not be
            # reached from any production feeder. Table 12 still files OTH;
            # `gstr1_builder._hsn_summary_and_gaps` does it where the row is
            # built, beside the gap naming the absence.
            unit=(r.get("unit") or "").strip() or None,
            rate_paise=int(r.get("rate_paise") or 0),
            taxable_paise=int(r.get("taxable_amount_paise") or 0),
            # Stored in basis points (1800 = 18%); the builder wants percent.
            gst_rate=float(r.get("gst_rate_bps") or 0) / 100.0,
            cgst_paise=int(r.get("cgst_paise") or 0),
            sgst_paise=int(r.get("sgst_paise") or 0),
            igst_paise=int(r.get("igst_paise") or 0),
            cess_paise=int(r.get("cess_paise") or 0),
        ))
    return by_doc


def _classification_by_parent_invoice(db, firm_id: str, client_id: str, note_rows: list[dict]) -> dict[str, dict]:
    """{sales_invoice_id: {supply_type, invoice_type, is_reverse_charge}} for every
    invoice referenced by these notes.

    WHY NOTES INHERIT RATHER THAN CARRY THEIR OWN
        CGST Act §34: a credit or debit note is always issued "in relation to" a
        specific original tax invoice — it adjusts that invoice's value or tax
        and has no standing to redeclare what kind of supply was made. GSTR-1
        table 9B (CDNR) enforces the same shape, requiring the original invoice
        number and date on every note. So a note against a nil-rated supply IS
        nil-rated; there is nothing for a CA to choose.

        The note tables therefore have no supply_type / invoice_type /
        is_reverse_charge columns, and none are added here — inheriting at build
        time cannot drift from the invoice the way a stored copy could.

    THE BUG THIS CLOSES
        Both builders below read those fields straight off the note row. Absent
        on the note, every one fell back to taxable / Regular / no reverse
        charge — so a credit note against an exempt, nil-rated, SEZ or
        deemed-export invoice was declared as an ordinary taxable adjustment,
        landing in the wrong GSTR-1 table and overstating the credit taken
        against taxable turnover in GSTR-3B.

    The parent invoice is fetched BY ID, not taken from the period's invoices:
    a note issued in August routinely adjusts a June invoice, which no
    period-bounded query would return.
    """
    parent_ids = {r.get("sales_invoice_id") for r in note_rows if r.get("sales_invoice_id")}
    if not parent_ids:
        return {}
    # `cess_paise` is here for a different reason from the three classification
    # fields: it is not inherited, it is REPORTED. A note carries its own cess
    # since migration 615, so one that carries NONE against a cess-bearing
    # invoice (every note recorded before 615, or one whose lines were given no
    # cess) may have adjusted the value and the GST and left the cess.
    # `_note_cess_not_carried` names it on the return rather than letting a CA
    # read a nil `csamt` on table 9B as an assertion that nothing was owed.
    rows = fetch_all(lambda: db.table("client_sales_invoices")
                         .select("id, supply_type, invoice_type, is_reverse_charge, "
                                 "cess_paise, supply_state_code, invoice_date, is_interstate, "
                                 "ecommerce_supply, ecommerce_gstin, "
                                 "taxable_amount_paise, cgst_paise, sgst_paise, igst_paise, round_off_paise")
                         .eq("firm_id", firm_id).eq("client_id", client_id).in_("id", list(parent_ids)))
    return {r["id"]: r for r in (rows or []) if r.get("id")}


def _note_cess_not_carried(note_rows: list[dict], parents: dict[str, dict]) -> list[str]:
    """One sentence per s.34 note that carries NO compensation cess and adjusts
    an invoice that carried some.

    A note has carried its own cess since migration 615 (POST-A-058), so a
    note that declares cess is answered by its own `csamt` and is not named.
    One that declares none against a cess-bearing invoice is named, because it
    may be right (a note correcting only a price on a per-unit cess, which the
    quantity limb does not follow) or short (a note recorded before 615, or one
    whose lines were given no cess), and only the CA can say which. Either way
    the return says which documents to look at instead of showing a nil that
    reads as "none due".
    """
    out: list[str] = []
    for r in note_rows:
        parent = parents.get(r.get("sales_invoice_id") or "") or {}
        if int(parent.get("cess_paise") or 0) <= 0 or int(r.get("cess_paise") or 0) > 0:
            continue
        ref = (r.get("credit_note_no") or r.get("debit_note_no") or r.get("id") or "")
        out.append(
            f"Note {ref} carries no compensation cess and adjusts an invoice that "
            f"carried {rupee_text(int(parent['cess_paise']))} of it. If the note "
            "changes the value or the quantity the cess was charged on, the cess "
            "it adjusts is not in this return: adjust the cess on the portal.")
    return out


def _document_value_paise(row: dict) -> int:
    """A document's VALUE, tax and round-off included: what CGST Rule 59(4) and the form's Table 5 measure against the limit."""
    return sum(int(row.get(k) or 0) for k in ("taxable_amount_paise", "cgst_paise", "sgst_paise", "igst_paise", "cess_paise", "round_off_paise"))


def _adjusts_a_table_5_invoice(row: dict, parents: dict[str, dict]) -> Optional[bool]:
    """Whether a note's invoice is one GSTR-1 lists in Table 5 when its customer is unregistered: inter-State and above the limit of ITS OWN date.

    Such a note goes to Table 9B. Any other note to a consumer is netted in Table 7 (`gstr1_builder._build_b2cs`). None: it names no invoice."""
    parent = parents.get(row.get("sales_invoice_id") or "")
    if not parent:
        return None
    return bool(parent.get("is_interstate")) and _document_value_paise(parent) > b2cl_threshold_paise(str(parent.get("invoice_date") or "")[:10])


#: The invoice types GSTR-1 declares in Table 6B, a supply to a Special Economic Zone developer or unit.
_SEZ_INVOICE_TYPES = frozenset({"SEZ_with_payment", "SEZ_without_payment"})


def _through_an_operator(row: dict, start: str, first_period: str) -> dict:
    """What a document through an e-commerce operator is on a return whose rows for one began with `first_period` (POST-B-094).

    `{"ecommerce_supply", "ecommerce_gstin"}` from then on. Before it the form had no such row: a supply on which the operator pays the tax is
    an exempt one, so `supply_type` comes back too, and the other two kinds are ordinary supplies (`ecommerce_operator.on_the_return`)."""
    kind = ecommerce_operator.on_the_return(row.get("ecommerce_supply") or None, start, first_period)
    if kind == ecommerce_operator.EXEMPT_FOR_THE_TIME_BEING:
        return {"ecommerce_supply": None, "ecommerce_gstin": None, "supply_type": "exempt"}
    return {"ecommerce_supply": kind, "ecommerce_gstin": (row.get("ecommerce_gstin") or None) if kind else None}


def _supply_type_on_the_gstr3b(supply_type, invoice_type, place_of_supply=None, *,
                               cgst_paise=0, sgst_paise=0, cess_paise=0) -> str:
    """Which row of GSTR-3B Table 3.1 a document is declared in, as the supply type the computer reads.

    THE ROW FOLLOWS THE GSTR-1 TABLE THE SAME DOCUMENT IS DECLARED IN (POST-A-732, 24-12-2026). GSTN's GSTR-3B FAQs, stored, say
    what the portal fills each row from: 3.1(a) from GSTR-1 Tables 4A, 4B, 5, 6C ("Deemed exports") and 7, and 3.1(b) from 6A
    ("Exports") and 6B ("Supplies made to SEZ unit or SEZ developer"). GSTR-1's table is chosen by `classifier.classify_transaction`
    from the supply type, the invoice type and the place of supply; this row was chosen from the supply type alone, so the two
    returns of one month disagreed about one document in two ways:

      * a DEEMED EXPORT typed "Zero-rated" (the editor's own note said a deemed export is "declared zero-rated") went to 3.1(b),
        which carries integrated tax only, so one inside the State lost its central and State tax from the return. IGST s.16(1)
        names an export and an SEZ supply as zero-rated and not a supply notified under CGST s.147, whose goods "do not leave
        India". It is 3.1(a).
      * an SEZ SUPPLY, or an export told by its place of supply, whose supply type was left at "Taxable" (the default) went to
        3.1(a) while GSTR-1 declared it in 6B or 6A. It is 3.1(b).

    The order is the classifier's: nil-rated, exempt and non-GST first (Table 8, rows (c) and (e)), then the invoice type, then
    an export. ONE THING IS NOT MOVED: a document typed "Taxable" that carries central tax, State tax or cess stays in 3.1(a),
    because the zero-rated row here declares a value and integrated tax only and moving it would drop tax this return declares
    today. Such a document is wrong at its source (IGST s.7(5) makes both supplies inter-State) and is the CA's to correct.
    """
    stype = supply_type or "taxable"
    if stype in ("nil_rated", "exempt", "non_gst"):
        return stype
    itype = invoice_type or "Regular"
    if itype == "Deemed_export":
        return "taxable"
    if stype == "zero_rated":
        return stype
    is_export = str(place_of_supply or "")[:2] == EXPORT_PLACE_OF_SUPPLY
    if itype in _SEZ_INVOICE_TYPES or is_export:
        if int(cgst_paise or 0) or int(sgst_paise or 0) or int(cess_paise or 0):
            return stype
        return "zero_rated"
    return stype


def _note_classification(row: dict, parents: dict[str, dict]) -> dict:
    """The classification a note declares: its parent invoice's, or the
    defaults when it is unlinked.

    An unlinked note keeps the migration 268 column defaults rather than
    guessing. §34 expects a reference; a note without one is already an
    exception a CA has to stand behind, and inventing a classification for it
    would hide that rather than surface it.
    """
    parent = parents.get(row.get("sales_invoice_id") or "") or {}
    return {
        "supply_type": parent.get("supply_type") or "taxable",
        "invoice_type": parent.get("invoice_type") or "Regular",
        "is_reverse_charge": bool(parent.get("is_reverse_charge") or False),
        # The parent's own place of supply, for the one reader that asks whether the supply was an export
        # (`_supply_type_on_the_gstr3b`). Empty on an unlinked note, which is then no export by this test.
        "place_of_supply": parent.get("supply_state_code") or "",
        "ecommerce_supply": parent.get("ecommerce_supply"),
        "ecommerce_gstin": parent.get("ecommerce_gstin"),
    }


def _issued_purchase_credit_notes_unscoped(db, firm_id, client_id, start, end) -> list[dict]:
    return fetch_all(lambda: db.table("purchase_credit_notes").select("*")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("status", "issued")
            .gte("credit_note_date", start).lte("credit_note_date", end))


# ── WHICH REGISTRATION'S DOCUMENTS (POST-B-091) ───────────────────────────────
#
# Each reader of a document a return declares keeps only the open scope's registration's rows (`gst_registration_scope`, opened by a build
# for one registration). With no scope open it returns every row, as it always did. The unscoped readers above are the queries; these
# are the names every caller uses, so no caller can read past the scope by using the old name.


def _posted_sales(db, firm_id, client_id, start, end) -> list[dict]:
    return gst_registration_scope.keep(_posted_sales_unscoped(db, firm_id, client_id, start, end))


def _cancelled_sales(db, firm_id, client_id, start, end) -> list[dict]:
    return gst_registration_scope.keep(_cancelled_sales_unscoped(db, firm_id, client_id, start, end))


def _issued_credit_notes(db, firm_id, client_id, start, end) -> list[dict]:
    return gst_registration_scope.keep(_issued_credit_notes_unscoped(db, firm_id, client_id, start, end))


def _bills_cancelled_in(db, firm_id, client_id, start, end) -> list[dict]:
    return gst_registration_scope.keep(_bills_cancelled_in_unscoped(db, firm_id, client_id, start, end))


def _bills_with_a_cess_that_has_ended(db, bills: list[dict]) -> list[ValidationError]:
    """A warning for each supplier's bill that charges a compensation cess after the rate went Nil (POST-A-764): Table 4(A) is about to
    claim it. The rule and the sentence are `domain/gst/cess_in_force`; the lines are read only for the bills that carry a cess on a
    day it could have ended, which for almost every client is none of them."""
    asked = [b for b in bills if int(b.get("cess_paise") or 0) > 0
             and (supplier_date.document_day(b) or "") >= cess_in_force.MOST_ITEMS_NIL_FROM.isoformat()]
    if not asked:
        return []
    by_bill: dict[str, list[dict]] = {}
    for ln in gst_read_memo.rows_by_id(
            "purchase_bill_lines", "bill_id, hsn_sac, cess_paise", [str(b["id"]) for b in asked],
            lambda ids: fetch_all(lambda: db.table("purchase_bill_lines").select("id, bill_id, hsn_sac, cess_paise").in_("bill_id", list(ids))),
            id_field="bill_id") or []:
        by_bill.setdefault(str(ln.get("bill_id")), []).append(ln)
    found = []
    for b in asked:
        said = cess_in_force.for_document(supplier_date.document_day(b), by_bill.get(str(b["id"]), []), cess_in_force.PURCHASE)
        if said:
            found.append(ValidationError("cess", said, str(b.get("bill_no") or b.get("our_reference") or ""), severity="warning"))
    return found


def _reverse_charge_from_a_supplier_nobody_placed(bills: list[dict], not_placed: dict) -> list[ValidationError]:
    """A warning naming the suppliers of the period's reverse-charge bills who have no GSTIN, no State and no residence recorded: whether the tax is an import of
    services (Table 4(A)(2); IGST Act s.2(11), the supplier is outside India) or another reverse charge (4(A)(3)) is not known (POST-A-998)."""
    names = sorted({not_placed[b["vendor_id"]] for b in bills if b.get("is_reverse_charge") and b.get("vendor_id") in not_placed})
    if not names:
        return []
    return [ValidationError("supplier", (
        f"Where {', '.join(names[:5])}{' and others' if len(names) > 5 else ''} {'is' if len(names) == 1 else 'are'} is not recorded (no GSTIN, no State and no residential status), "
        "and the client pays the tax on their bills under reverse charge. If the supplier is outside India the credit belongs in Table 4(A)(2), import of services; "
        "if inside, in 4(A)(3), where it stands now. Record the State or the residential status on the supplier and build the return again."),
        ", ".join(names[:5]), severity="warning")]


def _posted_bills(db, firm_id, client_id, start, end) -> list[dict]:
    return gst_registration_scope.keep(_posted_bills_unscoped(db, firm_id, client_id, start, end))


def _issued_debit_notes(db, firm_id, client_id, start, end) -> list[dict]:
    return gst_registration_scope.keep(_issued_debit_notes_unscoped(db, firm_id, client_id, start, end))


def _issued_sales_debit_notes(db, firm_id, client_id, start, end) -> list[dict]:
    return gst_registration_scope.keep(_issued_sales_debit_notes_unscoped(db, firm_id, client_id, start, end))


def _issued_purchase_credit_notes(db, firm_id, client_id, start, end) -> list[dict]:
    return gst_registration_scope.keep(_issued_purchase_credit_notes_unscoped(db, firm_id, client_id, start, end))


def _bank_lines_declaring_gst_unscoped(db, firm_id, client_id, start, end) -> list[dict]:
    """Posted bank lines on which the CA declared a GST rate (BANK-24).

    A bank charge is not a purchase bill, so nothing in the document set above
    sees it — but the posting drawer lets a CA say "there is 18% GST inside
    this ₹590", and `bank_posting_service` then posts a real Dr GST Input leg
    for it. Migration 382 records the rate that was POSTED on the transaction
    itself, which is what makes this a DOCUMENT fetch rather than a second
    reading of the ledger: sourcing it from `journal_lines` would make the
    books-vs-ledger reconciliation compare the ledger with itself on this
    slice and agree by construction, the same reason Table 4(B) is built from
    documents.

    `posted_journal_id` is asked for twice over — in the filter and again in
    `declared_gst` — because a test double that ignores `.not_` would
    otherwise let an unposted line onto the return.

    READ WITH THE SERVER'S ACCESS, NOT THE CALLER'S. A return is built from
    ALL of the client's documents, and a bank line carrying GST is one of
    them. The bank tables answer a signed-in person only if their Banking
    access reaches them (migration 524) and a read their tier hides comes back
    as zero rows, not as an error: a person who holds `gst:compute` and no
    Banking would have had a bank charge's input credit and a bank receipt's
    output tax silently left OUT of the return they prepare, a return that is
    wrong and says nothing. Every route that builds one asks
    `assert_client_access` first, and what comes out of this read is the
    declared tax of a line, which the return states anyway. The line's
    DESCRIPTION is selected too, because the GSTR-3B drill-down names the line
    by it (`_bank_detail_rows`, `party`): that text is already in the narration
    of the line's posted journal entry, which migration 524 leaves alone
    (`journal_entries` stays readable to every assigned staff role straight
    from the database, and over the API under `accounting:read`), so reading it
    with the server's access hands the drill-down nothing the same person
    cannot already read at the database. Over the API a person with `gst:read`
    and without `accounting:read` sees that one text by this one route. The
    unposted lines, which carry the narrations nobody has yet matched to a
    party, are not in this read (it asks `posted_journal_id` not null).
    """
    db = _service_db() or db
    whole = fetch_all(lambda: privileged_for(db).table("bank_transactions")
            # Spelled out rather than pulled from a constant so
            # test_backend_columns_exist_pg can read every name and check it
            # against the real schema — a projection built in Python is
            # invisible to it, and this is the only fetch of these columns.
            .select("id, transaction_date, description, debit_paise, "
                    "credit_paise, gst_rate_bps, gst_is_interstate, "
                    "posted_journal_id, category, gst_credit_blocked_clause, "
                    "gst_place_of_supply, gst_recipient_class")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .not_.is_("gst_rate_bps", "null")
            .not_.is_("posted_journal_id", "null")
            .gte("transaction_date", start).lte("transaction_date", end))
    # A line split across ledgers states its GST on its parts (POST-B-230, migration 875), and `gst_by_leg` names such a line.
    divided = fetch_all(lambda: privileged_for(db).table("bank_transactions")
            .select("id, transaction_date, description, debit_paise, credit_paise, posted_journal_id, category")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("gst_by_leg", True)
            .not_.is_("posted_journal_id", "null")
            .gte("transaction_date", start).lte("transaction_date", end))
    if not divided:
        return whole
    legs = fetch_all_in(lambda: privileged_for(db).table("bank_transaction_splits")
            .select("id, bank_transaction_id, amount_paise, narration, sequence_no, gst_rate_bps, gst_is_interstate, "
                    "gst_credit_blocked_clause, gst_place_of_supply, gst_recipient_class")
            .eq("firm_id", firm_id).eq("client_id", client_id),
        "bank_transaction_id", [str(r["id"]) for r in divided])
    return whole + bank_charge_gst.rows_of_split_lines(divided, sorted(legs, key=lambda r: int(r.get("sequence_no") or 0)))


def _disposals_declaring_gst_unscoped(db, firm_id, client_id, start, end) -> list[dict]:
    """Assets disposed in the period on which the CA declared output tax (FA-08b).

    A disposal is not a sales invoice, so nothing in the outward document set
    sees it — but `dispose_asset` now posts a real Cr GST Output leg for one
    (CGST Act §9 on the supply, §15 on its transaction value). Migration 383
    records the rate on the ASSET, which is what makes this a document fetch
    rather than a second reading of the ledger: sourcing it from `journal_lines`
    would make the books-vs-ledger comparison agree with itself on this slice.

    The credit-side columns come too, because §18(6)'s other limb is worked out
    from them and the return has to say when it demands more than the tax
    declared here.

    Columns are spelled out rather than pulled from a constant so
    test_backend_columns_exist_pg can check every name against the real schema.
    """
    return fetch_all(lambda: db.table("fixed_assets")
            .select("id, asset_name, purchase_date, disposal_date, "
                    "disposal_value_paise, disposal_is_supply, "
                    "disposal_gst_rate_bps, disposal_is_interstate, "
                    "cgst_paise, sgst_paise, igst_paise, itc_eligible, "
                    "is_disposed, deleted_at")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("is_disposed", True)
            .not_.is_("disposal_gst_rate_bps", "null")
            .gte("disposal_date", start).lte("disposal_date", end))


# Bank lines and fixed-asset disposals that declare GST name no registration (POST-B-091), so they are declared in the return of the
# registration a document with none named belongs to (the main one), and an additional registration's return reads none of them.
def _bank_lines_declaring_gst(db, firm_id, client_id, start, end) -> list[dict]:
    return _bank_lines_declaring_gst_unscoped(db, firm_id, client_id, start, end) if gst_registration_scope.is_main() else []


def _disposals_declaring_gst(db, firm_id, client_id, start, end) -> list[dict]:
    return _disposals_declaring_gst_unscoped(db, firm_id, client_id, start, end) if gst_registration_scope.is_main() else []


def _gstr2a_for_periods(db, firm_id, client_id, periods) -> list[dict]:
    """Supplier-filed records for every month the return covers (Rule 36(4)).

    ONE month for a monthly filer, THREE for a QRMP quarter. GSTR-2B is
    generated MONTHLY whatever the filing frequency, so a quarterly return has
    three of them and capping its book ITC against one would withhold credit
    §16(2)(aa) does not withhold (GST-11).

    `.in_` over the NAMED months and never a `gte`/`lte` range: `return_period`
    is TEXT in MMYYYY, so '042025' > '032026' and a range would keep the wrong
    three months of every Q4.

    The from-books path passed an empty list, so the cap has never been able to
    fire on the return a CA actually files — Rule 36(4) was live code reachable
    only from /gstr3b/compute, which nothing in the product calls.

    Returning [] when nothing has been uploaded is correct and safe:
    _apply_rule_36_4_cap treats a zero 2A total as "no data" and leaves book
    ITC alone rather than capping the whole return to nil.
    """
    # `id` is selected because it is NOT decoration: fetch_all keysets on
    # it and reads rows[-1]["id"] to advance. Omitting it works right up to the
    # 1000th row and then raises KeyError — so the failure appears only on a
    # client with a busy month, which is the one whose return most needs the
    # rows this function is fetching.
    #
    # ITC-UNAVAILABLE DOCUMENTS COME BACK AND ARE FILTERED BY THE CALLER
    # (GST-19). GSTR-2B marks each document `itcavl` Y or N — "N" with reason
    # "P" (the place of supply and the supplier's State are the same and the
    # recipient is elsewhere) or "C" (the supplier filed after the §16(4)
    # cut-off). §16(2)(aa) makes the credit turn on what 2B says, so counting a
    # blocked document towards the Rule 36(4) CEILING would raise the cap by
    # credit the portal has already refused, and `_2a_counting_towards_the_cap`
    # still drops them before the aggregate figure is built.
    #
    # They may NOT be dropped here, because the PER-DOCUMENT pass has to tell
    # a blocked document from an absent one. Both withhold the credit and the
    # CA's action is opposite: a document 2B does not carry means phoning the
    # supplier, and one 2B carries and refuses means reading the document —
    # phoning a supplier who has done nothing wrong is the failure this split
    # exists to prevent. A `.neq` in the query makes the two indistinguishable
    # by the time anything can look.
    #
    # `purchase_bill_id` is what `domain/gst/itc_matching` wrote (migration
    # 340) and is the key the per-document pass joins on; `match_status`,
    # `itc_available` and `itc_unavailable_reason_code` are the answer it
    # recorded. All four have been stored since 340 and nothing read them.
    #
    # THE REGISTRATION'S OWN 2B (POST-B-091, migration 794): a 2B is generated for one GSTIN, so a return for one registration reads
    # the documents reported to it; `registration_gstin` is in the projection because the filter reads it off the row.
    keys = [str(p) for p in (periods or []) if p]
    return gst_registration_scope.keep(fetch_all(lambda: db.table("gstr2a_records")
            .select("id, document_type, is_amendment, taxable_value_paise, igst_paise, cgst_paise, "
                    "sgst_paise, cess_paise, purchase_bill_id, match_status, "
                    "itc_available, itc_unavailable_reason_code, registration_gstin")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("return_period", keys)))


def _gstr2a_of_late_bills(db, firm_id: str, client_id: str, bills: list[dict], months) -> list[dict]:
    """The GSTR-2B rows of the bills that came late and are in this return, read from the 2B of the month of their INVOICE (POST-A-964).

    The supplier reported a June invoice in June, so June's 2B carries it, whatever month the bill was booked in. Section 16(2)(aa) asks whether it was
    communicated and not in which month, so the credit of that row counts here, once: June's own return never held the bill. A row already in this window
    is left to `_gstr2a_for_periods`."""
    late = sorted(str(b["id"]) for b in bills if b.get("id") and supplier_date.came_late(b))
    if not late:
        return []
    here = {str(m) for m in months}
    rows = fetch_all_in(lambda: db.table("gstr2a_records").select(
        "id, return_period, document_type, is_amendment, taxable_value_paise, igst_paise, cgst_paise, sgst_paise, cess_paise, purchase_bill_id, match_status, "
        "itc_available, itc_unavailable_reason_code, registration_gstin").eq("firm_id", firm_id).eq("client_id", client_id), "purchase_bill_id", late,
        label="gst_return.late_bills_2b")
    return gst_registration_scope.keep([r for r in rows if str(r.get("return_period")) not in here])


def _late_bills(db, firm_id: str, client_id: str, bills: list[dict], names: dict, *, end: str) -> list[dict]:
    """The bills of this return whose invoice is of an earlier month, each with what section 16(4) says of its credit on the first day this return can be filed."""
    late = [b for b in bills if supplier_date.came_late(b)]
    if not late:
        return []
    from services.gst_amendment_service import annual_returns_filed_safely
    filed = annual_returns_filed_safely(db, firm_id, client_id)
    first_day = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
    out = []
    for b in late:
        day = supplier_date.document_day(b)
        window = supplier_date.credit_window(day, first_day, annual_returns_filed=filed)
        credit = sum(int(b.get(f"{h}_paise") or 0) - int(b.get(f"ineligible_itc_{h}_paise") or 0) for h in ("igst", "cgst", "sgst", "cess"))
        over = window is not None and window["status"] == correction_window.CLOSED and credit > 0
        out.append({"bill_id": str(b["id"]), "bill_no": str(b.get("bill_no") or b.get("our_reference") or ""), "supplier": names.get(b.get("vendor_id"), ""),
                    "invoice_date": day, "booked_on": str(b["bill_date"])[:10], "credit_paise": credit, "credit_time_over": over,
                    "credit_until": window["closes_on"] if window else None})
    return sorted(out, key=lambda r: (r["invoice_date"], r["bill_no"]))


def _2a_counting_towards_the_cap(rows) -> list[dict]:
    """The rows the AGGREGATE Rule 36(4) ceiling is measured on.

    Exactly the predicate `_gstr2a_for_periods` used to apply in the query, so
    the aggregate figure, `gstr2a_record_count` and `compared` are unchanged by
    GST-19 having to fetch the blocked rows too.

    `!= "N"` rather than `== "Y"`: a row written before migration 340, and an
    import (which carries no `itcavl` at all), have an empty string here, and
    excluding those would silently shrink the cap instead.
    """
    return [r for r in rows
            if (r.get("itc_available") or "").strip().upper() != "N"]


def _2b_barred(rows) -> list[dict]:
    return [r for r in rows if (r.get("itc_available") or "").strip().upper() == "N" and r.get("document_type") != "credit_note"]


def _credit_2b_bars(rows) -> dict[str, int]:
    """GSTR-3B Table 4(D)(2), per head: the credit this period's GSTR-2B marks as not available (POST-A-064).

    GSTN's GSTR-3B FAQ, on what fills the row from 2B's Table 4 Part A: "Invoices and Debit Notes (including amendment) on which ITC is
    not available (Due to Section 16(4) Rule and POS is in supplier's state)". A credit note is not one of them. The same documents are
    kept out of the Rule 36(4) ceiling by `_2a_counting_towards_the_cap`, so they are in 4(A) nowhere. An AMENDED document is left out
    and named (`_undeclarable_rows`): the form declares the difference it makes and the file carries it whole."""
    barred = [r for r in _2b_barred(rows) if not r.get("is_amendment")]
    return {h: sum(int(r.get(f"{h}_paise") or 0) for r in barred) for h in ("igst", "cgst", "sgst", "cess")}


def _documents_the_recon_never_saw(bills, reconciled_at_by_period) -> set:
    """The bill ids recorded AFTER their own period's 2B was reconciled.

    `gst_2b_reconciliation_service.read_book_bills` matches against exactly the
    bills whose supplier's date falls in the period it is reconciling, at the moment
    it runs (POST-A-964: a bill that came late is asked of the month of its
    INVOICE). So a bill's examiner is its own month's reconciliation and no
    other, and a bill entered after that ran was never looked at — its absence
    from the match map is silence, not evidence. See
    `domain/gst/rule_36_4.NOT_ASSESSED_REASON`.

    `created_at` and NOT `updated_at`: a payment allocation, a TDS correction
    and a status change all move `updated_at` without touching anything
    §16(2)(aa) matches on, so using it would report most of a busy client's
    register as unexamined and make the whole pass inert.

    A bill with NO `created_at` is treated as unexamined — the safe direction,
    and the direction an in-memory double that does not stamp one produces.

    THE TWO INSTANTS ARE PARSED, NOT COMPARED AS STRINGS. Both come out of
    PostgREST in the same shape today, so `>` on the text happens to work — but
    `...T10:00:00+00:00` and `...T10:00:00Z` are the same instant and `+` sorts
    before `Z`, so one day a timestamp written the other way round would read
    as EARLIER than an instant it is equal to, and a bill would silently change
    verdict. An unparseable value is read as unexamined, which is the direction
    that cannot cost the client credit.
    """
    out = set()
    for b in bills:
        bid = str(b.get("id") or "")
        if not bid:
            continue
        bill_date = supplier_date.document_day(b) or ""
        # MMYYYY, the key every period-scoped table here uses.
        period = f"{bill_date[5:7]}{bill_date[0:4]}" if len(bill_date) >= 7 else ""
        when = _as_instant(reconciled_at_by_period.get(period))
        created = _as_instant(b.get("created_at"))
        # A period with no reconciliation cannot reach here with the pass on —
        # `have_2b` is false for the whole window and `assess` withholds
        # nothing — so an absent timestamp means a header written without one.
        if created is None or when is None or created > when:
            out.add(bid)
    return out


def _as_instant(value) -> Optional[datetime]:
    """An ISO-8601 timestamp as a tz-aware instant, or None.

    A naive value is read as UTC: every timestamp in this schema is
    `timestamptz` and PostgREST renders one with its offset, so a naive one can
    only come from a double, and comparing an aware instant with a naive one
    raises rather than answering.
    """
    text = str(value or "").strip()
    if not text:
        return None
    try:
        got = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        # Not a timestamp. A timestamptz column always reads back as ISO text, so a stored instant never lands here: this is an absent value or a
        # hand-built one, and None says there is no instant.
        return None
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


def _two_b_by_document(rows) -> dict:
    """`{purchase_bill_id: TwoBDocument}` for the per-document §16(2)(aa) pass.

    A row with no `purchase_bill_id` matched no bill and is simply absent from
    the map — `rule_36_4.assess` reads an absent key as "2B does not carry
    this document", which is what it means. The other direction is the one that
    needs care and is handled in the module: a bill with no 2B row at all is
    `not_in_2b`, and a bill whose row says `itcavl` N is `blocked_by_2b`.

    Several 2B rows may name one bill — a supplier who filed the same invoice
    in two periods of a QRMP quarter, or an amendment (`b2ba`). Their tax is
    SUMMED and the document counts as blocked if ANY row blocks it, because a
    single refusal is the portal refusing that credit however many rows carry
    it.
    """
    out: dict = {}
    for r in rows:
        bill = r.get("purchase_bill_id")
        if not bill:
            continue
        key = str(bill)
        blocked = (r.get("itc_available") or "").strip().upper() == "N"
        prev = out.get(key)
        if prev is None:
            out[key] = rule_36_4.TwoBDocument(
                matched=True,
                itc_available="N" if blocked else "Y",
                reason_code=str(r.get("itc_unavailable_reason_code") or ""),
                igst_paise=int(r.get("igst_paise") or 0),
                cgst_paise=int(r.get("cgst_paise") or 0),
                sgst_paise=int(r.get("sgst_paise") or 0),
                cess_paise=int(r.get("cess_paise") or 0))
            continue
        was_blocked = prev.itc_available == "N"
        out[key] = rule_36_4.TwoBDocument(
            matched=True,
            itc_available="N" if (was_blocked or blocked) else "Y",
            reason_code=(prev.reason_code
                         or str(r.get("itc_unavailable_reason_code") or "")),
            igst_paise=prev.igst_paise + int(r.get("igst_paise") or 0),
            cgst_paise=prev.cgst_paise + int(r.get("cgst_paise") or 0),
            sgst_paise=prev.sgst_paise + int(r.get("sgst_paise") or 0),
            cess_paise=prev.cess_paise + int(r.get("cess_paise") or 0))
    return out


def _customers_for_3b(db, firm_id, rows) -> dict:
    """id -> customer, for the Table 3.2 recipient split."""
    ids = {r.get("customer_id") for r in rows if r.get("customer_id")}
    if not ids:
        return {}
    got = (db.table("customers").select("id, gstin, state_code")
           .eq("firm_id", firm_id).in_("id", list(ids)).execute().data) or []
    return {c["id"]: c for c in got}


def _recipient_type(cust: dict | None) -> str:
    """Which Table 3.2 column a recipient belongs in, if any.

    A GSTIN means registered, and 3.2 does not report ordinary registered
    recipients. Composition dealers and UIN holders also hold a number, so on
    this platform's data they cannot be told apart from any other registered
    recipient — nothing records that a customer is one. They therefore never
    reach comp_details or uin_details, which stay empty. That is a data gap,
    not a classification the code is getting wrong.
    """
    return "registered" if (cust or {}).get("gstin") else "unregistered"


# ── GSTR-3B detail: the documents behind each figure ─────────────────────────
#
# WHY THIS EXISTS
#   Asked for by name, from experience of UK VAT under MTD: there you get a VAT
#   Return (the nine boxes) AND a VAT Detail report listing every transaction
#   behind each box. PracticeSync had the first and not the second.
#
#   GSTR-1 already has it — the firm-level screen lists B2B, B2CS, B2CL and HSN
#   invoice by invoice. GSTR-3B had nothing at all: a CA could see ITC of
#   Rs 54,32,625.99 and had no way to ask which 54 bills that was. The summary
#   is what gets filed; the detail is what gets CHECKED before filing, and it
#   was the half that did not exist.
#
# WHY IT REUSES THE RETURN'S OWN FETCHERS RATHER THAN QUERYING AFRESH
#   A detail report that disagrees with the summary it sits under is worse than
#   no detail report: it turns one trusted figure into two untrusted ones. So
#   this calls _posted_sales, _posted_bills and the rest — the same functions
#   gstr3b_from_books calls, with the same period bounds and the same status
#   rules, including the awkward ones (a bill cancelled AFTER period end still
#   belongs to 4(A); a bill cancelled DURING it is a 4(B)(1) reversal).
#
#   It also returns its own total, so the screen can print the detail's sum
#   beside the summary's figure. If they ever drift, it is visible on the
#   screen rather than discovered at a notice.
#
# ON THE REPORTING PERFORMANCE RULE (CLAUDE.md)
#   "What crosses the wire must be proportional to the size of the ANSWER."
#   Here the answer IS the documents, so returning them is the point — but only
#   ONE line is fetched per request, scoped to one period. Apex's April is 347
#   invoices for 3.1(a) or 54 bills for 4(A); nothing walks the ledger.

GSTR3B_DETAIL_LINES = ("3.1a", "3.1d", "4A", "4B1", "4B2")


def _detail_row(doc: dict, kind: str, no_field: str, date_field: str,
                party: str = "", sign: int = 1) -> dict:
    """One line of a detail report, in the shape the screen renders.

    `sign` is -1 for a credit note: it REDUCES the figure it sits under, and a
    detail report that lists a reduction as a positive number does not add up to
    the summary above it.
    """
    taxable = int(doc.get("taxable_amount_paise") or 0) * sign
    igst = int(doc.get("igst_paise") or 0) * sign
    cgst = int(doc.get("cgst_paise") or 0) * sign
    sgst = int(doc.get("sgst_paise") or 0) * sign
    return {
        "id": doc.get("id"),
        "kind": kind,
        "document_no": doc.get(no_field) or "",
        # A bill is named by the day on its supplier's invoice; `booked_on` is there only where it entered the books later (POST-A-964).
        "document_date": (supplier_date.document_day(doc) or "") if date_field == "bill_date" else str(doc.get(date_field) or "")[:10],
        "booked_on": str(doc["bill_date"])[:10] if supplier_date.came_late(doc) else None,
        "party": party,
        "taxable_paise": taxable,
        "igst_paise": igst,
        "cgst_paise": cgst,
        "sgst_paise": sgst,
        "tax_paise": igst + cgst + sgst,
        "status": doc.get("status") or "",
    }


def _party_ids(rows: list[dict], fk: str) -> list[str]:
    return sorted({r.get(fk) for r in rows if r.get(fk)})


_PARTY_CHUNK = 200


def _customer_names(db, firm_id: str, rows: list[dict]) -> dict:
    """{id: name} for the customers on these documents.

    Spelled out per table rather than parameterised on the table name, and that
    is not stylistic: tests/test_backend_columns_exist_pg.py reads select lists
    against the real schema, and `db.table(table)` with a variable is invisible
    to it. A column renamed out from under a dynamic reference fails in
    production instead of in CI, which is the whole point of that check.

    One query for the ids actually present, not the whole party list — a client
    with 4,000 customers and 54 bills fetches 54 names.
    """
    ids = _party_ids(rows, "customer_id")
    out: dict = {}
    for i in range(0, len(ids), _PARTY_CHUNK):
        got = (db.table("customers").select("id, name")
               .eq("firm_id", firm_id).in_("id", ids[i:i + _PARTY_CHUNK])
               .execute().data) or []
        out.update({r["id"]: r.get("name") or "" for r in got})
    return out


def _vendor_names(db, firm_id: str, rows: list[dict]) -> dict:
    """{id: name} for the vendors on these documents. See _customer_names."""
    ids = _party_ids(rows, "vendor_id")
    out: dict = {}
    for i in range(0, len(ids), _PARTY_CHUNK):
        got = (db.table("vendors").select("id, name")
               .eq("firm_id", firm_id).in_("id", ids[i:i + _PARTY_CHUNK])
               .execute().data) or []
        out.update({r["id"]: r.get("name") or "" for r in got})
    return out


def _reverse_charge_registrations(db, firm_id: str, client_id: str, rows: list[dict]) -> dict:
    """{document id: registered | unregistered | unrecorded}, for the reverse-charge ones: whether the supplier was registered when the supply was made.

    `rcm_documents.registration_of` is the rule: the day a registration ended, then a valid GSTIN, then what the CA recorded on the supplier. A note is about the
    supply its bill was for, so one that names a bill is judged on that bill's day: a return of goods bought while the supplier was registered takes the credit back
    out of the row it went into."""
    from domain.gst.rcm_documents import day_of, registration_of
    documents = [r for r in rows if r.get("is_reverse_charge") and r.get("id")]
    suppliers = _reverse_charge_suppliers(db, firm_id, client_id, documents)
    against = sorted({str(r["purchase_bill_id"]) for r in documents if r.get("purchase_bill_id")
                      and (suppliers.get(r.get("vendor_id")) or {}).get("gst_registration_ended_on")})
    bill_days = {str(b["id"]): supplier_date.document_day(b) for b in fetch_all_in(
        lambda: db.table("purchase_bills").select("id, bill_date, supplier_invoice_date").eq("firm_id", firm_id).eq("client_id", client_id), "id", against,
        label="gst_return.notes_bills")} if against else {}
    out: dict = {}
    for r in documents:
        vendor = suppliers.get(r.get("vendor_id"))
        if vendor is not None:
            day = bill_days.get(str(r.get("purchase_bill_id"))) or supplier_date.document_day(r) or r.get("debit_note_date") or r.get("credit_note_date")
            out[str(r["id"])] = registration_of(vendor, day_of(day))[0]
    return out


def _reverse_charge_suppliers(db, firm_id: str, client_id: str, rows: list[dict]) -> dict:
    """{vendor id: the supplier's row}, for the suppliers of these documents' reverse-charge supplies only."""
    ids = _party_ids([r for r in rows if r.get("is_reverse_charge")], "vendor_id")
    out: dict = {}
    for i in range(0, len(ids), _PARTY_CHUNK):
        got = (db.table("vendors").select("id, name, gstin, gst_registration_status, gst_registration_ended_on")
               .eq("firm_id", firm_id).eq("client_id", client_id).in_("id", ids[i:i + _PARTY_CHUNK])
               .execute().data) or []
        out.update({r["id"]: r for r in got})
    return out


def gstr3b_detail(db, firm_id: str, client_id: str, period: str, line: str,
                  frequency: Optional[str] = None, gstin: Optional[str] = None) -> dict:
    """`_gstr3b_detail` for the registration `gstin` names (None: the main one), so the drill-down lists the documents its own
    return declares (POST-B-091)."""
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin):
        return _gstr3b_detail(db, firm_id, client_id, period, line, frequency)


def _gstr3b_detail(db, firm_id: str, client_id: str, period: str, line: str,
                   frequency: Optional[str] = None) -> dict:
    """The documents behind one GSTR-3B line, with their own total.

    line is one of GSTR3B_DETAIL_LINES:
      3.1a  outward taxable supplies — invoices and sales debit notes, less credit notes
      3.1d  inward supplies liable to reverse charge — the bills and notes carrying it
      4A    ITC available — purchase bills, gross of any s.17(5) blocked portion
      4B1   permanent reversals — bills cancelled in the period, and blocked credit
      4B2   reclaimable reversals — the ITC reversal register

    `frequency` is the REGISTRATION's own — the detail has to cover the same
    window as the summary it explains, or a QRMP client is shown one month of
    documents behind a quarter's figure and told the two do not agree (GST-11).
    """
    if line not in GSTR3B_DETAIL_LINES:
        raise ValueError(f"unknown GSTR-3B line {line!r}; expected one of {GSTR3B_DETAIL_LINES}")

    window = return_period.resolve(period, frequency)
    start, end = window.start, window.end
    rows: list[dict] = []

    if line == "3.1a":
        invoices = _posted_sales(db, firm_id, client_id, start, end)
        sdns = _issued_sales_debit_notes(db, firm_id, client_id, start, end)
        cns = _issued_credit_notes(db, firm_id, client_id, start, end)
        names = _customer_names(db, firm_id, invoices + sdns + cns)
        rows += [_detail_row(i, "Invoice", "invoice_no", "invoice_date",
                             names.get(i.get("customer_id"), "")) for i in invoices]
        rows += [_detail_row(d, "Debit note", "debit_note_no", "debit_note_date",
                             names.get(d.get("customer_id"), "")) for d in sdns]
        # CGST §34: a credit note reduces outward tax, so it carries a minus.
        rows += [_detail_row(c, "Credit note", "credit_note_no", "credit_note_date",
                             names.get(c.get("customer_id"), ""), sign=-1) for c in cns]
        # A bank receipt the CA marked as carrying GST is in 3.1(a) too
        # (BANK-24), so it is in the listing under it.
        rows += _bank_detail_rows(db, firm_id, client_id, start, end, inward=False)

    elif line == "3.1d":
        # Inward supplies liable to reverse charge — §9(3)/(4). The documents
        # are the same purchase bills and notes 4(A) lists, filtered to the ones
        # carrying the charge. Listed because a CA reconciling 3.1(d) needs to
        # know WHICH vendors put them there — an RCM figure with no documents
        # behind it is the one line of the return nobody can check, and it is
        # also the line whose tax cannot be paid from credit (§49(4) with
        # §2(82)), so getting it wrong costs cash rather than credit.
        bills = [b for b in _posted_bills(db, firm_id, client_id, start, end)
                 if bool(b.get("is_reverse_charge"))]
        dns = [d for d in _issued_debit_notes(db, firm_id, client_id, start, end)
               if bool(d.get("is_reverse_charge"))]
        pcns = [c for c in _issued_purchase_credit_notes(db, firm_id, client_id, start, end)
                if bool(c.get("is_reverse_charge"))]
        names = _vendor_names(db, firm_id, bills + dns + pcns)
        rows += [_detail_row(b, "Bill", "bill_no", "bill_date",
                             names.get(b.get("vendor_id"), "")) for b in bills]
        rows += [_detail_row(d, "Debit note", "debit_note_no", "debit_note_date",
                             names.get(d.get("vendor_id"), "")) for d in dns]
        rows += [_detail_row(c, "Credit note", "credit_note_no", "credit_note_date",
                             names.get(c.get("vendor_id"), ""), sign=-1) for c in pcns]

    elif line == "4A":
        bills = _posted_bills(db, firm_id, client_id, start, end)
        dns = _issued_debit_notes(db, firm_id, client_id, start, end)
        pcns = _issued_purchase_credit_notes(db, firm_id, client_id, start, end)
        names = _vendor_names(db, firm_id, bills + dns + pcns)
        rows += [_detail_row(b, "Bill", "bill_no", "bill_date",
                             names.get(b.get("vendor_id"), "")) for b in bills]
        rows += [_detail_row(d, "Debit note", "debit_note_no", "debit_note_date",
                             names.get(d.get("vendor_id"), "")) for d in dns]
        rows += [_detail_row(c, "Credit note", "credit_note_no", "credit_note_date",
                             names.get(c.get("vendor_id"), ""), sign=-1) for c in pcns]
        rows += _bank_detail_rows(db, firm_id, client_id, start, end, inward=True)

    elif line == "4B1":
        cancelled = _bills_cancelled_in(db, firm_id, client_id, start, end)
        names = _vendor_names(db, firm_id, cancelled)
        rows += [_detail_row(b, "Cancelled bill", "bill_no", "bill_date",
                             names.get(b.get("vendor_id"), "")) for b in cancelled]
        # §17(5) blocked credit is a portion of a LIVE bill, not a document of
        # its own, so it is listed against the bill that carries it.
        for b in _posted_bills(db, firm_id, client_id, start, end):
            blocked_i = int(b.get("ineligible_itc_igst_paise") or 0)
            blocked_c = int(b.get("ineligible_itc_cgst_paise") or 0)
            blocked_s = int(b.get("ineligible_itc_sgst_paise") or 0)
            if blocked_i + blocked_c + blocked_s == 0:
                continue
            vend = _vendor_names(db, firm_id, [b])
            rows.append({
                "id": b.get("id"),
                "kind": "Blocked ITC (s.17(5))",
                "document_no": b.get("bill_no") or "",
                "document_date": supplier_date.document_day(b) or "",
                "party": vend.get(b.get("vendor_id"), ""),
                "taxable_paise": 0,
                "igst_paise": blocked_i,
                "cgst_paise": blocked_c,
                "sgst_paise": blocked_s,
                "tax_paise": blocked_i + blocked_c + blocked_s,
                "status": b.get("status") or "",
            })
        # And a bank payment the CA marked blocked under s.17(5) (POST-A-615): its whole tax is the blocked part.
        rows += [{**r, "kind": "Blocked ITC (s.17(5)), bank payment", "taxable_paise": 0}
                 for r in _bank_detail_rows(db, firm_id, client_id, start, end, inward=True, blocked_only=True)]
        # And the blocked part of a purchase note's tax (POST-A-459, migration 685), with the note's sign: a return to the supplier
        # takes blocked credit out, the supplier's increase adds it.
        for kind, notes, number, day, sign in (
                ("Blocked ITC (s.17(5)), debit note", _issued_debit_notes(db, firm_id, client_id, start, end),
                 "debit_note_no", "debit_note_date", -1),
                ("Blocked ITC (s.17(5)), credit note", _issued_purchase_credit_notes(db, firm_id, client_id, start, end),
                 "credit_note_no", "credit_note_date", 1)):
            for n in notes:
                blocked_i = sign * int(n.get("ineligible_itc_igst_paise") or 0)
                blocked_c = sign * int(n.get("ineligible_itc_cgst_paise") or 0)
                blocked_s = sign * int(n.get("ineligible_itc_sgst_paise") or 0)
                if blocked_i == blocked_c == blocked_s == 0:
                    continue
                vend = _vendor_names(db, firm_id, [n])
                rows.append({
                    "id": n.get("id"), "kind": kind, "document_no": n.get(number) or "",
                    "document_date": str(n.get(day) or "")[:10], "party": vend.get(n.get("vendor_id"), ""),
                    "taxable_paise": 0, "igst_paise": blocked_i, "cgst_paise": blocked_c, "sgst_paise": blocked_s,
                    "tax_paise": blocked_i + blocked_c + blocked_s, "status": n.get("status") or "",
                })

    elif line == "4B2":
        from services import itc_register_service
        reg = itc_register_service.for_periods(
            db, firm_id, client_id, list(window.months))
        for r in reg.get("reversals", []):
            i, c, sg = (int(r.get("igst_paise") or 0), int(r.get("cgst_paise") or 0),
                        int(r.get("sgst_paise") or 0))
            rows.append({
                "id": r.get("id"),
                "kind": f"Reversal ({r.get('reason_code')})",
                "document_no": str(r.get("journal_entry_id") or "")[:8],
                "document_date": _ist_day_text(r.get("created_at")),
                "party": r.get("notes") or "",
                "taxable_paise": 0,
                "igst_paise": i, "cgst_paise": c, "sgst_paise": sg,
                "tax_paise": i + c + sg,
                "status": "registered",
            })

    rows.sort(key=lambda r: (r["document_date"], r["document_no"]))
    return {
        "period": window.key,
        "period_window": window.as_dict(),
        "line": line,
        "rows": rows,
        "count": len(rows),
        # The detail's own arithmetic, for the screen to print beside the
        # summary figure. Two numbers that must match, shown together.
        "total_taxable_paise": sum(r["taxable_paise"] for r in rows),
        "total_igst_paise": sum(r["igst_paise"] for r in rows),
        "total_cgst_paise": sum(r["cgst_paise"] for r in rows),
        "total_sgst_paise": sum(r["sgst_paise"] for r in rows),
        "total_tax_paise": sum(r["tax_paise"] for r in rows),
    }


def _bank_detail_rows(db, firm_id, client_id, start, end, *, inward: bool, blocked_only: bool = False) -> list[dict]:
    """The declared bank lines behind 4(A) or 3.1(a), as detail rows.

    THE DETAIL HAS TO ADD UP TO THE SUMMARY — that is the whole contract of
    `gstr3b_detail`, and a figure the return now carries and the drill-down
    does not turns one trusted number into two untrusted ones. Built from the
    same `bank_charge_gst.declared_gst` the return uses, off the same fetch.

    `document_no` is deliberately EMPTY, and that is the finding in one field:
    a bank line has no supplier invoice number, which is exactly why
    §16(2)(aa) cannot be evidenced for it. Writing the transaction's own id
    there would read as a document reference the supplier issued.
    """
    declared = bank_charge_gst.declared_gst(
        _bank_lines_declaring_gst(db, firm_id, client_id, start, end))
    out: list[dict] = []
    for chg in (declared.inward if inward else declared.outward):
        if blocked_only and not chg.is_blocked:
            continue
        sp = chg.split
        out.append({
            "id": chg.transaction_id,
            "kind": "Bank charge" if inward else "Bank receipt",
            "document_no": "",
            "document_date": chg.transaction_date,
            "party": chg.description,
            "taxable_paise": sp.taxable_paise,
            "igst_paise": sp.igst_paise,
            "cgst_paise": sp.cgst_paise,
            "sgst_paise": sp.sgst_paise,
            "tax_paise": sp.tax_paise,
            "status": "posted",
        })
    return out


#: A figure that could not be read is not one that nobody recorded, and the sentences below it say "not recorded" (POST-A-998).
TURNOVER_NOT_READ = ("The client's aggregate turnover could not be read just now. Where this return says it is not recorded, open the return again before "
                     "recording it.")


def _late_fee_turnover(db, firm_id: str, client_id: str,
                       period: str) -> tuple[Optional[int], Optional[str]]:
    """(the turnover that bands §47's CAP, or None where none is recorded; `TURNOVER_NOT_READ` where it could not be read).

    THE SAME FIGURE AND THE SAME HOP the HSN-digit requirement uses — CGST
    §2(6) aggregate turnover for the PRECEDING financial year, resolved through
    `client_gst_turnover_service.turnover_governing_period` so the "which year
    governs" rule lives in one place. It is NOT
    `highest_turnover_within_rule_48_4`, which is a RATCHET across every year
    since 2017-18 because Rule 48(4) reads "any preceding financial year";
    Notification 19/2021 reads on the preceding year alone, so a client who
    shrinks falls back to a lower cap.

    FAILS TO None, NEVER TO ZERO. Zero is a real turnover meaning "below every
    band", which is exactly the mistake `lib/data/gst.ts` made with the HSN
    requirement — it sent `aggregate_turnover_paise: 0` and every client was
    silently told HSN was optional. None is the third state, which the engine
    asks about wherever the fee turns on it.
    """
    try:
        period_start = date(int(period[2:]), int(period[:2]), 1)
    except (ValueError, IndexError):
        # FAILS TO None, NEVER TO ZERO (docstring): no readable period, no turnover.
        return None, None
    try:
        return client_gst_turnover_service.turnover_governing_period(
            db, firm_id, client_id, period_start.isoformat()), None
    except Exception as exc:
        # A failed lookup must not fail the return, which then says that the
        # figure could not be read.
        capture_soft_failure(exc, operation="gst.late_fee_turnover",
                             client_id=str(client_id), period=str(period))
        return None, TURNOVER_NOT_READ


INTEREST_NEEDS_THE_CASH_FIGURE = (
    "Interest is charged on the tax paid in cash (CGST Act s.50(1), Rule 88B(1)), and that is not worked out until the opening balance of the "
    "electronic credit ledger is recorded.")


QUARTERLY_DUE_DATE_NEEDS_THE_STATE = (
    "A quarterly GSTR-3B is due on the 22nd in some States and on the 24th in the others (Rule 61), and the registration's State is not recorded, so how late this "
    "return is cannot be said. Record the State on the registration.")
INTEREST_IS_NOT_IN_THE_FILE = "Table 5.1 of this file says 0 for interest because the interest is not worked out yet. "


def late_filing_block(result, period: str, filed_on,
                       frequency: Optional[str] = None,
                       state_code: Optional[str] = None,
                       aggregate_turnover_paise: Optional[int] = None,
                       cash_in_ledger: "dict[str, int] | None" = None) -> dict:
    """§50 interest and the §47 refusal, for one period (GST-21).

    `available: false` where no filing date was given, so a screen can say
    "tell me when you filed and I will compute it" rather than showing a nil
    that reads as "nothing is owed".

    The interest is computed PER HEAD off `cash_payable_*`, which is what
    Rule 88B(1) charges on. `domain/gst/late_filing` explains why using the
    gross output tax instead would demand several times what is due.

    THE DUE DATE IS THE REGISTRATION'S OWN (GST-11). A QRMP filer's GSTR-3B is
    due the 22nd or 24th of the month after the QUARTER, not the 20th of the
    month after `period` — so quoting the monthly date here would run the
    §50(1) clock from up to two months too early and demand interest from a
    taxpayer who is not late at all. `compliance_engine.gstr3b_due_date` is the
    one authority for both and is asked with the frequency rather than
    restated. Where a quarterly registration's STATE is not recorded the due date
    is not known (the 22nd in some States and the 24th in the others), so
    nothing is worked out and the answer asks for it (POST-A-998); the 22nd was
    taken until then.
    """
    if filed_on is None or len(period) != 6 or not period.isdigit():
        return {
            "available": False,
            "reason": ("Interest and the late fee are computed once the filing "
                       "date is known. A return being prepared has none, and "
                       "using today's date would give the figure a value that "
                       "changes every day the return is not filed."),
        }
    from services.compliance_engine import MONTHLY, QUARTERLY, gst_state_category
    from domain.compliance import dates_in_force
    from domain.compliance.due_date_extensions import CLOCK_INTEREST, CLOCK_LATE_FEE
    from domain.gst import late_filing as _lf

    freq = QUARTERLY if (frequency or "").strip().lower() == QUARTERLY else MONTHLY
    if freq == QUARTERLY and gst_state_category(state_code) is None:
        return {"available": False, "reason": QUARTERLY_DUE_DATE_NEEDS_THE_STATE}
    # The date in force, a recorded extension included (POST-A-624). Interest and the late fee each run from their own clock, which
    # an extension moves only where its notification says so; otherwise from the rule's date, and the answer says which.
    py, pm = int(period[2:]), int(period[:2])
    due = dates_in_force.gstr3b(py, pm, freq, state_code)
    interest_from = dates_in_force.gstr3b(py, pm, freq, state_code, clock=CLOCK_INTEREST)
    fee_from = dates_in_force.gstr3b(py, pm, freq, state_code, clock=CLOCK_LATE_FEE)
    heads = [
        ("igst", result.cash_payable_igst),
        ("cgst", result.cash_payable_cgst),
        ("sgst", result.cash_payable_sgst),
        ("cess", result.cash_payable_cess),
    ]
    charges = []
    total = 0
    caveats: list[str] = []
    # Section 50(1) charges the tax paid in cash, so with no set-off there is nothing to charge it on and no figure is given (POST-A-998).
    # The late fee does not depend on it and is worked out all the same.
    cash_is_known = all(cash is not None for _, cash in heads)
    interest_gap = None if cash_is_known else INTEREST_NEEDS_THE_CASH_FIGURE
    for what, charged_from in (("interest", interest_from), ("late fee", fee_from)):
        note = dates_in_force.charged_from_note(what, due, charged_from)
        if note:
            caveats.append(note)
    period_start = date(int(period[2:]), int(period[:2]), 1)
    # The notifications that lowered the fee or the rate name a quarterly return by its quarter, so they are asked for its first month.
    first_month = dates_in_force.gst_period_start(py, pm, freq)
    for head, cash in heads if cash_is_known else []:
        c = _lf.interest_on_late_return(
            due_date=interest_from, filed_on=filed_on, cash_payable_paise=cash,
            period_start=first_month, quarterly=freq == QUARTERLY,
            preceding_turnover_paise=aggregate_turnover_paise, state_code=state_code,
            lying_in_cash_ledger_paise=(cash_in_ledger or {}).get(head) or 0)
        interest_gap = interest_gap or c.gap
        total += c.interest_paise or 0
        charges.append({"head": head, **c.as_dict()})
        for note in c.caveats:
            if note not in caveats:
                caveats.append(note)
    if total and interest_gap is None:
        caveats.extend(_lf.what_this_interest_does_not_read(filed_on, cash_ledger_given=cash_in_ledger is not None))
    # THE FY OF THE RETURN PERIOD, not of the due date. March 2026's 3B is due
    # on 20 April 2026, which falls in FY 2026-27 — so keying the late fee off
    # the due date would look up the wrong year's notification on every March
    # return, which is the one month a firm files late most often.
    # THE CAP IS BANDED BY AGGREGATE TURNOVER AND THE PER-DAY RATE IS NOT
    # (Notification 19/2021-CT). `None` is a real third state: the engine then
    # gives a fee only where every cap comes to the same one, and otherwise asks
    # for the turnover — CGST §2(6) turnover is PAN-level and all-India and
    # cannot be derived from one client's books.
    # NIL IS "the total amount of central tax payable in the said return is nil" (76/2018 and 19/2021): Table 6.1's payable column, before
    # credit pays any of it, so a return whose tax the credit ledger covers is not nil and an inter-State supplier's can be. It was never
    # passed, so a nil return was charged Rs 50 a day where the notification gives Rs 20 (POST-A-763).
    central_tax_payable = max(result.outward_taxable_cgst, 0) + result.rcm_cgst + result.operator_cash_cgst
    fee = _lf.late_fee(return_type="gstr3b",
                       financial_year=ist_fy_label(period_start.isoformat()),
                       due_date=fee_from, filed_on=filed_on,
                       is_nil_return=central_tax_payable == 0,
                       tax_period_start=first_month, quarterly=freq == QUARTERLY,
                       aggregate_turnover_paise=aggregate_turnover_paise, state_code=state_code)
    return {
        "available": True,
        "due_date": due.isoformat(),
        "filed_on": filed_on.isoformat(),
        "days_late": _lf.days_late(due, filed_on),
        "interest_by_head": charges if interest_gap is None else [],
        "interest_total_paise": total if interest_gap is None else None,
        "interest_gap": interest_gap,
        # A computed fee for any year `LATE_FEE_RATES` holds (FY 2017-18 to
        # 2026-27 for GSTR-3B); a dict with `refused` for a year it does not,
        # whose sentence names the range that IS held.
        "late_fee": fee if isinstance(fee, dict) else fee.as_dict(),
        "caveats": caveats,
    }


def _outward_transactions(db, firm_id: str, client_id: str,
                          start: str, end: str,
                          bank_gst: "bank_charge_gst.BankGSTOnTheReturn | None" = None,
                          disposals: "Iterable | None" = None,
                          ) -> "list[SalesTransaction]":
    """Every outward document of the period, as the computer wants to see it.

    MOVED here rather than copied (FA-19). Two callers need the outward side
    now: `gstr3b_from_books`, which has always built it inline, and
    `outward_turnover`, which Rule 43 asks for E and F. Two constructions of
    one list is how a return and a working come to disagree about what was
    supplied, and this one is not trivial — a note inherits its parent
    invoice's classification (CGST §34), a sales debit note is signed the
    other way from a credit note, and the recipient type feeds Table 3.2.
    """
    invoices_3b = _posted_sales(db, firm_id, client_id, start, end)
    cust_3b = _customers_for_3b(db, firm_id, invoices_3b)

    sales: list[SalesTransaction] = []
    for inv in invoices_3b:
        cust = cust_3b.get(inv.get("customer_id"))
        operator = _through_an_operator(inv, start, ecommerce_operator.TABLE_3_1_1_FROM)
        sales.append(SalesTransaction(
            transaction_type="sales_invoice",
            taxable_amount_paise=int(inv.get("taxable_amount_paise") or 0),
            cgst_paise=int(inv.get("cgst_paise") or 0),
            sgst_paise=int(inv.get("sgst_paise") or 0),
            igst_paise=int(inv.get("igst_paise") or 0),
            cess_paise=int(inv.get("cess_paise") or 0),
            # The place of supply is read as `_to_gstr1` reads it, so the two returns ask one question.
            ecommerce_supply=operator["ecommerce_supply"],
            supply_type=operator.get("supply_type") or _supply_type_on_the_gstr3b(
                inv.get("supply_type"), inv.get("invoice_type"),
                inv.get("supply_state_code") or (cust or {}).get("state_code"),
                cgst_paise=inv.get("cgst_paise"), sgst_paise=inv.get("sgst_paise"),
                cess_paise=inv.get("cess_paise")),
            is_reverse_charge=bool(inv.get("is_reverse_charge", False)),
            # Table 3.2 — the breakdown of 3.1(a) by recipient and place of
            # supply. supply_state_code is where the supply is made TO.
            is_interstate=bool(inv.get("is_interstate", False)),
            place_of_supply=str(inv.get("supply_state_code") or "")[:2],
            recipient_type=_recipient_type(cust),
        ))
    # Notes inherit their classification from the invoice they adjust (CGST §34)
    # — see _classification_by_parent_invoice.
    cns_3b = _issued_credit_notes(db, firm_id, client_id, start, end)
    sdns_3b = _issued_sales_debit_notes(db, firm_id, client_id, start, end)
    note_parents = _classification_by_parent_invoice(db, firm_id, client_id, cns_3b + sdns_3b)
    for cn in cns_3b:
        cls = _note_classification(cn, note_parents)
        operator = _through_an_operator(cls, start, ecommerce_operator.TABLE_3_1_1_FROM)
        sales.append(SalesTransaction(
            transaction_type="credit_note",
            taxable_amount_paise=int(cn.get("taxable_amount_paise") or 0),
            cgst_paise=int(cn.get("cgst_paise") or 0),
            sgst_paise=int(cn.get("sgst_paise") or 0),
            igst_paise=int(cn.get("igst_paise") or 0),
            cess_paise=int(cn.get("cess_paise") or 0),
            ecommerce_supply=operator["ecommerce_supply"],
            supply_type=operator.get("supply_type") or _supply_type_on_the_gstr3b(
                cls["supply_type"], cls["invoice_type"], cls["place_of_supply"],
                cgst_paise=cn.get("cgst_paise"), sgst_paise=cn.get("sgst_paise"),
                cess_paise=cn.get("cess_paise")),
            is_reverse_charge=cls["is_reverse_charge"],
        ))
    # Sales debit notes (sales_debit_notes table) INCREASE what the customer owes
    # (CGST Act §34(3)) — e.g. an undercharge correction — so they add to output
    # tax exactly like an invoice. compute_gstr3b only special-cases
    # transaction_type == "credit_note" (sign -1); anything else, including
    # "debit_note", is added at sign +1. Omitting these previously understated
    # every from-books GSTR-3B's output tax whenever a sales debit note was
    # issued, and silently broke the GL reconciliation below (task, 2026-07-24).
    for sdn in sdns_3b:
        cls = _note_classification(sdn, note_parents)
        operator = _through_an_operator(cls, start, ecommerce_operator.TABLE_3_1_1_FROM)
        sales.append(SalesTransaction(
            transaction_type="debit_note",
            taxable_amount_paise=int(sdn.get("taxable_amount_paise") or 0),
            cgst_paise=int(sdn.get("cgst_paise") or 0),
            sgst_paise=int(sdn.get("sgst_paise") or 0),
            igst_paise=int(sdn.get("igst_paise") or 0),
            cess_paise=int(sdn.get("cess_paise") or 0),
            ecommerce_supply=operator["ecommerce_supply"],
            supply_type=operator.get("supply_type") or _supply_type_on_the_gstr3b(
                cls["supply_type"], cls["invoice_type"], cls["place_of_supply"],
                cgst_paise=sdn.get("cgst_paise"), sgst_paise=sdn.get("sgst_paise"),
                cess_paise=sdn.get("cess_paise")),
            is_reverse_charge=cls["is_reverse_charge"],
        ))
    # A receipt into the bank on which the CA declared GST is an OUTWARD supply
    # the client made (CGST Act §9), and `charge_gst.build_inclusive_lines`
    # already credits GST Output for it — so the liability is in the ledger
    # whether or not the return declares it. Declared here, in the one place
    # both the return and Rule 43's turnover read, so a working and its return
    # cannot disagree about what was supplied.
    #
    # It reaches Table 3.1(a) and never Table 3.2: a bank line records no
    # recipient state and no recipient class, and the SalesTransaction defaults
    # (`place_of_supply=""`, `recipient_type="registered"`) keep it out by
    # construction. Do not helpfully fill those in — 3.2 is "of the supplies
    # shown in 3.1(a)" broken down by facts the books do not hold.
    # `bank_gst` is passed by `gstr3b_from_books`, which needs the same answer
    # for the INWARD side and the caveats: one Singapore-to-Mumbai round trip
    # instead of two for a figure that cannot differ between them. Fetched here
    # when nobody supplied it, so `outward_turnover` stays a one-argument call.
    if bank_gst is None:
        bank_gst = bank_charge_gst.declared_gst(
            _bank_lines_declaring_gst(db, firm_id, client_id, start, end))
    # The place of supply and the recipient's class, where the CA recorded both on the line (POST-A-615): that is what puts an
    # inter-State supply to an unregistered person, a composition dealer or a UIN holder into Table 3.2. A line without them keeps
    # the defaults and stays in 3.1(a) alone, as before.
    for out in bank_gst.outward:
        where: dict[str, Any] = ({"is_interstate": out.split.is_interstate, "place_of_supply": out.place_of_supply, "recipient_type": out.recipient_class}
                                 if out.place_of_supply and out.recipient_class else {})
        sales.append(SalesTransaction(
            transaction_type="bank_receipt",
            taxable_amount_paise=out.split.taxable_paise,
            cgst_paise=out.split.cgst_paise,
            sgst_paise=out.split.sgst_paise,
            igst_paise=out.split.igst_paise,
            cess_paise=0,
            supply_type="taxable",
            is_reverse_charge=False,
            **where,
        ))
    # An asset disposal is an outward supply too (FA-08b), and the disposal
    # journal already credits GST Output for it. Same argument as the bank
    # receipt above, same place: one list, so a working and a return cannot
    # disagree about what was supplied. And Table 3.1(a) only — a disposal
    # records no recipient state and no recipient class, so 3.2 would assert
    # what the books do not hold.
    if disposals is None:
        disposals, _ = section_18_6.outward_supplies(
            _disposals_declaring_gst(db, firm_id, client_id, start, end))
    for d in disposals:
        sales.append(SalesTransaction(
            transaction_type="asset_disposal",
            taxable_amount_paise=d.taxable_paise,
            cgst_paise=d.tax.cgst_paise,
            sgst_paise=d.tax.sgst_paise,
            igst_paise=d.tax.igst_paise,
            cess_paise=0,
            supply_type="taxable",
            is_reverse_charge=False,
        ))
    return sales


#: What the turnover working says when it has counted the client's own outward
#: reverse-charge supplies (POST-A-055). Worded for any reader of the figure:
#: Rule 42 and Rule 43 read it as F, CMP-08 as row 1.
OUTWARD_REVERSE_CHARGE_COUNTED = (
    "Turnover includes {amount} of outward supplies on which the recipient pays "
    "the tax under reverse charge. Section 2(112) leaves out of turnover in the "
    "State only the value of INWARD supplies on which tax is payable on reverse "
    "charge basis, so the client's own outward ones are counted.")


def outward_turnover(db, firm_id: str, client_id: str, period: str,
                     frequency: Optional[str] = None) -> dict:
    """E and F for one tax period — CGST Rule 42/43's turnover fractions.

    E is the "aggregate value of exempt supplies". §2(47) defines an exempt
    supply as one taxed at nil, wholly exempt under §11 of the CGST Act or §6
    of the IGST Act, AND a NON-TAXABLE supply — which §2(78) defines as one on
    which tax is not leviable at all. So nil-rated, exempt and non-GST are one
    figure here, not two.

    A ZERO-RATED SUPPLY IS NOT IN E, and that is the load-bearing exclusion.
    §16(1) of the IGST Act allows credit on a zero-rated supply expressly, and
    Rule 43(1)(b) names such supplies as being "other than exempted supplies".
    Putting an exporter's turnover in E would reverse the credit the export
    scheme exists to give back.

    F is "the total turnover in the State" — §2(112): taxable supplies, exempt
    supplies, exports and inter-State supplies of a person with the same PAN,
    excluding tax. Both are taxable VALUES, exclusive of GST, which is what the
    computer's `outward_*` figures already are.

    A SUPPLY THROUGH AN E-COMMERCE OPERATOR WHO PAYS THE TAX IS IN F (POST-B-094): the person who made it "shall account such services in his
    aggregate turnover ... for threshold consideration or any other purpose in the Act" (Circular 167/23/2021-GST, Q.4). What this client
    supplies AS the operator is not: GSTR-9 takes it off total turnover (row 5N, "4N + 5M - 4G - 4G1", Notification 12/2024-Central Tax), and the
    supplier counts it.

    AN OUTWARD SUPPLY THE RECIPIENT PAYS TAX ON IS IN F (POST-A-055). §2(112)
    leaves out "the value of inward supplies on which tax is payable by a
    person on reverse charge basis" and nothing else (read 18-12-2026 in the
    CGST Act consolidated to 28-09-2022, carried forward by the Finance Acts
    2023 to 2026), and Rule 43(1)(g) takes F as "the total turnover in the
    State of the registered person during the tax period". So a GTA's or an
    advocate's OWN outward supplies are turnover. `compute_gstr3b` left them
    out of `outward_taxable_value` until 24-12-2026 and they were added here;
    it now declares their value in Table 3.1(a), as the portal does (GSTN's
    GSTR-3B FAQs: 3.1(a) is filled from GSTR-1 Table 4B too), and keeps the
    figure apart as `outward_reverse_charge_value`, which is what is shown
    apart here as `reverse_charge_paise`. They are not in E: a supply taxed in
    the recipient's hands is a taxable supply, not an exempt one (§2(47)).

    Read through the SAME documents and the SAME computer that build GSTR-3B
    Table 3.1, so a Rule 43 working and the return it belongs to cannot
    disagree about what was supplied.

    `frequency` is the registration's — a QRMP client's Rule 43 working covers
    the same quarter its GSTR-3B does, or E and F measure one month against a
    reversal declared for three (GST-11).
    """
    window = return_period.resolve(period, frequency)
    start, end = window.start, window.end
    sales = _outward_transactions(db, firm_id, client_id, start, end)
    r = compute_gstr3b(sales, [], [], [], [])
    exempt = r.outward_nil_exempt + r.outward_non_gst
    # The client's own outward supplies on which the RECIPIENT pays tax: in
    # Table 3.1(a)'s value since 24-12-2026 and turnover all the same (see the
    # docstring), so they are inside `outward_taxable_value` and shown apart. A
    # note on a reverse-charge invoice inherits the flag from it (§34), so a
    # credit note takes the figure back down.
    rcm_out = r.outward_reverse_charge_value
    total = (r.outward_taxable_value + r.outward_zero_rated
             + r.outward_nil_exempt + r.outward_non_gst + r.through_operator_value)

    caveats: list[str] = []
    if rcm_out:
        caveats.append(OUTWARD_REVERSE_CHARGE_COUNTED.format(amount=rupee_text(rcm_out)))

    return {
        "period": window.key,
        "period_window": window.as_dict(),
        "exempt_paise": exempt,
        "total_paise": total,
        "breakdown": {
            "taxable_paise": r.outward_taxable_value - rcm_out,
            "zero_rated_paise": r.outward_zero_rated,
            "nil_exempt_paise": r.outward_nil_exempt,
            "non_gst_paise": r.outward_non_gst,
            "reverse_charge_paise": rcm_out,
            "through_an_operator_paise": r.through_operator_value,
        },
        "caveats": caveats,
    }


def _cmp_line_dict(line) -> dict:
    return {
        "taxable_value_paise": line.taxable_value_paise,
        "igst_paise": line.igst_paise,
        "cgst_paise": line.cgst_paise,
        "sgst_paise": line.sgst_paise,
        "cess_paise": line.cess_paise,
        "tax_paise": line.tax_paise,
    }


#: Said on a CMP-08 whose row 1 carries an outward reverse-charge supply
#: (POST-A-055). Neither s.10 nor Rule 7 says whether composition tax is due
#: on a supply the recipient pays tax on. FORM GST CMP-08 as substituted by
#: Notification 05/2026-Central Tax (para 27, in force 1 November 2026, read
#: 18-12-2026) takes no composition tax on a service supplied through an
#: e-commerce operator who pays the tax under s.9(5) (its row 1(b) and
#: instruction 3C) and says nothing of a reverse-charge supply, so the point is
#: the CA's and the sentence names both.
CMP08_REVERSE_CHARGE_OPEN = (
    "Row 1 carries {amount} of outward supplies on which the recipient pays the "
    "tax under reverse charge, so composition tax is worked out on them too. "
    "Section 2(112) counts them in turnover in the State, but neither section 10 "
    "nor Rule 7 says whether composition tax is due on a supply the recipient "
    "pays tax on. FORM GST CMP-08, from 1 November 2026, takes no composition tax "
    "on a service supplied through an e-commerce operator who pays the tax under "
    "section 9(5), and says nothing of a reverse-charge supply. Decide it, and "
    "take them out of row 1 by hand if it is not due.")


def _cmp08_reverse_charge_gap(outward: dict) -> list[str]:
    rcm = int((outward.get("breakdown") or {}).get("reverse_charge_paise") or 0)
    return [CMP08_REVERSE_CHARGE_OPEN.format(amount=rupee_text(rcm))] if rcm else []


def _cmp08_lines(db, table: str, fk: str, ids: list) -> list:
    """Every line of the given documents, for CMP-08's goods and services rows. The three line tables carry no firm of their own:
    each is keyed on its document, and the documents are already firm- and client-scoped. Each table is named where it is read."""
    if not ids:
        return []
    if table == "client_sales_invoice_lines":
        return fetch_all(lambda: db.table("client_sales_invoice_lines").select("*").in_("sales_invoice_id", ids))
    if table == "credit_note_lines":
        return fetch_all(lambda: db.table("credit_note_lines").select("*").in_("credit_note_id", ids))
    return fetch_all(lambda: db.table("sales_debit_note_lines").select("*").in_("debit_note_id", ids))


def _cmp08_outward_classified(db, firm_id: str, client_id: str, start: str, end: str) -> list:
    """[(is_service, signed taxable paise)] for the quarter's outward supplies, line by line (POST-A-748).

    The same documents `_outward_transactions` reads for row 1: posted sales invoices (their lines' recorded answer, else the
    HSN or SAC code, `domain/gst/goods_or_services.resolve`), credit notes (taken back down) and sales debit notes (their lines'
    codes; a note line records no answer of its own), and a document with no lines as one unclassified value. A document on which the
    e-commerce operator pays the tax is of row 1(b) whole, and says so in place of the answer (`composition.THROUGH_AN_OPERATOR`). Bank lines declaring
    GST and asset disposals are supplies with no lines, so they are unclassified too."""
    from domain.gst import goods_or_services
    from domain.gst.composition import THROUGH_AN_OPERATOR
    out: list = []
    invoices = _posted_sales(db, firm_id, client_id, start, end)
    credit_notes = _issued_credit_notes(db, firm_id, client_id, start, end)
    debit_notes = _issued_sales_debit_notes(db, firm_id, client_id, start, end)
    parents = _classification_by_parent_invoice(db, firm_id, client_id, credit_notes + debit_notes)
    for table, fk, docs, sign in (("client_sales_invoice_lines", "sales_invoice_id", invoices, 1),
                                  ("credit_note_lines", "credit_note_id", credit_notes, -1),
                                  ("sales_debit_note_lines", "debit_note_id", debit_notes, 1)):
        rows = _cmp08_lines(db, table, fk, [d["id"] for d in docs if d.get("id")])
        by_doc: dict = {}
        for r in rows or []:
            by_doc.setdefault(r.get(fk), []).append(r)
        for d in docs:
            marked = d if table == "client_sales_invoice_lines" else _note_classification(d, parents)
            if marked.get("ecommerce_supply") == ecommerce_operator.PAYS_TAX:
                out.append((THROUGH_AN_OPERATOR, sign * int(d.get("taxable_amount_paise") or 0)))
                continue
            lines = in_rupees(d, by_doc.get(d.get("id")) or [])
            if not lines:
                out.append((None, sign * int(d.get("taxable_amount_paise") or 0)))
                continue
            for ln in lines:
                kind, _source = goods_or_services.resolve(recorded=ln.get("is_service"), hsn_sac_code=ln.get("hsn_sac"))
                out.append((kind, sign * int(ln.get("taxable_amount_paise") or 0)))
    # The supplies with no lines, read from the same list row 1 is built from, so the two cannot disagree about their value.
    for t in _outward_transactions(db, firm_id, client_id, start, end):
        if t.transaction_type in ("bank_receipt", "asset_disposal"):
            out.append((None, int(t.taxable_amount_paise)))
    return out


#: Said on the statement of a composition registration that is not the client's main one. These two kinds of supply name no registration,
#: so they are declared once, with the main registration (`_bank_lines_declaring_gst`, `_disposals_declaring_gst`).
CMP08_NOT_THE_MAIN_REGISTRATION = (
    "This statement is built from the invoices, bills and notes recorded under this registration. Bank lines that declare GST and "
    "fixed-asset disposals do not record a registration, so they are in the statement of the client's main registration and not here.")


def composition_outward_rows(db, firm_id: str, client_id: str, start: str, end: str) -> Optional[dict]:
    """The outward rows CMP-08's Table 3 and GSTR-4's Table 5 have from 1 November 2026 (Notification 05/2026-Central Tax, paras 27 and
    50): goods, services, and services through an operator who pays the tax. None for a period that ends before then."""
    from domain.gst import composition as cmp
    if end < cmp.THREE_OUTWARD_ROWS_FROM:
        return None
    split = cmp.outward_rows(_cmp08_outward_classified(db, firm_id, client_id, start, end))
    return {"goods_paise": split.goods_paise, "services_paise": split.services_paise,
            "services_through_an_operator_paise": split.through_operator_paise, "unclassified_paise": split.unclassified_paise,
            "notes": list(split.gaps), "form_from": cmp.THREE_OUTWARD_ROWS_FROM}


def cmp08_statement(db, firm_id: str, client_id: str, period: str,
                    gstin: Optional[str] = None, *,
                    interest_paise: int = 0) -> dict:
    """FORM GST CMP-08 for one quarter (GST-25).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    `domain/gst/composition.py` computes what the form asks for; this fetches
    the two inputs it cannot see for itself, reusing the SAME documents an
    ordinary registration's GSTR-3B is built from rather than a second
    pipeline:

    * Row 1 (outward supplies, "including exempt supplies") is
      `outward_turnover`'s own `total_paise` — the identical figure Rule 42/43
      already read off `_outward_transactions` for the ordinary return, and
      CMP-08's row 1 asks for exactly that: the whole of turnover, not a
      taxable slice of it. That includes an outward supply on which the
      RECIPIENT pays the tax, because §2(112) counts it in turnover in the
      State and Rule 7 levies composition tax on the turnover in the State
      or on the turnover of taxable supplies, depending on the category.
      Whether composition tax is due on a supply the recipient also pays tax
      on is a point no text held here settles, so the statement says so
      (`CMP08_REVERSE_CHARGE_OPEN`) and leaves the figure for the CA to
      take out (POST-A-055).
    * Row 2 (inward RCM supplies) reads the same posted bills 3.1(d) reads,
      filtered to `is_reverse_charge` — s.10(4) bars a composition dealer from
      CLAIMING credit, not from being CHARGED under s.9(3)/(4) in the first
      place.

    `compute_gstr3b` is deliberately NOT called here: it carries the ITC and
    §49(5) set-off engine an ordinary registration needs and a composition
    dealer never reaches (s.10(4)), so reusing it whole would be over-built and
    reusing only pieces of it would be a second, parallel outward/RCM
    computation for the two figures above to drift against.

    ALWAYS RESOLVED QUARTERLY (Rule 62), regardless of what
    `Registration.filing_frequency` says — that field answers the QRMP
    question (CGST Rule 61A, an ordinary GSTR-1/3B filer's choice), which a
    composition registration never reaches at all.

    `gstin=None` means the client's PRIMARY registration — the common case for
    a small composition dealer holding one GSTIN (migration 420 let the
    primary itself be composition; before it, only an ADDITIONAL registration
    could be). A `gstin` the client does not hold, or one that is not
    COMPOSITION, is refused rather than silently answered as GSTR-3B would be.
    """
    from services.client_gst_registration_service import resolve as _resolve_registration
    from domain.gst.registrations import COMPOSITION

    registration = _resolve_registration(db, firm_id, client_id, gstin)
    if registration.registration_type != COMPOSITION:
        raise ValueError(
            f"{registration.gstin} is a {registration.registration_type} "
            f"registration. CMP-08 is for a COMPOSITION registration (CGST "
            f"s.10) only — this one files "
            f"{'GSTR-1 and GSTR-3B instead' if registration.files_gstr1_and_3b else 'a different return'}.")

    # ITS OWN DOCUMENTS ONLY. A person who opts for composition opts for every registration of the PAN (s.10(2) and (2A), provisos), so a client can
    # hold two of these, and each one's statement carried the turnover of both until 26-12-2026.
    with gst_registration_scope.for_gstin(db, firm_id, client_id, registration.gstin):
        return _cmp08_for(db, firm_id, client_id, period, registration, interest_paise)


def _cmp08_for(db, firm_id: str, client_id: str, period: str, registration, interest_paise: int) -> dict:
    """`cmp08_statement`'s figures, for the registration whose scope is open."""
    from domain.gst import composition as cmp
    from domain.gst.late_filing import CMP08_LATE_FEE_NOTE
    from domain.gst.registrations import QUARTERLY

    window = return_period.resolve(period, QUARTERLY)
    # window.label is e.g. "Q1 Apr-Jun 2026 (quarter)" — the bare quarter is
    # its first word. return_period.resolve is always asked QUARTERLY above,
    # so this is never the bare-month label the MONTHLY branch would produce.
    quarter = window.label.split()[0]
    financial_year = ist_fy_label(window.start)

    outward = outward_turnover(db, firm_id, client_id, window.key, QUARTERLY)

    rcm_bills = [b for b in _posted_bills(db, firm_id, client_id, window.start, window.end)
                if bool(b.get("is_reverse_charge"))]
    rcm_taxable = sum(int(b.get("taxable_amount_paise") or 0) for b in rcm_bills)
    rcm_igst = sum(int(b.get("igst_paise") or 0) for b in rcm_bills)
    rcm_cgst = sum(int(b.get("cgst_paise") or 0) for b in rcm_bills)
    rcm_sgst = sum(int(b.get("sgst_paise") or 0) for b in rcm_bills)
    rcm_cess = sum(int(b.get("cess_paise") or 0) for b in rcm_bills)

    stmt = cmp.compute_cmp08(
        financial_year=financial_year, quarter=quarter,
        category=registration.composition_category,
        outward_taxable_paise=outward["total_paise"],
        # Rule 7 row 3 charges any other supplier on taxable supplies only, so the
        # exempt part of row 1 travels too (POST-A-742).
        outward_exempt_paise=outward["exempt_paise"],
        outward_operator_pays_paise=outward["breakdown"]["through_an_operator_paise"],
        operator_row_on_the_form=window.end >= cmp.THREE_OUTWARD_ROWS_FROM,
        inward_rcm_taxable_paise=rcm_taxable,
        inward_rcm_igst_paise=rcm_igst,
        inward_rcm_cgst_paise=rcm_cgst,
        inward_rcm_sgst_paise=rcm_sgst,
        inward_rcm_cess_paise=rcm_cess,
        interest_paise=interest_paise,
    )

    # FORM GST CMP-08 Table 3 from 1 November 2026: row 1 goods, 1(a) services, 1(b) services through an e-commerce operator
    # under s.9(5) (POST-A-748, `domain/gst/composition.outward_rows`). A quarter that ends before then files the single row.
    rows = composition_outward_rows(db, firm_id, client_id, window.start, window.end)

    return {
        "period": window.key,
        "period_window": window.as_dict(),
        "gstin": registration.gstin,
        "registration_type": registration.registration_type,
        "outward_rows": rows,
        "financial_year": stmt.financial_year,
        "quarter": stmt.quarter,
        "category": stmt.category,
        "rate_bps": stmt.rate_bps,
        "outward_supplies": _cmp_line_dict(stmt.outward_supplies),
        # The part of row 1's value that bears no composition tax: a trader's exempt supplies (Rule 7 row 3), and from 1 November 2026 what an
        # e-commerce operator pays the tax on (instruction 3C). GSTR-4's Table 6 needs it.
        "outward_not_charged_paise": stmt.outward_not_charged_paise,
        "inward_rcm_supplies": _cmp_line_dict(stmt.inward_rcm_supplies),
        "tax_paid": _cmp_line_dict(stmt.tax_paid),
        "interest_paise": stmt.interest_paise,
        "gaps": (stmt.gaps + outward["caveats"] + _cmp08_reverse_charge_gap(outward)
                 + ([] if gst_registration_scope.is_main() else [CMP08_NOT_THE_MAIN_REGISTRATION])),
        "composition_rates_note": cmp.rate_note(registration.gstin),
        "late_fee_note": CMP08_LATE_FEE_NOTE,
    }


def _gstr8_finding_dict(finding) -> dict:
    return {"supplier_gstin": finding.supplier_gstin, "problems": finding.problems}


def gstr8_statement(db, firm_id: str, client_id: str, period: str,
                    gstin: Optional[str] = None) -> dict:
    """FORM GSTR-8 for one month (GST-25) — a s.52 e-commerce operator's TCS
    statement.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    Unlike `cmp08_statement`, this reads NOTHING from the client's own posted
    books: Table 3 is what THIRD-PARTY SELLERS supplied through this client's
    platform, a fact `services.ecommerce_operator_service` fetches from rows a
    CA records directly (`ecommerce_operator_supplies` /
    `..._unregistered_supplies`, migration 421) rather than from any document
    this product's own accounting engine produces. `domain/gst/gstr8.py`
    checks what was recorded rather than deriving it — see that module's
    header for why.

    ALWAYS RESOLVED AS A BARE CALENDAR MONTH (Rule 67(1) — GSTR-8 has no QRMP
    equivalent), so `return_period.resolve` is called with `MONTHLY`
    unconditionally rather than reading the registration's own
    `filing_frequency`, which answers a different question (the ordinary
    GSTR-1/3B QRMP election) this registration never reaches.

    `gstin=None` means the client's primary registration. A `gstin` the
    client does not hold, or one that is not TCS_COLLECTOR, is refused.
    """
    from services.client_gst_registration_service import resolve as _resolve_registration
    from services import ecommerce_operator_service as eco_svc
    from domain.gst.registrations import MONTHLY, TCS_COLLECTOR
    from domain.gst import gstr8

    registration = _resolve_registration(db, firm_id, client_id, gstin)
    if registration.registration_type != TCS_COLLECTOR:
        raise ValueError(
            f"{registration.gstin} is a {registration.registration_type} "
            f"registration. GSTR-8 is for a s.52 e-commerce operator "
            f"(TCS_COLLECTOR) only — this one files a different return.")

    window = return_period.resolve(period, MONTHLY)

    supply_rows = eco_svc.list_supplies(db, firm_id, client_id,
                                        registration.gstin, window.key)
    unregistered_rows = eco_svc.list_unregistered_supplies(
        db, firm_id, client_id, registration.gstin, window.key)
    # Table 4 / 4.1: the rows THIS month's statement declares against earlier months (POST-A-056, migration 617).
    amendment_rows = eco_svc.list_amendments(db, firm_id, client_id, registration.gstin, window.key)
    unregistered_amendment_rows = eco_svc.list_unregistered_amendments(
        db, firm_id, client_id, registration.gstin, window.key)

    stmt = gstr8.compute_gstr8(
        period=window.key,
        supply_rows=[gstr8.SupplyRow(
            supplier_gstin=r["supplier_gstin"],
            place_of_supply=r.get("place_of_supply"),
            gross_registered_paise=int(r.get("gross_registered_paise") or 0),
            returns_registered_paise=int(r.get("returns_registered_paise") or 0),
            gross_unregistered_paise=int(r.get("gross_unregistered_paise") or 0),
            returns_unregistered_paise=int(r.get("returns_unregistered_paise") or 0),
            igst_paise=int(r.get("igst_paise") or 0),
            cgst_paise=int(r.get("cgst_paise") or 0),
            sgst_paise=int(r.get("sgst_paise") or 0),
        ) for r in supply_rows],
        unregistered_rows=[gstr8.UnregisteredSupplyRow(
            enrolment_id=r["enrolment_id"],
            gross_value_paise=int(r.get("gross_value_paise") or 0),
            returns_paise=int(r.get("returns_paise") or 0),
        ) for r in unregistered_rows],
        amendment_rows=[gstr8.AmendmentRow.from_record(r) for r in amendment_rows],
        unregistered_amendment_rows=[gstr8.UnregisteredAmendmentRow.from_record(r) for r in unregistered_amendment_rows],
        # The registration's own GSTIN: the utility's "Home sheet" collector GSTIN its supplier checks compare against (POST-A-458).
        collector_gstin=registration.gstin,
    )

    return {
        "period": window.key,
        "period_window": window.as_dict(),
        "gstin": registration.gstin,
        "registration_type": registration.registration_type,
        "financial_year": stmt.financial_year,
        "pos_required": stmt.pos_required,
        "rate_band_bps": list(stmt.rate_band_bps),
        "total_net_liable_paise": stmt.total_net_liable_paise,
        "total_igst_paise": stmt.total_igst_paise,
        "total_cgst_paise": stmt.total_cgst_paise,
        "total_sgst_paise": stmt.total_sgst_paise,
        "total_unregistered_net_paise": stmt.total_unregistered_net_paise,
        "supplier_count": stmt.supplier_count,
        "unregistered_supplier_count": stmt.unregistered_supplier_count,
        "findings": [_gstr8_finding_dict(f) for f in stmt.findings],
        "supplies": supply_rows,
        "unregistered_supplies": unregistered_rows,
        # Table 4 / 4.1 — counts, findings and the sentence saying they are not netted against the rows they amend; never a total.
        "amendment_count": stmt.amendment_count,
        "unregistered_amendment_count": stmt.unregistered_amendment_count,
        "amendment_findings": [_gstr8_finding_dict(f) for f in stmt.amendment_findings],
        "amendment_note": stmt.amendment_note,
        "amendments": amendment_rows,
        "unregistered_amendments": unregistered_amendment_rows,
        "gstr8_rates_note": gstr8.rate_note(registration.gstin),
    }


def _table_4a_gaps(from_distributors: "Optional[isd_credit_service.DistributedToUs]" = None) -> list[dict]:
    """The 4(A) rows this return is short in, each with the reason.

    Not a caveat about a figure that might be wrong — it is correctly zero for
    every client with no such document. It is a statement that if the client
    DID have one, nothing here would know: the document that carries it does
    not exist in this product, so the CA has to add the figure on the portal.

    4(A)(1) IMPG LEFT THIS LIST ON 2026-09-14 (PUR-18). A Bill of Entry is a
    document now — migration 389 — so import IGST is derived like any other
    credit. 4(A)(4) ISD left it with POST-B-102 (migration 1003): the
    distributor's own month issues those documents, or the CA records one from
    a distributor kept elsewhere. It is here only when credit is on its way
    and its GSTR-6 is not recorded as filed.
    """
    said = isd_credit_service.not_here_yet(from_distributors.waiting) if from_distributors else None
    return [{"row": "4(A)(4)", "label": "Inward supplies from ISD", "reason": said}] if said else []


def _old_books_sentence(vouchers: int) -> str:
    """What a return says of vouchers that came over for its own period. They are in the books and in no return prepared here."""
    one = vouchers == 1
    return (f"{vouchers} voucher{' of this period was' if one else 's of this period were'} brought in from the client's old books. "
            f"{'It is' if one else 'They are'} in the ledger and not in this return, because what {'it' if one else 'they'} declared went into the return made "
            f"from those books.")


def _undeclarable_rows(table_5: Optional[Table5] = None, months_without_2b: Sequence[str] = (), amended_and_barred: int = 0,
                       old_books: int = 0, from_distributors: "Optional[isd_credit_service.DistributedToUs]" = None,
                       passed_on: "Optional[isd_credit_service.PassedOn]" = None) -> list[dict]:
    """EVERY row of this GSTR-3B that is nil, or short, because something it needs is not here.

    `_table_4a_gaps` above answers the same question for the ITC table and is
    the authority for those rows; this calls it rather than restating them, so
    the 4(A) list has exactly one definition and this one is provably a
    superset of it.

    WHY THE OTHER THREE WERE MISSING FOR SO LONG
        Each already carried its reason — in a SOURCE COMMENT, next to the
        literal zero it explains. That is the right place for the next
        programmer and no place at all for the CA, who sees 0.00 on a return
        they are about to file and has nothing to distinguish "this client had
        none" from "this product cannot see it". 4(A) got the treatment in
        GST-24 and the same payload's outward side never did.

    NONE OF THIS INVENTS A FIGURE. Every row below stays exactly as computed —
    nil — and the sentence travels beside the payload rather than inside it,
    because a GSTN payload has nowhere to carry one. Same shape as
    `payload_gaps` on the GSTR-1 side and `cess_gaps`.

    TABLE 3.1.1 IS DERIVED NOW TOO (POST-B-094), from what each invoice says of an e-commerce operator, so neither of its rows is named here.

    ROWS 5 AND 4(D)(2) ARE DERIVED NOW (POST-A-059, POST-A-064), so each is named only when something is missing from it: a purchase
    line at 0% that does not say why, and a month whose GSTR-2B has not been reconciled.
    """
    rows = _table_4a_gaps(from_distributors)
    rows += [{"row": "3.1(a)", "label": "Credit passed to the distributor as integrated tax", "reason": isd_credit_service.integrated_tax_sentence(r)}
             for r in (passed_on.integrated if passed_on else ())]
    table_5 = table_5 or Table5()
    if table_5.unsaid_documents or table_5.unsaid_paise:
        shown = table_5.unsaid_documents[:5]
        more = len(table_5.unsaid_documents) - len(shown)
        rows.append({
            "row": "5",
            "label": "Exempt, nil-rated and non-GST INWARD supplies",
            "reason": (f"Purchases of {rupee_text(table_5.unsaid_paise)} bear no GST and their bills do not say why, so they are not in this "
                       f"row: {', '.join(shown)}{f' and {more} more' if more else ''}. Open each bill and choose the reason on its 0% line: "
                       "exempt, nil-rated, a supplier under the composition scheme, or outside GST. No tax turns on this row."),
        })
    if any(v < 0 for v in (table_5.gst_inter_paise, table_5.gst_intra_paise, table_5.non_gst_inter_paise, table_5.non_gst_intra_paise)):
        rows.append({
            "row": "5",
            "label": "Exempt, nil-rated and non-GST INWARD supplies: more returned than bought",
            "reason": ("Goods returned to suppliers in this period come to more than the purchases of the same kind, so that cell is left nil. "
                       "Nothing we have read says whether the portal takes a negative value here; look at it before you file."),
        })
    if months_without_2b:
        rows.append({
            "row": "4(D)(2)",
            "label": "Ineligible ITC under §16(4) and the place-of-supply rules",
            "reason": (f"This row is what GSTR-2B marks as credit not available, and no GSTR-2B has been reconciled for {', '.join(f'{m[:2]}/{m[2:]}' for m in months_without_2b)}, "
                       "so anything it marks there is not in this row. §17(5) is deliberately NOT here: Circular 170/02/2022-GST puts that "
                       "reversal in Table 4(B)(1)."),
        })
    if amended_and_barred:
        rows.append({
            "row": "4(D)(2)",
            "label": "Ineligible ITC under §16(4) and the place-of-supply rules: amended documents",
            "reason": (f"GSTR-2B marks the credit on {amended_and_barred} amended document(s) as not available. The file gives an amended document "
                       "whole and this row takes only the difference the amendment made, so they are left out. Compare the row with the portal's own."),
        })
    if old_books:
        rows.append({"row": "Every row", "label": "Vouchers of the client's old books", "reason": _old_books_sentence(old_books)})
    return rows


def gstr3b_from_books(db, firm_id: str, client_id: str, period: str, gstin: str,
                      filed_on: "date | None" = None,
                      frequency: Optional[str] = None,
                      state_code: Optional[str] = None,
                      cash_in_ledger: "dict[str, int] | None" = None) -> dict:
    """`_gstr3b_from_books` for the registration `gstin` names, from that registration's documents alone (POST-B-091)."""
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin):
        result = _gstr3b_from_books(db, firm_id, client_id, period, gstin, filed_on, frequency, state_code, cash_in_ledger)
        shared = gst_registration_scope.ledger_is_shared()
    if shared:
        # The books-against-ledger check is the CLIENT's (the ledger is not split by registration): one registration's share of the
        # documents could never agree with it. Worked out once more over every registration's documents, for clients that hold several,
        # a distributor's among them (POST-B-102).
        with gst_registration_scope.unscoped():
            whole = _gstr3b_from_books(db, firm_id, client_id, period, gstin, filed_on, frequency, state_code, cash_in_ledger)
        result["reconciliation"] = {**whole["reconciliation"], "scope": "client",
                                    "scope_note": gst_registration_scope.LEDGER_IS_THE_CLIENTS}
    return result


def _3b_purchases(
        *, db: Any, firm_id: str, client_id: str, bank_gst: bank_charge_gst.BankGSTOnTheReturn, end: str, imps_vendors: set[Any], start: str
) -> tuple[dict, list[dict], list[dict], list[dict], list[PurchaseTransaction]]:
    """The purchase side of the return: every bill, and what a return, a price increase and a bank line's own GST do to it."""
    purchases: list[PurchaseTransaction] = []
    # ONE fetch for the bills, because the per-document §16(2)(aa) pass needs
    # to NAME each one it withholds (GST-19) and a list of ids a CA cannot read
    # is not an answer. `_vendor_names` is the resolver every other document
    # list here already uses, so the supplier reads the same on the Rule 36(4)
    # panel as it does on the Table 4(A) drill-down.
    bills = _posted_bills(db, firm_id, client_id, start, end)
    bill_vendor_names = _vendor_names(db, firm_id, bills)
    purchase_returns = _issued_debit_notes(db, firm_id, client_id, start, end)
    price_increases = _issued_purchase_credit_notes(db, firm_id, client_id, start, end)
    registered = _reverse_charge_registrations(db, firm_id, client_id, [*bills, *purchase_returns, *price_increases])
    # WHICH BILLS THE STORED MATCH ACTUALLY LOOKED AT (GST-19). One read of the
    # reconciliation headers — one row per period, not per document — because
    # `purchase_bill_id` is a point-in-time artefact and a bill entered after it
    # was written carries none for a reason that is not the supplier's.
    unexamined = _documents_the_recon_never_saw(
        bills,
        gst_2b_reconciliation_service.reconciled_at_by_period(
            db, firm_id=firm_id, client_id=client_id))
    for b in bills:
        purchases.append(PurchaseTransaction(
            # WHICH DOCUMENT THIS IS. Carried so `rule_36_4.assess` can ask
            # §16(2)(aa) of it rather than of a per-head sum — and only on this
            # builder, because the reconciliation keys `purchase_bill_id` on a
            # purchase BILL and nothing else. A note, a bank charge and an
            # import each carry None and are named as outside the pass.
            document_id=str(b.get("id") or "") or None,
            document_label=str(b.get("bill_no") or b.get("our_reference") or ""),
            supplier_name=bill_vendor_names.get(b.get("vendor_id"), ""),
            was_examined=str(b.get("id") or "") not in unexamined,
            taxable_amount_paise=int(b.get("taxable_amount_paise") or 0),
            cgst_paise=int(b.get("cgst_paise") or 0),
            sgst_paise=int(b.get("sgst_paise") or 0),
            igst_paise=int(b.get("igst_paise") or 0),
            cess_paise=int(b.get("cess_paise") or 0),
            is_reverse_charge=bool(b.get("is_reverse_charge", False)),
            # CGST Act §17(5) — blocked credit (migration 240).
            ineligible_igst_paise=int(b.get("ineligible_itc_igst_paise") or 0),
            ineligible_cgst_paise=int(b.get("ineligible_itc_cgst_paise") or 0),
            ineligible_sgst_paise=int(b.get("ineligible_itc_sgst_paise") or 0),
            ineligible_cess_paise=int(b.get("ineligible_itc_cess_paise") or 0),
            is_import_of_services=b.get("vendor_id") in imps_vendors,
            supplier_registration=registered.get(str(b.get("id")), "unrecorded"),
        ))
    # Debit notes (purchase returns) REVERSE ITC — they credit gst_input in the GL, so
    # the return's ITC must net them or it over-claims (mirror of credit notes reducing
    # output tax). Fed as negative-tax purchases so book ITC nets them.
    for dn in purchase_returns:
        purchases.append(PurchaseTransaction(
            taxable_amount_paise=-int(dn.get("taxable_amount_paise") or 0),
            cgst_paise=-int(dn.get("cgst_paise") or 0),
            sgst_paise=-int(dn.get("sgst_paise") or 0),
            igst_paise=-int(dn.get("igst_paise") or 0),
            cess_paise=-int(dn.get("cess_paise") or 0),
            is_reverse_charge=bool(dn.get("is_reverse_charge", False)),
            # CGST Act s.17(5) (POST-A-459, migration 685): the blocked part of the note's tax comes out of 4(B)(1) as its gross comes
            # out of 4(A), so 4(C) moves by the creditable tax only, as the bill's did.
            ineligible_igst_paise=-int(dn.get("ineligible_itc_igst_paise") or 0),
            ineligible_cgst_paise=-int(dn.get("ineligible_itc_cgst_paise") or 0),
            ineligible_sgst_paise=-int(dn.get("ineligible_itc_sgst_paise") or 0),
            ineligible_cess_paise=-int(dn.get("ineligible_itc_cess_paise") or 0),
            is_import_of_services=dn.get("vendor_id") in imps_vendors,
            supplier_registration=registered.get(str(dn.get("id")), "unrecorded"),
        ))
    # Purchase credit notes (purchase_credit_notes table) — in this codebase's
    # convention (routers/purchase_credit_notes.py) these are an INCREASE to
    # what we owe the vendor (undercharge correction), posted Dr Purchases /
    # Dr GST Input / Cr Trade Payables — the mirror image of the (purchase)
    # debit note above. They add to book ITC exactly like an extra purchase
    # bill. Previously fed nowhere into gstr3b_from_books: the GL's gst_input
    # debit already included them (they post a real journal), so the return's
    # ITC silently undercounted book ITC and the reconciliation below flagged a
    # permanent, unexplained mismatch for any client using this document type
    # (task, 2026-07-24).
    for pcn in price_increases:
        purchases.append(PurchaseTransaction(
            taxable_amount_paise=int(pcn.get("taxable_amount_paise") or 0),
            cgst_paise=int(pcn.get("cgst_paise") or 0),
            sgst_paise=int(pcn.get("sgst_paise") or 0),
            igst_paise=int(pcn.get("igst_paise") or 0),
            cess_paise=int(pcn.get("cess_paise") or 0),
            is_reverse_charge=bool(pcn.get("is_reverse_charge", False)),
            # CGST Act s.17(5) (POST-A-459): the blocked part goes to 4(B)(1), as a bill's does.
            ineligible_igst_paise=int(pcn.get("ineligible_itc_igst_paise") or 0),
            ineligible_cgst_paise=int(pcn.get("ineligible_itc_cgst_paise") or 0),
            ineligible_sgst_paise=int(pcn.get("ineligible_itc_sgst_paise") or 0),
            ineligible_cess_paise=int(pcn.get("ineligible_itc_cess_paise") or 0),
            is_import_of_services=pcn.get("vendor_id") in imps_vendors,
            supplier_registration=registered.get(str(pcn.get("id")), "unrecorded"),
        ))
    # A bank charge the CA marked as carrying GST (BANK-24). CGST Act §16 gives
    # the credit — a bank charge is an input service received in the course or
    # furtherance of business — and `bank_posting_service` has already debited
    # GST Input for it, so the credit is on the ledger whether or not the
    # return claims it. It goes on Table 4(A)(5), "All other ITC", which is
    # where an ordinary domestic inward supply belongs: not reverse charge
    # (the bank charges the tax and pays it over), not an import, not ISD.
    #
    # §16(2)(aa) is NOT satisfied by anything here and is not pretended to be —
    # there is no supplier GSTIN and no invoice number on a bank line, so the
    # credit cannot be matched to GSTR-2B. `bank_gst.caveats` says so on every
    # answer that carries one. Inventing a GSTIN so the 2B match would pass is
    # worse than the gap: it would claim a document exists.
    #
    # §17(5) (POST-A-615, migration 857): a payment the CA marked blocked under a clause of s.17(5) posted its whole amount to the
    # ledger chosen, and its tax is carried here as INELIGIBLE, exactly as a purchase bill's blocked lines are: it is in 4(A)(5),
    # gross, as GSTR-2B carries the supplier's invoice, and the computer takes it out again in 4(B)(1), which Notification 14/2022-CT
    # gives to reversals absolute in nature, s.17(5) among them. A line not marked blocked is claimed as before.
    for chg in bank_gst.inward:
        blocked = chg.is_blocked
        purchases.append(PurchaseTransaction(
            taxable_amount_paise=chg.split.taxable_paise,
            cgst_paise=chg.split.cgst_paise,
            sgst_paise=chg.split.sgst_paise,
            igst_paise=chg.split.igst_paise,
            cess_paise=0,
            is_reverse_charge=False,
            ineligible_cgst_paise=chg.split.cgst_paise if blocked else 0,
            ineligible_sgst_paise=chg.split.sgst_paise if blocked else 0,
            ineligible_igst_paise=chg.split.igst_paise if blocked else 0,
        ))
    return bill_vendor_names, bills, price_increases, purchase_returns, purchases


def _3b_reversals(
        *, db: Any, firm_id: str, client_id: str, end: str, start: str, window: return_period.ReturnPeriod
) -> tuple[list[ITCReversal], list[ITCReversal]]:
    """Table 4(B)'s reversals and 4(D)(1)'s reclaims: the bills cancelled in the window, and what the reversal register holds for its months."""
    # ── Table 4(B): credit given back in this period ────────────────────────
    # From the DOCUMENTS, never from the GL. The books-vs-ledger reconciliation
    # below is only worth reading while the two sides are derived
    # independently; sourcing 4(B) from the movement on gst_input would make it
    # compare the ledger with itself and agree by construction.
    #
    # 4(B)(1), and this one is a JUDGEMENT rather than a lookup. Circular
    # 170/02/2022-GST does not name a cancelled purchase anywhere; it names
    # rules 38, 42 and 43 and §17(5). But it names them as examples — the box
    # is for "reversal of ITC, which are absolute in nature and are not
    # reclaimable, such as on account of rule 38 ..." (para 4.3 B) — and a
    # cancelled purchase meets that test exactly: the supply is undone, the
    # credit is gone, and nothing will ever bring it back. 4(B)(2) is for
    # reversals "not permanent in nature" that "can be reclaimed in future"
    # (para 4.3 C), which this is not, and
    # declaring it there would leave a balance in the electronic credit
    # reversal and re-claimed statement that never clears.
    reversals = [
        ITCReversal(
            igst_paise=int(b.get("igst_paise") or 0),
            cgst_paise=int(b.get("cgst_paise") or 0),
            sgst_paise=int(b.get("sgst_paise") or 0),
            cess_paise=int(b.get("cess_paise") or 0),
            reclaimable=False,
            reason=f"purchase bill {b.get('bill_no') or b.get('id')} cancelled",
        )
        for b in _bills_cancelled_in(db, firm_id, client_id, start, end)
    ]

    # ── The register (migration 285, widened by 362) ────────────────────────
    # Each row classifies a journal the CA has already POSTED, so unlike the
    # Rule 37 report these amounts are on the ledger and the reconciliation
    # below must net them.
    # EVERY MONTH OF THE WINDOW. A row is registered against the MMYYYY of the
    # return it is declared in, and a QRMP quarter declares all three, so
    # asking for one would leave two months' reversals off a filed return.
    # The register names no registration (POST-B-091): its rows are the main registration's, and an additional one's return reads none.
    register = (itc_register_service.for_periods(db, firm_id, client_id, list(window.months)) if gst_registration_scope.is_main()
                else {"permanent_reversals": [], "reversals": [], "reclaims": []})

    # 4(B)(1), the half that had no route (INV-06). A cancelled bill can be
    # derived from documents; a §17(5)(h) stock write-off cannot — the supply
    # happened, the credit was taken, and the goods were destroyed. It was
    # posted to the GL and declared nowhere, so the prepared return claimed
    # credit the books had already given back.
    reversals.extend(
        ITCReversal(
            igst_paise=int(r.get("igst_paise") or 0),
            cgst_paise=int(r.get("cgst_paise") or 0),
            sgst_paise=int(r.get("sgst_paise") or 0),
            cess_paise=int(r.get("cess_paise") or 0),
            reclaimable=False,
            reason=f"{r.get('reason_code')} reversal",
        )
        for r in register["permanent_reversals"]
    )

    # ── Table 4(B)(2) and 4(D)(1): the reclaimable side ─────────────────────
    reversals.extend(
        ITCReversal(
            igst_paise=int(r.get("igst_paise") or 0),
            cgst_paise=int(r.get("cgst_paise") or 0),
            sgst_paise=int(r.get("sgst_paise") or 0),
            cess_paise=int(r.get("cess_paise") or 0),
            reclaimable=True,
            reason=f"{r.get('reason_code')} reversal",
        )
        for r in register["reversals"]
    )
    reclaims = [
        ITCReversal(
            igst_paise=int(r.get("igst_paise") or 0),
            cgst_paise=int(r.get("cgst_paise") or 0),
            sgst_paise=int(r.get("sgst_paise") or 0),
            cess_paise=int(r.get("cess_paise") or 0),
            reclaimable=True,
            reason="reclaimed after an earlier 4(B)(2) reversal",
        )
        for r in register["reclaims"]
    ]
    return reclaims, reversals


def _3b_against_the_statement(
        *, db: Any, firm_id: str, client_id: str, bills: list[dict], window: return_period.ReturnPeriod
) -> tuple[list[GSTR2ARecord], bool, list[str], list[dict], list[dict], dict]:
    """What the suppliers filed for these months, read once and split two ways: the rows the cap counts, and each document's own answer."""
    # Rule 36(4): ITC is capped at the credit suppliers have actually filed.
    # This used to pass [], so the cap could never fire on the return a CA
    # files.
    #
    # ONE read, split two ways (GST-19). The AGGREGATE ceiling is measured on
    # the rows the portal allows; the PER-DOCUMENT pass needs the refused ones
    # too, so it can tell a document 2B blocked from one 2B never carried.
    # What this window's 2B bars is Table 4(D)(2)'s; a late bill's row was in the return of its own month there (POST-A-964).
    two_a_here = _gstr2a_for_periods(db, firm_id, client_id, window.months)
    two_a_all = two_a_here + _gstr2a_of_late_bills(db, firm_id, client_id, bills, window.months)
    two_a_rows = _2a_counting_towards_the_cap(two_a_all)
    two_b_by_document = _two_b_by_document(two_a_all)
    gstr2a = [
        GSTR2ARecord(
            cgst_paise=int(x.get("cgst_paise") or 0),
            sgst_paise=int(x.get("sgst_paise") or 0),
            igst_paise=int(x.get("igst_paise") or 0),
        )
        for x in two_a_rows
    ]

    # WHETHER A 2B IS ON FILE IS A DIFFERENT QUESTION FROM WHETHER IT HAS ROWS,
    # and it is asked of the reconciliation header rather than of `gstr2a`.
    # Deriving it from `len(gstr2a)` — which the first version did — makes
    # "reconciled, and nobody filed anything" identical to "never reconciled",
    # so the cap does not fire and the return claims the whole book ITC. That is
    # the credit §16(2)(aa) exists to withhold, on exactly the client whose
    # suppliers are delinquent. `_gstr2a_for_periods` also filters out
    # itcavl = "N" documents, so a period whose every document is blocked
    # legitimately reaches here with an empty list and MUST still cap.
    # ALL of them, for a quarter. Rule 36(4) caps against what the portal
    # communicated, and a quarter whose June 2B is on file and whose April and
    # May are not has not been communicated — capping on one third of the
    # supporting documents would withhold credit that IS in the other two.
    # `reconciled_periods` reads the same table `was_reconciled` asks, so the
    # monthly answer is unchanged by construction.
    reconciled = set(gst_2b_reconciliation_service.reconciled_periods(
        db, firm_id=firm_id, client_id=client_id))
    months_without_2b = [m for m in window.months if m not in reconciled]
    have_2b = not months_without_2b
    return gstr2a, have_2b, months_without_2b, two_a_here, two_a_rows, two_b_by_document


def _3b_advances(*, db: Any, firm_id: str, client_id: str, period: str, end: str, start: str) -> AdvanceTaxOnReceipts | None:
    """The tax on advances received (GSTR-1's Table 11), or None where it could not be read, which is reported."""
    # GSTR-1 Table 11 — the advances 3.1(a) has to pay (GST-15). Read through
    # the SAME function that builds the GSTR-1 rows, so the two returns cannot
    # declare different tax on one receipt; that they could is the whole
    # finding. Empty unless the client is marked
    # `gst_advance_tax_applicable`, which is most clients (Notification
    # 66/2017-CT removed the charge on advances for goods).
    #
    # Best-effort, and NOT silent: a Table 11 the return cannot read is an
    # under-declaration, so the failure is reported through the same channel
    # every other soft failure uses rather than swallowed into a zero.
    advances = None
    try:
        # Each registration's own advances: the receipts it received (POST-B-091, migration 795; the scope is open).
        t11 = gst_advance_service.table_11_sections(db, firm_id, client_id, period, bounds=(start, end))
        if t11.get("applicable"):
            paise = t11.get("paise") or {}
            advances = AdvanceTaxOnReceipts(received=paise.get("at") or {},
                                            adjusted=paise.get("txpd") or {})
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="gstr3b.table_11_advances",
                             firm_id=firm_id, client_id=client_id)
    return advances


def _3b_against_the_ledger(*, gl: dict, passed_on: isd_credit_service.PassedOn, result: GSTR3BResult) -> tuple[int, int, int, Any, int, Any]:
    """The figures the ledger can be asked for, and whether it says the same: output tax and credit, each less what no entry carries."""
    # Output side = Table 3.1(a) outward + Table 3.1(d) reverse-charge inward:
    # journal_for_purchase_bill posts the RCM self-assessed tax as a credit to
    # the GST output accounts (CGST Act §9(3)/(4)), so the ledger's output
    # movement legitimately carries BOTH heads — the books-side comparator
    # must too, or every RCM bill flags a false mismatch.
    books_rcm = result.rcm_cgst + result.rcm_sgst + result.rcm_igst
    # ...plus IGST on a zero-rated supply made ON PAYMENT OF TAX (IGST
    # §16(4)): that IGST is charged, posted to the output account and
    # refunded later under §54, so it is on the ledger like any other output
    # tax. An LUT/bond export under §16(3) carries nil and adds nothing here.
    # Omitting it made every exporter-on-payment show a permanent false mismatch
    # against their own general ledger.
    # ...plus what the client pays AS an e-commerce operator (Table 3.1.1(i)): the invoice it issues credits the output accounts too.
    operator_output = result.operator_igst + result.operator_cgst + result.operator_sgst
    books_output = (result.outward_taxable_cgst + result.outward_taxable_sgst
                    + result.outward_taxable_igst
                    + result.outward_zero_rated_igst + books_rcm + operator_output)
    # The ledger's gst_input movement is NET of reversals — cancelling a bill
    # credits the account — so the books comparator has to net them too. It did
    # not, and that was the whole of the Rs 88,141.67 the July 2026 reconciliation
    # reported for Apex: four February bills cancelled on 17 July.
    #
    # EVERY POSTED REVERSAL, both kinds. This used to net permanent reversals
    # only, because the reclaimable ones — Rule 37, §16(2) — existed nowhere
    # but a report and had no journal behind them, so netting them would have
    # invented the mismatch this comparator exists to detect.
    #
    # The register changed that. A row there classifies a journal the CA has
    # already posted (migration 285 refuses a row that exceeds the GST Input
    # movement on its own journal), so a registered reversal IS on the ledger
    # and leaving it out would now create the mismatch instead.
    #
    # A RECLAIM is deliberately not netted back. It takes the credit again, and
    # that debit belongs to the period's ordinary ITC — which _posted_bills
    # does not see, because the purchase was in an earlier period. Netting it
    # here as well would count the same movement twice.
    books_reversed = (result.itc_rev_perm_cgst + result.itc_rev_perm_sgst
                      + result.itc_rev_perm_igst
                      + result.itc_rev_temp_cgst + result.itc_rev_temp_sgst
                      + result.itc_rev_temp_igst)
    books_itc = (result.itc_book_cgst + result.itc_book_sgst + result.itc_book_igst
                 - books_reversed)
    # THE LEDGER HAS NO LINE FOR THE ADVANCE TAX, so the comparator must not
    # ask it for one. §13(2) makes an advance for services taxable on receipt
    # and 3.1(a) now declares it (GST-15) — but a receipt posts Bank Dr / Trade
    # Receivable Cr and nothing else (`receipt_service`; the foreign path adds
    # only an FX leg), so no output-tax movement exists for it anywhere in the
    # GL. Comparing the declared figure against a ledger that structurally
    # cannot carry it would mark every advance-bearing client permanently
    # unreconciled, on a difference no entry in this product can close — the
    # same permanent false mismatch the RCM and zero-rated notes above exist to
    # prevent. EXCLUDED AND NAMED, never hidden: `tax_liability_paise` still
    # carries the whole liability, and `advance_tax_excluded_paise` below says
    # how much of it this comparison left out and why.
    advance_output = (result.advance_igst + result.advance_cgst
                      + result.advance_sgst)
    # Nor for the tax on a Rule 54(1A) invoice: the credit moves between two registrations of one client, and the client's ledger does not (POST-B-102).
    ledger_comparable_output = books_output - advance_output - passed_on.tax_paise
    output_matched = ledger_comparable_output == gl["output_paise"]
    itc_matched = books_itc == gl["itc_paise"]
    return advance_output, books_itc, books_output, itc_matched, ledger_comparable_output, output_matched


def _3b_working(*, result: GSTR3BResult, reversals: list[ITCReversal], two_a_rows: list[dict]) -> dict:
    """The return table by table, as the screen shows it."""
    return {
        "outward": {
            "taxable_value_paise": result.outward_taxable_value,
            "taxable_cgst_paise": result.outward_taxable_cgst,
            "taxable_sgst_paise": result.outward_taxable_sgst,
            "taxable_igst_paise": result.outward_taxable_igst,
            "zero_rated_paise": result.outward_zero_rated,
            # The tax on it, which is nil under an LUT/bond (IGST §16(3)) and
            # real on a §16(4) export made on payment of tax. Table 6.1
            # of the portal's form includes it, so the screen needs it too.
            "zero_rated_igst_paise": result.outward_zero_rated_igst,
            "nil_exempt_paise": result.outward_nil_exempt,
            # 3.1(e). A DIFFERENT line from 3.1(c): nil-rated and exempt
            # are supplies GST reaches and then charges at nil or relieves
            # (§11); non-GST is a supply the levy does not reach at all —
            # petroleum, alcoholic liquor for human consumption, Schedule
            # III. The computer accumulated neither until GST-06; it
            # accumulated nil/exempt and dropped non-GST on the floor,
            # while GSTR-1 declared the same invoice as `ngsup_amt`.
            "non_gst_paise": result.outward_non_gst,
        },
        # Table 3.1.1, in neither row of which is anything of 3.1 above: what this client supplied as the e-commerce operator, with its
        # tax, and what it supplied through one who pays the tax (CGST s.9(5)).
        "operator_3_1_1": {
            "as_operator": {
                "taxable_value_paise": result.operator_value, "igst_paise": result.operator_igst, "cgst_paise": result.operator_cgst,
                "sgst_paise": result.operator_sgst, "cess_paise": result.operator_cess},
            "through_operator_paise": result.through_operator_value,
        },
        # OF the 3.1(a) figures above, the part that is GSTR-1 Table 11
        # rather than an invoice: 11A received less 11B adjusted, per head
        # (GST-15). A breakdown, never an addition — it is already inside
        # `outward.taxable_*`. Served because a CA cross-checking 3.1(a)
        # against the GSTR-1 they filed needs to see the piece that has no
        # invoice behind it, and because the GL comparison below leaves it
        # out: the receipt posts no output-tax leg, so the ledger has
        # nothing to compare it to.
        "advances_11": {
            "taxable_value_paise": result.advance_taxable_value,
            "cgst_paise": result.advance_cgst,
            "sgst_paise": result.advance_sgst,
            "igst_paise": result.advance_igst,
            "rule": "CGST Act s.13(2); Notification 66/2017-Central Tax",
        },
        # Table 3.2 — OF the supplies already in 3.1(a), the inter-state
        # ones to unregistered persons, composition dealers and UIN
        # holders, per place of supply. A breakdown, never an addition:
        # the portal cross-checks it against 3.1(a) and against GSTR-1's
        # B2CL and B2CS tables. Computed since the set-off work and served
        # to nobody until now.
        "inter_state_3_2": {
            "unregistered": result.inter_sup_unreg,
            "composition": result.inter_sup_comp,
            "uin": result.inter_sup_uin,
        },
        "rcm_inward": {
            "taxable_value_paise": result.rcm_taxable_value,
            "cgst_paise": result.rcm_cgst,
            "sgst_paise": result.rcm_sgst,
            "igst_paise": result.rcm_igst,
        },
        "itc": {
            "cgst_paise": result.itc_book_cgst,
            "sgst_paise": result.itc_book_sgst,
            "igst_paise": result.itc_book_igst,
            # Table 4(A) and 4(C), in paise. 4(A) is GROSS — it includes
            # blocked credit and credit reversed below — because the portal
            # populates it from GSTR-2B. 4(C) is what is actually claimed.
            "avail_cgst_paise": result.itc_avail_cgst,
            "avail_sgst_paise": result.itc_avail_sgst,
            "avail_igst_paise": result.itc_avail_igst,
            "net_cgst_paise": result.net_on_the_form("cgst"),
            "net_sgst_paise": result.net_on_the_form("sgst"),
            "net_igst_paise": result.net_on_the_form("igst"),
        },
        # Table 4 as the portal lays it out since Notification 14/2022 read
        # with Circular 170/02/2022-GST. The payload above carries the same
        # figures in whole rupees; these are the paise a CA reconciles with,
        # and the reasons are what lets them answer "why is 4(B) this much".
        "itc_reversal": {
            "permanent_paise": {          # 4(B)(1) — Rules 38/42/43, §17(5)
                "cgst_paise": result.itc_ineligible_cgst + result.itc_rev_perm_cgst,
                "sgst_paise": result.itc_ineligible_sgst + result.itc_rev_perm_sgst,
                "igst_paise": result.itc_ineligible_igst + result.itc_rev_perm_igst,
                "cess_paise": result.itc_ineligible_cess + result.itc_rev_perm_cess,
            },
            "reclaimable_paise": {        # 4(B)(2) — Rule 37/37A, §16(2)(b)/(c)
                "cgst_paise": result.itc_rev_temp_cgst,
                "sgst_paise": result.itc_rev_temp_sgst,
                "igst_paise": result.itc_rev_temp_igst,
                "cess_paise": result.itc_rev_temp_cess,
            },
            "reasons": [
                {"reason": rv.reason,
                 "reclaimable": rv.reclaimable,
                 "cgst_paise": rv.cgst_paise,
                 "sgst_paise": rv.sgst_paise,
                 "igst_paise": rv.igst_paise,
                 "cess_paise": rv.cess_paise}
                for rv in reversals
            ],
        },
        # Rule 36(4). A CA reading a capped return needs to know the cap
        # fired and what it was measured against; a CA reading an uncapped
        # one needs to know whether that is because the books agree with 2A
        # or because no 2A has been uploaded at all. Those are very
        # different, and the figures alone cannot tell them apart.
        "rule_36_4": {
            "gstr2a_record_count": len(two_a_rows),
            "gstr2a_cgst_paise": result.itc_2a_cgst,
            "gstr2a_sgst_paise": result.itc_2a_sgst,
            "gstr2a_igst_paise": result.itc_2a_igst,
            "cap_applied": result.itc_capped_by_2a,
            "compared": bool(two_a_rows),
            # WHY THE BOOK FIGURE CAN EXCEED THE 2A WITHOUT A CAP (GST-19).
            # Rule 36(4) reaches only invoices "the details of which are
            # required to be furnished by the supplier under sub-section (1)
            # of section 37"; reverse-charge tax is self-assessed on the
            # recipient's own §31(3)(f) invoice, so no supplier furnishes it
            # and GSTR-2B structurally cannot carry it. Without this figure
            # the screen shows a book total above the 2A with no cap applied
            # and no way to tell whether that is right.
            "self_assessed_cgst_paise": result.itc_self_assessed_cgst,
            "self_assessed_sgst_paise": result.itc_self_assessed_sgst,
            "self_assessed_igst_paise": result.itc_self_assessed_igst,
            # WHICH DOCUMENTS (GST-19). The four figures above say how much
            # was trimmed; §16(2)(aa) is a condition on each invoice, so
            # the answer a CA can act on is the list. Only the WITHHELD
            # documents travel — see `Rule364Assessment.to_dict`.
            "per_document": result.rule_36_4.to_dict(),
        },
        # Table 6. Computed HERE, not in the browser: the Section 49(5)
        # cross-utilisation order is a statutory rule, and CLAUDE.md keeps
        # those in apps/api. The screen renders these; it derives nothing.
        # The payment table by head, KEPT with the return (this whole block is the saved return's `summary_json`), so the annual
        # return's Table 9 can add up what was paid through which credit (POST-A-630). It is what was PREPARED: a CA who splits the
        # integrated-tax credit differently on the portal, as Rule 88A allows, pays another way.
        "payment_by_head": {
            "payable": {"igst": result.liability_igst + result.rcm_igst + result.operator_cash_igst,
                        "cgst": result.liability_cgst + result.rcm_cgst + result.operator_cash_cgst,
                        "sgst": result.liability_sgst + result.rcm_sgst + result.operator_cash_sgst,
                        "cess": result.liability_cess + result.rcm_cess + result.operator_cash_cess},
            "through_credit": result.credit_applied,
            "cash": {"igst": result.cash_payable_igst, "cgst": result.cash_payable_cgst,
                     "sgst": result.cash_payable_sgst, "cess": result.cash_payable_cess},
        },
        # Table 4(A)(3)'s credit by whether the supplier is registered, KEPT with the return as the block above is, because GSTR-9
        # asks for the two in rows 6C and 6D and the filed return holds one figure (POST-B-103). Paise, before the form's rounding.
        "reverse_charge_by_supplier": result.rcm_by_supplier,
        "net_payable": {
            "igst_paise": result.net_igst,
            "cgst_paise": result.net_cgst,
            "sgst_paise": result.net_sgst,
            "total_paise": result.net_tax_paise,
            # The reverse-charge tax, which the set-off above cannot touch
            # (§49(4) with §2(82)) and which is therefore payable in cash on
            # top. `challan_total_paise` is the figure a CA carries to the
            # payment screen; `total_paise` is only the credit-settled part.
            "rcm_cash_paise": result.rcm_cash_paise,
            "operator_cash_paise": result.operator_cash_paise,
            "challan_total_paise": result.cash_payable_paise,
        },
        # The other side of Table 6, which the form itself never states:
        # credit available, credit spent, credit left. Derived from the
        # net_payable figures directly above rather than by a second
        # set-off pass, so the two cannot drift apart.
        "itc_utilisation": {
            "available_paise": result.itc_available_paise,
            "consumed_paise": result.itc_consumed_paise,
            "carried_forward_paise": result.itc_carried_forward_paise,
        },
    }


def _closing_credit(result: Any) -> Optional[credit_ledger.CreditBalance]:
    """What the set-off left in the credit ledger, per head; None where no set-off was run."""
    left = [p for p in (result.closing_igst, result.closing_cgst, result.closing_sgst, result.closing_cess) if p is not None]
    return credit_ledger.CreditBalance(*left) if len(left) == len(credit_ledger.HEADS) else None


def _3b_reconciliation(
        *, advance_output: int, bank_gst: bank_charge_gst.BankGSTOnTheReturn, books_itc: int, disposals: tuple[section_18_6.DisposalSupply, ...], gl:
        dict, itc_matched: Any, ledger_comparable_output: int, output_matched: Any) -> dict:
    """The return beside the general ledger, with what the comparison leaves out named."""
    return {
        "output_gst": {
            "books_paise": ledger_comparable_output,
            "ledger_paise": gl["output_paise"],
            "difference_paise": ledger_comparable_output - gl["output_paise"],
            "matched": output_matched,
            # The §13(2) advance tax 3.1(a) declares and the ledger has no
            # entry for, held out of the comparison above and stated here
            # so a CA reading "matched" knows what it was measured on. It
            # IS in tax_liability_paise, which is the return's liability
            # rather than the ledger's movement.
            "advance_tax_excluded_paise": advance_output,
        },
        "itc": {
            "books_paise": books_itc,
            "ledger_paise": gl["itc_paise"],
            "difference_paise": books_itc - gl["itc_paise"],
            "matched": itc_matched,
        },
        # BANK-24 — what the bank lines put on BOTH sides of the two
        # comparisons above. Unlike the advance tax, this is NOT held out:
        # a bank charge posts a real GST Input debit, so the ledger carries
        # it and the return now does too, and the two agree. It is named
        # because a CA looking at a Table 4(A) figure larger than the
        # purchase register needs to see where the difference came from,
        # and because the §16(2)(aa) caveat beside it is about exactly
        # these rupees.
        "bank_lines": {
            "itc_paise": bank_gst.itc_paise,
            "blocked_paise": bank_gst.blocked_paise,
            "output_tax_paise": bank_gst.output_tax_paise,
            "inward_line_count": len(bank_gst.inward),
            "outward_line_count": len(bank_gst.outward),
        },
        # FA-08b — the disposals' own contribution to 3.1(a), on both sides
        # of the output-tax comparison. Named for the same reason: a CA
        # looking at 3.1(a) above the sales register needs to see where the
        # difference came from, and the s.18(6) caveat is about these
        # rupees.
        "asset_disposals": {
            "output_tax_paise": sum(d.tax.total_paise for d in disposals),
            "taxable_value_paise": sum(d.taxable_paise for d in disposals),
            "count": len(disposals),
        },
        "reconciled": output_matched and itc_matched,
        "ledger_by_head": gl["by_head"],
    }


def _gstr3b_from_books(db, firm_id: str, client_id: str, period: str, gstin: str,
                       filed_on: "date | None" = None,
                       frequency: Optional[str] = None,
                       state_code: Optional[str] = None,
                       cash_in_ledger: "dict[str, int] | None" = None) -> dict:
    """Compute GSTR-3B from posted books and reconcile to the General Ledger.

    `filed_on` is the date the return is (or will be) filed, and it is
    OPTIONAL for a reason: a return being prepared has no filing date, and
    substituting today would give Table 5.1 a figure that changes every day
    the return is not filed. Give it and §50(1) interest is computed per
    head; omit it and 5.1 is zeros, as before.

    `frequency` and `state_code` are the REGISTRATION'S OWN (GST-11). Rule 61A
    with the proviso to CGST §39(1) lets a person whose preceding-year
    aggregate turnover was up to ₹5 crore furnish this return QUARTERLY, and
    both facts follow from that: the books are read over the whole quarter,
    and the §50(1) clock runs from the 22nd or 24th of the month after the
    quarter rather than the 20th of the month after one of its months.
    Omitting them means monthly, which is what every caller predating QRMP
    meant and still means.

    EVERY PERIOD-KEYED READ IS ASKED FOR EVERY MONTH THE WINDOW COVERS, which
    is the rule worth keeping: a GSTR-2B is generated MONTHLY for a quarterly
    filer too, so capping three months of book ITC against one month's 2B
    would withhold credit Rule 36(4) does not withhold.
    """
    window = return_period.resolve(period, frequency)
    period, start, end = window.key, window.start, window.end

    # BANK-24 — resolved once and used three times: the outward side below, the
    # inward side after the bills, and the caveats on the way out. Both the
    # return and the reconciliation have to see the same set, and re-fetching
    # it per use is three cross-region round trips for one small answer.
    bank_gst = bank_charge_gst.declared_gst(
        _bank_lines_declaring_gst(db, firm_id, client_id, start, end))
    # FA-08b — the same shape, one fetch, used for the outward side and for the
    # caveats. `disposal_caveats` carries the two things the figures cannot
    # say: GSTR-1 has no invoice to carry these supplies, and s.18(6) may
    # demand more than the tax charged.
    disposals, disposal_caveats = section_18_6.outward_supplies(
        _disposals_declaring_gst(db, firm_id, client_id, start, end))

    sales = _outward_transactions(db, firm_id, client_id, start, end,
                                  bank_gst=bank_gst, disposals=disposals)
    # Credit handed to an Input Service Distributor (Rule 54(1A), POST-B-102) is in 3.1(a) because the portal fills it from the GSTR-1. Added
    # HERE and not in `_outward_transactions`, whose other reader is the turnover, and the circular says this is none.
    passed_on = isd_credit_service.credit_passed_on(db, firm_id, client_id, start, end)
    sales += isd_credit_service.as_3b_sales(passed_on)

    # Table 4(A)(2). Resolved once for the whole return — see
    # _import_of_services_vendors — and applied to bills AND to the notes that
    # adjust them, so a debit note against an imported service reduces the row
    # it was declared on rather than the domestic one beside it.
    imps_vendors, not_placed = _import_of_services_vendors(db, firm_id, client_id)

    bill_vendor_names, bills, price_increases, purchase_returns, purchases = _3b_purchases(
        db=db, firm_id=firm_id, client_id=client_id, bank_gst=bank_gst, end=end, imps_vendors=imps_vendors, start=start)

    reclaims, reversals = _3b_reversals(db=db, firm_id=firm_id, client_id=client_id, end=end, start=start, window=window)

    gstr2a, have_2b, months_without_2b, two_a_here, two_a_rows, two_b_by_document = _3b_against_the_statement(
        db=db, firm_id=firm_id, client_id=client_id, bills=bills, window=window)

    advances = _3b_advances(db=db, firm_id=firm_id, client_id=client_id, period=period, end=end, start=start)

    # Table 4(A)(1) — the Bill of Entry (PUR-18). POSTED documents only: a
    # draft has no journal behind it, and claiming credit on the return that
    # the ledger does not carry is exactly the books-vs-ledger difference the
    # reconciliation below exists to catch.
    #
    # NOT appended to `purchases`. A Bill of Entry is not a purchase bill: it
    # carries no reverse-charge liability, no CGST or SGST, and no accounts
    # payable, and `PurchaseTransaction` has a field for each of those that
    # would then have to be set to a lie.
    imports_of_goods = [
        ImportOfGoods(
            igst_paise=int(b.get("igst_paise") or 0),
            cess_paise=int(b.get("cess_paise") or 0),
            ineligible_igst_paise=int(b.get("ineligible_igst_paise") or 0),
            ineligible_cess_paise=int(b.get("ineligible_cess_paise") or 0),
        )
        for b in (bill_of_entry_service.for_period(db, firm_id, client_id, start, end) if gst_registration_scope.is_main() else [])
    ]

    # THE ELECTRONIC CREDIT LEDGER IS A RUNNING BALANCE (gst-06). What it held
    # when this window opened is spent with this return's own credit — CGST Act
    # s.49(4) — so the set-off runs against it, and the credit it leaves is the
    # next return's opening. Read per REGISTRATION (the ledger is per GSTIN) and
    # never raises: a balance nobody gave, or that could not be read, is reported
    # as such and no set-off is worked out on it (POST-A-998).
    opening_credit = gst_credit_ledger_service.opening_for(
        db, firm_id, client_id, gstin, start)

    # Table 4(A)(4): what a distributor sent this registration, in the month its GSTR-2B shows it (POST-B-102).
    from_distributors = isd_credit_service.credit_from_distributors(db, firm_id, client_id, window.months, end)

    result = compute_gstr3b(sales, purchases, gstr2a, reversals, reclaims,
                            have_2b=have_2b, advances=advances,
                            imports_of_goods=imports_of_goods,
                            two_b_by_document=two_b_by_document,
                            opening_credit=opening_credit.balance,
                            itc_barred=_credit_2b_bars(two_a_here),
                            from_distributors=from_distributors.credit,
                            inward_untaxed=inward_untaxed_service.table_5(
                                db, bills=bills, purchase_returns=purchase_returns, price_increases=price_increases, abroad=imps_vendors))

    # ── Reconcile the return to the posted General Ledger ─────────────────────
    gl = _gl_gst_movements(db, firm_id, client_id, start, end)
    advance_output, books_itc, books_output, itc_matched, ledger_comparable_output, output_matched = _3b_against_the_ledger(
        gl=gl, passed_on=passed_on, result=result)

    # THE SAME GAP GSTR-1 HAD, and the same fix. validate_gstr3b ran only from
    # POST /gst/gstr3b/compute — the endpoint that takes invoices FROM the
    # caller — and lib/data/gst.ts posts to /gstr3b/from-books, so its one
    # substantive rule never saw a real return. That rule is narrow (ITC more
    # than three times the output tax is a warning, not an error, because a
    # capital-goods month or an exporter under an LUT legitimately looks like
    # that), which is why the figures are the NET ones the return claims rather
    # than the gross: Table 4(C), not 4(A).
    gstr3b_validation = _validator.validate_gstr3b(
        gstin=gstin, period=period,
        output_igst=result.outward_taxable_igst,
        output_cgst=result.outward_taxable_cgst,
        output_sgst=result.outward_taxable_sgst,
        itc_igst=result.itc_net_igst,
        itc_cgst=result.itc_net_cgst,
        itc_sgst=result.itc_net_sgst,
    ) + _bills_with_a_cess_that_has_ended(db, bills) + _reverse_charge_from_a_supplier_nobody_placed(bills, not_placed)

    # A CLIENT WITH SEVERAL REGISTRATIONS (GST-05): asked once, because the
    # return carries it AND the tie-out below repeats it among its gaps.
    registration_caveat = gst_registration_scope.client_wide_sentence()
    # GST-07 — does the portal's Table 3.1, which it fills from the filed GSTR-1,
    # say what this build says? Reports a difference with its cause and changes
    # neither return. Never raises: see `gstr3b_tie_out_service`.
    gstr1_tie_out = gstr3b_tie_out_service.build(
        db, firm_id, client_id, gstin, window=window, result=result,
        sales=sales, registration_caveat=registration_caveat)

    turnover, turnover_not_read = _late_fee_turnover(db, firm_id, client_id, period)
    late_filing = late_filing_block(result, period, filed_on, frequency=window.frequency, state_code=state_code, cash_in_ledger=cash_in_ledger,
                                     aggregate_turnover_paise=turnover)
    if turnover_not_read and late_filing["available"]:
        late_filing["caveats"].append(turnover_not_read)
    # TABLE 5.1 IS THE SCREEN'S OWN INTEREST, not a second working of it (POST-A-763).
    # A quarter's file carries the quarter's LAST month (`ReturnPeriod.payload_period`), never the storage key.
    payload = result.as_gstn_payload(
        gstin, window.payload_period,
        interest_by_head={c["head"]: c["interest_paise"] for c in late_filing["interest_by_head"]} if late_filing["available"] else {})
    # What the GST department's own Excel utility would refuse in this file (POST-A-803): a warning each, the figure being right as computed.
    gstr3b_validation += [ValidationError(f.box, f.message, severity="warning") for f in gstr3b_utility_rules.findings(payload)]
    if late_filing.get("interest_gap") or (filed_on is not None and not late_filing["available"]):
        gstr3b_validation.append(ValidationError("intr_ltfee", INTEREST_IS_NOT_IN_THE_FILE + (late_filing.get("interest_gap") or late_filing["reason"]), severity="warning"))
    # The portal's reclaim and reverse-charge statements, which this return is refused or warned against (GSTN advisory 643, POST-C-031).
    portal_statements, statement_findings = gst_portal_statement_service.block(db, firm_id, client_id, gstin, window, payload)
    gstr3b_validation += [ValidationError(f.box, f.message, severity="warning") for f in statement_findings]
    owed_to_a_distributor = result.isd_owed_igst + result.isd_owed_cgst + result.isd_owed_sgst + result.isd_owed_cess
    return {
        "period": period,
        # WHAT THIS RETURN ACTUALLY COVERS (GST-11). A monthly registration
        # sees the month it asked for; a QRMP one (Rule 61A) sees the whole
        # quarter, keyed on its first month, with every month it contains
        # named. Served rather than derived on the screen, because the
        # frequency is a fact about the REGISTRATION and the browser holds no
        # registration.
        "period_window": window.as_dict(),
        # A NIL CAP IS NOT THE SAME AS A CAP NOBODY COULD APPLY. Rule 36(4)
        # only bites where a GSTR-2B is on file, and a quarter has three of
        # them; the months with none are named so a CA is not shown a return
        # whose ITC was left uncapped without being told why.
        "months_without_gstr2b": months_without_2b,
        "gstin": gstin,
        "source": "posted_general_ledger",
        "validation_errors": [e.as_dict() for e in gstr3b_validation
                              if e.severity == "error"],
        "validation_warnings": [e.as_dict() for e in gstr3b_validation
                                if e.severity == "warning"],
        # Paise-precise header totals for gst-workspace SaveGSTR3BRequest — kept
        # server-side (CLAUDE.md: zero business logic in the frontend) so the
        # caller never has to derive these from the rupee-rounded payload/summary.
        "tax_liability_paise": books_output,
        # Table 4(C): the credit actually claimed, net of the 4(B) reversals.
        # This is the figure stored on gst_returns and shown as "ITC Claimed",
        # so it has to be the one the return claims, not the gross 4(A).
        "itc_claimed_paise": result.itc_net_igst + result.itc_net_cgst + result.itc_net_sgst,
        # Table 6 after set-off. This is the credit-settled part ONLY, and it
        # is deliberately not the challan figure — see cash_payable_paise below.
        # None, with the three figures below it, where the ledger's opening
        # balance is not known: `credit_ledger.opening` says so and what to do.
        "net_tax_paise": result.net_tax_paise,
        # WHAT THE CA ACTUALLY PAYS. Reverse-charge tax under §9(3)/(4) cannot
        # be discharged out of credit: §49(4) allows the credit ledger to pay
        # only "output tax", and §2(82) defines output tax as EXCLUDING "tax
        # payable by him on reverse charge basis". So the challan is the
        # set-off result PLUS the whole 3.1(d) tax in cash. net_tax_paise alone
        # was being read as the amount to pay and was short by exactly that.
        "rcm_cash_paise": result.rcm_cash_paise,
        # Table 3.1.1(i)'s tax, in cash too: no credit pays it (Circular 167/23/2021-GST, Q.7).
        "operator_cash_paise": result.operator_cash_paise,
        "cash_payable_paise": result.cash_payable_paise,
        # What this return leaves behind. net_tax_paise of 0 is true both when
        # liability and credit cancel out and when credit exceeds liability by
        # lakhs; without this the screen cannot say which, and the difference
        # is the client's money. Computed in apps/api like every other
        # statutory figure — the screen renders it and derives nothing.
        "itc_carried_forward_paise": result.itc_carried_forward_paise,
        # THE LEDGER THIS RETURN OPENED WITH AND LEFT (gst-06): per head, where
        # the opening came from and whether it was KNOWN, and the closing the
        # next return chains from. ALWAYS PRESENT — an absent key and a null
        # one read the same to a screen, and "the ledger was not consulted" is
        # not the same answer as "nothing was in it". `itc_carried_forward_paise`
        # above is this block's closing total, kept as its own figure because
        # two screens already read it.
        "credit_ledger": credit_ledger.ledger_block(
            opening_credit,
            closing=_closing_credit(result), window_end=end),
        # The portal's two running statements: what each holds as this period opens, what this return adds and uses, and whether that is known.
        "portal_statements": portal_statements,
        "payload": payload,
        # WHAT BEING LATE COSTS (GST-21). Absent until a filing date is given —
        # a return being prepared has none, and computing interest against
        # today would give the screen a figure that changes every day the
        # return is not filed. The LATE FEE is computed for every year the
        # §47 table holds and is a refusal with a named gap for one it does
        # not. See domain/gst/late_filing.
        "late_filing": late_filing,
        # TWO OF TABLE 4(A)'S FIVE ROWS ARE STRUCTURALLY NIL, and a nil that
        # means "this product cannot see it" is not the same as a nil that
        # means "this client had none". 4(A)(2) is filled from the books now
        # (GST-24); these two cannot be, and say so rather than reading as an
        # answer. Same shape as `cess_gaps` and `payload_gaps`.
        "table_4a_gaps": _table_4a_gaps(from_distributors),
        # AND EVERY OTHER ROW THIS RETURN DECLARES NIL WITHOUT BEING ABLE TO
        # DERIVE IT. `table_4a_gaps` above has been served since GST-24 and NO
        # SCREEN EVER RENDERED IT, so the ISD sentence reached nobody; and
        # three more structurally-nil blocks in this same payload — 3.1.1's two
        # §9(5) rows, Table 5's inward exempt/nil-rated/non-GST values and
        # 4(D)(2) — carried their reason only in a source comment beside the
        # literal zero. All three are derived since. A superset, so a screen
        # renders one list.
        "undeclarable_rows": _undeclarable_rows(
            result.inward_untaxed, months_without_2b, sum(1 for r in _2b_barred(two_a_here) if r.get("is_amendment")),
            carried_over_voucher_service.of_the_period(db, firm_id, client_id, start, end, OLD_BOOKS_SUPPLIES), from_distributors, passed_on),
        # What an Input Service Distributor sent (Table 4(A)(4)) and what was handed to one (in 3.1(a)), document by document (POST-B-102).
        "distributor": {"received": from_distributors.documents, "waiting": from_distributors.waiting, "owed_paise": owed_to_a_distributor,
                        "said": isd_credit_service.said_of_a_distributor(from_distributors, passed_on, owed_to_a_distributor)},
        # Two rows that move no tax, in paise (POST-A-059, POST-A-064): the screen's figures behind Table 5 and Table 4(D)(2).
        "inward_untaxed": result.inward_untaxed.as_dict(),
        "itc_barred": {f"{h}_paise": getattr(result, f"itc_barred_{h}") for h in ("igst", "cgst", "sgst", "cess")},
        # A CLIENT WITH SEVERAL REGISTRATIONS (GST-05). Every document here is
        # fetched by client and none names a registration, so this return
        # contains the client's documents whichever GSTIN it is for. A sentence,
        # or None — ALWAYS PRESENT, because an absent key and a null key read
        # the same to a screen and are different states: null says the question
        # was asked and the answer was no.
        "registration_caveat": registration_caveat,
        # THE FILED GSTR-1, TIED OUT AGAINST THIS BUILD (GST-07). From July 2025
        # the portal fills Table 3.1 from the period's GSTR-1 and locks it, so
        # an invoice raised after that return was filed makes this 3B differ
        # from the one the portal will show. `status` says which of "filed and
        # compared", "not filed" (NOT a zero — there is nothing to compare
        # against yet) and "could not be read" this is.
        "gstr1_tie_out": gstr1_tie_out,
        # WHAT THE BANK LINES PUT ON THE RETURN, AND WHAT THEY CANNOT SUPPLY
        # (BANK-24). A charge the CA marked as carrying GST now reaches Table
        # 4(A)(5) and a receipt so marked reaches 3.1(a) — both were on the
        # ledger and on neither return before. These sentences are the half
        # that cannot be computed: §16(2)(aa) wants a supplier document nothing
        # here holds, and an outward supply with no tax invoice will not appear
        # in the GSTR-1 the portal compares this return against. Empty when no
        # bank line declared any GST, so a client who never uses the feature
        # sees nothing.
        "bank_line_caveats": list(bank_gst.caveats),
        # A reverse-charge bill is declared in the month it is dated in, and CGST Act ss.12(3) and 13(3) may put its tax in an earlier one
        # (POST-A-887). Named here and moved by nothing.
        # Bills whose invoice is of an earlier month and are claimed here because this is when they were booked (POST-A-964).
        "late_bills": _late_bills(db, firm_id, client_id, bills, bill_vendor_names, end=end),
        "reverse_charge_timing": rcm_timing_service.build(db, firm_id, client_id, bills=bills, start=start, end=end, vendor_names=bill_vendor_names),
        # The papers this return's credit rests on that are not there (POST-B-109): a self-invoice not issued, and a bill that charges GST from a
        # supplier whose registration had ended. Named; no figure moves.
        "papers_behind_the_credit": self_invoice_clock_service.behind_the_credit(db, firm_id, client_id, bills),
        # Tax on goods cleared in this period whose customs duty was still unpaid when it ended (POST-B-198): not in Table 4(A)(1), and said so.
        "imports_waiting": bill_of_entry_service.waiting_sentence(db, firm_id, client_id, start, end) if gst_registration_scope.is_main() else None,
        # WHAT AN ASSET DISPOSAL PUTS ON THIS RETURN, AND WHAT IT CANNOT SAY
        # (FA-08b). A sale of a capital asset is a supply and the disposal
        # journal now credits GST Output for it, so Table 3.1(a) declares it —
        # it was in neither the ledger nor the return before. These sentences
        # are the half that cannot be computed: GSTR-1 is built from invoices
        # and there is none behind a disposal (Rule 46), and CGST Act s.18(6)
        # charges the HIGHER of this tax and the credit taken on the asset
        # reduced for the time it was held, which the return does not carry.
        "disposal_caveats": list(disposal_caveats),
        "working": _3b_working(result=result, reversals=reversals, two_a_rows=two_a_rows),
        "reconciliation": _3b_reconciliation(
            advance_output=advance_output, bank_gst=bank_gst, books_itc=books_itc, disposals=disposals, gl=gl, itc_matched=itc_matched,
            ledger_comparable_output=ledger_comparable_output, output_matched=output_matched),
        "ca_review_required": True,   # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    }


@dataclass
class ClassifiedSales:
    """One window's outward documents, classified, plus the raw rows behind
    them.

    The RAW rows travel with the classified ones because the GSTR-1 path
    reconciles against them — a GL comparison and the note-cess gaps read
    per-head paise off the stored row, which `InvoiceForGSTR1` has already
    folded into its own shape. Re-fetching them beside the classified list
    would be a second read of the same three tables, and re-deriving them from
    the classified list would be a second definition of what the row said.
    """
    invoices: list[InvoiceForGSTR1]
    invoices_raw: list[dict]
    cns_raw: list[dict]
    sdns_raw: list[dict]
    note_parents: dict
    #: Rule 54(1A) documents handed to an Input Service Distributor (POST-B-102). Those carried are in `invoices` and in none of the raw rows.
    passed_on: isd_credit_service.PassedOn


def _classified_sales_documents(db, firm_id: str, client_id: str,
                                start: str, end: str) -> "ClassifiedSales":
    """Every outward document of a window, classified, ready for a builder.

    EXTRACTED RATHER THAN COPIED, and that is the point. `gstr1_from_books`
    held this inline, and the Invoice Furnishing Facility (CGST Rule 59(2))
    needs the SAME documents for one month of a quarter. Two fetch-and-classify
    paths would be two answers to "what did this client supply in March", and
    the IFF's whole value rests on furnishing exactly what the quarterly return
    will later declare — a document furnished early under one classification
    and declared later under another is worse for the recipient than not
    furnishing it at all.

    The window is a (start, end) pair rather than a period key because
    `return_period.resolve` has already decided what the period means by the
    time a caller gets here; resolving it twice is how the two would disagree
    about a quarter.
    """
    invoices_raw = _posted_sales(db, firm_id, client_id, start, end)
    cns_raw = _issued_credit_notes(db, firm_id, client_id, start, end)
    # Sales debit notes (sales_debit_notes) belong in Table 9B (CDNR/CDNUR) same
    # as credit notes — domain/gst/classifier.py and gstr1_builder.py already
    # treat transaction_type "debit_note" as a first-class CDNR member (the
    # "ntty": "D" vs "C" flag). This function previously never fetched the
    # table at all, so a sales debit note issued in the period never appeared
    # in the from-books GSTR-1 and the reconciliation below silently ignored
    # its GL output-tax movement (task, 2026-07-24).
    sdns_raw = _issued_sales_debit_notes(db, firm_id, client_id, start, end)

    # Resolve customer GSTIN / name / place of supply (no nested select — join here).
    cust_ids = {r.get("customer_id") for r in (invoices_raw + cns_raw + sdns_raw) if r.get("customer_id")}
    cust_by_id: dict = {}
    if cust_ids:
        rows = gst_read_memo.rows_by_id("customers", firm_id, cust_ids, lambda ids: (
            db.table("customers").select("id, name, gstin, state_code")
            .eq("firm_id", firm_id).in_("id", list(ids)).execute().data) or [])
        cust_by_id = {c["id"]: c for c in rows}

    _REF_FIELD = {"sales_invoice": "invoice_no", "credit_note": "credit_note_no", "debit_note": "debit_note_no"}
    _DATE_FIELD = {"sales_invoice": "invoice_date", "credit_note": "credit_note_date", "debit_note": "debit_note_date"}

    # A note declares the classification of the invoice it adjusts (CGST §34).
    # Resolved once here; the parent may pre-date the period being filed.
    note_parents = _classification_by_parent_invoice(db, firm_id, client_id, cns_raw + sdns_raw)

    # Line items for table 12's HSN summary — invoices AND both note types, so
    # the summary can net (task #166). Each document type keeps its own map;
    # ids are only unique within a table.
    lines_by_doc = {
        "sales_invoice": _document_lines(
            db, "client_sales_invoice_lines", "sales_invoice_id",
            [r["id"] for r in invoices_raw if r.get("id")], invoices_raw),
        "credit_note": _document_lines(
            db, "credit_note_lines", "credit_note_id",
            [r["id"] for r in cns_raw if r.get("id")], cns_raw),
        "debit_note": _document_lines(
            db, "sales_debit_note_lines", "debit_note_id",
            [r["id"] for r in sdns_raw if r.get("id")], sdns_raw),
    }

    def _to_gstr1(r: dict, doc_type: str) -> InvoiceForGSTR1:
        cust = cust_by_id.get(r.get("customer_id"), {})
        gstin_party = cust.get("gstin")
        pos = r.get("supply_state_code") or cust.get("state_code") or ""
        # Was hardcoded "Regular", so an SEZ supply or a deemed export was
        # declared as an ordinary B2B invoice and the recipient had nothing to
        # match an IGST §16(4) refund claim against. Notes carry no such column
        # of their own and used to keep the default outright — they now inherit
        # from the original invoice instead.
        if doc_type == "sales_invoice":
            cls = {
                "supply_type": r.get("supply_type") or "taxable",
                "invoice_type": r.get("invoice_type") or "Regular",
                "ecommerce_supply": r.get("ecommerce_supply"),
                "ecommerce_gstin": r.get("ecommerce_gstin"),
            }
        else:
            cls = _note_classification(r, note_parents)
        # Tables 14 and 15, from the period whose form has them.
        cls = {**cls, **_through_an_operator(cls, start, ecommerce_operator.TABLES_14_AND_15_FROM)}
        txn = TransactionForClassification(
            id=r.get("id", ""),
            transaction_type=doc_type,
            party_gstin=gstin_party,
            is_interstate=bool(r.get("is_interstate", False)),
            taxable_amount_paise=int(r.get("taxable_amount_paise") or 0),
            supply_type=cls["supply_type"],
            invoice_type=cls["invoice_type"],
            place_of_supply=pos,
            # Rule 59(4) tests the invoice VALUE, and the limit it is tested
            # against depends on the invoice date.
            invoice_value_paise=_document_value_paise(r),
            transaction_date=r.get(_DATE_FIELD[doc_type]) or "",
            # IGST Act s.16: a zero-rated supply either bears IGST (sub-section 4,
            # refunded afterwards) or does not (sub-section 3, under an LUT or bond).
            # The classifier could not tell, so every export was declared
            # WOPAY — asking for a refund of accumulated credit rather than of
            # the tax actually paid.
            igst_paise=int(r.get("igst_paise") or 0),
        )
        return InvoiceForGSTR1(
            id=r.get("id", ""),
            transaction_type=doc_type,
            reference_no=r.get(_REF_FIELD[doc_type]) or "",
            transaction_date=r.get(_DATE_FIELD[doc_type]) or "",
            party_gstin=gstin_party,
            party_name=cust.get("name") or "",
            place_of_supply=pos,
            is_interstate=bool(r.get("is_interstate", False)),
            taxable_amount_paise=int(r.get("taxable_amount_paise") or 0),
            cgst_paise=int(r.get("cgst_paise") or 0),
            sgst_paise=int(r.get("sgst_paise") or 0),
            igst_paise=int(r.get("igst_paise") or 0),
            cess_paise=int(r.get("cess_paise") or 0),
            # Credit/debit notes (credit_notes / sales_debit_notes tables) have no
            # round_off column → .get None → 0.
            round_off_paise=int(r.get("round_off_paise") or 0),
            # Same resolved classification the classifier was handed above —
            # NOT r.get(...) again. _build_nil reads supply_type off this
            # object to split table 8's nil/exempt/non-GST columns, so reading
            # the note's own absent column here would classify it as nil and
            # then report it as taxable.
            is_reverse_charge=cls.get("is_reverse_charge", bool(r.get("is_reverse_charge", False))),
            invoice_type=cls["invoice_type"],
            supply_type=cls["supply_type"],
            gst_invoice_category=classify_transaction(txn),
            original_invoice_ref=r.get("sales_invoice_id") if doc_type != "sales_invoice" else None,
            original_invoice_date=None,
            # Real lines, so table 12 reports actual HSN/SAC codes instead of a
            # single "OTH" row — for notes too, which _build_hsn_summary now
            # nets rather than skipping.
            lines=lines_by_doc.get(doc_type, {}).get(r.get("id") or "", []),
            # Table 6A's shipping bill — migration 349. Only a sales invoice
            # carries one; a credit note against an export has no shipping bill
            # of its own, and .get on a row that has no such column returns
            # None anyway, which is the "not recorded" state.
            shipping_bill_no=(r.get("shipping_bill_no") or None),
            shipping_bill_date=(str(r.get("shipping_bill_date"))[:10]
                                if r.get("shipping_bill_date") else None),
            port_code=(r.get("port_code") or None),
            adjusts_a_table_5_invoice=(None if doc_type == "sales_invoice" else _adjusts_a_table_5_invoice(r, note_parents)),
            ecommerce_supply=cls["ecommerce_supply"],
            ecommerce_gstin=cls["ecommerce_gstin"],
        )

    invoices = ([_to_gstr1(r, "sales_invoice") for r in invoices_raw]
                + [_to_gstr1(r, "credit_note") for r in cns_raw]
                + [_to_gstr1(r, "debit_note") for r in sdns_raw])
    # A Rule 54(1A) invoice is declared here "to transmit the same to the ISD" and is in no sales register (POST-B-102): added to what the return declares, never to
    # the raw rows the ledger check adds up.
    passed_on = isd_credit_service.credit_passed_on(db, firm_id, client_id, start, end)
    invoices += isd_credit_service.as_gstr1_documents(passed_on)
    return ClassifiedSales(invoices=invoices, passed_on=passed_on, invoices_raw=invoices_raw,
                           cns_raw=cns_raw, sdns_raw=sdns_raw,
                           note_parents=note_parents)


def iff_from_books(db, firm_id: str, client_id: str, period: str,
                   gstin: str) -> dict:
    """`_iff_from_books` for the registration `gstin` names, from that registration's documents alone (POST-B-091)."""
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin):
        return _iff_from_books(db, firm_id, client_id, period, gstin)


def _iff_from_books(db, firm_id: str, client_id: str, period: str,
                    gstin: str) -> dict:
    """One month's Invoice Furnishing Facility (CGST Rule 59(2)) from the books.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    `period` is the MMYYYY of the CALENDAR MONTH being furnished for, and it is
    resolved MONTHLY however the registration files. That is the one place this
    differs from every other reader in this module: `return_period.resolve`
    would widen a QRMP client's March to the whole of Q4, which is exactly what
    the facility exists to avoid — the point is to furnish ONE month early.

    IT READS THE SAME DOCUMENTS THE QUARTERLY RETURN WILL. Both go through
    `_classified_sales_documents`, so a document furnished here and the same
    document declared in the quarter three weeks later cannot be classified
    differently. Two fetch paths would make that possible, and a recipient
    whose 2B shows one figure early and another later is worse off than one who
    simply waited.

    Nothing is stored and nothing is transmitted. The facility has no row of
    its own: `gstr1_returns` is keyed on (client, period, gstin) and a month of
    a quarter is not a return period — writing one would collide with the
    quarter it belongs to, which is migration 390's key doing its job.
    """
    # Imported HERE rather than at module scope, the way the s.50(1) clock
    # above already imports its own dates: `services.compliance_engine` is
    # reached from a service, and this module is imported by it in turn.
    from services.compliance_engine import (
        gst_period_month_in_quarter, iff_due_date)
    from domain.gst.registrations import MONTHLY

    window = return_period.resolve(period, MONTHLY)
    period, start, end = window.key, window.start, window.end

    classified = _classified_sales_documents(db, firm_id, client_id, start, end)

    # WHERE THIS MONTH SITS IN ITS QUARTER decides whether the facility exists
    # for it at all — the third month has none — and that is derived here from
    # the one authority rather than counted locally.
    month_number = int(period[:2])
    position = gst_period_month_in_quarter(month_number)

    # Tables 9A and 9C (POST-A-601): the outstanding corrections the quarterly GSTR-1 would declare, gathered by the one
    # function that gathers them, and only for a month the facility reaches.
    amendment_sections: dict = {}
    if iff.month_has_iff(position):
        from services.gst_amendment_service import outstanding_amendments
        outstanding = outstanding_amendments(db, firm_id, client_id, period, gstin=gstin)
        amendment_sections = {k: v for k, v in (outstanding.get("sections") or {}).items()
                              if k in iff.AMENDMENT_SECTIONS_IN_IFF}
    try:
        built = iff.build_iff(classified.invoices, gstin, period,
                              month_in_quarter=position, amendment_sections=amendment_sections)
    except ValueError as e:
        # A refusal, not a failure: the third month of a quarter is a real
        # month a CA may well ask about, and the answer is a sentence rather
        # than a 500.
        return {"period": period, "gstin": gstin, "available": False,
                "reason": str(e), "month_in_quarter": position,
                "payload": {}, "not_carried": [], "notes": []}

    due = iff_due_date(int(period[2:]), month_number)
    return {
        "period": period,
        "gstin": gstin,
        "available": True,
        "month_in_quarter": position,
        "due_date": due.isoformat() if due else None,
        "window_opens_day": iff.WINDOW_OPENS_DAY,
        "window_closes_day": iff.WINDOW_CLOSES_DAY,
        "payload": built.payload,
        "summary": built.summary,
        "document_count": built.document_count,
        "cumulative_value_paise": built.cumulative_value_paise,
        "cap_paise": built.cap_paise,
        "cap_exceeded": built.cap_exceeded,
        "excess_paise": built.excess_paise,
        "not_carried": built.not_carried,
        "notes": built.notes,
        "verified": iff.VERIFIED,
    }


def gstr1_from_books(db, firm_id: str, client_id: str, period: str, gstin: str,
                     aggregate_turnover_paise: Optional[int] = None,
                     frequency: Optional[str] = None,
                     reconcile_to_ledger: bool = True,
                     with_table_13_coverage: bool = True) -> dict:
    """`_gstr1_from_books` for the registration `gstin` names, from that registration's documents alone (POST-B-091)."""
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin):
        return _gstr1_from_books(db, firm_id, client_id, period, gstin, aggregate_turnover_paise, frequency,
                                 reconcile_to_ledger, with_table_13_coverage)


def _gstr1_from_books(db, firm_id: str, client_id: str, period: str, gstin: str,
                      aggregate_turnover_paise: Optional[int] = None,
                      frequency: Optional[str] = None,
                      reconcile_to_ledger: bool = True,
                      with_table_13_coverage: bool = True) -> dict:
    """Build GSTR-1 from posted sales invoices + issued credit/debit notes, and
    reconcile the total output tax to the General Ledger GST-output control
    accounts.

    `with_table_13_coverage=False` (POST-A-415) leaves out the reads of the other documents Table 13 declares (delivery challans, and the
    self-invoices and payment vouchers of reverse-charge purchases): the payload's Table 13 then has rows for invoices and notes only, and
    `"table_13_coverage"` is None. Only for a rebuild that is not itself a return to be filed: the comparison of a filed return with the
    books, which never compares Table 13, and the IRN check.

    `reconcile_to_ledger=False` (POST-A-265) leaves that reconciliation out and returns `"reconciliation": None`. It is the only thing in
    this build that reads the LEDGER (every entry dated in the window and then every line of each of them, in chunks of two hundred), which
    is by far the heaviest read of the build and the one a caller that wants the RETURN does not use: the comparison of a filed return with
    the books (`gst_exception_service.drift_since_filing`) reads the rebuilt payload and its gaps only, and an amendment build asks it
    once per earlier filed period. Left at its default every other caller is unchanged.

    `aggregate_turnover_paise` is the client's CGST §2(6) aggregate turnover for
    the PRECEDING financial year — what Notification 78/2020-Central Tax reads
    on for Table 12's HSN digits. **None means nobody recorded it**, which the
    return reports as a gap; it used to default to `0`, a real turnover meaning
    "below every threshold", so every client was silently told HSN was optional
    (GST-17).

    `frequency` is the REGISTRATION'S OWN (GST-11). Rule 59(2) with Rule 61A
    lets a QRMP filer furnish this return QUARTERLY, so the window is the whole
    quarter and the return is keyed on its first month. Omitting it means
    monthly. The two interim months' INVOICE FURNISHING FACILITY is built apart
    from this return by `iff_from_books` above, and this return names it — see
    `return_period.IFF_AVAILABLE`.
    """
    window = return_period.resolve(period, frequency)
    period, start, end = window.key, window.start, window.end

    classified = _classified_sales_documents(db, firm_id, client_id, start, end)
    invoices = classified.invoices
    invoices_raw, cns_raw, sdns_raw = (classified.invoices_raw, classified.cns_raw,
                                       classified.sdns_raw)
    note_parents = classified.note_parents

    # THE VALIDATOR RUNS HERE, on the path a CA actually uses.
    #
    # domain/gst/validator.validate_gstr1 checks the things that get a return
    # REJECTED at the portal or filed wrong — a duplicate invoice number, a
    # place of supply that is not a state, CGST != SGST on an intra-state
    # supply, IGST on an intra-state supply, tax that does not follow from the
    # taxable value, an invoice dated outside the period being filed. It was
    # reachable only from POST /gst/gstr1/build and POST /gst/validate/gstr1,
    # and NEITHER SCREEN CALLS EITHER: the GST workspace posts to
    # /gstr1/from-books, which validated the FILER's own GSTIN and the period
    # string and nothing else. So the one path in use was the one path with no
    # checks.
    #
    # In the service, not in the router, because /gstr1/with-amendments spreads
    # this function's result and would otherwise need its own copy — and two
    # copies of a validation are how one of them stops being run (CLAUDE.md:
    # when a rule has to exist twice, MOVE it).
    #
    # REPORTED, NOT RAISED. A 422 would hide every other table from the CA over
    # one bad invoice, and the CA is the one who decides what to do about it —
    # the same reason /gstr1/build returns them in the body. Nothing here files
    # anything.
    validation = _validator.validate_gstr1(gstin, period, [
        InvoiceToValidate(
            reference_no=inv.reference_no,
            transaction_date=inv.transaction_date,
            party_gstin=inv.party_gstin,
            place_of_supply=inv.place_of_supply,
            taxable_amount_paise=inv.taxable_amount_paise,
            cgst_paise=inv.cgst_paise,
            sgst_paise=inv.sgst_paise,
            igst_paise=inv.igst_paise,
            is_interstate=inv.is_interstate,
            gst_rate=None,
            # These CGST and SGST figures are the books' own, summed from
            # lines taxed by domain/sales/line_tax.compute_line_gst, whose
            # SGST carries each line's odd paisa -- so the halves may differ
            # by up to one paisa per line (CGST Act s.9(1)) and not otherwise.
            line_count=len(inv.lines),
        )
        for inv in invoices
    ])
    # A cess on an invoice dated after the rate went Nil (POST-A-764). Invoices only: a note adjusts its original supply's tax, so its
    # own date does not decide it (`domain/gst/cess_in_force`).
    for inv in invoices:
        if inv.transaction_type != "sales_invoice":
            continue
        ended = cess_in_force.notice(inv.transaction_date, [ln.hsn_sac_code for ln in inv.lines if ln.cess_paise > 0])
        if ended:
            validation.append(ValidationError("cess", ended, inv.reference_no, severity="warning"))

    # THE CALLER'S FIGURE WINS, AND THE BOOKS ANSWER WHERE THERE IS NONE —
    # `domain/tds/deductor.resolve`'s shape. A screen that has one (a CA typing
    # over it for a one-off build) is honoured; every other caller gets the
    # figure recorded on `client_gst_turnover` for the PRECEDING financial
    # year, which is what Notification 78/2020 reads on. Still None where
    # nobody has recorded one, and the return NAMES that rather than filing a
    # zero that reads as "below every threshold".
    if aggregate_turnover_paise is None:
        try:
            aggregate_turnover_paise = (
                client_gst_turnover_service.turnover_governing_period(
                    db, firm_id, client_id, start))
        except Exception:  # noqa: BLE001 — a missing table or a failed read
            # must not take the whole return down: the requirement is then
            # not known, and the return says it is because the read failed.
            aggregate_turnover_paise = None
            validation.append(ValidationError("aggregate_turnover", TURNOVER_NOT_READ, severity="warning"))

    # TABLE 13's CANCELLED DOCUMENTS (GST-18). Fetched here rather than derived
    # in the builder, which is given the posted-and-issued documents only —
    # which is why `cancel` was a hard-coded 0 for every client and period.
    # A read that fails hands the builder None rather than an empty list, so
    # the return says the count was not read instead of declaring that none
    # were cancelled.
    try:
        cancelled_docs = [
            CancelledDocument(reference_no=str(r.get("invoice_no") or r.get("id") or ""),
                              transaction_type="sales_invoice")
            for r in _cancelled_sales(db, firm_id, client_id, start, end)
        ]
    except Exception:  # noqa: BLE001 — see above; a named gap, not a nil
        cancelled_docs = None

    # TABLE 13's OTHER DOCUMENTS (POST-A-415): the challans, self-invoices and payment vouchers one of the form's rows names.
    other_docs = (table_13_coverage_service.other_documents(db, firm_id, client_id, start, end) if with_table_13_coverage else None)
    payload = build_gstr1(invoices, gstin, period, aggregate_turnover_paise,
                          cancelled_documents=cancelled_docs, other_documents=other_docs)

    # Tables 11A and 11B — advances. Merged here rather than inside
    # build_gstr1() because they come from RECEIPTS, not from the invoices the
    # builder is given, and the builder stays a pure function of its input.
    #
    # Empty unless the client is marked as one whose advances bear tax:
    # Notification 66/2017-Central Tax removed the charge for advances on
    # goods, so for most registered persons there is no Table 11 at all. A
    # section with no rows is omitted rather than sent empty — the GSTN tool
    # writes a section only when it has something to declare.
    # build_gstr1 returns a GSTR1Payload dataclass; the GSTN JSON is the
    # `.payload` dict inside it. Writing to the dataclass raises, which is how
    # the payload-level test caught this merge never working at all.
    # Each registration's own advances: the receipts it received (POST-B-091, migration 795; the scope is open).
    table_11 = gst_advance_service.table_11_sections(db, firm_id, client_id, period, bounds=(start, end))
    for key in ("at", "txpd"):
        if table_11.get(key):
            payload.payload[key] = table_11[key]
    # An advance the client's own settings make taxable, that this return does
    # not declare because nobody recorded its rate or its place of supply. Same
    # list as the builder's own gaps: a document the return does not carry.
    payload.gaps.extend(table_11.get("gaps") or [])

    # Asked with the ledger, and not for an earlier period built only to be compared with what was filed.
    old_books = carried_over_voucher_service.of_the_period(
        db, firm_id, client_id, start, end, OLD_BOOKS_SUPPLIES - {"Purchase"}) if reconcile_to_ledger else 0
    if old_books:
        payload.gaps.append({"kind": "old_books_vouchers", "reference_no": period, "reason": _old_books_sentence(old_books)})

    # WHAT A QUARTERLY RETURN SAYS ABOUT ITSELF (GST-11; POST-A-732). Two
    # sentences: the form's own `fp` carries the quarter's LAST month, as GSTN's
    # offline tool manual asks, while the return is stored under the first; and
    # CGST Rule 59(2)'s Invoice Furnishing Facility
    # for months 1 and 2 is available but is prepared apart from this return
    # (`iff_from_books`) — so without it the recipient's credit waits for this
    # return. Emitted only on a quarter: a monthly filer owes neither.
    if window.is_quarter:
        payload.payload["fp"] = window.payload_period
        # `GAP_RETURN_CAVEAT`, not the literal "REPORTED_NOT_WITHHELD" that
        # stood here: that is the name of the SET and is not a member of it,
        # so `withheld_gaps` counted both of these as documents held out of
        # the payload and the screen headed them "Not declared in this return".
        payload.gaps.append({
            "kind": gstr1_builder.GAP_RETURN_CAVEAT,
            "reference_no": window.key,
            "reason": return_period.PAYLOAD_PERIOD_CAVEAT.format(key=window.key, filed_under=window.payload_period),
        })
        payload.gaps.append({
            "kind": gstr1_builder.GAP_RETURN_CAVEAT,
            "reference_no": window.key,
            "reason": return_period.IFF_AVAILABLE,
        })

    # A CLIENT WITH SEVERAL REGISTRATIONS (GST-05). Nothing on an invoice, note
    # or bill names the registration it belongs to, so this return is built from
    # the client-wide documents whichever GSTIN it is "for". Said on the return
    # as a caveat — not refused, because a saved return must stay readable — and
    # asked once, here, rather than by each router that calls this.
    registration_caveat = gst_registration_scope.client_wide_sentence()
    if registration_caveat:
        payload.gaps.append({
            "kind": gstr1_builder.GAP_RETURN_CAVEAT,
            "reference_no": gstin,
            "reason": registration_caveat,
        })

    # What was handed to an Input Service Distributor (POST-B-102): said where the return carries it, and named as left out where it passes integrated tax.
    passed_on = classified.passed_on
    said_of_it = isd_credit_service.passed_on_sentence(passed_on)
    if said_of_it:
        payload.gaps.append({"kind": gstr1_builder.GAP_RETURN_CAVEAT, "reference_no": window.key, "reason": said_of_it})
    payload.gaps += [{"kind": "isd_integrated_tax", "reference_no": str(r["document_no"]), "reason": isd_credit_service.integrated_tax_sentence(r)} for r in passed_on.integrated]

    # What the GST department's own offline tool would refuse in this file (POST-A-803). A row the validator above already reports for the
    # same reason is not reported twice.
    said = {(e.field, e.invoice_ref or "") for e in validation}
    validation.extend(ValidationError(r.field, r.message, r.reference_no or None)
                      for r in gstn_offline_rules.refusals(payload.payload) if (r.field, r.reference_no) not in said)

    reconciliation = (_ledger_reconciliation(db, firm_id, client_id, start, end, invoices_raw, cns_raw, sdns_raw)
                      if reconcile_to_ledger else None)

    return {
        "period": period,
        # WHAT THIS RETURN COVERS (GST-11) — the month asked for, or the whole
        # QRMP quarter keyed on its first month. See gstr3b_from_books.
        "period_window": window.as_dict(),
        "gstin": gstin,
        "source": "posted_general_ledger",
        # Paise-precise header totals for gst-workspace SaveGSTR1Request — mirrors
        # build_gstr1()'s own "totals_rupees" (payload.summary), computed in paise
        # here so the caller never rounds a rupee figure back into paise
        # (CLAUDE.md: integer paise arithmetic only, never floats).
        # The sales invoices and what was handed to a distributor, as the payload carries them.
        **{f"total_{h}_paise": sum(int(r.get(f"{h}_paise") or 0) for r in [*invoices_raw, *(p for p in passed_on.carried if p["kind"] == "invoice")]) for h in ("igst", "cgst", "sgst", "cess")},
        "payload": payload.payload,
        "summary": payload.summary,
        "invoice_count": payload.invoice_count,
        "taxable_total_paise": payload.taxable_total_paise,
        "tax_total_paise": payload.tax_total_paise,
        # Same two keys, same shape, as POST /gst/gstr1/build — so a screen
        # reads one contract whichever way the payload was produced.
        "validation_errors": [e.as_dict() for e in validation if e.severity == "error"],
        "validation_warnings": [e.as_dict() for e in validation if e.severity == "warning"],
        # DOCUMENTS THE PAYLOAD DOES NOT CARRY. Distinct from validation: a
        # validation error is a document that IS in the return and is wrong; a
        # gap is a document that is NOT in the return at all. Filing short is
        # the failure a CA finds out about from the recipient.
        # STAMPED with `withheld`, because two of the kinds in this list are
        # about a row the payload DOES carry — see `stamp_withheld`.
        "payload_gaps": gstr1_builder.stamp_withheld(payload.gaps),
        # WHAT TABLE 13 LOOKED AT AND WHAT IT DID NOT (POST-A-415). Its own field and not a gap: a sentence true of every return would
        # make every return a draft and would be listed by the GSTR-3B tie-out as a document held out of the GSTR-1. None means the
        # caller did not ask (the rebuild that compares a filed return with the books), which is not the same as "nothing to say".
        "table_13_coverage": (
            gstr1_builder.table_13_coverage(other_docs, several_registrations=gst_registration_scope.several())
            if other_docs is not None else None),
        # A s.34 note in this period that carries no compensation cess and
        # adjusts an invoice that did (POST-A-058, migration 615). Empty on
        # every return whose notes adjust cess-free invoices, which is almost
        # all of them, and on every note that carries its own cess.
        "cess_gaps": _note_cess_not_carried(cns_raw + sdns_raw, note_parents),
        "reconciliation": reconciliation,
        "ca_review_required": True,   # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    }


def _ledger_reconciliation(db, firm_id: str, client_id: str, start: str, end: str,
                           invoices_raw: list, cns_raw: list, sdns_raw: list) -> dict:
    """The books' net output tax against the General Ledger's GST-output control accounts for the window. GSTR-1 tax total is gross (before
    credit notes, before debit notes); compare against sales-only GST in the GL (credit notes are the CDNR reduction, debit notes the CDNR
    increase).

    For one of several registrations the check is the CLIENT's (POST-B-091): the ledger is not split by registration, so every
    registration's documents are compared with it, and the answer says so."""
    several = gst_registration_scope.several()
    if several:   # not `ledger_is_shared`: an Input Service Distributor issues no sale, so its documents are in no output ledger
        with gst_registration_scope.unscoped():
            invoices_raw = _posted_sales(db, firm_id, client_id, start, end)
            cns_raw = _issued_credit_notes(db, firm_id, client_id, start, end)
            sdns_raw = _issued_sales_debit_notes(db, firm_id, client_id, start, end)
    gl = _gl_gst_movements(db, firm_id, client_id, start, end)
    inv_output = sum(int(r.get("cgst_paise") or 0) + int(r.get("sgst_paise") or 0)
                     + int(r.get("igst_paise") or 0) for r in invoices_raw)
    cn_output = sum(int(r.get("cgst_paise") or 0) + int(r.get("sgst_paise") or 0)
                    + int(r.get("igst_paise") or 0) for r in cns_raw)
    dn_output = sum(int(r.get("cgst_paise") or 0) + int(r.get("sgst_paise") or 0)
                    + int(r.get("igst_paise") or 0) for r in sdns_raw)
    net_books_output = inv_output - cn_output + dn_output
    return {
        "net_output_gst": {
            "books_paise": net_books_output,
            "ledger_paise": gl["output_paise"],
            "difference_paise": net_books_output - gl["output_paise"],
            "matched": net_books_output == gl["output_paise"],
        },
        "reconciled": net_books_output == gl["output_paise"],
        **({"scope": "client", "scope_note": gst_registration_scope.LEDGER_IS_THE_CLIENTS} if several else {}),
    }


# ── GSTR-9 annual summary (CGST Act §44) ─────────────────────────────────────
#
# There is no gstr9 computation builder in domain/gst yet: nothing derives the
# annual return's tables from the books. What CAN be derived honestly today is
# the picture the portal itself starts from — which months of the FY have a
# filed GSTR-1 and GSTR-3B, which are missing, and the year's totals from the
# filed GSTR-1 headers. That is at most 24 HEADER rows for a year (CLAUDE.md:
# rows proportional to the answer, never per-line transaction data), and the
# aggregation is pure so it is testable without a database.

# April-first month labels of an Indian financial year (1 April – 31 March).
_FY_MONTH_LABELS = ("Apr", "May", "Jun", "Jul", "Aug", "Sep",
                    "Oct", "Nov", "Dec", "Jan", "Feb", "Mar")


def gstr9_fy_periods(financial_year: str) -> list[str]:
    """'2025-26' → the twelve MMYYYY period strings of that FY, April first.

    The financial year runs 1 April to 31 March (the CGST Act leaves
    "financial year" to the General Clauses Act 1897 §3(21), which starts it
    on 1 April), so FY 2025-26 is 042025..122025 then 012026..032026. Raises ValueError in plain words on a malformed FY string
    so a demo endpoint can answer instead of 500ing.
    """
    parts = str(financial_year or "").split("-")
    if (len(parts) != 2 or len(parts[0]) != 4 or not parts[0].isdigit()
            or len(parts[1]) != 2 or not parts[1].isdigit()):
        raise ValueError(
            f"Financial year {financial_year!r} is not in the '2025-26' form "
            "this return stores.")
    start_year = int(parts[0])
    if int(parts[1]) != (start_year + 1) % 100:
        raise ValueError(
            f"Financial year {financial_year!r} does not name two consecutive "
            "years — expected e.g. '2025-26'.")
    return ([f"{mm:02d}{start_year}" for mm in range(4, 13)]
            + [f"{mm:02d}{start_year + 1}" for mm in range(1, 4)])


def gstr9_summary_from_returns(financial_year: str, gstr1_rows: list[dict],
                               gstr3b_rows: list[dict]) -> dict:
    """The annual picture GSTR-9 is auto-populated from, out of the year's
    monthly return HEADER rows.

    CGST Act §44 read with Rule 80(1): the annual return consolidates the
    financial year's GSTR-1 and GSTR-3B, and the portal opens FORM GSTR-9 for
    filing only once every one of them is filed. So per month the demo needs:
    is there a filed GSTR-1, is there a filed GSTR-3B — and the FY totals of
    the FILED GSTR-1 headers, in integer paise throughout.

    "Filed" means status == 'submitted' — the status the genuine
    record-it-after-filing-on-the-portal path writes. A draft or approved
    return is prepared, not filed, and does not count.

    Pure: rows in, dict out, no database. gstr1_rows may contain rows of any
    return_type (the gstr1_returns store also holds GSTR-9 rows since
    migration 053, and rows predating that migration carry no return_type at
    all — the column's DB default is 'gstr1'); anything that is not a monthly
    GSTR-1 of this FY is ignored.
    """
    periods = gstr9_fy_periods(financial_year)
    in_fy = set(periods)

    g1_by_period: dict[str, dict] = {}
    for r in gstr1_rows:
        if (r.get("return_type") or "gstr1") != "gstr1":
            continue
        p = str(r.get("period") or "")
        if p in in_fy:
            g1_by_period[p] = r
    g3b_by_period: dict[str, dict] = {}
    for r in gstr3b_rows:
        p = str(r.get("period") or "")
        if p in in_fy:
            g3b_by_period[p] = r

    months: list[dict] = []
    missing_gstr1: list[str] = []
    missing_gstr3b: list[str] = []
    gstr1_filed = gstr3b_filed = 0
    totals = {"taxable_paise": 0, "igst_paise": 0, "cgst_paise": 0,
              "sgst_paise": 0, "cess_paise": 0}

    for i, p in enumerate(periods):
        label = f"{_FY_MONTH_LABELS[i]} {p[2:]}"
        g1 = g1_by_period.get(p)
        g3b = g3b_by_period.get(p)
        g1_status = (g1 or {}).get("status")
        g3b_status = (g3b or {}).get("status")
        if g1 and g1_status == "submitted":
            gstr1_filed += 1
            totals["taxable_paise"] += int(g1.get("total_taxable_paise") or 0)
            totals["igst_paise"] += int(g1.get("total_igst_paise") or 0)
            totals["cgst_paise"] += int(g1.get("total_cgst_paise") or 0)
            totals["sgst_paise"] += int(g1.get("total_sgst_paise") or 0)
            totals["cess_paise"] += int(g1.get("total_cess_paise") or 0)
        else:
            missing_gstr1.append(label)
        if g3b_status == "submitted":
            gstr3b_filed += 1
        else:
            missing_gstr3b.append(label)
        months.append({"period": p, "label": label,
                       "gstr1_status": g1_status, "gstr3b_status": g3b_status})

    return {
        "financial_year": financial_year,
        "periods": periods,
        "months": months,
        "gstr1_filed_months": gstr1_filed,
        "gstr3b_filed_months": gstr3b_filed,
        "missing_gstr1": missing_gstr1,
        "missing_gstr3b": missing_gstr3b,
        "totals": totals,
    }
