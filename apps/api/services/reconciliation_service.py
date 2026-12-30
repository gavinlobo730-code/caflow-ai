"""
Books-integrity reconciliation engine (task #244).

Generalizes the manual SQL audit performed by hand on 2026-07-25 (which found
a ₹38.14L inventory-ledger drift and a ₹15,036.14 gap from 5 sales invoices
whose COGS journal silently never posted) into a standing, reusable set of
checks. Both the daily scheduled job (jobs/scheduler.py) and the on-demand
"Verify Books" endpoint (routers/reconciliation.py) call run_reconciliation()
below, so there is exactly one code path producing findings — a CA pressing
"Verify Books" sees the same checks the nightly sweep already ran.

REPORT-ONLY, DELIBERATELY. Unlike services/balance_cache_service.py's
audit_and_heal — which safely self-heals because a derived cache is a PURE
function of the ledger and can never be made worse by recomputing it — a
genuine finding here (a missing journal, a drifted inventory cache) needs the
same human judgement today's manual fixes required (was this money actually
missing, or already covered somewhere else? does correcting it need its own
GL entry, or would that double-count?). Findings are persisted for a CA to
review and act on deliberately; nothing here writes a correcting entry.

Reuses domain.reporting.sources.SupabaseLedgerSource — the SAME paginated,
retried, firm/client-scoped posted-ledger fetch the live P&L/Balance Sheet
reports use — so "the posted ledger" can never mean something different
here than what the CA is already looking at on screen.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Optional

from core.ist_clock import ist_today
from domain.accounting import control_accounts, journal_exceptions, journal_source, ledger_anomalies, party_ledger
from domain.accounting.ledger_choice import LedgerAmbiguous
from domain.accounting.note_credit import credit_left_on_notes
from domain.tds import nothing_withheld
from domain.money_sentence import rupee_text
from domain.reporting.sources import SupabaseLedgerSource
from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from services import journal_party_service
from services.control_ledger_service import resolve_id

_logger = logging.getLogger("caflow.reconciliation")


def _account_balance(entries, account_id: Optional[str]) -> int:
    """Net DEBIT balance (debit - credit) for one account across a set of
    already-fetched posted JournalEntry objects — no extra DB round trip."""
    if not account_id:
        return 0
    total = 0
    for entry in entries.values():
        for line in entry.lines:
            if line.account_id == account_id:
                total += line.debit_paise - line.credit_paise
    return total


def _finding(check_name: str, severity: str, summary: str, *, amount_paise: Optional[int] = None, **details) -> dict:
    return {
        "check_name": check_name, "severity": severity, "summary": summary,
        "amount_paise": amount_paise, "details": details,
    }


# ── Individual checks — each takes (db, firm_id, client_id, entries) and ────
# returns a list of finding dicts. `entries` is the client's full posted
# ledger (dict[id -> JournalEntry]), fetched once by run_reconciliation and
# shared across checks that need it, to avoid re-fetching the same data.

def check_trial_balance(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """The most basic invariant: total debits must equal total credits across
    every posted entry. A break here means something bypassed the posting
    kernel's own balance guard entirely (see migration 243's DB-level
    backstop, added specifically to make this structurally harder)."""
    total_debit = sum(line.debit_paise for e in entries.values() for line in e.lines)
    total_credit = sum(line.credit_paise for e in entries.values() for line in e.lines)
    if total_debit != total_credit:
        return [_finding(
            "trial_balance", "critical",
            f"Trial balance is out by {rupee_text(abs(total_debit - total_credit))} — "
            "total debits do not equal total credits across posted entries.",
            amount_paise=total_debit - total_credit,
            total_debit_paise=total_debit, total_credit_paise=total_credit,
        )]
    return []


def check_missing_cogs_journals(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """Every posted sales invoice with inventory ('good') lines must have a
    matching Dr COGS / Cr Inventory journal (see
    domain/inventory_service.py::apply_sale_to_inventory /
    post_cogs_journal_entry, reference_no = f"{invoice_no}-COGS"). This is
    the exact bug class found by hand on 2026-07-25: the stock ledger
    correctly recorded 5 invoices' goods leaving, but their COGS journal
    silently never posted."""
    ledger_rows = fetch_all(lambda: (
        db.table("inventory_stock_ledger").select("id, source_id, value_delta_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("source_type", "sales_invoice").eq("movement_type", "sale")
    ))
    if not ledger_rows:
        return []
    by_invoice: dict[str, int] = {}
    for row in ledger_rows:
        sid = row.get("source_id")
        if sid:
            by_invoice[sid] = by_invoice.get(sid, 0) + abs(int(row["value_delta_paise"] or 0))
    by_invoice = {k: v for k, v in by_invoice.items() if v > 0}
    if not by_invoice:
        return []

    # CHUNKED (fetch_all_in): an IN list of every invoice id, sent whole, is a
    # PostgREST filter riding in the URL — measured on Apex Trading Solutions
    # (~5,645 invoice ids) this exceeded httpx's own URL-length ceiling
    # ("URL component 'query' too long") before the request ever reached the
    # gateway, so this check has never once completed for that client and the
    # nightly sweep reported "Check failed to run" silently, every night.
    invoices = fetch_all_in(
        lambda: (db.table("client_sales_invoices").select("id, invoice_no")
                 .eq("firm_id", firm_id).eq("client_id", client_id)),
        "id", list(by_invoice.keys()),
        label="reconciliation.missing_cogs_journals.invoices")
    invoice_no_by_id = {i["id"]: (i.get("invoice_no") or i["id"]) for i in invoices}

    posted_refs = {e.reference_no for e in entries.values() if e.reference_no}

    findings = []
    for invoice_id, cogs_paise in by_invoice.items():
        invoice_no = invoice_no_by_id.get(invoice_id, invoice_id)
        if f"{invoice_no}-COGS" not in posted_refs:
            findings.append(_finding(
                "missing_cogs_journal", "critical",
                f"Sales invoice {invoice_no} sold inventory ({rupee_text(cogs_paise)} cost) "
                "but no matching COGS journal was ever posted to the GL.",
                amount_paise=cogs_paise, invoice_id=invoice_id, invoice_no=invoice_no,
            ))
    return findings


def check_missing_inventory_receipt_journals(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """Mirror of check_missing_cogs_journals for the purchase side: every
    posted purchase bill with inventory lines must have a matching Dr
    Inventory / Cr [expense] capitalisation journal (reference_no =
    f"{purchase_bill_journal_ref(bill_id)}-INV", or the pre-fix
    f"{bill_no}-INV" for older bills — see
    domain/inventory_service.py::apply_purchase_to_inventory /
    reverse_purchase_stock, which itself tries both patterns for the same
    reason)."""
    from services.phase2_journal_service import purchase_bill_journal_ref

    ledger_rows = fetch_all(lambda: (
        db.table("inventory_stock_ledger").select("id, source_id, value_delta_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("source_type", "purchase_bill").eq("movement_type", "purchase")
    ))
    if not ledger_rows:
        return []
    by_bill: dict[str, int] = {}
    for row in ledger_rows:
        sid = row.get("source_id")
        if sid:
            by_bill[sid] = by_bill.get(sid, 0) + abs(int(row["value_delta_paise"] or 0))
    by_bill = {k: v for k, v in by_bill.items() if v > 0}
    if not by_bill:
        return []

    # CHUNKED (fetch_all_in): the same failure mode as the COGS check above,
    # confirmed live on Apex Trading Solutions with ~755 bill ids (~29,000
    # characters) — there the gateway itself returned 400 "JSON could not be
    # generated" rather than httpx refusing to build the request, but the
    # effect on this check was identical: it never ran.
    bills = fetch_all_in(
        lambda: (db.table("purchase_bills").select("id, bill_no")
                 .eq("firm_id", firm_id).eq("client_id", client_id)),
        "id", list(by_bill.keys()),
        label="reconciliation.missing_inventory_receipt_journals.bills")
    bill_no_by_id = {b["id"]: (b.get("bill_no") or b["id"]) for b in bills}

    posted_refs = {e.reference_no for e in entries.values() if e.reference_no}

    findings = []
    for bill_id, receipt_paise in by_bill.items():
        bill_no = bill_no_by_id.get(bill_id, bill_id)
        candidates = (f"{purchase_bill_journal_ref(bill_id)}-INV", f"{bill_no}-INV")
        if not any(ref in posted_refs for ref in candidates):
            findings.append(_finding(
                "missing_inventory_receipt_journal", "critical",
                f"Purchase bill {bill_no} received inventory ({rupee_text(receipt_paise)}) "
                "but no matching Inventory capitalisation journal was ever posted to the GL.",
                amount_paise=receipt_paise, bill_id=bill_id, bill_no=bill_no,
            ))
    return findings


def check_inventory_cache_drift(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """service_catalogue's cached stock_qty_units/avg_cost_paise (what the
    Inventory tab displays) must match its item's own last
    inventory_stock_ledger row (the authoritative, append-only chain) —
    the exact ₹38.14L drift found and corrected by hand on 2026-07-25.
    _insert_and_cache (domain/inventory_service.py) keeps these in lockstep
    on every live write, so drift here means either the cache/ledger fell
    out of sync some other way (a data-load, a direct write bypassing the
    normal code path) or the ledger's own running-total chain itself
    diverged from what its rows' individual deltas sum to — this check
    catches the SYMPTOM (cache vs. ledger) either way; distinguishing the
    two root causes is a manual follow-up, same as it was this time."""
    items = fetch_all(lambda: (
        db.table("service_catalogue").select("id, name, stock_qty_units, avg_cost_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("kind", "good")
    ))
    if not items:
        return []

    # Each item's latest row, the one the next movement chains from, asked of the database once (POST-A-435): the same function and
    # the same tie-break (the larger id) the stock register shows, instead of every movement the client ever made compared as text.
    from services.stock_latest_rows_service import latest_rows_for
    last_by_item = latest_rows_for(db, firm_id, client_id, [i["id"] for i in items])

    drifted = []
    total_drift_paise = 0
    for item in items:
        last = last_by_item.get(item["id"])
        if last is None:
            continue  # no ledger history at all — a separate, pre-existing setup gap, not drift
        cached_qty = float(item.get("stock_qty_units") or 0)
        cached_avg = int(item.get("avg_cost_paise") or 0)
        true_qty = float(last["running_qty_units"] or 0)
        true_avg = int(last["running_avg_cost_paise"] or 0)
        if cached_qty != true_qty or cached_avg != true_avg:
            drift_paise = round(cached_qty * cached_avg) - round(true_qty * true_avg)
            total_drift_paise += drift_paise
            drifted.append({
                "service_catalogue_id": item["id"], "name": item.get("name"),
                "cached_qty": cached_qty, "cached_avg_cost_paise": cached_avg,
                "ledger_qty": true_qty, "ledger_avg_cost_paise": true_avg,
                "drift_paise": drift_paise,
            })

    if not drifted:
        return []
    # The drift is signed (cached minus ledger): a positive total is a cache that is too high, a negative one too low, and "net
    # overstatement of minus ₹x" says the opposite of what it means.
    if total_drift_paise > 0:
        net = f"net overstatement of {rupee_text(total_drift_paise)}"
    elif total_drift_paise < 0:
        net = f"net understatement of {rupee_text(-total_drift_paise)}"
    else:
        net = "no net difference, because the items drift in opposite directions"
    return [_finding(
        "inventory_cache_drift", "critical",
        f"{len(drifted)} inventory item(s) have a cached stock value that doesn't match "
        f"their own ledger history — {net}.",
        amount_paise=total_drift_paise, items=drifted[:100], item_count=len(drifted),
    )]


# An invoice carries a receivable in every status from the day it is issued:
# ``issued``, ``partially_paid`` and ``paid`` (migration 050's CHECK allows no
# other live one; ``draft`` has posted nothing and ``cancelled`` has reversed
# it). The purchase side has always read its three live statuses; the sales
# side read ``issued`` alone, so a PART-PAID invoice -- whose open balance the
# ledger still carries -- was left out of the sub-ledger sum and the check
# reported the part-paid balance as a critical difference on every book that
# had taken a part payment.
_LIVE_INVOICE_STATUSES = ["issued", "partially_paid", "paid"]


def _held_against_no_document(db, firm_id: str, client_id: str, *, is_bill: bool) -> int:
    """What stands in the parties' control account against no invoice or bill, as a sum that LOWERS it: money received or paid before its document, what is left of a note
    worth more than its document still owed, what a bank line settled beyond its document, and what a manual journal put on a party's account. A note that raises a balance and names no document is the other way.

    Until POST-A-585 the check read documents alone, so a book holding one advance was reported as a critical difference."""
    if is_bill:
        advances = fetch_all(lambda: db.table("purchase_payments").select("id, unallocated_paise, is_reversed").eq("firm_id", firm_id).eq("client_id", client_id)
                             .gt("unallocated_paise", 0), label="reconciliation.payments_on_account")
        raised = fetch_all(lambda: db.table("purchase_credit_notes").select("id, total_paise, deleted_at").eq("firm_id", firm_id).eq("client_id", client_id)
                           .eq("status", "issued").is_("purchase_bill_id", "null"), label="reconciliation.credit_notes_on_account")
    else:
        advances = fetch_all(lambda: db.table("receipts").select("id, unallocated_paise, is_reversed").eq("firm_id", firm_id).eq("client_id", client_id)
                             .gt("unallocated_paise", 0), label="reconciliation.receipts_on_account")
        raised = fetch_all(lambda: db.table("sales_debit_notes").select("id, total_paise, deleted_at").eq("firm_id", firm_id).eq("client_id", client_id)
                           .eq("status", "issued").is_("sales_invoice_id", "null"), label="reconciliation.debit_notes_on_account")
    journals = journal_party_service.on_account(db, firm_id, client_id, party_ledger.VENDOR if is_bill else party_ledger.CUSTOMER, ist_today().isoformat())
    over = fetch_all(lambda: db.table("party_credit_balances").select("id, balance_paise").eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("party_type", "vendor" if is_bill else "customer").gt("balance_paise", 0), label="reconciliation.credit_balances")
    return (sum(int(a.get("unallocated_paise") or 0) for a in advances if not a.get("is_reversed"))
            + sum(int(b.get("balance_paise") or 0) for b in over)
            + sum(n["left_paise"] for n in credit_left_on_notes(db, firm_id, client_id, is_bill=is_bill))
            + sum(j["lowers_paise"] for j in journals)
            - sum(int(n.get("total_paise") or 0) for n in raised if not n.get("deleted_at")))


def check_ar_subledger_vs_gl(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """GL Trade Receivables balance must equal the sum of what is still open on
    the client's live sales invoices (total - paid - credited + debit notes),
    less what its customers hold against no invoice."""
    try:
        account_id = resolve_id(db, firm_id=firm_id, client_id=client_id, ledger=control_accounts.AR)
    except LedgerAmbiguous as two:
        return [_finding("ar_subledger_vs_gl", "warning", two.sentence)]
    if not account_id:
        return []
    gl_paise = _account_balance(entries, account_id)

    invoices = fetch_all(lambda: (
        db.table("client_sales_invoices")
        .select("id, total_paise, paid_paise, credited_paise, debit_note_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .in_("status", _LIVE_INVOICE_STATUSES)
    ))
    subledger_paise = sum(
        int(i.get("total_paise") or 0) - int(i.get("paid_paise") or 0)
        - int(i.get("credited_paise") or 0) + int(i.get("debit_note_paise") or 0)
        for i in invoices
    ) - _held_against_no_document(db, firm_id, client_id, is_bill=False)
    diff = gl_paise - subledger_paise
    if diff != 0:
        return [_finding(
            "ar_subledger_vs_gl", "warning" if abs(diff) < 100_000 else "critical",
            f"GL Trade Receivables ({rupee_text(gl_paise)}) does not match what the sales invoices "
            f"still owe, less what customers have in credit ({rupee_text(subledger_paise)}) — off by {rupee_text(diff)}.",
            amount_paise=diff, gl_paise=gl_paise, subledger_paise=subledger_paise,
        )]
    return []


def check_ap_subledger_vs_gl(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """Mirror of check_ar_subledger_vs_gl for Trade Payables / purchase bills."""
    try:
        account_id = resolve_id(db, firm_id=firm_id, client_id=client_id, ledger=control_accounts.AP)
    except LedgerAmbiguous as two:
        return [_finding("ap_subledger_vs_gl", "warning", two.sentence)]
    if not account_id:
        return []
    gl_paise = -_account_balance(entries, account_id)  # AP is credit-normal

    bills = fetch_all(lambda: (
        db.table("purchase_bills")
        .select("id, net_payable_paise, paid_paise, debited_paise, credit_note_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .in_("status", ["received", "partially_paid", "paid"])
    ))
    subledger_paise = sum(
        int(b.get("net_payable_paise") or 0) - int(b.get("paid_paise") or 0)
        - int(b.get("debited_paise") or 0) + int(b.get("credit_note_paise") or 0)
        for b in bills
    ) - _held_against_no_document(db, firm_id, client_id, is_bill=True)
    diff = gl_paise - subledger_paise
    if diff != 0:
        return [_finding(
            "ap_subledger_vs_gl", "warning" if abs(diff) < 100_000 else "critical",
            f"GL Trade Payables ({rupee_text(gl_paise)}) does not match what the purchase bills "
            f"still owe, less what is held with suppliers in advance or credit ({rupee_text(subledger_paise)}) — off by {rupee_text(diff)}.",
            amount_paise=diff, gl_paise=gl_paise, subledger_paise=subledger_paise,
        )]
    return []


def check_bank_reconciliation_discrepancies(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """A COMPLETED bank reconciliation must still be true.

    Completing a reconciliation freezes a snapshot of exactly which transactions
    were reconciled and for how much (bank_reconciliation_service._compute_report,
    stored on completion). That snapshot is a certification: the CA asserted this
    period ties out.

    Nothing stopped the underlying data moving afterwards. A reconciled
    transaction's journal can be reversed, or the transaction can be detached
    from the session — and the completed reconciliation goes on claiming a
    tie-out that is no longer true, silently, because the frozen report is
    exactly what makes it immune to noticing.

    This is the check QuickBooks calls the Reconciliation Discrepancy Report.
    It compares each completed session's snapshot against live data and reports
    what has moved since. It reads only; the CA decides what to do (which, now
    that Tier 2.5 exists, may be to reopen the period and redo it).

    Deliberately NOT flagged: a session that has been reopened and is back in
    progress. Its snapshot is preserved in reopen_history precisely because it
    no longer describes a current certification, so comparing against it would
    manufacture findings for a period someone is already fixing.
    """
    sessions = fetch_all(lambda: (
        privileged_for(db).table("bank_reconciliations")
        .select("id, account_no, period_start, period_end, status, snapshot, completed_at")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "completed")
    ))
    if not sessions:
        return []

    # Every transaction still attached to any of these sessions, keyed by id.
    # CHUNKED (fetch_all_in): `sessions` is every COMPLETED reconciliation this
    # client has ever run — unbounded the same way the invoice and bill ids
    # above are — so the same defect class applies here too.
    session_ids = [s["id"] for s in sessions]
    live_txns = fetch_all_in(
        lambda: (privileged_for(db).table("bank_transactions")
                 .select("id, reconciliation_id, debit_paise, credit_paise, posted_journal_id")
                 .eq("firm_id", firm_id)),
        "reconciliation_id", session_ids,
        label="reconciliation.bank_reconciliation_discrepancies.live_txns")
    live_by_id = {t["id"]: t for t in live_txns}

    findings: list[dict] = []
    for s in sessions:
        snap = s.get("snapshot")
        if isinstance(snap, str):
            try:
                snap = json.loads(snap)
            except Exception:
                snap = None
        if not isinstance(snap, dict):
            continue  # completed before snapshots existed — nothing to compare
        period = f"{str(s.get('period_start'))[:10]} → {str(s.get('period_end'))[:10]}"
        label = f"{s.get('account_no') or 'bank account'} {period}"

        for line in snap.get("reconciled") or []:
            txn_id = line.get("id")
            live = live_by_id.get(txn_id)

            if live is None or live.get("reconciliation_id") != s["id"]:
                findings.append(_finding(
                    "bank_reconciliation_discrepancy", "critical",
                    f"A transaction reconciled in the completed reconciliation for {label} "
                    "is no longer attached to it — that period's tie-out is no longer true.",
                    reconciliation_id=s["id"], transaction_id=txn_id,
                    reason="detached", description=line.get("description"),
                ))
                continue

            snap_debit = int(line.get("debit_paise") or 0)
            snap_credit = int(line.get("credit_paise") or 0)
            if (int(live.get("debit_paise") or 0) != snap_debit
                    or int(live.get("credit_paise") or 0) != snap_credit):
                delta = ((int(live.get("debit_paise") or 0) - snap_debit)
                         - (int(live.get("credit_paise") or 0) - snap_credit))
                findings.append(_finding(
                    "bank_reconciliation_discrepancy", "critical",
                    f"A transaction reconciled in the completed reconciliation for {label} "
                    "has changed amount since it was certified.",
                    amount_paise=delta,
                    reconciliation_id=s["id"], transaction_id=txn_id, reason="amount_changed",
                    snapshot_debit_paise=snap_debit, snapshot_credit_paise=snap_credit,
                    live_debit_paise=int(live.get("debit_paise") or 0),
                    live_credit_paise=int(live.get("credit_paise") or 0),
                ))

            # The posting behind the line: reversed after the fact means the cash
            # movement the reconciliation certified has been undone in the books.
            je_id = live.get("posted_journal_id") or line.get("posted_journal_id")
            if je_id and je_id not in entries:
                findings.append(_finding(
                    "bank_reconciliation_discrepancy", "critical",
                    f"The journal behind a transaction reconciled in the completed "
                    f"reconciliation for {label} is no longer posted — it was reversed or "
                    "deleted after the period was certified.",
                    reconciliation_id=s["id"], transaction_id=txn_id,
                    journal_entry_id=je_id, reason="journal_not_posted",
                ))

    return findings


# THE ENTRIES THIS CHECK JUDGES ARE THE ONES WHOSE DOCUMENT IT CAN LOOK FOR.
# A journal stamped ``receipt`` should have a ``receipts`` row pointing at it
# and one stamped ``purchase_payment`` a ``purchase_payments`` row; those two
# tables are the whole of what the check searches. Many other postings are
# typed Payment or Receipt and have no row in either table by design -- a
# payroll disbursement, a bill of entry (the duty is paid to customs), a
# voucher passed from the bank queue, a bank overpayment, a typed voucher --
# so judging them reported a healthy book as "most likely a document insert
# failed" (20 payroll disbursements and every bank-queue voucher on the demo
# firm). The pairing below is the one place both halves are written: the
# table the check searches and the source that makes an entry worth searching
# for. An entry with NO source is judged too -- it predates the stamping
# (migration 104) and cannot be told from an orphan, which is the safe side.
# The check below names each of these tables as a LITERAL in its own query (a
# table chosen by a variable is a chain the firm-scope reader cannot read, and
# its budget is exact), so what keeps the two statements of the pairing from
# drifting apart is a test: the tables the check queries must equal this tuple.
_MONEY_DOCUMENT_TABLES = (
    ("purchase_payments", journal_source.PURCHASE_PAYMENT),
    ("receipts", journal_source.RECEIPT),
)
_JUDGED_SOURCES = frozenset(source for _table, source in _MONEY_DOCUMENT_TABLES)


def _is_judged_money_entry(entry) -> bool:
    """True when this entry is a first posting whose document the check can find.

    A REVERSAL is the compensation itself, not a posting needing a document: it
    carries the original's entry type and source (reverse_entry propagates
    both) and no receipts / purchase_payments row of its own points at it, so
    judging it flagged every reversed receipt or payment as an orphan -- the
    mechanism this check calls "working" reported as the fault.
    """
    if getattr(entry, "entry_type", None) not in ("Payment", "Receipt"):
        return False
    if getattr(entry, "reversal_of", None):
        return False
    source = (getattr(entry, "source_type", None) or "").strip()
    return not source or source in _JUDGED_SOURCES


def check_orphan_money_journals(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """Posted Payment / Receipt journal entries with no document behind them.

    WHAT THIS CATCHES, AND WHY IT IS NOT HYPOTHETICAL
        create_purchase_payment posts the journal FIRST and inserts the payment
        row second, compensating with an append-only reversal if the insert
        fails. routers/purchase_payments.py's own log line admits what happens
        when the compensation ALSO fails: "manual reconciliation required, a
        phantom GL entry may remain."

        Driving a client through a full financial year produced eleven of them
        — Rs 2,00,000 each, all posted — and the client's bank balance read
        Rs 3,00,000 against a true Rs 25,00,000. The log said so eleven times
        and nothing else did: no screen, no report, and no sweep looking for
        the shape.

        So this is the sweep. It cannot prevent the gap — the ledger is
        written before the document, and closing that would mean one
        transaction across two tables PostgREST cannot give — but it means the
        books stop being quietly wrong until somebody reads a log.

    A reversal is NOT an orphan. A compensated entry has a reversal against it
    and nets to zero, which is the mechanism working; flagging those would bury
    the real ones in noise. Neither is the reversal ENTRY itself, nor a posting
    whose source is not one of the two document tables this check searches (see
    _MONEY_DOCUMENT_TABLES).
    """
    orphans, total = [], 0
    for entry in (entries or {}).values():
        if not _is_judged_money_entry(entry):
            continue
        eid = getattr(entry, "id", None)
        if not eid:
            continue
        owned = (
            (db.table("purchase_payments").select("id")
             .eq("firm_id", firm_id).eq("journal_entry_id", eid).limit(1).execute().data)
            or (db.table("receipts").select("id")
                .eq("firm_id", firm_id).eq("journal_entry_id", eid).limit(1).execute().data)
        )
        if owned:
            continue
        reversed_by = (db.table("journal_entries").select("id")
                       .eq("firm_id", firm_id).eq("reversal_of", eid)
                       .limit(1).execute().data)
        if reversed_by:
            continue                      # compensated; nets to zero
        amount = sum(int(getattr(l, "debit_paise", 0) or 0)
                     for l in (getattr(entry, "lines", None) or []))
        total += amount
        orphans.append({"journal_entry_id": eid,
                        "entry_date": getattr(entry, "entry_date", None),
                        "reference_no": getattr(entry, "reference_no", None),
                        "amount_paise": amount})

    if not orphans:
        return []
    return [_finding(
        "orphan_money_journals", "critical",
        f"{len(orphans)} posted payment/receipt journal entr"
        f"{'y' if len(orphans) == 1 else 'ies'} totalling {rupee_text(total)} have no "
        "payment or receipt document behind them, and no reversal. The money "
        "moved in the ledger and nothing records why — most likely a document "
        "insert that failed after its journal had posted, whose compensating "
        "reversal also failed. Reverse them, or restore the missing documents.",
        amount_paise=total, entries=orphans[:50], orphan_count=len(orphans),
    )]


def check_fixed_asset_register(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """The fixed-asset register against the ledger, and against Schedule II.

    WHY IT IS HERE AND NOT ONLY BEHIND A BUTTON (FA-20)

        `GET /api/fixed-assets/register-integrity` has run these checks since
        FA-02, and only when a CA opened the Reports tab and pressed Re-check.
        The nightly sweep and "Verify Books" — the two things that tell a CA
        their books are wrong without being asked — said nothing whatever about
        fixed assets. An asset with no acquisition journal is a machine on the
        register that never reached the balance sheet, which is the same class
        of defect as `check_missing_cogs_journals`, and it sat outside the
        engine that exists to find exactly that.

    ONE RULE, TWO CALLERS

        `domain.fixed_assets.integrity.register_findings` is the rule; this
        function and the endpoint both fetch and call it. Writing a second copy
        here — over the same register, for the same client — is how the sweep
        and the screen come to disagree about a client's assets, and the copy
        that stops being updated is always the one nobody is looking at.

    SEVERITY IS DECIDED HERE, not in the domain, because it is a statement
    about this engine's own vocabulary rather than about Schedule II. The two
    that mean money is MISSING from the ledger are critical; the two Schedule II
    ones are warnings, because Part A expressly permits a different life or
    residual provided it is disclosed — they are a prompt to correct or
    disclose, not an assertion that the books are wrong.
    """
    # The DOMAIN, never the router: a service importing a router to reach a
    # statutory rule is the wrong direction and one refactor from a cycle.
    from domain.fixed_assets import integrity as fa_integrity
    from services.fixed_asset_accumulated_ledger import (
        CHECKS_NOT_RUN_SENTENCE, checks_could_not_run, fetch_facts as fetch_accumulated_facts)
    from services.fixed_asset_ledger_links import fetch_ledger_links

    rows = fetch_all(lambda: (
        db.table("fixed_assets").select(fa_integrity.COLUMNS)
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .is_("deleted_at", "null")
    ))
    if not rows:
        return []

    bill_ids = sorted({r["purchase_bill_id"] for r in rows if r.get("purchase_bill_id")})
    live: set = set()
    for i in range(0, len(bill_ids), 200):
        got = (db.table("purchase_bills").select("id")
               .eq("firm_id", firm_id).in_("id", bill_ids[i:i + 200])
               .execute().data) or []
        live.update(str(b["id"]) for b in got)

    severity = {
        "no_acquisition_journal": "critical",
        "bill_capitalised_more_than_once": "critical",
        "capitalised_from_a_bill_that_is_gone": "critical",
        "depreciation_basis_departs_from_schedule_ii": "warning",
        "wdv_asset_has_no_stopping_point": "warning",
        # Money on the balance sheet that the register disowns, and a disposal the ledger never saw: both break the tie between
        # the register and the ledger, so both are critical (POST-A-110).
        "disposed_asset_has_no_disposal_journal": "critical",
        "acquisition_journal_has_no_asset": "critical",
        # POST-A-345. The books balance and two Schedule III lines are out by the same amount: a prompt to move it. Whereas the
        # accumulated ledger disagreeing with the assets pointed at it breaks the tie between register and ledger.
        "intangible_amortisation_in_the_shared_ledger": "warning",
        "accumulated_amortisation_ledger_disagrees_with_register": "critical",
    }
    out: list[dict] = []
    ledger = fetch_ledger_links(db, firm_id, client_id, rows)
    accumulated = fetch_accumulated_facts(db, firm_id, client_id, rows)
    for f in fa_integrity.register_findings(rows, live_bill_ids=live, ledger=ledger, accumulated=accumulated):
        kind = f["kind"]
        subject = f.get("asset_code") or f.get("purchase_bill_id") or "an asset"
        out.append(_finding(
            f"fixed_asset_register.{kind}",
            severity.get(kind, "warning"),
            f"{subject}: {f['what_it_means']}",
            amount_paise=f.get("amount_paise"),
            **{k: v for k, v in f.items() if k not in ("kind", "what_it_means", "amount_paise")},
        ))
    # POST-A-349. The two Accumulated Amortisation checks are skipped, not failed, when their facts could not be read, and a sweep with
    # no finding for it reads as "all clear" over checks that did not run. The register-integrity screen says so in the same words.
    if checks_could_not_run(accumulated):
        out.append(_finding("fixed_asset_register.accumulated_amortisation_checks_not_run", "warning", CHECKS_NOT_RUN_SENTENCE))
    return out


def check_ledger_anomalies(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """Which accounts LOOK wrong — a contra balance, a dormant balance, a month
    far above the account's own usual month. `domain/accounting/
    ledger_anomalies` is the rule and this function decides none of it.

    EVERY ANSWER IS A HEURISTIC AND IS FILED AS A WARNING, NEVER CRITICAL.
    The other eight checks in this engine assert an INVARIANT — debits equal
    credits, a sales invoice with inventory lines has a COGS journal, the AR
    sub-ledger foots to the GL — and a break is a defect. This one says "go and
    look", and a benign reading travels with each finding, so filing one as
    critical would put a judgement call beside a broken invariant and cost the
    invariants their meaning.

    NO EXTRA ROUND TRIP FOR THE MOVEMENTS. `entries` is the posted ledger the
    runner already fetched, so the monthly buckets are folded out of it here.
    Reading `account_period_balances` instead was the plan and is rejected in
    the domain module's own header: it is a cache with a healing auditor, and a
    check looking for things wrong with the ledger must not read something that
    can itself be wrong.

    THE CHART IS THE ONE FETCH, and it is bounded by the size of the chart
    rather than the ledger — about 130 rows on a real client — which is the
    reporting rule's "proportional to the ANSWER" applied to an input.
    """
    # Only the accounts this client actually posted to. A firm's chart carries
    # every account the seed created; fetching and scanning all of them would
    # be the forty-findings failure the domain module is written to avoid.
    posted_to = {ln.account_id for e in entries.values() for ln in e.lines}
    if not posted_to:
        return []

    rows: list[dict] = []
    ids = sorted(posted_to)
    for i in range(0, len(ids), 200):
        got = (db.table("chart_of_accounts")
               .select("id, account_code, account_name, account_type, "
                       "account_subtype, system_account_key")
               .eq("firm_id", firm_id).in_("id", ids[i:i + 200])
               .execute().data) or []
        rows.extend(got)

    accounts = [
        ledger_anomalies.LedgerAccount(
            id=str(r["id"]), code=r.get("account_code") or "",
            name=r.get("account_name") or "", type=r.get("account_type") or "",
            subtype=r.get("account_subtype"), system_key=r.get("system_account_key"),
        )
        for r in rows
    ]

    # (account, month) -> net debit paise. The month key is the entry date's
    # own first-of-month, ISO — the same shape account_period_balances.
    # period_month uses, so a later caller that does read the buckets needs no
    # translation.
    nets: dict[tuple[str, str], int] = {}
    for e in entries.values():
        month = f"{str(e.entry_date)[:7]}-01"
        for ln in e.lines:
            key = (ln.account_id, month)
            nets[key] = nets.get(key, 0) + ln.debit_paise - ln.credit_paise

    by_account: dict[str, list[ledger_anomalies.MonthlyMovement]] = {}
    for (account_id, month), net in sorted(nets.items()):
        by_account.setdefault(account_id, []).append(
            ledger_anomalies.MonthlyMovement(period_month=month, net_paise=net))

    return [
        _finding(
            f"{a.kind}", "warning",
            f"{a.summary} {a.also_could_be}",
            amount_paise=a.amount_paise,
            account_id=a.account_id, account_code=a.account_code,
            account_name=a.account_name, period_month=a.period_month,
            materiality_floor_paise=ledger_anomalies.DEFAULT_MATERIALITY_PAISE,
        )
        for a in ledger_anomalies.scan(accounts, by_account)
    ]


def _exception_details(x) -> dict:
    out = {"entry_id": x.entry_id, "entry_date": x.entry_date,
           "reference_no": x.reference_no, "innocent_reading": x.also_could_be}
    out.update(x.details or {})
    return out


# ── Four entry-level exceptions (POST-A-090). `domain/accounting/
# journal_exceptions` is the rule; these fetch and file. Each is a WARNING
# carrying its innocent reading, for the reason `check_ledger_anomalies` gives.
# The literal check name in each `_finding` call is what the catalogue guard
# reads, and `tests/test_the_nightly_check_finds_entry_level_exceptions.py`
# pins the four literals to `journal_exceptions.ALL_KINDS`.

def check_round_figure_journals(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """A one-off manual journal for a large round sum. Reads only `entries`."""
    from core.ist_clock import ist_today
    return [
        _finding("journal_round_figure", "warning", f"{x.summary} {x.also_could_be}",
                 amount_paise=x.amount_paise, **_exception_details(x))
        for x in journal_exceptions.round_figure_journals(entries.values(), as_of=ist_today())
    ]


def check_sunday_journals(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """A manual journal dated on a Sunday, for a client that does not trade on
    Sundays. Reads only `entries`."""
    from core.ist_clock import ist_today
    return [
        _finding("journal_dated_on_a_sunday", "warning", f"{x.summary} {x.also_could_be}",
                 amount_paise=x.amount_paise, **_exception_details(x))
        for x in journal_exceptions.sunday_journals(entries.values(), as_of=ist_today())
    ]


def check_entries_after_their_maker_was_suspended(db, firm_id: str, client_id: str,
                                                  entries) -> list[dict]:
    """An entry made after the member it names was suspended.

    Two narrow reads, both bounded by the ANSWER: the firm's suspended members
    (a handful), then only this client's entries naming one of them and made
    after the earliest suspension. A firm with nobody suspended reads nothing
    more."""
    members = fetch_all(lambda: (
        db.table("users").select("id, is_active, sessions_revoked_at")
        .eq("firm_id", firm_id).eq("is_active", False)
        .not_.is_("sessions_revoked_at", "null")),
        label="reconciliation.suspended_members")
    if not members:
        return []
    earliest = min(str(m["sessions_revoked_at"]) for m in members)
    rows = fetch_all_in(
        lambda: (db.table("journal_entries")
                 .select("id, entry_date, created_at, created_by, reference_no")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .eq("is_posted", True).is_("deleted_at", "null")
                 .gte("created_at", earliest)),
        "created_by", [str(m["id"]) for m in members],
        label="reconciliation.entries_by_suspended_members")
    for r in rows:
        e = entries.get(r.get("id"))
        r["amount_paise"] = sum(ln.debit_paise for ln in e.lines) if e else None
    return [
        _finding("entry_made_after_its_maker_was_suspended", "warning",
                 f"{x.summary} {x.also_could_be}", amount_paise=x.amount_paise,
                 **_exception_details(x))
        for x in journal_exceptions.departed_member_entries(rows, members)
    ]


def check_receipts_against_output_tax(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """Money received rose while the output tax charged on sales fell.

    The chart is the one fetch (firm-wide and this client's accounts, bounded by
    the chart's size); the months are folded out of `entries`. Which accounts
    are output tax is `domain/gst/tax_control_accounts`, the rule the GST
    return reads; which are bank and cash is `ledger_anomalies.is_bank_or_cash`."""
    from core.ist_clock import ist_today
    from domain.gst import tax_control_accounts

    coa = fetch_all(lambda: (
        db.table("chart_of_accounts")
        .select("id, client_id, system_account_key, account_name, account_type, account_subtype")
        .eq("firm_id", firm_id).or_(f"client_id.eq.{client_id},client_id.is.null")),
        label="reconciliation.receipts_against_output_tax.chart")
    output_ids, _input_ids = tax_control_accounts.output_and_input_ids(coa)
    money_ids = {c["id"] for c in coa
                 if ledger_anomalies.is_bank_or_cash(c.get("account_subtype"),
                                                     c.get("system_account_key"))}
    if not output_ids or not money_ids:
        return []
    receipts, output = journal_exceptions.monthly_receipts_and_output_tax(
        entries.values(), money_accounts=money_ids, output_accounts=output_ids)
    return [
        _finding("receipts_rise_while_output_tax_falls", "warning",
                 f"{x.summary} {x.also_could_be}", amount_paise=x.amount_paise,
                 **_exception_details(x))
        for x in journal_exceptions.receipts_against_output_tax(receipts, output, as_of=ist_today())
    ]


def check_tds_limits_with_nothing_withheld(db, firm_id: str, client_id: str, entries) -> list[dict]:
    """A supplier nobody marked for TDS, nearing or past the limit of the section its bills read as (POST-A-090).
    `domain/tds/nothing_withheld` is the rule and `services/tds_nothing_withheld_service` the reads; the ledger is not needed."""
    from core.ist_clock import ist_today
    from services import tds_nothing_withheld_service
    return [
        _finding("expense_near_a_tds_limit_with_nothing_withheld", "warning", f"{x.summary} {x.also_could_be}", amount_paise=x.amount_paise,
                 section=x.section, financial_year=x.fy, level=x.level, innocent_reading=x.also_could_be)
        for x in tds_nothing_withheld_service.find(db, firm_id=firm_id, client_id=client_id, as_of=ist_today())
    ]


# ── What this engine checks, in the CA's words ───────────────────────────────
#
# THE BROWSER USED TO KEEP THIS AND HAD DRIFTED BOTH WAYS. `CHECK_LABEL` in
# the client accounting page held SIX entries against the sixteen check names
# `_CHECKS` can emit, so a CA looking at a real finding read the raw
# `orphan_money_journals` or `fixed_asset_register.wdv_asset_has_no_stopping_
# point` — and the tab's own blurb named five of the nine checks and was
# written before four of them existed. The Schedule III caption lesson: the
# module that OWNS a vocabulary is the only place that can stay right about
# it, and a copy in `apps/web` asserts nothing.
#
# Keyed on the exact `check_name` a finding carries. `label` is the chip beside
# a finding; `looks_for` is the one sentence the tab lists so a CA knows what
# pressing the button covers. A check that emits several names has an entry per
# NAME rather than per function, because the name is what reaches the row.
#
# `tests/test_every_check_this_engine_emits_is_named.py` derives the emitted
# set from the modules and fails an entry that is missing or spare — so an
# added kind cannot render as its own snake_case identifier again.
CHECK_CATALOGUE: dict[str, dict[str, str]] = {
    "trial_balance": {
        "label": "Trial Balance",
        "looks_for": "Total debits equal total credits across every posted entry.",
    },
    "missing_cogs_journal": {
        "label": "Missing COGS Journal",
        "looks_for": "Every posted sales invoice with stock lines has its cost-of-goods journal.",
    },
    "missing_inventory_receipt_journal": {
        "label": "Missing Inventory Receipt Journal",
        "looks_for": "Every received purchase bill with stock lines has its inventory receipt journal.",
    },
    "inventory_cache_drift": {
        "label": "Inventory Cache Drift",
        "looks_for": "The cached stock quantity on each item agrees with the stock ledger.",
    },
    "ar_subledger_vs_gl": {
        "label": "Receivables vs the GL",
        "looks_for": "Open sales invoices foot to the Trade Receivables control account.",
    },
    "ap_subledger_vs_gl": {
        "label": "Payables vs the GL",
        "looks_for": "Open purchase bills foot to the Trade Payables control account.",
    },
    "bank_reconciliation_discrepancy": {
        "label": "Bank Reconciliation",
        "looks_for": "Each completed bank reconciliation still ties to the ledger it certified.",
    },
    "orphan_money_journals": {
        "label": "Orphan Money Journal",
        "looks_for": "Every receipt and payment journal still has the document it was posted from.",
    },
    "fixed_asset_register.no_acquisition_journal": {
        "label": "Asset With No Acquisition Journal",
        "looks_for": "Every asset in the register was posted to the ledger when it was acquired.",
    },
    "fixed_asset_register.bill_capitalised_more_than_once": {
        "label": "Bill Capitalised Twice",
        "looks_for": "No purchase bill has been capitalised into two assets.",
    },
    "fixed_asset_register.capitalised_from_a_bill_that_is_gone": {
        "label": "Asset From a Deleted Bill",
        "looks_for": "Every capitalised asset's source bill still exists.",
    },
    "fixed_asset_register.depreciation_basis_departs_from_schedule_ii": {
        "label": "Depreciation Off Schedule II",
        "looks_for": "Each asset's recorded rate or life matches Companies Act Schedule II Part C.",
    },
    "fixed_asset_register.wdv_asset_has_no_stopping_point": {
        "label": "Reducing Balance With No Floor",
        "looks_for": "No written-down-value asset can be depreciated for ever.",
    },
    "fixed_asset_register.disposed_asset_has_no_disposal_journal": {
        "label": "Disposed Asset, No Disposal Entry",
        "looks_for": "Every asset the register shows as disposed of has a disposal entry in the ledger.",
    },
    "fixed_asset_register.acquisition_journal_has_no_asset": {
        "label": "Acquisition Entry, No Asset",
        "looks_for": "Every asset acquisition entry in the ledger has its asset in the register.",
    },
    "fixed_asset_register.intangible_amortisation_in_the_shared_ledger": {
        "label": "Amortisation on the Tangible Line",
        "looks_for": "Each intangible asset's accumulated amortisation is in the Accumulated Amortisation ledger, not the shared "
                     "Accumulated Depreciation ledger on the tangible line.",
    },
    "fixed_asset_register.accumulated_amortisation_ledger_disagrees_with_register": {
        "label": "Amortisation Ledger Off the Register",
        "looks_for": "The Accumulated Amortisation ledger holds what the assets pointed at it account for.",
    },
    "fixed_asset_register.accumulated_amortisation_checks_not_run": {
        "label": "Amortisation Checks Not Run",
        "looks_for": "The two checks of the Accumulated Amortisation ledger could be run: a read that failed is reported here instead of "
                     "being left looking like a clean result.",
    },
    ledger_anomalies.CONTRA_BALANCE: {
        "label": "Balance on the Unusual Side",
        "looks_for": (
            "An account closing on the side its type does not normally carry — "
            "contra accounts, and a bank account in overdraft, are left alone."
        ),
    },
    ledger_anomalies.DORMANT_BALANCE: {
        "label": "Balance That Never Moves",
        "looks_for": "An account carrying a balance with no movement at all in the period.",
    },
    "journal_round_figure": {
        "label": "Round-Figure Manual Journal",
        "looks_for": (
            f"A one-off manual journal in the last {journal_exceptions.RECENT_MONTHS} months for a "
            "multiple of ₹10,000 of at least ₹1,00,000. A narration and account set that "
            "recurs in another month is left alone."),
    },
    "journal_dated_on_a_sunday": {
        "label": "Manual Journal Dated on a Sunday",
        "looks_for": (
            "A manual journal dated on a Sunday, for a client whose own documents are "
            f"dated on a Sunday less than one time in {journal_exceptions.SUNDAY_TRADING_ONE_IN}. "
            f"Needs at least {journal_exceptions.MIN_DOCUMENT_ENTRIES} documents in the window."),
    },
    "entry_made_after_its_maker_was_suspended": {
        "label": "Entry After Its Maker Was Suspended",
        "looks_for": "An entry made after the member it names as its maker was suspended in this product.",
    },
    "receipts_rise_while_output_tax_falls": {
        "label": "Receipts Up, Output Tax Down",
        "looks_for": (
            "Money received in the last three complete months up by a quarter or more "
            "(and by at least ₹1,00,000) while the output tax charged on sales fell by a "
            "quarter or more, against the three months before."),
    },
    nothing_withheld.KIND: {
        "label": "Near a TDS Limit, No TDS",
        "looks_for": (
            f"A supplier not marked for TDS whose bills have reached {nothing_withheld.NEAR_PERCENT}% of a TDS limit or passed it, for rent, "
            "professional fees, commission, interest or contract work, with no TDS deducted from them. The kind of payment is read from "
            "the supplier's record or the name of the expense ledger."),
    },
    ledger_anomalies.OUTLIER_MONTH: {
        "label": "Month Far Above the Usual",
        "looks_for": (
            f"A month more than {ledger_anomalies.OUTLIER_MULTIPLE}x the account's own "
            f"median month. Needs at least {ledger_anomalies.MIN_MONTHS_FOR_A_MEDIAN + 1} "
            "months of movement, so it stays quiet on a new client."
        ),
    },
}

#: These are judgement calls, not invariants. Said out loud on the
#: screen, because a CA reading sixteen chips of equal weight will treat the
#: heuristic ones as defects and the invariants as noise.
HEURISTIC_CHECKS: frozenset[str] = frozenset(ledger_anomalies.ALL_KINDS) | frozenset(journal_exceptions.ALL_KINDS) | {nothing_withheld.KIND}


def check_catalogue() -> dict:
    """The vocabulary `GET /api/reconciliation/checks` serves."""
    # `NOT_CHECKED`'s own "the other N checks" sentence names a count this
    # module owns and that one does not — CHECK_CATALOGUE minus the three
    # `ledger_anomalies` contributes itself. Filled in here, with `.format`,
    # rather than written as a literal in `ledger_anomalies.py`, which is the
    # defect this replaced: "nine" survived four checks being added after it.
    other_checks = len(CHECK_CATALOGUE) - len(HEURISTIC_CHECKS)
    return {
        "checks": [
            {"check_name": name, "is_heuristic": name in HEURISTIC_CHECKS, **body}
            for name, body in CHECK_CATALOGUE.items()
        ],
        "not_checked": [
            sentence.format(other_checks=other_checks)
            for sentence in ledger_anomalies.NOT_CHECKED
        ] + list(journal_exceptions.NOT_CHECKED) + list(nothing_withheld.NOT_CHECKED),
    }


_CHECKS = [
    check_trial_balance,
    check_missing_cogs_journals,
    check_missing_inventory_receipt_journals,
    check_inventory_cache_drift,
    check_ar_subledger_vs_gl,
    check_ap_subledger_vs_gl,
    check_bank_reconciliation_discrepancies,
    check_orphan_money_journals,
    check_fixed_asset_register,
    check_ledger_anomalies,
    check_round_figure_journals,
    check_sunday_journals,
    check_entries_after_their_maker_was_suspended,
    check_receipts_against_output_tax,
    check_tds_limits_with_nothing_withheld,
]


def run_reconciliation(db, firm_id: str, client_id: str, *, trigger: str, triggered_by: Optional[str] = None) -> dict:
    """Run every check for one client, persisting a reconciliation_runs row
    and one reconciliation_findings row per discrepancy (migration 244).

    trigger: "scheduled" (jobs/scheduler.py) or "manual" (the on-demand
    "Verify Books" endpoint). Never raises for an individual check's own
    failure — one broken check must not hide the others' results, and must
    itself become a visible finding rather than a silent gap in coverage.
    """
    run = (
        db.table("reconciliation_runs")
        .insert({
            "firm_id": firm_id, "client_id": client_id, "trigger": trigger,
            "status": "running", "triggered_by": triggered_by,
        })
        .execute()
    )
    run_id = run.data[0]["id"]

    try:
        entries = SupabaseLedgerSource(db)._entries(firm_id, client_id)
    except Exception as e:
        from core.observability import capture_posting_failure
        capture_posting_failure(e, operation="run_reconciliation.fetch_ledger", firm_id=firm_id, client_id=client_id)
        db.table("reconciliation_runs").update({
            "status": "failed", "error": str(e),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", run_id).execute()
        return {"run_id": run_id, "status": "failed", "error": str(e)}

    all_findings: list[dict] = []
    checks_run = 0
    for check_fn in _CHECKS:
        checks_run += 1
        try:
            all_findings.extend(check_fn(db, firm_id, client_id, entries))
        except Exception as e:
            from core.observability import capture_posting_failure
            capture_posting_failure(
                e, operation=f"reconciliation_check.{check_fn.__name__}",
                firm_id=firm_id, client_id=client_id,
            )
            all_findings.append(_finding(
                f"{check_fn.__name__}.execution_error", "critical",
                f"The '{check_fn.__name__}' check itself failed to run: {e}",
            ))

    if all_findings:
        rows = [
            {"run_id": run_id, "firm_id": firm_id, "client_id": client_id, **f}
            for f in all_findings
        ]
        for i in range(0, len(rows), 500):
            db.table("reconciliation_findings").insert(rows[i:i + 500]).execute()
        _logger.error(
            "reconciliation run %s (firm=%s client=%s trigger=%s) found %d finding(s)",
            run_id, firm_id, client_id, trigger, len(all_findings),
        )

    db.table("reconciliation_runs").update({
        "status": "completed", "checks_run": checks_run,
        "findings_count": len(all_findings),
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", run_id).execute()

    # POST-A-050: the three results the digest could not compute per page load
    # (GSTR-2B/ITC, near-duplicate bills, recurring journals) are stored here,
    # from the ledger this run already holds. After the run is marked complete
    # and never raising, so a failure in a stage the books check did not have
    # yesterday cannot turn a finished check into a failed one.
    from services import nightly_exception_results_service
    nightly_exception_results_service.refresh_client(db, firm_id, client_id, entries)

    return {
        "run_id": run_id, "status": "completed", "checks_run": checks_run,
        "findings_count": len(all_findings), "findings": all_findings,
    }


def run_reconciliation_for_firm(db, firm_id: str) -> dict:
    """Run reconciliation for every client of a firm — the unit the nightly
    scheduler job runs (jobs/scheduler.py), mirroring
    services/balance_cache_service.py's own audit_and_heal_firm. One bad
    client's run must not abort the firm-wide sweep."""
    # PAGED: this is the client enumeration the nightly "Verify Books" sweep iterates over,
    # and PostgREST caps a response at ~1000 rows without saying so — past that
    # a client is silently never checked — and the CA is told the books are sound. `id` is in the projection because it
    # is fetch_all's cursor.
    clients = fetch_all(
        lambda: db.table("clients").select("id").eq("firm_id", firm_id),
        label="reconciliation_service.clients")
    checked = 0
    findings_total = 0
    per_client: list[dict] = []
    for c in clients:
        cid = c["id"]
        try:
            result = run_reconciliation(db, firm_id, cid, trigger="scheduled")
        except Exception as e:  # one bad client must not abort the whole firm sweep
            from core.observability import capture_posting_failure
            capture_posting_failure(e, operation="run_reconciliation_for_firm", firm_id=firm_id, client_id=cid)
            per_client.append({"client_id": cid, "error": str(e)})
            continue
        checked += 1
        findings_total += result.get("findings_count", 0)
        per_client.append({
            "client_id": cid, "status": result["status"],
            "findings_count": result.get("findings_count", 0),
        })
    return {"clients_checked": checked, "findings_total": findings_total, "clients": per_client}
