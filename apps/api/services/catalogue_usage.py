"""What still uses a catalogue item: every document, movement, count, lot, template, recipe and schedule that names it.

The permanent delete of one item asks this (`routers/service_catalogue`), and so does undoing a Tally import, which asks it of hundreds together
(POST-C-157). So it is asked of a list, a few reads per table and not a few per item. It was in the router until 27-12-2026.

Two reads per document kind (the lines, then their documents' status) and not one embedded join, so it also runs against the in-memory test
database, which joins nothing. The ids were read under the firm by the caller, and every row that counts is the firm's too: a line with no firm of
its own counts only through a document found under the firm.
"""
from __future__ import annotations

from typing import Any, Iterable

from core.db_paging import IN_CHUNK, fetch_all, fetch_all_in
from core.db_provider import privileged_for

#: (what it is called, its lines, the column that names the document, the document). A draft or cancelled document does not count.
USAGE_CHECKS = [
    ("a sales invoice", "client_sales_invoice_lines", "sales_invoice_id", "client_sales_invoices"),
    ("a purchase bill", "purchase_bill_lines", "bill_id", "purchase_bills"),
    ("a credit note", "credit_note_lines", "credit_note_id", "credit_notes"),
    ("a debit note", "debit_note_lines", "debit_note_id", "debit_notes"),
    # Migration 210's two note families carry the service link too (ledger POST-A-312); their status is draft or issued.
    ("a sales debit note", "sales_debit_note_lines", "debit_note_id", "sales_debit_notes"),
    ("a purchase credit note", "purchase_credit_note_lines", "credit_note_id", "purchase_credit_notes"),
    # Migrations 392 and 393: the documents that come BEFORE the tax invoice and the bill carry the link too, ON DELETE SET NULL
    # (ledger POST-A-324), so the delete would not be stopped by the database: it would quietly cut the link from a quotation
    # that was sent, an order being delivered, a challan in transit, a purchase order that was approved or a goods receipt that
    # was recorded. All five families have a draft and a cancelled state, and a document in any other state (closed ones
    # included, as with the paid invoice above) is a record that names the item.
    ("a sales quotation", "sales_quotation_lines", "quotation_id", "sales_quotations"),
    ("a sales order", "sales_order_lines", "order_id", "sales_orders"),
    ("a delivery challan", "delivery_challan_lines", "challan_id", "delivery_challans"),
    ("a purchase order", "purchase_order_lines", "order_id", "purchase_orders"),
    ("a goods receipt", "goods_receipt_lines", "receipt_id", "goods_receipt_notes"),
]

#: The same shape with the one state that does not count. A stock count that was abandoned never posted anything; a template that is archived never
#: bills again. Three of these keys would let a delete through and take the record or the link with it: stock_count_lines CASCADES (migration 387,
#: POST-A-324), recurring_purchase_bill_template_lines is SET NULL (migration 379, POST-A-312); recurring_invoice_template_lines is NOT NULL and
#: would refuse it, so asking first gives the sentence.
_COUNTS = [("a physical stock count", "stock_count_lines", "session_id", "stock_count_sessions", "abandoned")]
_TEMPLATES = [
    ("a recurring invoice template", "recurring_invoice_template_lines", "template_id", "recurring_invoice_templates", "archived"),
    ("a recurring purchase bill template", "recurring_purchase_bill_template_lines", "template_id", "recurring_purchase_bill_templates", "archived"),
]

LEDGER = "your inventory stock ledger (it has recorded stock movements)"


def what_uses_items(db: Any, firm_id: str, item_ids: Iterable[str], *, opening_row_counts: bool = True) -> dict[str, list[str]]:
    """{item id: what uses it, in words}, with every id asked about in it. `opening_row_counts=False` leaves out the item's own opening stock row,
    for a caller that is about to take that row back."""
    ids = sorted({str(i) for i in item_ids if i})
    found: dict[str, list[str]] = {i: [] for i in ids}

    def say(label: str, rows: Iterable[dict], column: str = "service_catalogue_id") -> None:
        for item in sorted({str(r[column]) for r in rows if r.get(column)} & set(found)):
            if label not in found[item]:
                found[item].append(label)

    def lines_of_live(line_table: str, fk: str, parent_table: str, dead: tuple[str, ...]) -> list[dict]:
        lines: list[dict] = []
        for at in range(0, len(ids), IN_CHUNK):
            part = ids[at:at + IN_CHUNK]
            lines += fetch_all(lambda part=part: db.table(line_table).select(f"id, service_catalogue_id, {fk}").in_("service_catalogue_id", part),
                               label=f"catalogue_usage:{line_table}")
        parents = fetch_all_in(lambda: db.table(parent_table).select("id, status").eq("firm_id", firm_id), "id", [ln[fk] for ln in lines if ln.get(fk)],
                               label=f"catalogue_usage:{parent_table}")
        live = {p["id"] for p in parents if p.get("status") not in dead}
        return [ln for ln in lines if ln.get(fk) in live]

    for label, line_table, fk, parent_table in USAGE_CHECKS:
        say(label, lines_of_live(line_table, fk, parent_table, ("draft", "cancelled")))
    # inventory_stock_ledger.service_catalogue_id cascades on delete (migration 188): the movements would go with the item.
    moves = fetch_all_in(lambda: db.table("inventory_stock_ledger").select("id, service_catalogue_id, movement_type").eq("firm_id", firm_id),
                         "service_catalogue_id", ids, label="catalogue_usage:inventory_stock_ledger")
    say(LEDGER, (m for m in moves if opening_row_counts or m.get("movement_type") != "opening"))
    for label, line_table, fk, parent_table, dead in _COUNTS:
        say(label, lines_of_live(line_table, fk, parent_table, (dead,)))
    # A lot can be recorded before any movement, so it is asked for itself; its key cascades too (migration 398). One that was removed is gone.
    say("a stock batch", fetch_all_in(lambda: db.table("inventory_batches").select("id, service_catalogue_id").eq("firm_id", firm_id)
                                      .is_("deleted_at", "null"), "service_catalogue_id", ids, label="catalogue_usage:inventory_batches"))
    for label, line_table, fk, parent_table, dead in _TEMPLATES:
        say(label, lines_of_live(line_table, fk, parent_table, (dead,)))
    # A recipe names its finished item and its components ON DELETE RESTRICT (migration 812, POST-B-217). An ARCHIVED one counts: it stays readable
    # and the restriction holds for it as for a live one. The two tables are the API's alone (migration 812), so they are read with its own client: read
    # as the person, the database refused them, and with them every permanent delete of an item and every undone stock import.
    recipe, own = "a recipe (bill of materials)", privileged_for(db)
    say(recipe, fetch_all_in(lambda: own.table("bills_of_materials").select("id, finished_item_id").eq("firm_id", firm_id), "finished_item_id", ids,
                             label="catalogue_usage:bills_of_materials"), "finished_item_id")
    say(recipe, fetch_all_in(lambda: own.table("bill_of_materials_components").select("id, component_item_id").eq("firm_id", firm_id),
                             "component_item_id", ids, label="catalogue_usage:bill_of_materials_components"), "component_item_id")
    # billing_schedules.service_id is NOT NULL (migration 206); a schedule switched off never bills again.
    say("a billing schedule", fetch_all_in(lambda: db.table("billing_schedules").select("id, service_id").eq("firm_id", firm_id).eq("is_active", True),
                                           "service_id", ids, label="catalogue_usage:billing_schedules"), "service_id")
    return found
