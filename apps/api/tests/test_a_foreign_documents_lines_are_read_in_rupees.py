"""An invoice or bill billed in a foreign currency keeps its lines in that currency and its totals in rupees, and every reader that calls a line's
figure rupees reads it through one rule (found while building POST-B-115, 26-12-2026).

What was wrong, before it: the GSTR-1's rate rows and Table 12 declared dollars as rupees beside an invoice value in rupees; goods bought in dollars
went into stock at the dollar figure; a foreign bill's expense ledgers were lost, everything going to Purchases; a self-invoice for an imported
service showed its lines in dollars under a total in rupees; and so did the printed invoice, which said nothing of the currency it was billed in.

No live client has a foreign document, so nothing recorded needed repair.
"""
from __future__ import annotations

import io
import pathlib
import re

import pytest

from domain.currency import lines_in_rupees as rule
from models.invoices import InvoiceLineIn, PurchaseBillIn, PurchaseBillLineIn, SalesInvoiceIn
from models.parties import CustomerIn, VendorIn
from tests.e2e_harness import account_balance
from tests.test_multi_currency_phase3 import CALLER, FIRM, _setup
from services.purchase_bills import bill_creation

RATE = "83.5"
HEADER = {"txn_currency": "USD", "txn_taxable": 300_01, "taxable_amount_paise": 25_050_84, "igst_paise": 4_509_15, "cgst_paise": 0, "sgst_paise": 0,
          "cess_paise": 0}


# ── the rule ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_every_head_adds_back_to_the_header_to_the_paisa():
    lines = [{"taxable_amount_paise": a, "igst_paise": t, "rate_paise": a, "quantity": 1, "gst_rate_bps": 1800, "line_total_paise": a + t}
             for a, t in ((100_00, 18_00), (100_01, 18_00), (100_00, 18_00))]
    got = rule.in_rupees(HEADER, lines)
    assert sum(r["taxable_amount_paise"] for r in got) == HEADER["taxable_amount_paise"]
    assert sum(r["igst_paise"] for r in got) == HEADER["igst_paise"]
    assert all(r["line_total_paise"] == r["taxable_amount_paise"] + r["igst_paise"] for r in got)
    assert [r["gst_rate_bps"] for r in got] == [1800] * 3 and [r["quantity"] for r in got] == [1] * 3
    assert "cess_paise" not in got[0], "a column the read did not ask for is not invented"
    assert lines[0]["taxable_amount_paise"] == 100_00, "the rows handed in are left as they were"


def test_a_document_in_rupees_comes_back_as_it_was_given():
    line = {"taxable_amount_paise": 100_00, "igst_paise": 18_00}
    for currency in ("INR", None, ""):
        assert rule.in_rupees({**HEADER, "txn_currency": currency}, [line]) == [line]
        assert rule.amount_in_rupees({"txn_currency": currency}, 100_00) == 100_00


def test_one_amount_is_converted_at_the_headers_own_rate():
    assert rule.amount_in_rupees({"txn_currency": "USD", "txn_taxable": 1_000_00, "taxable_amount_paise": 83_500_00}, 10_00) == 835_00
    # Yen has no smaller unit: 1,000 yen at Rs. 0.55 is Rs. 550.
    assert rule.amount_in_rupees({"txn_currency": "JPY", "txn_taxable": 1_000, "taxable_amount_paise": 550_00}, 100) == 55_00


def test_weights_with_nothing_in_them_take_nothing():
    assert rule.in_proportion(500, [0, 0]) == [0, 0]
    assert rule.in_proportion(100, [1, 1, 1]) == [34, 33, 33]


# ── the readers ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _export(monkeypatch, **extra):
    cu, si, rc, pb, pp, ve, db = _setup(monkeypatch)
    buyer = cu.create_customer(CustomerIn(client_id="CLI", name="US Buyer", state_code="96"), CALLER)["data"]
    invoice = si.create_invoice(SalesInvoiceIn(
        client_id="CLI", customer_id=buyer["id"], invoice_no="EXP-1", invoice_date="2025-06-01", currency="USD", exchange_rate=RATE,
        supply_type="zero_rated", supply_state_code="96",
        lines=[InvoiceLineIn(service_catalogue_id="SVC-1", description="Design", hsn_sac="998311", quantity=1, rate_paise=1_000_00, gst_rate_percent=18.0),
               InvoiceLineIn(service_catalogue_id="SVC-1", description="Support", hsn_sac="998313", quantity=2, rate_paise=250_05, gst_rate_percent=18.0)],
        **extra), CALLER)["data"]
    si.issue_invoice(invoice["id"], CALLER)
    return db, invoice


def test_the_gstr1_declares_an_export_in_rupees_on_every_row(monkeypatch):
    from services import gst_return_service as grs
    db, invoice = _export(monkeypatch)
    payload = grs.gstr1_from_books(db, FIRM, "CLI", "062025", "27ABCDE1234F1Z5")["payload"]
    entry = payload["exp"][0]["inv"][0]
    rupees = invoice["taxable_amount_paise"] / 100
    assert rupees == 125_258.35                      # USD 1,500.10 at 83.5
    assert sum(i["txval"] for i in entry["itms"]) == pytest.approx(rupees)
    assert entry["val"] == pytest.approx(sum(i["txval"] + i["iamt"] for i in entry["itms"]))
    hsn = payload["hsn"]
    rows = hsn.get("data") or hsn.get("hsn_b2b", []) + hsn.get("hsn_b2c", [])
    assert sum(r["txval"] for r in rows) == pytest.approx(rupees)
    assert sum(r["iamt"] for r in rows) == pytest.approx(invoice["igst_paise"] / 100)


def _bill(monkeypatch, *, line: dict, vendor: dict | None = None, **extra):
    cu, si, rc, pb, pp, ve, db = _setup(monkeypatch)
    db.seed("service_catalogue", {"id": "GOOD-1", "firm_id": FIRM, "client_id": "CLI", "name": "Sensor", "kind": "good", "unit": "NOS",
                                  "stock_qty_units": 0, "stock_value_paise": 0, "stock_avg_cost_paise": 0})
    db.seed("chart_of_accounts", {"id": "ACC-SOFT", "firm_id": FIRM, "client_id": "CLI", "account_code": "5099", "account_name": "Software",
                                  "account_type": "expense", "is_active": True})
    seller = ve.create_vendor(VendorIn(**{"client_id": "CLI", "name": "Overseas Inc", "state_code": "96", **(vendor or {})}), CALLER)["data"]
    bill = bill_creation.create_purchase_bill(PurchaseBillIn(
        client_id="CLI", vendor_id=seller["id"], bill_no="B-1", bill_date="2025-06-01", currency="USD", exchange_rate=RATE,
        lines=[PurchaseBillLineIn(description="Line", hsn_sac="998313", quantity=4, rate_paise=250_00, gst_rate_percent=18.0, **line)], **extra),
        CALLER)["data"]
    return pb, db, bill


def test_a_foreign_bills_line_moves_the_ledger_it_names(monkeypatch):
    pb, db, bill = _bill(monkeypatch, line={"service_catalogue_id": "SVC-1", "expense_account_id": "ACC-SOFT"})
    pb.receive_purchase_bill(bill["id"], CALLER)
    assert account_balance(db, "ACC-SOFT") == 83_500_00


def test_goods_bought_in_dollars_go_into_stock_at_their_rupee_cost(monkeypatch):
    pb, db, bill = _bill(monkeypatch, line={"service_catalogue_id": "GOOD-1"})
    pb.receive_purchase_bill(bill["id"], CALLER)
    movement, = db.table("inventory_stock_ledger").select("*").eq("service_catalogue_id", "GOOD-1").execute().data
    assert movement["value_delta_paise"] == 83_500_00


def test_a_self_invoices_lines_come_to_its_total(monkeypatch):
    from services import rcm_document_service as rcm
    pb, db, bill = _bill(monkeypatch, line={"service_catalogue_id": "SVC-1"}, vendor={"gst_registration_status": "unregistered"}, is_reverse_charge=True)
    said = rcm.preview_self_invoice(db, firm_id=FIRM, client_id="CLI", bill_id=bill["id"])["particulars"]
    assert sum(ln["taxable_paise"] for ln in said["lines"]) == said["taxable_paise"] == 83_500_00


def _printed(monkeypatch, db, invoice) -> str:
    import core.supabase_client as sb
    from pypdf import PdfReader

    from services import invoice_pdf_service as pdf
    monkeypatch.setattr(sb, "get_supabase", lambda: db)
    client = db.table("clients").select("*").eq("id", "CLI").execute().data[0]
    client.update(legal_name="Exporter Private Limited")
    out, _name = pdf.get_sales_invoice_pdf(invoice["id"], FIRM)
    return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(out)).pages).split())


def test_the_printed_invoice_says_the_currency_it_is_billed_in_and_adds_up_in_rupees(monkeypatch):
    db, invoice = _export(monkeypatch)
    said = _printed(monkeypatch, db, invoice)
    assert "Billed in USD: 1,770.11 USD is payable. The figures above are in rupees, at Rs. 83.5 to 1 USD." in said
    assert "83,500.00" in said and "41,758.35" in said, "each line's taxable value is in rupees"
    assert "1,000.00" not in said, "no line is left in dollars"


def test_the_printed_invoice_states_the_discount_it_gives(monkeypatch):
    """CGST s.15(3)(a): a discount comes off the value only where it is recorded in the invoice. The page could print one and was never handed it."""
    db, invoice = _export(monkeypatch, discount_percent_bps=1000)
    assert invoice["discount_paise"] == 12_525_84, "the header's discount is in rupees, as its other figures are"
    assert "Less: Discount @ 10%" in _printed(monkeypatch, db, invoice)


# ── nobody reads one without it ─────────────────────────────────────────────────────────────────────────────────────────────

#: A module that reads the MONEY on the lines of a sales invoice, a purchase bill or a note (POST-A-585), and why it may do so in the document's own currency. A module not
#: here that reads it goes through `lines_in_rupees`.
IN_THE_DOCUMENTS_OWN_CURRENCY = {
    "domain/account_recent.py": "reads which ledger a line used, not its amount",
    "routers/credit_notes.py": "the editor shows and saves a line in the note's currency",
    "routers/debit_notes.py": "the editor shows and saves a line in the note's currency",
    "routers/purchase_credit_notes.py": "the editor shows and saves a line in the note's currency",
    "routers/sales_debit_notes.py": "the editor shows and saves a line in the note's currency",
    "services/note_kinds.py": "hands the lines on as they were typed: `note_money` adds them up in their own currency and converts the sums, `note_journal` puts them in rupees",
    "services/purchase_bills/bill_reads.py": "the editor shows and saves a line in the document's currency",
    "services/sales_invoices/invoice_reads.py": "the editor shows and saves a line in the document's currency",
    "services/export_sections.py": "copies each column as stored, the document's currency and rate beside it in the header file",
    "services/draft_integrity_service.py": "adds the lines up in their own currency and converts the sum, which is the check the issue makes",
    "services/draft_document_lines.py": "replaces the lines as they were typed",
    "services/filing_demo/einvoice.py": "counts lines, codes and units; no amount of a line is read",
    "services/income_ledger.py": "shares the header's rupee value by `in_proportion` itself",
    "services/late_interest_service.py": "the interest invoice this product raises itself, always in rupees",
    "services/purchase_cycle_service.py": "compares quantities and prices with an order in the same currency",
    "services/sales_cycle_service.py": "copies an order's or a quotation's line on to the next document in the same currency",
}
_READS = re.compile(r'table\("(?:client_sales_invoice_lines|purchase_bill_lines|credit_note_lines|debit_note_lines|sales_debit_note_lines|purchase_credit_note_lines)"\)\s*\.select\((.*?)\)', re.S)


def _readers() -> dict[str, str]:
    root = pathlib.Path(__file__).resolve().parents[1]
    out = {}
    for folder in ("domain", "services", "routers", "jobs"):
        for path in (root / folder).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if any("*" in m or "_paise" in m for m in _READS.findall(text)):
                out[path.relative_to(root).as_posix()] = text
    return out


def test_every_reader_of_a_lines_money_goes_through_the_rule_or_says_why_not():
    readers = _readers()
    assert len(readers) >= 8, "the scan has stopped seeing the readers"
    bare = {name for name, text in readers.items() if "lines_in_rupees" not in text}
    assert bare <= set(IN_THE_DOCUMENTS_OWN_CURRENCY), sorted(bare - set(IN_THE_DOCUMENTS_OWN_CURRENCY))
