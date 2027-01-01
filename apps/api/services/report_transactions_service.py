"""
The unified transaction feed the reporting screens read.

WHY THIS EXISTS
    /reports and /client-portal used to read a `transactions` table: one row per
    sale or purchase, with party, tax split and status on it. Migration 139
    dropped that table as an abandoned parallel model — correctly, the live
    double-entry books are journal_entries + journal_lines — but the two screens
    were never moved, so both have been failing on a missing relation since.

    There is no single live table to point them at. A sale is a row in
    client_sales_invoices and a purchase is a row in purchase_bills, with
    different column names for the same ideas (invoice_no vs bill_no, invoice_date
    vs bill_date) and different parties (customers vs vendors). Something has to
    decide what "a transaction" means now. That decision belongs here rather than
    in the browser — CLAUDE.md, zero business logic in the frontend — so the two
    screens, and anything built on them later, agree by construction.

WHAT COUNTS AS A TRANSACTION
    * A sales invoice that is not a draft and not cancelled.
    * A purchase bill that is not a draft and not cancelled.
    * Never a soft-deleted row (deleted_at IS NULL) on either side.

    Drafts are excluded because an unissued invoice is not yet a transaction with
    anyone; it has no counterparty obligation and including it would overstate
    turnover in the P&L report. Cancelled rows are excluded for the same reason
    in reverse. Both are decisions, not facts — they are stated here, asserted in
    tests, and easy to change in one place.

    ⚠️ The sets below used to hold ONLY the unpaid status ("issued" /
    "received"), which contradicted the rule written above them: a PART-paid
    invoice vanished from the Outstanding Invoices report although money was
    still owed on it, and a PAID one vanished from the P&L although a paid sale
    is still turnover. Both CHECKs (client_sales_invoices_status_check,
    purchase_bills_status_check) allow exactly draft / issued-or-received /
    partially_paid / paid / cancelled, so every non-draft, non-cancelled
    status is now listed.

MONEY
    Every amount stays in integer paise, end to end (CLAUDE.md). Nothing here
    divides by 100; formatting is the caller's job.

WHAT IS STILL OWED IS `outstanding_paise`, READ, NOT RE-SUBTRACTED
    Migration 278 made it a GENERATED column on both tables precisely so the
    formula lives once (CLAUDE.md, "What a document still has OPEN"). `total −
    paid` is a different figure: it omits the CGST §34 note terms, and on a
    purchase bill it starts from the GROSS total where the column starts from
    `net_payable_paise` — so it overstated every bill carrying TDS by the tax
    withheld, and a sales invoice reduced by a credit note by the note.

EVERY ROW, PAGED (reports-documents-04)
    Both reads were a bare `.execute()`, and PostgREST caps a response at ~1000
    rows and says nothing when it does: a firm holding 5,656 issued invoices
    was shown 1,000 of them on the Outstanding Invoices report, confidently
    totalled. Both reads now go through `core.db_paging.fetch_all`, and the
    party-name lookup through `fetch_all_in`, because an `in.()` list of
    several hundred ids becomes a URL the gateway refuses before PostgREST
    sees it.

    ⚠️ PAGING IS NOT BOUNDING. This read is still proportional to the ledger —
    every counted document in the window crosses the wire so the browser can
    total or filter it — which the reporting-performance rule forbids for a
    REPORT. It is the stop-gap that makes the figures complete; the proper
    shape is a server-side answer per report: the outstanding report filtered
    in the query on `outstanding_paise > 0` (the `ar_aging` shape migration 278
    enabled). The P&L Statement no longer reads this feed: since migration
    745 its sums by party are public.report_party_totals (`party_totals`
    below), with the Python rule as the fallback (POST-A-469).
"""
from typing import Any, Optional

import logging

from core.db_paging import fetch_all, fetch_all_in
from domain.gst.credit_ledger import why_there_is_no_set_off
from domain.reporting import party_totals as party_totals_rule

_logger = logging.getLogger("caflow.reports.party_totals")


# Statuses that represent a real transaction, per source table. Kept as explicit
# sets rather than "not draft" so that a NEW status added to either table fails
# closed — it is excluded until someone decides where it belongs.
_SALES_COUNTED = {"issued", "partially_paid", "paid"}
_PURCHASE_COUNTED = {"received", "partially_paid", "paid"}
# A CGST section 34 note counts once issued (a credit note's CHECK also allows "applied"); a draft is not yet a document
# and a soft-deleted one is gone. The same rule public.report_party_totals applies (migration 766).
_NOTE_COUNTED = {"issued", "applied"}


def _party_names(db, table: str, ids: set[str], firm_id: str) -> dict[str, str]:
    """id -> display name for customers/vendors, in chunks of ids.

    Firm-scoped even though the ids came from firm-scoped rows: a stray id from
    another firm must not turn into a name. Chunked (`fetch_all_in`) because a
    firm-wide report names hundreds of parties, and one `in.()` list that long
    is a 400 from the gateway rather than a query.
    """
    if not ids:
        return {}

    def one_page():
        return db.table(table).select("id, name").eq("firm_id", firm_id)

    rows = fetch_all_in(one_page, "id", ids, label=f"reports.transactions.{table}")
    return {str(r["id"]): (r.get("name") or "") for r in rows}


def _outstanding(row: dict) -> int:
    """What is still owed on a document: its generated `outstanding_paise`,
    floored at zero.

    Read, never re-derived (see the module docstring). Floored because an
    overpayment (advances applied against a smaller invoice) must not appear
    as a NEGATIVE outstanding amount that then cancels out someone else's
    genuine debt in a total.
    """
    return max(0, int(row.get("outstanding_paise") or 0))


def _counted_rows(db, firm_id: str, client_ids: Optional[list[str]],
                  date_from: Optional[str], date_to: Optional[str]) -> tuple[list[dict], list[dict]]:
    """Every counted sales invoice and purchase bill in the window, paged.

    The one definition of which documents a report counts, read by the feed and by the P&L's Python twin alike.
    """
    # Each page is a FRESH builder carrying every filter — fetch_all calls
    # this once per page and adds its own `id > cursor ORDER BY id`, so reusing
    # one builder would stack each page's cursor on the last. `id` is in both
    # projections because the next cursor is read off the last row.
    def sales_page():
        q = (db.table("client_sales_invoices")
             .select("id, client_id, customer_id, invoice_no, reference_no, invoice_date, "
                     "is_interstate, supply_state_code, taxable_amount_paise, cgst_paise, "
                     "sgst_paise, igst_paise, total_paise, paid_paise, outstanding_paise, "
                     "status")
             .eq("firm_id", firm_id).is_("deleted_at", "null")
             .in_("status", sorted(_SALES_COUNTED)))
        if client_ids is not None:
            q = q.in_("client_id", client_ids)
        if date_from:
            q = q.gte("invoice_date", date_from)
        if date_to:
            q = q.lte("invoice_date", date_to)
        return q

    def bills_page():
        q = (db.table("purchase_bills")
             .select("id, client_id, vendor_id, bill_no, our_reference, bill_date, "
                     "is_interstate, taxable_amount_paise, cgst_paise, sgst_paise, "
                     "igst_paise, total_paise, paid_paise, outstanding_paise, tds_paise, "
                     "tds_section, status")
             .eq("firm_id", firm_id).is_("deleted_at", "null")
             .in_("status", sorted(_PURCHASE_COUNTED)))
        if client_ids is not None:
            q = q.in_("client_id", client_ids)
        if date_from:
            q = q.gte("bill_date", date_from)
        if date_to:
            q = q.lte("bill_date", date_to)
        return q

    return (fetch_all(sales_page, key="id", label="reports.transactions.sales"),
            fetch_all(bills_page, key="id", label="reports.transactions.bills"))


def list_transactions(db, firm_id: str, *, client_ids: Optional[list[str]] = None,
                      date_from: Optional[str] = None,
                      date_to: Optional[str] = None) -> list[dict[str, Any]]:
    """Sales invoices and purchase bills as one list, newest first.

    `client_ids` None means every client in the firm; the caller is responsible
    for having narrowed it to the caller's assigned clients first.
    """
    # Checked BEFORE any query is built: a caller assigned to zero clients gets
    # an empty list, and touching the tables at all would be wasted work whose
    # only possible outcome is []. Also guards against `.in_("client_id", [])`,
    # whose behaviour on an empty list is not something to depend on when the
    # wrong answer is "every client in the firm".
    if client_ids is not None and not client_ids:
        return []

    sales, bills = _counted_rows(db, firm_id, client_ids, date_from, date_to)

    customers = _party_names(db, "customers",
                             {str(r["customer_id"]) for r in sales if r.get("customer_id")},
                             firm_id)
    vendors = _party_names(db, "vendors",
                           {str(r["vendor_id"]) for r in bills if r.get("vendor_id")},
                           firm_id)

    out: list[dict[str, Any]] = []
    for r in sales:
        total, paid = r.get("total_paise") or 0, r.get("paid_paise") or 0
        out.append({
            "id": str(r["id"]),
            "client_id": str(r.get("client_id") or ""),
            # The old vocabulary is kept deliberately: the reporting screens
            # split on these exact strings, and renaming them here would be a
            # silent behaviour change dressed up as a rename.
            "transaction_type": "sales_invoice",
            "transaction_date": r.get("invoice_date"),
            "reference_no": r.get("reference_no") or r.get("invoice_no"),
            "party_name": customers.get(str(r.get("customer_id") or ""), ""),
            "taxable_amount_paise": r.get("taxable_amount_paise") or 0,
            "cgst_paise": r.get("cgst_paise") or 0,
            "sgst_paise": r.get("sgst_paise") or 0,
            "igst_paise": r.get("igst_paise") or 0,
            # Sales carry no TDS of their own here: TDS on a sale is deducted by
            # the CUSTOMER and tracked against their payment, not on the invoice.
            "tds_paise": 0,
            "total_paise": total,
            "paid_paise": paid,
            "outstanding_paise": _outstanding(r),
            "is_interstate": bool(r.get("is_interstate")),
            "place_of_supply": r.get("supply_state_code"),
            "status": r.get("status"),
        })
    for r in bills:
        total, paid = r.get("total_paise") or 0, r.get("paid_paise") or 0
        out.append({
            "id": str(r["id"]),
            "client_id": str(r.get("client_id") or ""),
            "transaction_type": "purchase_invoice",
            "transaction_date": r.get("bill_date"),
            "reference_no": r.get("our_reference") or r.get("bill_no"),
            "party_name": vendors.get(str(r.get("vendor_id") or ""), ""),
            "taxable_amount_paise": r.get("taxable_amount_paise") or 0,
            "cgst_paise": r.get("cgst_paise") or 0,
            "sgst_paise": r.get("sgst_paise") or 0,
            "igst_paise": r.get("igst_paise") or 0,
            "tds_paise": r.get("tds_paise") or 0,
            "tds_section": r.get("tds_section"),
            "total_paise": total,
            "paid_paise": paid,
            "outstanding_paise": _outstanding(r),
            "is_interstate": bool(r.get("is_interstate")),
            "place_of_supply": None,
            "status": r.get("status"),
        })

    # Newest first, matching the order the old query asked Postgres for. A stable
    # tiebreak on id keeps the list from reshuffling between identical dates,
    # which would make a report look different on every refresh.
    out.sort(key=lambda t: (t["transaction_date"] or "", t["id"]), reverse=True)
    return out


def party_totals(db, firm_id: str, *, client_ids: Optional[list[str]] = None,
                 date_from: Optional[str] = None, date_to: Optional[str] = None) -> dict[str, Any]:
    """The firm Reports page's P&L Statement: taxable value by party, with both totals (POST-A-469).

    public.report_party_totals (migrations 745 and 766) answers it where the rows are, net of the issued credit and debit
    notes (POST-A-502); an answer from before 766 lacks the three note keys and a screen then says nothing about notes. The Python rule
    (domain/reporting/party_totals.py) answers it from the paged rows only where the function cannot be reached: mock
    mode, and the minutes the API runs before the migration has. It is logged at ERROR when it is, because it reads
    every counted document, which the reporting rule forbids in production; tests/test_report_party_totals_parity_pg.py
    holds the two identical.

    `db` must be the API's privileged client: the function is executable by the service role alone, and the route has
    already asked whether the caller may read each client in `client_ids`. `client_ids` None means every client of the
    firm; an empty list means none, and nothing is read.
    """
    if client_ids is not None and not client_ids:
        return party_totals_rule.party_totals([], [], customer_names={}, vendor_names={})

    if hasattr(db, "rpc"):
        try:
            res = db.rpc("report_party_totals", {
                "p_firm": firm_id, "p_client_ids": client_ids,
                "p_from": date_from, "p_to": date_to,
            }).execute()
            out = getattr(res, "data", None)
            if isinstance(out, dict) and "revenue" in out and "expenses" in out:
                return out
            raise ValueError(f"report_party_totals returned {type(out).__name__}, not an answer")
        except Exception as e:                              # noqa: BLE001 — the twin answers instead, loudly
            _logger.error("report_party_totals failed (%s) — falling back to the Python rule: %s", firm_id, e)

    sales, bills = _counted_rows(db, firm_id, client_ids, date_from, date_to)
    notes = _counted_note_rows(db, firm_id, client_ids, date_from, date_to)
    customers = _party_names(
        db, "customers",
        {str(r["customer_id"]) for r in [*sales, *notes["sales_credit_notes"], *notes["sales_debit_notes"]] if r.get("customer_id")},
        firm_id)
    vendors = _party_names(
        db, "vendors",
        {str(r["vendor_id"]) for r in [*bills, *notes["purchase_debit_notes"], *notes["purchase_credit_notes"]] if r.get("vendor_id")},
        firm_id)
    return party_totals_rule.party_totals(sales, bills, customer_names=customers, vendor_names=vendors, **notes)


# The four note reads, one function each with the table, columns and filters as literals: a table or column named by a variable is
# invisible to tests/test_backend_columns_exist_pg.py, which checks every literal name against the real schema.
def _credit_notes_page(db, firm_id, client_ids, date_from, date_to):
    q = (db.table("credit_notes").select("id, client_id, customer_id, credit_note_date, taxable_amount_paise, status")
         .eq("firm_id", firm_id).is_("deleted_at", "null").in_("status", sorted(_NOTE_COUNTED)))
    if client_ids is not None:
        q = q.in_("client_id", client_ids)
    if date_from:
        q = q.gte("credit_note_date", date_from)
    if date_to:
        q = q.lte("credit_note_date", date_to)
    return q


def _sales_debit_notes_page(db, firm_id, client_ids, date_from, date_to):
    q = (db.table("sales_debit_notes").select("id, client_id, customer_id, debit_note_date, taxable_amount_paise, status")
         .eq("firm_id", firm_id).is_("deleted_at", "null").in_("status", sorted(_NOTE_COUNTED)))
    if client_ids is not None:
        q = q.in_("client_id", client_ids)
    if date_from:
        q = q.gte("debit_note_date", date_from)
    if date_to:
        q = q.lte("debit_note_date", date_to)
    return q


def _purchase_debit_notes_page(db, firm_id, client_ids, date_from, date_to):
    q = (db.table("debit_notes").select("id, client_id, vendor_id, debit_note_date, taxable_amount_paise, status")
         .eq("firm_id", firm_id).is_("deleted_at", "null").in_("status", sorted(_NOTE_COUNTED)))
    if client_ids is not None:
        q = q.in_("client_id", client_ids)
    if date_from:
        q = q.gte("debit_note_date", date_from)
    if date_to:
        q = q.lte("debit_note_date", date_to)
    return q


def _purchase_credit_notes_page(db, firm_id, client_ids, date_from, date_to):
    q = (db.table("purchase_credit_notes").select("id, client_id, vendor_id, credit_note_date, taxable_amount_paise, status")
         .eq("firm_id", firm_id).is_("deleted_at", "null").in_("status", sorted(_NOTE_COUNTED)))
    if client_ids is not None:
        q = q.in_("client_id", client_ids)
    if date_from:
        q = q.gte("credit_note_date", date_from)
    if date_to:
        q = q.lte("credit_note_date", date_to)
    return q


def _counted_note_rows(db, firm_id: str, client_ids: Optional[list[str]],
                       date_from: Optional[str], date_to: Optional[str]) -> dict[str, list[dict]]:
    """The four kinds of CGST section 34 note the P&L Statement nets, in the window, paged (POST-A-502).

    A sales credit note reduces revenue and a sales debit note increases it; a purchase debit note reduces expense and a
    purchase credit note increases it, which is how the ledger posts them. Each is read by its own date, for the clients
    asked for, issued (or applied) and not deleted: the rule public.report_party_totals applies in SQL.
    """
    # Each read is a function that builds a FRESH query, which `fetch_all` calls once per page.
    where = (db, firm_id, client_ids, date_from, date_to)
    return {
        "sales_credit_notes": fetch_all(lambda: _credit_notes_page(*where), key="id", label="reports.party_totals.credit_notes"),
        "sales_debit_notes": fetch_all(lambda: _sales_debit_notes_page(*where), key="id", label="reports.party_totals.sales_debit_notes"),
        "purchase_debit_notes": fetch_all(lambda: _purchase_debit_notes_page(*where), key="id", label="reports.party_totals.debit_notes"),
        "purchase_credit_notes": fetch_all(lambda: _purchase_credit_notes_page(*where), key="id",
                                           label="reports.party_totals.purchase_credit_notes"),
    }


def gst_summary(db, firm_id: str, client_id: str, month: str) -> dict[str, Any]:
    """GSTR-1 / GSTR-3B figures for one client-month — the SAME figures the
    return itself computes, plus the documents behind outward supplies.

    WHY THIS NO LONGER DOES ITS OWN ARITHMETIC
        It used to sum client_sales_invoices and purchase_bills directly and
        subtract per head. That produced a second, quieter GST summary that
        could disagree with the one a CA files from, in at least four ways:

          * it ignored credit and debit notes entirely, on both sides, so any
            month with a CGST §34 note overstated output tax;
          * "net" was a raw per-head difference, not the §49(5) set-off, so it
            could show tax payable on one head while credit sat unused on
            another;
          * it never reconciled to the General Ledger, which is the whole point
            of the from-books path;
          * it keyed on a calendar month while the return keys on MMYYYY, so
            even the period could differ.

        Two GST summaries in one product is worse than one imperfect summary: a
        CA who notices the difference cannot tell which is wrong, and one of
        them is what they filed. So this now DELEGATES. There is one
        computation of GST figures in this codebase and this is a view of it.

    `month` stays 'YYYY-MM' because that is what the reports screen sends; it is
    converted to the return's MMYYYY here rather than at the caller.
    """
    import services.gst_return_service as gst_return_service

    y, m = (int(p) for p in month.split("-", 1))
    period = f"{m:02d}{y:04d}"

    gstin = ""
    try:
        rows = (db.table("clients").select("gstin")
                .eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data) or []
        gstin = (rows[0].get("gstin") or "") if rows else ""
    except Exception:  # noqa: BLE001 — a missing GSTIN must not fail the report
        gstin = ""

    # NO FILING FREQUENCY, DELIBERATELY. This is a MONTHLY movement report and
    # the screen asks for a month — a QRMP registration's quarterly RETURN is a
    # different question, asked at /gstr3b/from-books, which resolves the
    # registration's own regime (GST-11). Passing it here would make "March" on
    # a reports screen silently mean January to March.
    r = gst_return_service.gstr3b_from_books(db, firm_id, client_id, period, gstin)
    w = r["working"]
    out, itc, net = w["outward"], w["itc"], w["net_payable"]

    out_igst = int(out.get("taxable_igst_paise") or 0)
    out_cgst = int(out.get("taxable_cgst_paise") or 0)
    out_sgst = int(out.get("taxable_sgst_paise") or 0)
    taxable = int(out.get("taxable_value_paise") or 0)

    # Table 4(C) — the credit actually claimed, net of the 4(B) reversals. The
    # gross 4(A) would overstate what this month's return may use.
    itc_igst = int(itc.get("net_igst_paise") or 0)
    itc_cgst = int(itc.get("net_cgst_paise") or 0)
    itc_sgst = int(itc.get("net_sgst_paise") or 0)

    # The documents behind outward supplies — the detail half, from the same
    # fetchers, so the listing sums to the figure above it.
    detail = gst_return_service.gstr3b_detail(db, firm_id, client_id, period, "3.1a")

    return {
        "period": month,
        "return_period": period,
        "source": "posted_general_ledger",
        # CGST Act Section 37 — outward supplies.
        "gstr1": {
            "taxable": taxable,
            "cgst": out_cgst, "sgst": out_sgst, "igst": out_igst,
            "total": taxable + out_cgst + out_sgst + out_igst,
            "lines": detail["rows"],
        },
        # CGST Act Section 39 — summary return.
        "gstr3b": {
            "output_cgst": out_cgst, "output_sgst": out_sgst, "output_igst": out_igst,
            "itc_cgst": itc_cgst, "itc_sgst": itc_sgst, "itc_igst": itc_igst,
            # The §49(5) set-off, not a per-head subtraction — IGST credit is
            # used against IGST first and then cross-utilised, so a raw
            # difference can show tax payable on a head whose liability the
            # return actually discharges from another head's credit.
            #
            # None where the credit ledger's opening balance is not recorded: the
            # set-off is then not worked out, and `set_off_gap` says why
            # (POST-A-998). The same of the carry-forward and the cash below.
            "net_cgst": net["cgst_paise"],
            "net_sgst": net["sgst_paise"],
            "net_igst": net["igst_paise"],
            "set_off_gap": why_there_is_no_set_off(r),
            # Nil tax payable is true both when liability and credit cancel out
            # and when credit exceeds liability by lakhs. This says which.
            "itc_carried_forward": r["itc_carried_forward_paise"],
            # Reverse-charge tax under §9(3)/(4), which the three net_* figures
            # above cannot include: §49(4) allows the electronic credit ledger
            # to pay only "output tax", and §2(82) defines that as EXCLUDING
            # "tax payable by him on reverse charge basis". So it is always
            # cash, always on top, and a summary that reports only the set-off
            # result understates what the client owes by the whole of Table
            # 3.1(d).
            "rcm_cash": int(r.get("rcm_cash_paise") or 0),
            # What the client pays AS an e-commerce operator (Table 3.1.1(i)), in cash too: Circular 167/23/2021-GST, Q.7.
            "operator_cash": int(r.get("operator_cash_paise") or 0),
            "cash_payable": r["cash_payable_paise"],
        },
        # Proof the figures above tie to the ledger, which the old arithmetic
        # could not offer at all.
        "reconciliation": r.get("reconciliation"),
        "tds_deducted": _tds_for_month(db, firm_id, client_id, month),
        # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. A working view of the return,
        # not a filed one.
        "ca_review_required": True,
    }


def _tds_for_month(db, firm_id: str, client_id: str, month: str) -> int:
    """TDS deducted on purchases in the month.

    Not part of the GST return, and so not something gstr3b_from_books computes
    — it is carried on the same bills and the reports screen shows it alongside.
    Summed here rather than dropped, because removing a figure a screen already
    shows is a different change from correcting the ones that were wrong.
    """
    y, m = (int(p) for p in month.split("-", 1))
    end_y, end_m = (y + 1, 1) if m == 12 else (y, m + 1)
    rows = list_transactions(db, firm_id, client_ids=[client_id],
                             date_from=f"{y:04d}-{m:02d}-01")
    return sum(int(r.get("tds_paise") or 0) for r in rows
               if r["transaction_type"] == "purchase_invoice"
               and (r["transaction_date"] or "") < f"{end_y:04d}-{end_m:02d}-01")
