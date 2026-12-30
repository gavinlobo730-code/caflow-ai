"""Which of MANY customers or suppliers have something recorded against them (POST-A-942).

A permanent delete of one party counts its records table by table (`routers/customers._customer_dependencies` and the supplier's), because every
key that points at a party is ON DELETE CASCADE and the count is what stands between a delete and the books. Undoing a Tally import deletes
thousands of parties at once and asked nothing, so an invoice raised on an imported customer went with the customer. This asks the same tables for
all of them together: a few reads per table, not one per party.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from core.db_paging import fetch_all_in
from core.db_provider import privileged_for
from services.party_erasure import record_word

# Tables that hold a customer's accounting history. EVERY FK that references
# customers is ON DELETE CASCADE, so a raw hard-delete would silently wipe these
# rows. CGST Act §35/36 (and IT Act §44AA) require books & records to be
# preserved, so we BLOCK a permanent delete at the application layer whenever any
# of these exist and steer the user to deactivation instead.
# (label, table, date column). The DATE is what lets the refusal name a
# statute AND the day the duty lapses instead of only "records exist" — see
# domain/dpdp/retention.py. Each table names its own column because they differ,
# and reading the wrong one silently anchors retention to the wrong year.
#
# recurring_invoice_templates carries None deliberately: a template is a
# SCHEDULE, not an accounting record. Its start_date says when billing begins,
# not when a transaction happened, so using it as a retention anchor would date
# a statutory duty from a diary entry. It still blocks the delete — a live
# template pointing at a deleted customer is a bug — but on referential
# grounds, which is the honest reason for it.
CUSTOMER_TABLES: list[tuple[str, str, str | None]] = [
    ("invoices", "client_sales_invoices", "invoice_date"),
    ("receipts", "receipts", "receipt_date"),
    ("credit_notes", "credit_notes", "credit_note_date"),
    # A CGST §34(3) debit note. Its customer_id is ON DELETE CASCADE like the rest, and it was the one document table that cascades
    # from customers and was not listed here (migration 210 added it long after this list was written), so a customer whose only
    # record was an issued debit note could be hard-deleted and the document would go with it.
    ("debit_notes", "sales_debit_notes", "debit_note_date"),
    ("recurring_templates", "recurring_invoice_templates", None),
    # A memorandum of a cheque the practice holds or has presented, until it is converted to a receipt (POST-A-334). Its customer_id
    # is ON DELETE CASCADE, so a hard delete removed the memorandum of money held without a word. UNDATED on purpose: it blocks on
    # referential grounds and says no statutory clock, because whether a memorandum is a book of account is not something this list
    # decides.
    ("cheques", "post_dated_cheques", None),
    # A voucher of the books the client came from that moved this customer (POST-C-154). DATED: it is an entry of the books.
    ("old_books", "carried_over_voucher_parties", "voucher_date"),
    # A line of a manual journal that names this customer (migration 983). UNDATED: the day is on the entry; the key refuses the delete whatever became of it.
    ("journals", "journal_lines", None),
    # GST this customer deducted or collected (POST-B-102). DATED: it is an entry of the books, and the key refuses the delete.
    ("gst_deducted", "gst_tds_credits", "taken_on"),
    # Credit paid back to this customer (POST-A-969). DATED: it is an entry of the books, and the key refuses the delete.
    ("refunds", "party_refunds", "refund_date"),
]
#: A table no signed-in session may read: counted with the API's own client, for a customer the route has already vouched for.
CUSTOMER_PRIVILEGED = {"carried_over_voucher_parties", "journal_lines", "gst_tds_credits", "party_refunds"}
# Tables with a deleted_at (soft-delete) column — a deleted row is no longer
# a live accounting record and must not block a customer's permanent delete.
CUSTOMER_SOFT_DELETED = {"client_sales_invoices", "credit_notes", "sales_debit_notes"}

# Tables that hold a vendor's accounting history — mirrors
# CUSTOMER_TABLES exactly (same CGST Act §35/36 / IT Act §44AA rationale).
# purchase_bills/purchase_payments are FK ON DELETE CASCADE to vendors; a raw
# hard-delete would silently wipe them. debit_notes/purchase_credit_notes
# carry a vendor_id column with NO enforced FK (added later, never backfilled
# with one) — a hard-delete would leave those rows pointing at a vendor that
# no longer exists instead of cascading, which is worse than data loss, so
# they must be guarded here at the application layer regardless.
# (label, table, date column) — mirrors customers.py. The DATE is what lets the
# refusal name a statute AND the day the duty lapses instead of only "records
# exist"; each table names its own column because they differ, and reading the
# wrong one silently anchors retention to the wrong year.
SUPPLIER_TABLES: list[tuple[str, str, str | None]] = [
    ("bills", "purchase_bills", "bill_date"),
    ("payments", "purchase_payments", "payment_date"),
    ("debit_notes", "debit_notes", "debit_note_date"),
    ("credit_notes", "purchase_credit_notes", "credit_note_date"),
    # A schedule and not an accounting record, so it carries no date (the customer side's recurring template is the same). Its
    # vendor_id is ON DELETE CASCADE, so a hard delete of the vendor would remove the schedule without a word.
    ("recurring_templates", "recurring_purchase_bill_templates", None),
    # A memorandum of a cheque issued, until it is converted to a payment, and a section 197 certificate held on this payee that the
    # withholding reads (services/vendor_tds) (POST-A-334). Both vendor_id columns are ON DELETE CASCADE, so a hard delete removed them
    # without a word. UNDATED on purpose, as the recurring template is: they block on referential grounds and claim no statutory clock.
    ("cheques", "post_dated_cheques", None),
    ("certificates", "tds_lower_deduction_certificates", None),
    # A deduction typed on the TDS screen that names this supplier (POST-A-078, migration 594). Its vendor_id is ON DELETE RESTRICT, so
    # without this line a permanent delete would reach the database's refusal and come back as a general failure. DATED: it is a statutory
    # register row (s.200, the 26Q), kept as the rest of the register is.
    ("tds_register", "tds_deductions", None),
    # What the supplier was credited earlier in the year than the client's books came here (POST-B-139, migration 874): typed by a person,
    # ON DELETE CASCADE, and counted toward the payee's yearly limit. UNDATED: it is a figure about documents kept elsewhere.
    ("earlier_in_the_year", "vendor_tds_carried_in", None),
    # A voucher of the books the client came from that moved this supplier (POST-C-154). DATED: it is an entry of the books.
    ("old_books", "carried_over_voucher_parties", "voucher_date"),
    # A line of a manual journal that names this supplier (migration 983). UNDATED: the day is on the entry; the key refuses the delete whatever became of it.
    ("journals", "journal_lines", None),
    # GST deducted from this supplier (POST-B-102). DATED: it is an entry of the books and a row of the client's GSTR-7, and the key refuses the delete.
    ("gst_deducted", "gst_tds_deductions", "deducted_on"),
    # Credit this supplier paid back (POST-A-969). DATED, and the key refuses the delete.
    ("refunds", "party_refunds", "refund_date"),
]
#: A table no signed-in session may read (migration 874): counted with the API's own client, for a supplier the route has already vouched for.
SUPPLIER_PRIVILEGED = {"vendor_tds_carried_in", "carried_over_voucher_parties", "journal_lines", "gst_tds_deductions", "party_refunds"}
# Tables with a deleted_at (soft-delete) column — a deleted row is no longer
# a live accounting record and must not block a vendor's permanent delete.
SUPPLIER_SOFT_DELETED = {"purchase_bills", "debit_notes", "purchase_credit_notes"}

#: What else can name a party, beyond what blocks one party's permanent delete. Those deletes leave these to the database (it refuses some and
#: empties the party's name on others); undoing an import is thousands of deletes behind one click, so it keeps a party any of them names.
ALSO_NAMES_A_CUSTOMER: list[tuple[str, str, Optional[str]]] = [
    ("quotations", "sales_quotations", None), ("sales_orders", "sales_orders", None), ("delivery_challans", "delivery_challans", None),
    ("advance_vouchers", "advance_vouchers", None),
]
ALSO_NAMES_A_SUPPLIER: list[tuple[str, str, Optional[str]]] = [
    ("purchase_orders", "purchase_orders", None), ("goods_receipts", "goods_receipt_notes", None), ("delivery_challans", "delivery_challans", None),
    ("reverse_charge_documents", "rcm_documents", None), ("bills_of_entry", "bills_of_entry", None), ("fixed_assets", "fixed_assets", None),
    ("work_in_progress", "cwip_additions", None), ("no_deduction_declarations", "no_deduction_declarations", None),
]
#: Of those, the ones no signed-in session may read, so they are counted with the API's own client. (The ones with a deleted row are asked for
#: every row on purpose: a deleted asset or bill of entry still names its supplier, and the register keeps it.)
ALSO_PRIVILEGED = {"advance_vouchers", "no_deduction_declarations"}


#: Lines that hang from a row that names the firm. The parties asked about are the firm's own, which the opening-balance read below asks again.
NAMES_NO_FIRM = {"journal_lines"}


def recorded_against(db: Any, *, party_table: str, party_column: str, firm_id: str, ids: Iterable[str],
                     tables: list[tuple[str, str, Optional[str]]], soft_deleted: set[str], privileged: Iterable[str] = ()) -> dict[str, list[str]]:
    """{party id: what is recorded against it, in words} for the parties that have anything. A table that cannot be read raises: an unknown
    count is a reason to stop, never a party with nothing against it (POST-A-334)."""
    wanted, private = sorted({str(i) for i in ids if i}), set(privileged)
    found: dict[str, list[str]] = {}
    for label, table, _date in tables:
        reader = privileged_for(db) if table in private else db

        def rows(table=table, reader=reader):
            if table in NAMES_NO_FIRM:
                return reader.table("journal_lines").select("id, customer_id, vendor_id")
            q = reader.table(table).select(f"id, {party_column}").eq("firm_id", firm_id)
            return q.is_("deleted_at", "null") if table in soft_deleted else q

        for party in sorted({str(r[party_column]) for r in fetch_all_in(rows, party_column, wanted, label=f"recorded_against:{table}")}):
            found.setdefault(party, []).append(record_word(label))
    balances = fetch_all_in(lambda: db.table(party_table).select("id, opening_balance_paise").eq("firm_id", firm_id), "id", wanted,
                            label=f"recorded_against:{party_table}")
    for row in balances:
        if int(row.get("opening_balance_paise") or 0):
            found.setdefault(str(row["id"]), []).append("an opening balance")
    return found


def imported_parties_with_records(db: Any, firm_id: str, table: str, ids: list[str]) -> dict[str, list[str]]:
    """`recorded_against` for the customers or the suppliers an import made, over every list above for that kind."""
    if table == "customers":
        return recorded_against(db, party_table=table, party_column="customer_id", firm_id=firm_id, ids=ids,
                                tables=CUSTOMER_TABLES + ALSO_NAMES_A_CUSTOMER, soft_deleted=CUSTOMER_SOFT_DELETED,
                                privileged=CUSTOMER_PRIVILEGED | ALSO_PRIVILEGED)
    return recorded_against(db, party_table=table, party_column="vendor_id", firm_id=firm_id, ids=ids,
                            tables=SUPPLIER_TABLES + ALSO_NAMES_A_SUPPLIER, soft_deleted=SUPPLIER_SOFT_DELETED,
                            privileged=SUPPLIER_PRIVILEGED | ALSO_PRIVILEGED)
