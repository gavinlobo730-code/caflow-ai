"""
The FY lock is the firm's own switch. The CLIENT lock is the portal's.

THE RULE THIS STATES
    A path that writes a dated accounting fact for a client must ask BOTH:

      period_validation_service.validate_posting_date(firm_id, date)
          — the financial year the FIRM closed (migration 020). Firm-scoped:
            it takes no client_id and cannot know about a filed return.

      period_lock_service.assert_open(db, firm_id, client_id, date)
          — the period a RETURN has closed, or a client year-end has
            (migrations 266/267/289/361). Client-scoped, answered in SQL by the
            same function the journal edit path enforces with.

    They are different questions with different answers, and only the second
    one knows that this client's GSTR-3B for June went to the portal on 20
    July. Checking the first alone reads as a guard and is not one.

WHAT THIS LIST IS NOT, SINCE MIGRATION 361
    It is not a list of paths that can post into a closed period. The posting
    KERNEL now asks `period_closure_reason` for every entry it writes, so the
    firm's locked year and the client's finalised year-end reach every one of
    these paths whether they ask or not.

    What is still missing on each is the FILED-RETURN branch, which the kernel
    deliberately does not carry: a filed GSTR-1 freezes the supplies it
    reported, not the whole ledger, and refusing every June posting from 11
    July would stop routine bookkeeping for every client in the practice.
    Migration 361's header carries the argument. So an entry here means "this
    path can write a dated fact inside a period whose return has gone to the
    portal", and whether that matters depends on whether the fact could change
    what the return said.

WHY A LIST OF DEBT RATHER THAN A CLEAN ASSERTION
    Thirty-four functions ask the first question and not the second. Some of
    those are correct and argued; most are simply not done yet. A guard that
    demanded all of them at once would have to be switched off, and a guard
    that is off protects nothing — so the debt is NAMED, with a reason each,
    and this test fails if the list GROWS.

    Same shape as test_no_posting_path_names_a_ledger_by_string.py's
    STILL_NAMING_IT, for the same reason: the entries are the work, and a list
    that can only shrink turns "we will get to it" into something a test can
    hold you to.
"""
from __future__ import annotations

import ast
import pathlib
from tests import seams

API = pathlib.Path(__file__).resolve().parent.parent

# function -> why it does not (yet) assert the client lock. Entries may be
# REMOVED as each is done. Adding one needs a reason that survives review.
NOT_YET: dict[str, str] = {
    # ── Deliberate, argued where the code lives ──────────────────────────────
    # The two receipt paths LEFT this list on 17-09-2026 (SALES-15). They read
    # "DELIBERATE — a receipt moves Bank and Debtors and touches no output
    # tax", which GST-15 falsified for a client marked
    # `gst_advance_tax_applicable`: CGST s.13(2) charges tax on an advance for
    # services when it is RECEIVED, so the receipt is declared in GSTR-1
    # Table 11A and discharged in GSTR-3B Table 3.1(a). Both now go through
    # `receipt_service._assert_open_where_a_receipt_feeds_a_return`, which asks
    # the lock for exactly those clients and leaves every other one alone.
    "services/opening_balance_service.py:post_opening_balances":
        "Opening balances are dated the FY's first day by construction; the "
        "year-open check is the question that applies to them.",
    "services/tally_openings_service.py:why_the_day_is_shut":
        "Asks, before a Tally import writes anything, whether the opening day is shut; it posts nothing. It asks the client's own closures too "
        "(`assert_not_closed`), and an opening balance feeds no return, the reason `post_opening_balances` is above.",
    "services/trial_balance_import_service.py:post_ledger_openings":
        "The opening balances of the ledgers a Tally import brought in, on the day the books open. They feed no return, the reason `post_opening_balances` "
        "is above, and the kernel asks the client's own closures.",
    "services/customs_duty_service.py:decide":
        "Money received back from Customs: Bank against the duty's own account. It moves no output or input tax (the tax taken as credit is no part of the "
        "refund, POST-B-198), so it feeds no return, and the kernel asks the client's own closures. Paying a deferred duty DOES feed one and asks `assert_open`.",
    "services/gst_tds_service.py:_checked_day":
        "GST deducted from a supplier under section 51 (POST-B-102). The entry lowers what the supplier is owed and raises what is payable to the Government, and feeds neither GSTR-1 nor "
        "GSTR-3B. The return it belongs to is the GSTR-7 of its month, and a day in a month whose GSTR-7 is recorded as filed is refused here. It asks the client's own closures and the firm's year.",
    "services/gst_tds_credit_service.py:record_tax_taken":
        "GST a customer deducted, or a marketplace collected (POST-B-102). The entry settles part of the customer's dues with money in the client's electronic cash ledger, and changes no output or "
        "input tax, so it feeds no return of the client's. It asks the client's own closures and the firm's year.",
    "services/isd_service.py:_write_the_run":
        "An Input Service Distributor's documents (POST-B-102). The entry moves credit between the client's own input ledgers and feeds neither GSTR-1 nor GSTR-3B, which read "
        "the documents; the return it belongs to is the GSTR-6, whose filing `_refuse_once_filed` asks. One issued late, after the client's other registrations filed for the "
        "month, must still go out. It asks the client's own closures (`assert_not_closed`) and the firm's year.",
    "services/fixed_asset_valuation_service.py:_ask_the_locks":
        "A revaluation or an impairment of fixed assets (POST-B-222). It moves no cash and no input or output tax, so it feeds no GST return, as the depreciation it "
        "revises does not, and a year end is prepared after the year's returns are filed. It asks the client's own closures (`assert_not_closed`) and the firm's year.",
    "services/period_validation_service.py:validate_posting_date_cached":
        "This IS the FY check. Not a posting path.",
    "routers/service_catalogue.py:_resolve_opening_balance_date":
        "Resolves a date; posts nothing.",

    # ── Cancellations and reversals: the reversal is dated TODAY ─────────────
    # These post into an OPEN period on purpose, so the ledger never disagrees
    # with a filed return. What changes is the source document's status — and
    # a filed return's payload is frozen at filing (gst_filing_record_service
    # stores filing_data), so a regenerated return is not what a CA is shown.
    # Left out of this phase deliberately: adding the lock here would REFUSE a
    # legitimate cancellation, and whether it should is a return-regeneration
    # question rather than a posting one.
    "services/sales_invoices/invoice_issue.py:cancel_invoice":
        "Cancellation reversal is dated today; see the block comment above.",
    "services/purchase_bills/bill_receipt.py:cancel_purchase_bill":
        "Cancellation reversal is dated today; see the block comment above.",
    "routers/accounting.py:reverse_journal_entry":
        "The reversal is dated today by construction; see the block comment above.",
    "services/payroll/run_release.py:reverse_run":
        "Payroll run reversal, dated today; see the block comment above.",
    "services/reversal_service.py:_undo":
        "A receipt's or a payment's reversal, dated today; see the block comment above.",
    "services/reversal_service.py:build":
        "A receipt's or a payment's reversal (`_undo`), dated today; see the block comment above.",
    "services/cheque_return_service.py:_return_posted_line":
        "Dated the day the bank returned the cheque, on a statement line; a line that carries GST is refused before it, so no return is touched, "
        "and the kernel asks whether the year is closed.",
    "services/foreign_bank_entry_service.py:record":
        "A bank entry with no GST in it, whose other side may not be a GST ledger, so it feeds no return; the kernel asks whether the year is "
        "closed. June's bank charges are booked after June's returns are filed, as an ordinary bank line's are.",
    "services/bank_line_document_service.py:reversal_day":
        "The day a bank line's receipt or payment is undone on. It posts nothing: `reversal_service` does, and it asks what a receipt has to ask.",
    "services/party_refund_service.py:refund":
        "Credit paid back (POST-A-969): the bank against the party's account. It moves no output or input tax, and an advance on which GST was due, which is in a return, is refused "
        "before it, so no return is touched. The database function asks the client's own closures.",

    # ── DECIDED 17-10-2026 (POST-A-089): the ten paths the ledger called "one call in the established shape" ──
    # They were not. The question per path is the one the receipts argument asks (SALES-15): could this fact change what
    # a filed return said? Three could, and now ask the lock, each BY ITS EFFECT and not by a flag: `dispose_asset` WHEN
    # THE DISPOSAL STATES A GST RATE (it is a supply, s.18(6); the journal credits GST Output and GSTR-3B Table 3.1(a)
    # declares it; a scrapping that states no rate posts no tax and is declared nowhere), a stock adjustment WHEN IT
    # REVERSES INPUT CREDIT (a decrease the CA marked, on an item with a non-zero rate: s.17(5)(h) registers the reversal
    # GSTR-3B Table 4(B)(1) declares; asked identically by `adjust_stock` and by the count sheet through
    # `domain/inventory/adjustment_effect`, so one shortage gets one answer on both doors) and `bank_posting_service.post`
    # WHEN THE LINE IS POSTED WITH A GST SPLIT (BANK-24: the rate posted is what GSTR-3B Table 4(A) reads; a line posted
    # without a split declares nothing and stays open). All three are carried by GSTR-3B, which is the return the product's
    # own builders put them in (`gstr1_3b_tie_out.books_only_figures`).
    # WHICH RETURN (POST-A-963, 28-12-2026, migration 973): a filed GSTR-1 closes the month to outward supplies alone. A stock adjustment and a bank line PAID OUT are in
    # the GSTR-3B only and say so (`only_in_gstr3b`); a disposal and a bank line RECEIVED are outward supplies, which section 37 puts in the GSTR-1, and keep the wider lock.
    # The rest stay out ON PURPOSE, each for the reason beside it, and the posting kernel's CLOSURE lock (a locked year, a
    # finalised client year) still reaches every one of them.
    "services/sales_invoices/ledger_repair.py:repost_journal":
        "DELIBERATE. Re-posts the journal of an invoice that already exists, at the invoice's own date. GSTR-1 is built "
        "from the invoice rows, not the journal, so the filed return already declares this supply; refusing would leave "
        "the ledger WITHOUT revenue and tax the filed return carries, which is the disagreement the lock exists to prevent.",
    "routers/inventory.py:writedown_stock_to_nrv":
        "DELIBERATE. A lower-of-cost-or-NRV write-down changes inventory VALUE and the P&L (AS 2); it carries no GST line "
        "and reverses no credit, so it cannot change what a return said. It does ask the client's own closures "
        "(period_lock_service.assert_not_closed) before the stock row is written.",
    "routers/inventory.py:post_nrv_review":
        "DELIBERATE, the single write-down's reason: the cross-item NRV review (POST-A-111) posts the same write-downs through "
        "the same function, which change inventory VALUE and the P&L (AS 2), carry no GST line and reverse no credit. It asks "
        "the client's own closures (period_lock_service.assert_not_closed) before any line is written, as the single door does.",
    "services/production_service.py:post_run":
        "DELIBERATE. A production run moves stock and posts one journal (Dr Inventory, Cr the expense accounts its conversion "
        "costs were booked to); it carries no GST line and reverses no credit, so it cannot change what a return said, like the "
        "NRV write-down. It asks the client's own closures (period_lock_service.assert_not_closed) before its first movement.",
    "services/production_service.py:reverse_run":
        "DELIBERATE, the post's reason: undoing a run moves the same stock back and reverses the same journal, with no GST line. "
        "It asks the client's own closures (period_lock_service.assert_not_closed) before its first movement.",
    "routers/purchase_payments.py:_create_purchase_payment":
        "The payment side of the receipts argument, and it has NOT been taken: "
        "a payment moves Bank and Creditors, but it can also carry TDS, which "
        "does land in a return. Decide it deliberately rather than by default.",
    "services/purchase_payment_service.py:create_payment_core":
        "The service behind create_purchase_payment; same undecided question.",
    "services/purchase_payment_service.py:_record_foreign_payment":
        "Same question as create_purchase_payment, plus §195 withholding. The one function both foreign shapes (a payment that "
        "names its bill, and one across several bills) are recorded by since POST-A-575; it took the place of two entries here "
        "(routers/purchase_payments.py:_create_foreign_payment and create_foreign_payment_core), so the list is one shorter. "
        "The closures (the firm's locked year, the client's finalised year-end) are asked by settle_payment_atomic's own door.",
    "routers/year_end_adjustments.py:post_adjustment":
        "DELIBERATE. A year-end adjustment is posted AFTER the period it adjusts, by nature: a March entry is made in "
        "April or May, when March's GSTR-3B is already filed. The lock would refuse the work the engagement exists to "
        "do. The locks that do belong (the firm's locked year, the client's finalised year-end) are the kernel's. The "
        "route takes any debit and credit account, GST Output or Input included, which is the free-form power that locks "
        "manual journals (ACC-12); a year-end true-up of the GST ledgers to the filed returns is the accepted case here, "
        "and the tax ledgers are not carved out of it (the refusals the owner settled under POST-B-170 do not name them).",
    "services/gst_workspace/gstr1_desk.py:save_gstr1":
        "Writes the RETURN row rather than the ledger; whether saving a draft "
        "return for a filed period should be refused is its own question.",
    "services/gst_workspace/gstr3b_desk.py:save_gstr3b":
        "Same as save_gstr1 — the return row, not a journal.",
    "services/gst_workspace/return_desk.py:_keep_built_return":
        "Same as save_gstr1 — the return row the build-and-keep writes (POST-A-619), not a journal; a filed return of the "
        "same period is refused by its own check.",
    "services/gst_workspace/annual_desk.py:save_gstr9":
        "Same as save_gstr1, and GSTR-9 is annual, so the period test differs.",
    "routers/tds_workspace.py:create_challan":
        "A challan is a dated payment to the government; it does not reach a "
        "GST return, so the lock's current filing types do not cover it.",
    "routers/tds_workspace.py:retract_challan":
        "The mirror of create_challan, for the same reason: a challan is a dated payment to the government, not a document that "
        "feeds a GST return, so the lock's current filing types do not cover it. It asks the firm's locked year as recording "
        "does. A TDS statement already recorded as filed for the quarter is NAMED in the answer (`statement_note`) and not made a "
        "refusal: the statement is the CA's own record of what went to the portal, and the register cannot say whether this "
        "challan was in it.",
    "routers/tds_workspace.py:create_return":
        "A TDS return is not a GST period; see create_challan.",
    "services/manual_journal_service.py:update":
        "ASKED UNDER ANOTHER NAME. It refuses on `entry['lock_reason']` and, for a date the entry is moved into, on "
        "`self._lock_reason`, both the SQL function `journal_period_lock_reason` that the posted-row rewrite enforces "
        "with, so the Python path and the SQL agree about what closed means. This guard recognises only `assert_open`, "
        "which is why the entry is still listed. `create` is done too (ACC-12).",
    "services/banking_service.py:post_transaction":
        "DELIBERATE, on migration 361's argument. A bank line is posted when it is reconciled, which is after the returns "
        "for its month: GSTR-1 on the 11th and GSTR-3B on the 20th, June's reconciliation in July. Refusing it from the "
        "11th would stop routine bookkeeping for every client. This older path posts no GST split; the path that does, "
        "`bank_posting_service.post`, asks the lock when a split is posted.",
    "services/trial_balance_import_service.py:import_trial_balance":
        "DELIBERATE. An imported trial balance is the position of a client brought over from another system, dated at a "
        "year-end by construction. The filed-return branch would refuse the very migration the importer exists for; the "
        "closure lock (a locked or finalised year) and the double-opening check are what apply.",
    "domain/currency/fx_revaluation_service.py:revalue":
        "DELIBERATE. The AS 11 revaluation posts at a period end and reverses the next day: balance sheet and P&L only, "
        "no GST, no TDS. The kernel's closure lock reaches both dates.",
}

_FY_CHECKS = ("validate_posting_date", "validate_posting_date_cached")


def _attr_calls(fn: ast.AST) -> set[str]:
    """Every name this function CALLS — `x.assert_open(...)` and `helper(...)`.

    Plain-name calls are collected as well as attribute ones (SALES-15). A path
    whose answer is conditional — the receipt paths ask the lock only for a
    client who bears tax on advances — has to put that condition somewhere, and
    a helper is the one place it can live without being copied into both. A
    scan that saw only `period_lock_service.assert_open(...)` reported such a
    path as unguarded, which would push the next author into duplicating the
    rule to satisfy a test.
    """
    out: set[str] = set()
    for n in ast.walk(fn):
        if not isinstance(n, ast.Call):
            continue
        if isinstance(n.func, ast.Attribute):
            out.add(n.func.attr)
        elif isinstance(n.func, ast.Name):
            out.add(n.func.id)
    return out


def _asserts_the_lock(calls: set[str]) -> bool:
    """Directly, or through a helper whose name says that is what it does.

    Deliberately narrow: `assert_open` itself, or a private helper NAMED
    `_assert_open...`. Anything else has to call the service by name, so the
    indirection cannot be used to hide a path that does not ask at all.
    """
    return any(c == "assert_open" or c.startswith("_assert_open") for c in calls)


def _functions_missing_the_client_lock() -> dict[str, None]:
    found: dict[str, None] = {}
    for root in ("routers", "services", "domain"):
        for path in sorted((API / root).rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError:                                   # pragma: no cover
                continue
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                calls = _attr_calls(fn)
                if calls & set(_FY_CHECKS) and not _asserts_the_lock(calls):
                    found[f"{root}/{path.relative_to(API / root).as_posix()}:{fn.name}"] = None
    return found


def test_no_new_posting_path_checks_only_the_firms_own_lock():
    missing = _functions_missing_the_client_lock()
    new = sorted(set(missing) - set(NOT_YET))
    assert not new, (
        "these ask the FY lock but not the client's, and are not on the "
        "acknowledged list:\n  " + "\n  ".join(new) +
        "\n\nAdd period_lock_service.assert_open(db, firm_id, client_id, date) "
        "beside the FY check, or add an entry to NOT_YET with the reason.")


def test_the_debt_list_only_shrinks():
    """An entry that no longer applies must be DELETED, not left behind.

    A stale entry is worse than none: it silently re-permits the defect if the
    call is ever removed and re-added, and it makes the list read longer than
    the work actually left.
    """
    missing = _functions_missing_the_client_lock()
    stale = sorted(set(NOT_YET) - set(missing))
    assert not stale, (
        "these are on the debt list but no longer miss the lock — delete "
        "their entries:\n  " + "\n  ".join(stale))


def test_every_debt_entry_gives_a_reason():
    for key, why in NOT_YET.items():
        assert why and len(why) > 20, f"{key} has no real reason: {why!r}"


def test_the_six_gst_document_routers_are_clean():
    """The claim this phase actually makes, asserted directly rather than by
    the absence of a list entry.

    Every path that creates, edits, issues or receives a document that lands in
    a GST return asks both questions. Sales invoices, sales credit notes and
    sales debit notes reached this in SALES-15; purchase bills, purchase credit
    notes and purchase debit notes reach it here (PUR-08), which is the whole
    purchase half of the ledger.
    """
    document_routers = (
        "sales_invoices.py", "credit_notes.py", "sales_debit_notes.py",
        "purchase_bills.py", "purchase_credit_notes.py", "debit_notes.py",
    )
    offenders = []
    for path in [p for name in document_routers for p in seams.files(API / "routers" / name)]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            calls = _attr_calls(fn)
            if not (calls & set(_FY_CHECKS)) or "assert_open" in calls:
                continue
            key = f"{path.relative_to(API).as_posix()}:{fn.name}"
            if key not in NOT_YET:
                offenders.append(key)
    assert not offenders, (
        "a GST document path checks only the firm's own lock:\n  "
        + "\n  ".join(offenders))


def test_the_posting_kernels_draft_approval_asserts_it():
    """post_draft is the one path where a document that was NEVER checked can
    still reach the books: a draft journal is off-books until somebody approves
    it, and approval posts with the DRAFT's date, not today's."""
    src = (API / "services" / "journal_posting_service.py").read_text()
    tree = ast.parse(src)
    post_draft = next(fn for fn in ast.walk(tree)
                      if isinstance(fn, ast.FunctionDef) and fn.name == "post_draft")
    calls = _attr_calls(post_draft)
    assert "validate_posting_date" in calls, "the FY lock must stay"
    assert "assert_open" in calls, "and the client's lock must be asked too"


def test_post_draft_selects_the_columns_its_own_guards_read():
    """A guard that reads a column the SELECT never asked for is not a guard.

    post_draft tested `je.get("deleted_at")` to refuse a soft-deleted draft and
    logged the timeline against `je.get("client_id")`, while _SELECT asked for
    neither — so both were always None: a deleted draft could be posted, and
    every timeline row was written with no client. The mock suite could not see
    it because FakeDB skips its column projection when the select carries an
    embed, and this one carries journal_lines(...).
    """
    from services.journal_posting_service import journal_posting_service as svc
    for column in ("client_id", "deleted_at"):
        assert column in svc._SELECT, (
            f"post_draft reads {column} but does not select it")
