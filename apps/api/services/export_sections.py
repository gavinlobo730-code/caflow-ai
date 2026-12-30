"""Which tables an export copies, and how each is read: one literal chain per table, with the firm and the client on every one (POST-A-205).

`services/client_books_export_service` builds a file from a list of these. Four lists: a client's books, the practice's own records about a client, the firm's own
records, and payroll. A table that names a client and is in none of them is on the list in `NOT_COPIED` in `tests/test_952_an_export_is_of_one_kind_and_may_come_in_parts_pg.py` with its reason,
so a table added later cannot be left out of what a firm takes with it without somebody saying so.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from core.db_provider import privileged_for
from domain.notices import INCOME_TAX_TYPES
from domain.notices import LABELS as NOTICE_LABELS


@dataclass(frozen=True)
class Child:
    """The rows that hang from a parent by a foreign key and carry no firm or client of their own."""
    file: str
    fk: str
    read: Callable[[Any, str], Any]   # (db, firm_id) -> a builder with the table and the projection `*`, and the firm where the table carries one


@dataclass(frozen=True)
class Section:
    """One parent table, read with the firm and the client on every request. `reads` is more than one only where a file is the union of two scopes."""
    file: str
    reads: tuple[Callable[..., Any], ...]   # (db, firm_id, client_id, **select_kwargs) -> a builder over the table with every column; the kwargs carry the count request
    children: tuple[Child, ...] = ()
    #: Columns read but not written: a column that holds another kind of data than the file is named for. Named in the manifest.
    drop: frozenset = frozenset()
    #: The permission tier whose `read` the screens of this table ask. A person blocked from it is not handed the file (`build(readable_tiers=)`).
    tier: str = "accounting"


# One literal chain per table, written out, so the firm-scope reader can see each one carries the firm and the client.
_THE_BOOKS: tuple[Section, ...] = (
    Section("chart_of_accounts.csv", (
        lambda db, f, c, **kw: db.table("chart_of_accounts").select("*", **kw).eq("firm_id", f).eq("client_id", c),
        # An account with no client is the firm's own and may sit on any of the firm's entries, so the books are not readable without it.
        lambda db, f, c, **kw: db.table("chart_of_accounts").select("*", **kw).eq("firm_id", f).is_("client_id", "null"),
    )),
    Section("customers.csv", (
        lambda db, f, c, **kw: db.table("customers").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("vendors.csv", (
        lambda db, f, c, **kw: db.table("vendors").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("journal_entries.csv", (
        lambda db, f, c, **kw: db.table("journal_entries").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("journal_lines.csv", "journal_entry_id", lambda db, f: db.table("journal_lines").select("*")),)),
    Section("sales_invoices.csv", (
        lambda db, f, c, **kw: db.table("client_sales_invoices").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("sales_invoice_lines.csv", "sales_invoice_id", lambda db, f: db.table("client_sales_invoice_lines").select("*")),)),
    Section("purchase_bills.csv", (
        lambda db, f, c, **kw: db.table("purchase_bills").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("purchase_bill_lines.csv", "bill_id", lambda db, f: db.table("purchase_bill_lines").select("*")),)),
    Section("credit_notes.csv", (
        lambda db, f, c, **kw: db.table("credit_notes").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("credit_note_allocations.csv", "credit_note_id", lambda db, f: privileged_for(db).table("credit_note_allocations").select("*").eq("firm_id", f)),
        Child("credit_note_lines.csv", "credit_note_id", lambda db, f: db.table("credit_note_lines").select("*")),)),
    Section("debit_notes.csv", (
        lambda db, f, c, **kw: db.table("debit_notes").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("debit_note_allocations.csv", "debit_note_id", lambda db, f: privileged_for(db).table("debit_note_allocations").select("*").eq("firm_id", f)),
        Child("debit_note_lines.csv", "debit_note_id", lambda db, f: db.table("debit_note_lines").select("*")),)),
    Section("sales_debit_notes.csv", (
        lambda db, f, c, **kw: db.table("sales_debit_notes").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("sales_debit_note_allocations.csv", "debit_note_id", lambda db, f: privileged_for(db).table("sales_debit_note_allocations").select("*").eq("firm_id", f)),
        Child("sales_debit_note_lines.csv", "debit_note_id", lambda db, f: db.table("sales_debit_note_lines").select("*")),)),
    Section("purchase_credit_notes.csv", (
        lambda db, f, c, **kw: db.table("purchase_credit_notes").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("purchase_credit_note_allocations.csv", "credit_note_id", lambda db, f: privileged_for(db).table("purchase_credit_note_allocations").select("*").eq("firm_id", f)),
        Child("purchase_credit_note_lines.csv", "credit_note_id", lambda db, f: db.table("purchase_credit_note_lines").select("*")),)),
    Section("receipts.csv", (
        lambda db, f, c, **kw: db.table("receipts").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("receipt_allocations.csv", "receipt_id", lambda db, f: db.table("receipt_allocations").select("*")),)),
    Section("purchase_payments.csv", (
        lambda db, f, c, **kw: db.table("purchase_payments").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("purchase_payment_allocations.csv", "purchase_payment_id", lambda db, f: db.table("purchase_payment_allocations").select("*")),)),
    Section("party_refunds.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("party_refunds").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("party_refund_lines.csv", "refund_id", lambda db, f: privileged_for(db).table("party_refund_lines").select("*")),)),
    Section("vendor_tds_carried_in.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("vendor_tds_carried_in").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="tds"),
    Section("tds_deductions.csv", (
        lambda db, f, c, **kw: db.table("tds_deductions").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="tds"),
    Section("tds_challans.csv", (
        lambda db, f, c, **kw: db.table("tds_challans").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="tds"),
    # `fvu_json` is the statement's body, and on a 24Q it names every employee with their PAN and gross pay: payroll data, which this export does not carry.
    Section("tds_returns.csv", (
        lambda db, f, c, **kw: db.table("tds_returns").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        drop=frozenset({"fvu_json"}), tier="tds"),
    # ── fixed assets (slice 2) ──
    Section("fixed_assets.csv", (
        lambda db, f, c, **kw: db.table("fixed_assets").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("fixed_asset_movements.csv", (
        lambda db, f, c, **kw: db.table("fixed_asset_movements").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("fixed_asset_gst_uses.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("fixed_asset_gst_uses").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("fixed_asset_valuations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("fixed_asset_valuations").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("fixed_asset_valuation_lines.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("fixed_asset_valuation_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    # An Input Service Distributor's months (POST-B-102): what each office turned over, who used each service, the documents issued and received, and what was filed.
    Section("isd_recipient_years.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("isd_recipient_years").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("isd_transfers.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("isd_transfers").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("isd_service_users.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("isd_service_users").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("isd_documents.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("isd_documents").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("isd_document_lines.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("isd_document_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("isd_returns.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("isd_returns").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    # GST deducted at source (POST-B-102): what the client deducted from its suppliers, the bills it said need none, its GSTR-7s as filed, and what its customers deducted.
    Section("gst_tds_deductions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gst_tds_deductions").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("gst_tds_not_due.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gst_tds_not_due").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("gst_tds_returns.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gst_tds_returns").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("gst_tds_credits.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gst_tds_credits").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("gstr1a_statements.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gstr1a_statements").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr2b_variance_reviews.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gstr2b_variance_reviews").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gst_exempt_turnover_exclusions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gst_exempt_turnover_exclusions").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("fixed_asset_shift_days.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("fixed_asset_shift_days").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("fixed_asset_verifications.csv", (
        lambda db, f, c, **kw: db.table("fixed_asset_verifications").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("fixed_asset_verification_findings.csv", (
        lambda db, f, c, **kw: db.table("fixed_asset_verification_findings").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("capital_work_in_progress.csv", (
        lambda db, f, c, **kw: db.table("capital_work_in_progress").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("cwip_additions.csv", (
        lambda db, f, c, **kw: db.table("cwip_additions").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    # ── stock (slice 2): the item master is the service catalogue, goods and services alike ──
    Section("service_catalogue.csv", (
        lambda db, f, c, **kw: db.table("service_catalogue").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("godowns.csv", (
        lambda db, f, c, **kw: db.table("godowns").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("inventory_batches.csv", (
        lambda db, f, c, **kw: db.table("inventory_batches").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("inventory_stock_ledger.csv", (
        lambda db, f, c, **kw: db.table("inventory_stock_ledger").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("stock_transfer_supplies.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("stock_transfer_supplies").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("stock_count_sessions.csv", (
        lambda db, f, c, **kw: db.table("stock_count_sessions").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("stock_count_lines.csv", (
        lambda db, f, c, **kw: db.table("stock_count_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("purchase_bill_landed_costs.csv", (
        lambda db, f, c, **kw: db.table("purchase_bill_landed_costs").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("stock_effect_settlements.csv", (
        lambda db, f, c, **kw: db.table("stock_effect_settlements").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    # ── beside the books (slice 3, 18-11-2026): cost centres, advances and credits, loans and deposits, FX revaluations, rate cards, recurring templates,
    #    quotations, orders, delivery and job-work challans with the lots that came back, goods receipts, bills of entry and post-dated cheques ──
    Section("chart_groups.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("chart_groups").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("chart_group_accounts.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("chart_group_accounts").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("cost_centre_parents.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("cost_centre_parents").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("cost_centre_split_rules.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("cost_centre_split_rules").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("cost_centre_budgets.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("cost_centre_budgets").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("cost_centres.csv", (
        lambda db, f, c, **kw: db.table("cost_centres").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("party_credit_balances.csv", (
        lambda db, f, c, **kw: db.table("party_credit_balances").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("party_credit_ledger.csv", (
        lambda db, f, c, **kw: db.table("party_credit_ledger").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    # The two below read through the privileged client (POST-A-605): the signed-in role's grants on both go in a later migration.
    Section("loans.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("loans").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("loan_schedules.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("loan_schedules").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("loan_instalments.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("loan_instalments").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("fixed_deposits.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("fixed_deposits").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("related_party_loans.csv", (
        lambda db, f, c, **kw: db.table("related_party_loans").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("fx_revaluations.csv", (
        lambda db, f, c, **kw: db.table("fx_revaluations").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("fx_adjustments.csv", (
        lambda db, f, c, **kw: db.table("fx_adjustments").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("price_lists.csv", (
        lambda db, f, c, **kw: db.table("price_lists").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("price_list_items.csv", (
        lambda db, f, c, **kw: db.table("price_list_items").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("customer_groups.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("customer_groups").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("recurring_journal_templates.csv", (
        lambda db, f, c, **kw: db.table("recurring_journal_templates").select("*", **kw).eq("firm_id", f).eq("client_id", c),), (
        Child("recurring_journal_runs.csv", "template_id", lambda db, f: privileged_for(db).table("recurring_journal_runs").select("*").eq("firm_id", f)),
        Child("recurring_journal_template_lines.csv", "template_id", lambda db, f: privileged_for(db).table("recurring_journal_template_lines").select("*")),)),
    Section("recurring_invoice_templates.csv", (
        lambda db, f, c, **kw: db.table("recurring_invoice_templates").select("*", **kw).eq("firm_id", f).eq("client_id", c),), (
        Child("recurring_invoice_runs.csv", "template_id", lambda db, f: privileged_for(db).table("recurring_invoice_runs").select("*").eq("firm_id", f)),
        Child("recurring_invoice_template_lines.csv", "template_id", lambda db, f: privileged_for(db).table("recurring_invoice_template_lines").select("*")),)),
    Section("recurring_purchase_bill_templates.csv", (
        lambda db, f, c, **kw: db.table("recurring_purchase_bill_templates").select("*", **kw).eq("firm_id", f).eq("client_id", c),), (
        Child("recurring_purchase_bill_runs.csv", "template_id", lambda db, f: privileged_for(db).table("recurring_purchase_bill_runs").select("*").eq("firm_id", f)),
        Child("recurring_purchase_bill_template_lines.csv", "template_id", lambda db, f: privileged_for(db).table("recurring_purchase_bill_template_lines").select("*")),)),
    Section("sales_quotations.csv", (
        lambda db, f, c, **kw: db.table("sales_quotations").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("sales_quotation_lines.csv", (
        lambda db, f, c, **kw: db.table("sales_quotation_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("sales_orders.csv", (
        lambda db, f, c, **kw: db.table("sales_orders").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("sales_order_lines.csv", (
        lambda db, f, c, **kw: db.table("sales_order_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("purchase_orders.csv", (
        lambda db, f, c, **kw: db.table("purchase_orders").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("purchase_order_lines.csv", (
        lambda db, f, c, **kw: db.table("purchase_order_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("delivery_challans.csv", (
        lambda db, f, c, **kw: db.table("delivery_challans").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("delivery_challan_lines.csv", (
        lambda db, f, c, **kw: db.table("delivery_challan_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("delivery_challan_returns.csv", (
        lambda db, f, c, **kw: db.table("delivery_challan_returns").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("goods_receipt_notes.csv", (
        lambda db, f, c, **kw: db.table("goods_receipt_notes").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("goods_receipt_lines.csv", (
        lambda db, f, c, **kw: db.table("goods_receipt_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("goods_receipts_billed.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("goods_receipts_billed").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("goods_accruals.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("goods_accruals").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("goods_accrual_lines.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("goods_accrual_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("bills_of_entry.csv", (
        lambda db, f, c, **kw: db.table("bills_of_entry").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("bill_of_entry_lines.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bill_of_entry_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("customs_duty_refunds.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("customs_duty_refunds").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("post_dated_cheques.csv", (
        lambda db, f, c, **kw: db.table("post_dated_cheques").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    # ── GST (slice 3, 18-11-2026): the registrations, the returns as the product built them (payload_json is the return's JSON), the GST challans, the
    #    GSTR-2B lines and reconciliations, the ITC reversal register, the reverse-charge documents and the e-invoice and e-way bill records ──
    Section("client_gst_registrations.csv", (
        lambda db, f, c, **kw: db.table("client_gst_registrations").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr1_returns.csv", (
        lambda db, f, c, **kw: db.table("gstr1_returns").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr3b_returns.csv", (
        lambda db, f, c, **kw: db.table("gstr3b_returns").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gst_challans.csv", (
        lambda db, f, c, **kw: db.table("gst_challans").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr2a_records.csv", (
        lambda db, f, c, **kw: db.table("gstr2a_records").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr2b_reconciliations.csv", (
        lambda db, f, c, **kw: db.table("gstr2b_reconciliations").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("itc_reversal_register.csv", (
        lambda db, f, c, **kw: db.table("itc_reversal_register").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("rcm_documents.csv", (
        lambda db, f, c, **kw: db.table("rcm_documents").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("advance_vouchers.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("advance_vouchers").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("einvoice_records.csv", (
        lambda db, f, c, **kw: db.table("einvoice_records").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("eway_bill_records.csv", (
        lambda db, f, c, **kw: db.table("eway_bill_records").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    # ── the bank (slice 2): accounts, imported statements and their lines, splits, matches, reconciliations and the matching rules. These tables are closed to a
    #    signed-in session (POST-A-339), so each is read on the privileged client, visibly, after the door's Partner, client-scope and two-factor checks ──
    Section("bank_accounts.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bank_accounts").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="banking"),
    Section("bank_statements.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bank_statements").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="banking"),
    Section("bank_transactions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bank_transactions").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("bank_reconciliation_matches.csv", "bank_transaction_id",
               lambda db, f: privileged_for(db).table("bank_reconciliation_matches").select("*").eq("firm_id", f)),), tier="banking"),
    Section("bank_transaction_splits.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bank_transaction_splits").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="banking"),
    Section("bank_reconciliations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bank_reconciliations").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="banking"),
    Section("bank_matching_rules.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bank_matching_rules").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="banking"),
    # ── income tax (slice 4, 5-12-2026): the returns of income and their saved versions, the computations as the product made them, the challans, capital gains,
    #    carried-forward losses, AIS and Form 26AS, tax audits, notices and tax planning. Read on the privileged client, visibly, after the door's Partner,
    #    client-scope and two-factor checks, as the bank is: some of these tables are the API's alone, and the export must not depend on which ──
    Section("itr_filings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("itr_filings").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        (Child("itr_filing_versions.csv", "itr_filing_id",
               lambda db, f: privileged_for(db).table("itr_filing_versions").select("*").eq("firm_id", f)),), tier="income_tax"),
    Section("tax_computation_snapshots.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tax_computation_snapshots").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("advance_tax_payments.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("advance_tax_payments").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("self_assessment_challans.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("self_assessment_challans").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("capital_gains.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("capital_gains").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("capital_gain_reinvestments.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("capital_gain_reinvestments").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("brought_forward_losses.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("brought_forward_losses").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("ais_uploads.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("ais_uploads").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("ais_records.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("ais_records").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("ais_reconciliations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("ais_reconciliations").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("ais_computation_decisions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("ais_computation_decisions").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("form_26as_uploads.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("form_26as_uploads").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("form_26as_records.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("form_26as_records").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("form_26as_reconciliations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("form_26as_reconciliations").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("tax_audits.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tax_audits").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("regime_elections.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("regime_elections").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("manufacturing_ledgers.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("manufacturing_ledgers").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    Section("tax_audit_checklists.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tax_audit_checklists").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
    # The register is `government_notices` since POST-B-123; the income-tax ones are what this tier may be handed.
    Section("income_tax_notices.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("government_notices").select("*", **kw).eq("firm_id", f).eq("client_id", c)
        .in_("notice_type", list(INCOME_TAX_TYPES)),), tier="income_tax"),
    Section("tax_planning_records.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tax_planning_records").select("*", **kw).eq("firm_id", f).eq("client_id", c),),
        tier="income_tax"),
)

# ── the records beside the books that the first five slices left out (slice 6) ──
_BESIDE_THE_BOOKS: tuple[Section, ...] = (
    Section("account_budgets.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("account_budgets").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("client_business_turnover.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_business_turnover").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("client_equity_shares.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_equity_shares").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("client_year_locks.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_year_locks").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("filings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("filings").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("bills_of_materials.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bills_of_materials").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("bill_of_materials_components.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bill_of_materials_components").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("production_vouchers.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("production_vouchers").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("production_voucher_components.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("production_voucher_components").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("production_voucher_costs.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("production_voucher_costs").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("production_voucher_outputs.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("production_voucher_outputs").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("carried_over_vouchers.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("carried_over_vouchers").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("carried_over_voucher_parties.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("carried_over_voucher_parties").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("late_interest_charges.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("late_interest_charges").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("customer_payment_links.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("customer_payment_links").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("customer_payments.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("customer_payments").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("customer_statement_deliveries.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("customer_statement_deliveries").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("invoice_deliveries.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("invoice_deliveries").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("client_invoice_looks.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_invoice_looks").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("stock_write_off_credits.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("stock_write_off_credits").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("item_freight_measures.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("item_freight_measures").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("client_month_summaries.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_month_summaries").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("client_month_summary_sends.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_month_summary_sends").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("trade_document_deliveries.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("trade_document_deliveries").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("journal_narration_templates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("journal_narration_templates").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("hsn_sac_preferences.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("hsn_sac_preferences").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("schedule_iii_ratio_inputs.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("schedule_iii_ratio_inputs").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("schedule_iii_ratio_explanations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("schedule_iii_ratio_explanations").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("schedule_iii_unbilled_reviews.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("schedule_iii_unbilled_reviews").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("year_end_engagements.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("year_end_engagements").select("*", **kw).eq("firm_id", f).eq("client_id", c),), (
        Child("year_end_notes.csv", "engagement_id", lambda db, f: privileged_for(db).table("year_end_notes").select("*").eq("firm_id", f)),
        Child("year_end_checklist_items.csv", "engagement_id", lambda db, f: privileged_for(db).table("year_end_checklist_items").select("*").eq("firm_id", f)),
        Child("year_end_review_events.csv", "engagement_id", lambda db, f: privileged_for(db).table("year_end_review_events").select("*").eq("firm_id", f)),
    )),
    Section("year_end_adjustments.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("year_end_adjustments").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("gratuity_provisions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gratuity_provisions").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("financial_statement_versions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("financial_statement_versions").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("xbrl_filing_classes.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("xbrl_filing_classes").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("xbrl_packages.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("xbrl_packages").select("*", **kw).eq("firm_id", f).eq("client_id", c),)),
    Section("client_tds_signatories.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_tds_signatories").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="tds"),
    Section("no_deduction_declarations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("no_deduction_declarations").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="tds"),
    Section("tds_certificates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tds_certificates").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="tds"),
    Section("tds_lower_deduction_certificates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tds_lower_deduction_certificates").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="tds"),
    Section("client_gst_turnover.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_gst_turnover").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gst_credit_ledger_openings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gst_credit_ledger_openings").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gst_iff_furnished.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gst_iff_furnished").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gst_portal_statement_openings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gst_portal_statement_openings").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gst_portal_snapshots.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gst_portal_snapshots").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gst_sync_jobs.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gst_sync_jobs").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr2b_uploads.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gstr2b_uploads").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr4_annual_b2b_supplies.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gstr4_annual_b2b_supplies").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr4_annual_b2b_rc_supplies.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gstr4_annual_b2b_rc_supplies").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr4_annual_urp_supplies.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gstr4_annual_urp_supplies").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr4_annual_import_of_services.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gstr4_annual_import_of_services").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr9c_reconciliations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gstr9c_reconciliations").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr9c_expense_lines.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gstr9c_expense_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("gstr9c_rate_wise_lines.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("gstr9c_rate_wise_lines").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("ecommerce_operator_supplies.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("ecommerce_operator_supplies").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("ecommerce_operator_supply_amendments.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("ecommerce_operator_supply_amendments").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("ecommerce_operator_unregistered_supplies.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("ecommerce_operator_unregistered_supplies").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    Section("ecommerce_operator_unregistered_supply_amendments.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("ecommerce_operator_unregistered_supply_amendments").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="gst"),
    # Every notice that is not an income-tax one: those are in income_tax_notices.csv, under their own permission.
    Section("other_government_notices.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("government_notices").select("*", **kw).eq("firm_id", f).eq("client_id", c)
        .in_("notice_type", [t for t in NOTICE_LABELS if t not in INCOME_TAX_TYPES]),), tier="gst"),
    Section("income_tax_asset_blocks.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("income_tax_asset_blocks").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("income_tax_worksheets.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("income_tax_worksheets").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("it_deductions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("it_deductions").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("itr_papers_received.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("itr_papers_received").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("tax_deduction_claims.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tax_deduction_claims").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("tax_disallowances.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tax_disallowances").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="income_tax"),
    Section("mca_companies.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("mca_companies").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="mca"),
    Section("mca_directors.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("mca_directors").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="mca"),
    Section("mca_filings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("mca_filings").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="mca"),
    Section("tds_challan_statements.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tds_challan_statements").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="tds"),
    Section("tds_challan_statement_payees.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tds_challan_statement_payees").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="tds"),
    Section("llp_partners.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("llp_partners").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="mca"),
    Section("llp_form_papers.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("llp_form_papers").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="mca"),
)

#: One client's books: what the client's own export and each client's folder of the whole firm's export hold.
BOOKS: tuple[Section, ...] = _THE_BOOKS + _BESIDE_THE_BOOKS

#: The practice's own records ABOUT a client. Only in the whole firm's export: a client's books are what a practice hands a client that leaves, and its notes, hours and
#: fee letters are not the client's.
PRACTICE: tuple[Section, ...] = (
    Section("client_profiles.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_profiles").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("client_profile_history.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_profile_history").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("client_statutory_identity.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_statutory_identity").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("engagements.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("engagements").select("*", **kw).eq("firm_id", f).eq("client_id", c),), (
        Child("engagement_events.csv", "engagement_id", lambda db, f: privileged_for(db).table("engagement_events").select("*").eq("firm_id", f)),), drop=frozenset({"sign_token"}), tier="client"),
    Section("engagement_letters.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("engagement_letters").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("proposals.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("proposals").select("*", **kw).eq("firm_id", f).eq("client_id", c),), drop=frozenset({"sign_token"}), tier="client"),
    Section("compliance_records.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("compliance_records").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("client_documents.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_documents").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("document_requests.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("document_requests").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("client_questionnaires.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_questionnaires").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("client_questionnaire_answers.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_questionnaire_answers").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("document_acceptance_requests.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("document_acceptance_requests").select("*", **kw).eq("firm_id", f).eq("client_id", c),), drop=frozenset({"token_hash"}), tier="client"),
    Section("client_portal_users.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_portal_users").select("*", **kw).eq("firm_id", f).eq("client_id", c),), drop=frozenset({"invite_token"}), tier="client"),
    Section("portal_messages.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("portal_messages").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("client_instructions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_instructions").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("client_timeline_events.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_timeline_events").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("client_lifecycle_events.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_lifecycle_events").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("health_overrides.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("health_overrides").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("renewals.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("renewals").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("billing_schedules.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("billing_schedules").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("fee_engagements.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("fee_engagements").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("fee_invoices.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("fee_invoices").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("scheduled_reports.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("scheduled_reports").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("shared_reports.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("shared_reports").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("time_entries.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("time_entries").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("time_write_downs.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("time_write_downs").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="client"),
    Section("tasks.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tasks").select("*", **kw).eq("firm_id", f).eq("client_id", c),), (
        Child("task_dependencies.csv", "task_id", lambda db, f: privileged_for(db).table("task_dependencies").select("*")),
        Child("task_timeline_events.csv", "task_id", lambda db, f: privileged_for(db).table("task_timeline_events").select("*").eq("firm_id", f)),
        Child("task_tags.csv", "task_id", lambda db, f: privileged_for(db).table("task_tags").select("*").eq("firm_id", f)),
    ), tier="client"),
)

#: The firm's own records, which belong to no client. `c` is not used: there is none.
FIRM: tuple[Section, ...] = (
    Section("clients.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("clients").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("users.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("users").select("*", **kw).eq("firm_id", f),), drop=frozenset({"invite_token"}), tier="firm"),
    Section("user_client_assignments.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("user_client_assignments").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("staff_teams.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("staff_teams").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("staff_team_members.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("staff_team_members").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("staff_team_clients.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("staff_team_clients").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("user_permissions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("user_permissions").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("leads.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("leads").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("engagement_templates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("engagement_templates").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("knowledge_articles.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("knowledge_articles").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("knowledge_article_versions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("knowledge_article_versions").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("questionnaire_lists.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("questionnaire_lists").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("email_templates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("email_templates").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("invoice_settings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("invoice_settings").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("invoice_templates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("invoice_templates").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("firm_profiles.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("firm_profiles").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("firm_branding.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("firm_branding").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("firm_hsn_library.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("firm_hsn_library").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("firm_hsn_rate_history.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("firm_hsn_rate_history").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("firm_lwf_amounts.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("firm_lwf_amounts").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("firm_pt_slabs.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("firm_pt_slabs").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("entities.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("entities").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("entity_roles.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("entity_roles").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("entity_client_links.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("entity_client_links").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("entity_relationships.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("entity_relationships").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("entity_to_entity_relationships.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("entity_to_entity_relationships").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("properties.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("properties").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("practice_email_log.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("practice_email_log").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("dsc_records.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("dsc_records").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("client_document_types.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_document_types").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("obligation_stage_lists.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("obligation_stage_lists").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("compliance_effort_estimates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("compliance_effort_estimates").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("task_templates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("task_templates").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("task_recurring_configs.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("task_recurring_configs").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("task_assignment_rules.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("assignment_rules").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("timesheet_weeks.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("timesheet_weeks").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("team_appraisals.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("team_appraisals").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("data_principal_requests.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("data_principal_requests").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("personal_data_breaches.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("personal_data_breaches").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("account_group_mappings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("account_group_mappings").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("approval_requests.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("approval_requests").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("automation_rules.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("automation_rules").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("escalation_rules.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("escalation_rules").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("fee_receipts.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("fee_receipts").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("dtaa_treaty_rates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("dtaa_treaty_rates").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("user_capacity.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("user_capacity").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("onboarding_checklists.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("onboarding_checklists").select("*", **kw).eq("firm_id", f),), tier="firm"),
    Section("onboarding_workflows.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("onboarding_workflows").select("*", **kw).eq("firm_id", f),), (
        Child("onboarding_tasks.csv", "workflow_id", lambda db, f: privileged_for(db).table("onboarding_tasks").select("*").eq("firm_id", f)),
        Child("onboarding_checklist_steps.csv", "workflow_id", lambda db, f: privileged_for(db).table("onboarding_checklist_steps").select("*").eq("firm_id", f)),
    ), tier="firm"),
    # The same tables a client's folder holds, for the rows that name no client: a lead's proposal and letter, the practice's own tasks and hours.
    Section("proposals.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("proposals").select("*", **kw).eq("firm_id", f).is_("client_id", "null"),), drop=frozenset({"sign_token"}), tier="firm"),
    Section("engagements.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("engagements").select("*", **kw).eq("firm_id", f).is_("client_id", "null"),), drop=frozenset({"sign_token"}), tier="firm"),
    Section("tasks.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tasks").select("*", **kw).eq("firm_id", f).is_("client_id", "null"),), tier="firm"),
    Section("time_entries.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("time_entries").select("*", **kw).eq("firm_id", f).is_("client_id", "null"),), tier="firm"),
    Section("workflow_templates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("workflow_templates").select("*", **kw).eq("firm_id", f),), (
        Child("workflow_steps.csv", "template_id", lambda db, f: privileged_for(db).table("workflow_steps").select("*")),
    ), tier="firm"),
)

#: Payroll, which is a download of its own: the most sensitive data the product holds is never in a file somebody took for the books.
PAYROLL: tuple[Section, ...] = (
    Section("payroll_employees.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_employees").select("*", **kw).eq("firm_id", f).eq("client_id", c),), (
        Child("attendance.csv", "employee_id", lambda db, f: privileged_for(db).table("attendance").select("*").eq("firm_id", f)),
        Child("leave_balances.csv", "employee_id", lambda db, f: privileged_for(db).table("leave_balances").select("*").eq("firm_id", f)),
    ), drop=frozenset({"portal_invite_token_hash"}), tier="payroll"),
    Section("payroll_runs.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_runs").select("*", **kw).eq("firm_id", f).eq("client_id", c),), (
        Child("payroll_slips.csv", "run_id", lambda db, f: privileged_for(db).table("payroll_slips").select("*")),
        Child("payroll_run_transitions.csv", "run_id", lambda db, f: privileged_for(db).table("payroll_run_transitions").select("*").eq("firm_id", f)),
    ), tier="payroll"),
    Section("payroll_it_declarations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_it_declarations").select("*", **kw).eq("firm_id", f).eq("client_id", c),), (
        Child("payroll_it_declaration_items.csv", "declaration_id", lambda db, f: privileged_for(db).table("payroll_it_declaration_items").select("*").eq("firm_id", f)),
    ), tier="payroll"),
    Section("payroll_settlements.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_settlements").select("*", **kw).eq("firm_id", f).eq("client_id", c),), (
        Child("payroll_settlement_components.csv", "settlement_id", lambda db, f: privileged_for(db).table("payroll_settlement_components").select("*").eq("firm_id", f)),
    ), tier="payroll"),
    Section("payroll_salary_revisions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_salary_revisions").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_one_time_earnings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_one_time_earnings").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_loans.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_loans").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_loan_recoveries.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_loan_recoveries").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_perquisites.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_perquisites").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_opening_positions.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_opening_positions").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_other_employer_salary.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_other_employer_salary").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_pf_terms.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_pf_terms").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_employer_nps.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_employer_nps").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_voluntary_pf.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_voluntary_pf").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_pay_heads.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_pay_heads").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_pay_head_formulas.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_pay_head_formulas").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_leave_settings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_leave_settings").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_leave_kinds.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_leave_kinds").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_leave_holidays.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_leave_holidays").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_leave_openings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_leave_openings").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_leave_requests.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_leave_requests").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_claim_kinds.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_claim_kinds").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_claims.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_claims").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_flexible_plans.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_flexible_plans").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("payroll_employee_pay_heads.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("payroll_employee_pay_heads").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("bonus_declarations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bonus_declarations").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("bonus_disqualifications.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("bonus_disqualifications").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("statutory_remittances.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("statutory_remittances").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("epfo_ecr_filings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("epfo_ecr_filings").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("employee_tax_certificates.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("employee_tax_certificates").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("salary_structures.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("salary_structures").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("client_payroll_settings.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_payroll_settings").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("client_pt_registrations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_pt_registrations").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("client_lwf_registrations.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_lwf_registrations").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    Section("client_statutory_identity.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("client_statutory_identity").select("*", **kw).eq("firm_id", f).eq("client_id", c),), tier="payroll"),
    # The salary statement's own body names every employee with their PAN and pay, so the books' export leaves it out and this one carries it.
    Section("salary_tds_statements.csv", (
        lambda db, f, c, **kw: privileged_for(db).table("tds_returns").select("*", **kw).eq("firm_id", f).eq("client_id", c).eq("return_type", "24Q"),), tier="payroll"),
)
