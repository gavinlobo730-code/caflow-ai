"""
What DOCUMENT a journal entry came from — the vocabulary, in one place.

`journal_entries.source_type` / `source_id` have existed since migration 104,
and migration 104 created `idx_je_source (source_type, source_id)` for the
lookup they enable. But only twelve of the twenty-six posting paths ever filled
them in. The fourteen that did not include every sales invoice, every purchase
bill, all four §34 note paths, payroll, the settlement, all four fixed-asset
paths and the bank-transaction journal — that is, most of the general ledger of
a real practice. So the index was there and the answer was not.

WHY IT MATTERS, beyond navigation
    A general ledger whose entries cannot name the document behind them is a
    ledger you have to take on trust. A CA reading "Trade Receivables 1,18,000
    Dr" wants the invoice, and Tally has trained them to expect one keystroke
    to it. More than convenience: when the GL and a sub-ledger disagree, the
    link is how you find WHICH document drifted, and `reverse_entry` already
    propagates source_type/source_id onto a reversal precisely so the document
    can be found from either.

WHAT THIS IS NOT
    Not a second opinion about what an entry IS. `entry_type` (Sales, Purchase,
    Payment, Receipt, Journal, Contra, Opening — CHECK-constrained by migration
    003) says what KIND of entry it is, and the posting kernel already sets it.
    This says which ROW of which table produced it, which is a different fact
    and the only one you can navigate to.

TWO SPELLINGS ALREADY EXIST AND ARE KEPT
    The twelve paths that stamped a source used lowercase snake_case for
    documents (`receipt`, `purchase_payment`, `bank_transaction`) and
    CamelCase for two of the opening paths (`Opening`, `TrialBalance`). The new
    fourteen all take the snake_case form, because it is the dominant one and
    because it matches the table each document lives in — which is what lets a
    reader resolve one without a translation table. The two CamelCase values
    are NOT renamed: they are in production data, and a rename would strand
    every entry already carrying them for no gain (neither names a row a CA can
    open — an opening balance and a trial-balance import are events, not
    documents).

NULL IS STILL MEANINGFUL, and stamping does not change what it means
    Every guard that reads source_type treats NULL as NOT manual —
    `manual_journal_service._is_manual` is `(source_type or "") == "manual"`,
    and migrations 275 and 338 use `COALESCE(source_type, '') <> 'manual'`. So
    an entry that gains a real source is refused by the edit and discard paths
    exactly as it was when it had none. What changes is only that the refusal
    can now say WHICH document to go and correct, instead of "a source
    document".
"""
from __future__ import annotations

#: A person typed it. The one value the edit and discard paths allow.
MANUAL = "manual"

#: Sales cycle.
SALES_INVOICE = "sales_invoice"
CREDIT_NOTE = "credit_note"                 # §34(1) — sales value/tax DECREASE
SALES_DEBIT_NOTE = "sales_debit_note"       # §34(3) — sales value/tax INCREASE
RECEIPT = "receipt"

#: Purchase cycle.
PURCHASE_BILL = "purchase_bill"
DEBIT_NOTE = "debit_note"                   # purchase return — AP DECREASE
PURCHASE_CREDIT_NOTE = "purchase_credit_note"   # purchase value/tax INCREASE
PURCHASE_PAYMENT = "purchase_payment"
#: An import of goods. The duty is assessed and collected by CUSTOMS against a
#: Bill of Entry (IGST Act s.5(1) proviso with Customs Tariff Act s.3(7)), so
#: it is not the supplier's invoice under another name and it touches no
#: accounts payable. Migration 389.
BILL_OF_ENTRY = "bill_of_entry"

#: Goods that had arrived by a day and were not billed by it, owed on that day and taken back the next (POST-B-210). It names the RUN (`goods_accruals`): no
#: supplier's paper is behind it, and the run says which deliveries it counted.
GOODS_ACCRUAL = "goods_accrual"

#: Payroll.
PAYROLL_RUN = "payroll_run"
PAYROLL_DISBURSEMENT = "payroll_disbursement"
SETTLEMENT = "settlement"

#: Fixed assets. All four point at the ASSET, because that is the row a CA
#: opens — a depreciation charge has no document of its own, and its asset is
#: what explains it.
FIXED_ASSET = "fixed_asset"
DEPRECIATION = "depreciation"
ASSET_DISPOSAL = "asset_disposal"
#: The entry that moves an intangible asset's accumulated amortisation out of the shared ledger into the ledger of its own (POST-A-345).
#: It names the ASSET, like the other fixed-asset sources, and is a source of its own on purpose: stamped `fixed_asset` it would be read
#: as an acquisition by the register-integrity check, and stamped `manual` it would be editable and discardable through the manual-
#: journal path. A generic reversal REFUSES it (the asset's pointer would stay set while its history moved back); the dedicated undo is
#: the only way back.
AMORTISATION_RECLASS = "amortisation_reclass"
#: A revaluation, an impairment, an impairment reversed or a surplus moved to retained earnings (POST-B-222). It names the ENTRY of `fixed_asset_valuations` and not an
#: asset, because one of them values a whole class. It moves no cash and is no acquisition, and only its own taking back puts the register back with it.
ASSET_VALUATION = "asset_valuation"
#: Central and State credit an Input Service Distributor sent to other States as integrated tax (POST-B-102): the same rupees moved between two input ledgers. It names one RUN of
#: `isd_documents`, and only taking the month's distribution back reverses it.
ISD_DISTRIBUTION = "isd_distribution"
#: Tax deducted at source under GST (POST-B-102): from a supplier, naming a row of `gst_tds_deductions`, or by a customer, naming one of `gst_tds_credits`. Its line on the party's account
#: names the party and what it settles, as a manual journal's does, so the statement and the document follow it.
GST_TDS = "gst_tds"
#: Money sent back to a customer, or received back from a supplier, against what they hold in credit (POST-A-969): names a row of `party_refunds`.
PARTY_REFUND = "party_refund"
#: Those whose own lines say whose account they move (migrations 983, 1004 and 1007).
NAMES_ITS_PARTY = (MANUAL, GST_TDS, PARTY_REFUND)
#: Of those, the ones that leave something standing on a party's account against no document. A refund does not: it takes down the credit it pays back, which is counted.
ON_A_PARTYS_ACCOUNT = (MANUAL, GST_TDS)
#: An asset UNDER CONSTRUCTION, which is not one of the four above and must not
#: be (migration 397). Schedule III Division I presents capital work-in-progress
#: on its own line and AS-10 paragraph 20 does not start depreciating it, so a
#: CWIP cost tranche stamped `fixed_asset` would point a drill-through at a
#: `fixed_assets` row that does not exist yet. Both point at the PROJECT.
CWIP_ADDITION = "cwip_addition"
CWIP_CAPITALISATION = "cwip_capitalisation"

#: Manufacturing. A production run's conversion journal, and its reversal, point at the RUN (migration 813, POST-B-217).
PRODUCTION_VOUCHER = "production_voucher"
#: Stock somebody corrected by hand, or wrote down to what it will fetch (POST-A-981): each names the MOVEMENT (`inventory_stock_ledger`) it was posted for, and the
#: movement names the item whose ledger a CA opens.
STOCK_ADJUSTMENT = "stock_adjustment"
STOCK_WRITEDOWN = "stock_write_down"
#: The value of the items a client already held when the books began. One entry stands for every item of the save, so it is the record.
OPENING_STOCK = "opening_stock"
#: Foreign balances restated at the closing rate of a day, and taken back the next (AS 11 paragraph 11). `fx_revaluations` is written after its two entries and names them,
#: so the entry is the record.
FX_REVALUATION = "currency_revaluation"

#: Banking.
BANK_TRANSACTION = "bank_transaction"
BANK_OVERPAYMENT = "bank_overpayment"
#: One transaction typed on a foreign-currency bank account with its rate (POST-A-617). There is no statement line and no document: the entry
#: is the record. It is NOT `manual`, on purpose: the manual-journal edit rewrites lines in rupees and would drop the foreign amount.
FOREIGN_BANK_ENTRY = "foreign_bank_entry"

#: Events rather than documents — kept in their original spelling, see above.
OPENING = "Opening"
TRIAL_BALANCE_IMPORT = "TrialBalance"
YEAR_END_ADJUSTMENT = "year_end_adjustment"
#: A voucher of the books the client came from, posted as it stood there (POST-C-154, migration 944). It is no document of ours, so no return and no
#: register reads it, and the entry is the record. The customers and suppliers it moved are on `carried_over_voucher_parties`.
CARRIED_OVER_VOUCHER = "carried_over_voucher"

#: Every value this codebase writes. A test asserts that nothing is stamped
#: that is not in here, so a fifteenth spelling cannot appear quietly.
ALL_SOURCES = frozenset({
    MANUAL,
    SALES_INVOICE, CREDIT_NOTE, SALES_DEBIT_NOTE, RECEIPT,
    PURCHASE_BILL, DEBIT_NOTE, PURCHASE_CREDIT_NOTE, PURCHASE_PAYMENT,
    BILL_OF_ENTRY, GOODS_ACCRUAL, ISD_DISTRIBUTION, GST_TDS, PARTY_REFUND,
    PAYROLL_RUN, PAYROLL_DISBURSEMENT, SETTLEMENT,
    FIXED_ASSET, DEPRECIATION, ASSET_DISPOSAL, AMORTISATION_RECLASS, ASSET_VALUATION,
    CWIP_ADDITION, CWIP_CAPITALISATION,
    PRODUCTION_VOUCHER, STOCK_ADJUSTMENT, STOCK_WRITEDOWN, OPENING_STOCK,
    FX_REVALUATION,
    BANK_TRANSACTION, BANK_OVERPAYMENT, FOREIGN_BANK_ENTRY,
    OPENING, TRIAL_BALANCE_IMPORT, YEAR_END_ADJUSTMENT, CARRIED_OVER_VOUCHER,
})

#: The sources where the ENTRY IS THE RECORD — there is no separate row to
#: open, so they carry no source_id and must not be made to.
#:
#: A manual journal is typed directly into the ledger; its "document" is the
#: entry. An opening balance and a trial-balance import are EVENTS that
#: produced an entry, and the thing a CA would want to see for either is the
#: entry itself. Stamping a source_id on these would mean inventing a row id
#: that points at nothing, which is worse than the honest absence: a
#: drill-through would offer a link and then fail to resolve it.
#:
#: Every OTHER source names a row — an invoice, a bill, a note, a payroll run,
#: an asset, a bank line — and a source_type without its source_id there is a
#: breadcrumb leading nowhere, which is what the guard test refuses.
ENTRY_IS_THE_RECORD = frozenset({MANUAL, OPENING, TRIAL_BALANCE_IMPORT, FOREIGN_BANK_ENTRY, CARRIED_OVER_VOUCHER, OPENING_STOCK, FX_REVALUATION})

#: What to call each one when telling a CA where to go. Used by the refusal in
#: manual_journal_service, so the sentence names the document rather than
#: echoing a column value at them.
SOURCE_LABEL = {
    MANUAL: "manual journal",
    SALES_INVOICE: "sales invoice",
    CREDIT_NOTE: "credit note",
    SALES_DEBIT_NOTE: "debit note",
    RECEIPT: "receipt",
    PURCHASE_BILL: "purchase bill",
    DEBIT_NOTE: "debit note",
    PURCHASE_CREDIT_NOTE: "credit note",
    PURCHASE_PAYMENT: "payment",
    BILL_OF_ENTRY: "bill of entry",
    GOODS_ACCRUAL: "goods received and not billed",
    PAYROLL_RUN: "payroll run",
    PAYROLL_DISBURSEMENT: "salary disbursement",
    SETTLEMENT: "full and final settlement",
    FIXED_ASSET: "fixed asset",
    DEPRECIATION: "depreciation charge",
    ASSET_DISPOSAL: "asset disposal",
    AMORTISATION_RECLASS: "reclassification of accumulated amortisation",
    ASSET_VALUATION: "revaluation or impairment of fixed assets",
    CWIP_ADDITION: "capital work-in-progress",
    CWIP_CAPITALISATION: "capitalisation of work-in-progress",
    PRODUCTION_VOUCHER: "production run",
    STOCK_ADJUSTMENT: "stock adjustment",
    STOCK_WRITEDOWN: "write-down of stock to its realisable value",
    OPENING_STOCK: "opening stock",
    FX_REVALUATION: "revaluation of foreign currency balances",
    ISD_DISTRIBUTION: "Input Service Distributor's distribution",
    GST_TDS: "GST deducted at source",
    PARTY_REFUND: "refund of a party's credit",
    BANK_TRANSACTION: "bank entry",
    BANK_OVERPAYMENT: "bank entry",
    FOREIGN_BANK_ENTRY: "foreign bank entry",
    OPENING: "opening balance",
    TRIAL_BALANCE_IMPORT: "trial balance import",
    YEAR_END_ADJUSTMENT: "year-end adjustment",
    CARRIED_OVER_VOUCHER: "voucher of the client's old books",
}


def label_for(source_type: str | None) -> str:
    """What to call this entry's origin in a sentence, or a safe generic.

    Deliberately falls back rather than raising: an entry posted before its
    path stamped a source has NULL here, and the sentence it appears in is a
    refusal the CA needs to read — failing to render it would turn a clear
    "correct the document" into a 500.
    """
    return SOURCE_LABEL.get((source_type or "").strip(), "source document")
