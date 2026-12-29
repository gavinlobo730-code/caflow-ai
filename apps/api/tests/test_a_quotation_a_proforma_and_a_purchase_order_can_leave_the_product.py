"""A quotation, a proforma invoice and a purchase order print and are sent by one click (POST-B-204).

The money on the page is the document's own; the page of a quotation or proforma invoice says it is not a tax invoice (CGST Act section 31); the client is the sender and
the practice is named nowhere.
"""
import io
import re

import pytest
from fastapi import HTTPException

from domain.sales import trade_document as trade
from domain.sales.order_cycle import NOT_A_TAX_INVOICE
from routers import purchase_cycle, sales_cycle
from services import email_events_service, email_service
from tests.e2e_harness import FakeDB

FIRM, CLIENT, OTHER_CLIENT = "firm-1", "client-1", "client-2"
USER = {"id": "user-1", "auth_user_id": "auth-1", "firm_id": FIRM, "email": "partner@gupta-ca.test", "role": "Partner", "full_name": "Priya Gupta"}
TODAY = "2026-10-08"


def _read(pdf: bytes) -> str:
    from pypdf import PdfReader
    return re.sub(r"\s+", " ", " ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages))


@pytest.fixture
def held(monkeypatch):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Acme", "legal_name": "Acme Traders Private Limited", "gstin": "27AABCU9603R1ZN", "email": "accounts@acme.test",
                        "address_line1": "12 Mill Road", "city": "Pune", "state": "Maharashtra", "pincode": "411001"})
    db.seed("customers", {"id": "cust-1", "firm_id": FIRM, "client_id": CLIENT, "name": "Bharat Stores (renamed)", "email": "buy@bharat.test", "address": "4 Market Lane"})
    db.seed("vendors", {"id": "vend-1", "firm_id": FIRM, "client_id": CLIENT, "name": "Steel & Sons", "email": "sales@steel.test", "address": "9 Foundry Street"})
    quote = {"firm_id": FIRM, "client_id": CLIENT, "customer_id": "cust-1", "document_date": "2026-10-01", "valid_until": "2026-10-31", "status": "draft", "currency": "INR",
             "customer_name": "Bharat Stores", "customer_gstin": None, "supply_state_code": "27", "is_inter_state": False, "taxable_paise": 9_000_00, "cgst_paise": 810_00,
             "sgst_paise": 810_00, "igst_paise": 0, "cess_paise": 0, "total_paise": 10_620_00}
    db.seed("sales_quotations", {**quote, "id": "q-1", "kind": "quotation", "document_no": "QT/26-27/001"})
    db.seed("sales_quotations", {**quote, "id": "q-2", "kind": "proforma", "document_no": "PI-1"})
    for q in ("q-1", "q-2"):
        db.seed("sales_quotation_lines", {"id": f"{q}-l", "firm_id": FIRM, "client_id": CLIENT, "quotation_id": q, "line_order": 0, "description": "Bolts <M8>", "hsn_sac": "7318",
                                          "quantity": "10.000", "unit": "BOX", "rate_paise": 1_000_00, "gst_rate_percent": 18.0, "discount_paise": 1_000_00,
                                          "taxable_amount_paise": 9_000_00, "cgst_paise": 810_00, "sgst_paise": 810_00, "igst_paise": 0, "line_cess_paise": 0})
    db.seed("purchase_orders", {"id": "po-1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "vend-1", "document_no": "PO-7", "document_date": "2026-10-02", "expected_date": "2026-10-20",
                                "status": "approved", "vendor_name": "Steel & Sons", "vendor_gstin": None, "place_of_supply": "27", "is_inter_state": False, "currency": "INR",
                                "taxable_paise": 5_000_00, "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "cess_paise": 0, "total_paise": 5_000_00})
    db.seed("purchase_order_lines", {"id": "pol-1", "firm_id": FIRM, "client_id": CLIENT, "order_id": "po-1", "line_order": 0, "description": "Steel rod", "hsn_sac": "7214", "quantity": "5.000",
                                     "unit": "KGS", "rate_paise": 1_000_00, "gst_rate_percent": 0, "taxable_amount_paise": 5_000_00, "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0})
    for module in (sales_cycle, purchase_cycle):
        monkeypatch.setattr(module, "_db", lambda: db)
        monkeypatch.setattr(module, "_mock", lambda: False)
        monkeypatch.setattr(module, "assert_client_access", lambda *a, **k: None)
    logged: list = []
    from services import trade_document_service as paper
    monkeypatch.setattr(paper, "ist_today", lambda: __import__("datetime").date.fromisoformat(TODAY))
    monkeypatch.setattr(paper, "log_event", lambda *a, **k: logged.append((a, k)))
    db.logged = logged
    return db


@pytest.fixture
def mail(monkeypatch):
    sent: list = []
    answer = {"value": (True, "msg-9")}

    def go(to, subject, html, attachments, *, sender_name=None, reply_to=None):
        sent.append({"to": to, "subject": subject, "html": html, "attachments": attachments, "sender_name": sender_name, "reply_to": reply_to})
        return answer["value"]
    monkeypatch.setattr(email_service, "send_with_attachments", go)
    return sent, answer


def _send(kind: str, record: str, address=None, client=CLIENT):
    from models.sales_cycle import SendTradeDocumentIn
    route = purchase_cycle.send_order if kind == "order" else sales_cycle.send_quotation
    return route(record, SendTradeDocumentIn(to_email=address), client_id=client, current_user=USER)


# ── the page ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("record, title", [("q-1", "QUOTATION"), ("q-2", "PROFORMA INVOICE")])
def test_a_quotation_prints_its_own_figures_and_says_it_is_not_a_tax_invoice(held, record, title):
    response = sales_cycle.download_quotation_pdf(record, client_id=CLIENT, current_user=USER)
    page = _read(response.body)
    assert title in page and NOT_A_TAX_INVOICE.split(".")[0] in page
    assert "TAX INVOICE (Issued under" not in page and "reverse charge" not in page and "Status:" not in page
    for words in ("Acme Traders Private Limited", "27AABCU9603R1ZN", "Bharat Stores", "4 Market Lane", "Bolts <M8>", "7318", "Valid Until: 31 Oct 2026", "10,620.00"):
        assert words in page, words
    assert "renamed" not in page, "the name is the one the document holds"
    assert "Gross Value 10,000.00" in page and "Less: Discount -1,000.00" in page, "the discount of the lines, a header percentage's share included"
    assert "Not recorded" not in page and "Gupta" not in page


def test_an_approved_order_prints_for_the_supplier(held):
    response = purchase_cycle.download_order_pdf("po-1", client_id=CLIENT, current_user=USER)
    page = _read(response.body)
    for words in ("PURCHASE ORDER", "Purchase Order No: PO-7", "Supplier:", "Steel & Sons", "9 Foundry Street", "Deliver By: 20 Oct 2026", "5,000.00"):
        assert words in page, words
    assert "not a tax invoice" not in page and "Taxable Value" not in page
    assert response.headers["content-disposition"] == 'attachment; filename="purchase-order-PO-7.pdf"'


@pytest.mark.parametrize("kind, row, says", [
    ("purchase_order", {"status": "draft"}, "Approve the order first"), ("purchase_order", {"status": "cancelled"}, "is cancelled"), ("quotation", {"status": "cancelled"}, "is cancelled"),
    ("proforma", {"status": "sent", "currency": "USD"}, "in USD"),
])
def test_what_is_not_given_out(kind, row, says):
    assert says in trade.why_not_printed(kind, row) and says in trade.why_not_sent(kind, row, today=TODAY)


@pytest.mark.parametrize("row, says", [
    ({"status": "declined"}, "declined this quotation"), ({"status": "sent", "valid_until": "2026-10-07"}, "valid until 07 Oct 2026"), ({"status": "draft", "valid_until": "2026-10-07"}, "valid until"),
])
def test_an_offer_that_is_over_prints_and_is_not_sent(row, says):
    assert trade.why_not_printed("quotation", row) is None
    assert says in trade.why_not_sent("quotation", row, today=TODAY)


@pytest.mark.parametrize("row", [{"status": "draft"}, {"status": "sent", "valid_until": TODAY}, {"status": "accepted", "valid_until": "2026-10-07"}, {"status": "converted", "valid_until": "2026-10-07"}])
def test_an_offer_that_stands_or_was_taken_up_is_sent(row):
    assert trade.why_not_sent("quotation", row, today=TODAY) is None


# ── the send ─────────────────────────────────────────────────────────────────

def test_a_quotation_goes_to_the_customer_from_the_client_and_is_recorded(held, mail):
    sent, _ = mail
    answer = _send("quotation", "q-1")["data"]
    assert answer == {"sent": True, "sent_to": "buy@bharat.test", "said": None}
    (letter,) = sent
    assert letter["to"] == "buy@bharat.test" and letter["sender_name"] == "Acme Traders Private Limited" and letter["reply_to"] == "accounts@acme.test"
    assert letter["subject"] == "Quotation QT/26-27/001 from Acme Traders Private Limited"
    assert "₹10,620.00" in letter["html"] and "31 Oct 2026" in letter["html"] and "Gupta" not in letter["html"]
    ((pdf, name),) = letter["attachments"]
    assert name == "quotation-QT-26-27-001.pdf" and "QUOTATION" in _read(pdf)
    (row,) = held.rows("trade_document_deliveries")
    assert (row["status"], row["quotation_id"], row["purchase_order_id"], row["document_no"], row["total_paise"], row["sent_by"], row["provider_message_id"]) == (
        "sent", "q-1", None, "QT/26-27/001", 10_620_00, "user-1", "msg-9")
    assert row["sent_at"]
    assert next(q for q in held.rows("sales_quotations") if q["id"] == "q-1")["status"] == "sent"
    assert held.logged[0][0][1:4] == ("sales_quotation", "q-1", "send") and held.logged[0][1]["actor_id"] == "auth-1"


def test_an_order_goes_to_the_supplier_and_its_status_is_its_own(held, mail):
    sent, _ = mail
    assert _send("order", "po-1", "  other@steel.test ")["data"]["sent_to"] == "other@steel.test"
    assert "Purchase Order <strong>PO-7</strong>" in sent[0]["html"] and "Dear Steel &amp; Sons," in sent[0]["html"]
    assert held.rows("purchase_orders")[0]["status"] == "approved"
    assert held.rows("trade_document_deliveries")[0]["purchase_order_id"] == "po-1"


def test_a_mail_that_fails_is_said_and_the_draft_stays_a_draft(held, mail):
    _, answer = mail
    answer["value"] = (False, None)
    said = _send("quotation", "q-1")["data"]
    assert said["sent"] is False and said["said"] == email_service.GENERIC_SEND_FAILURE_MESSAGE
    assert held.rows("trade_document_deliveries")[0]["status"] == "failed" and not held.rows("trade_document_deliveries")[0].get("sent_at")
    assert next(q for q in held.rows("sales_quotations") if q["id"] == "q-1")["status"] == "draft"


@pytest.mark.parametrize("prepare, address, says", [
    (lambda db: db.rows("sales_quotations")[0].update(valid_until="2026-10-01"), None, "offers nothing today"), (lambda db: None, "not an address", "format is invalid"),
    (lambda db: db.rows("customers")[0].update(email=None), None, "no e-mail address for this customer"),
])
def test_nothing_is_recorded_when_nothing_may_go(held, mail, prepare, address, says):
    prepare(held)
    with pytest.raises(HTTPException) as refused:
        _send("quotation", "q-1", address)
    assert refused.value.status_code == 422 and says in refused.value.detail
    assert mail[0] == [] and held.rows("trade_document_deliveries") == []


@pytest.mark.parametrize("kind, record", [("quotation", "q-1"), ("order", "po-1")])
def test_a_document_of_another_client_is_not_there(held, mail, kind, record):
    with pytest.raises(HTTPException) as missing:
        _send(kind, record, client=OTHER_CLIENT)
    assert missing.value.status_code == 404 and mail[0] == []


def test_the_screen_is_told_the_address_what_stops_it_and_what_has_changed_since(held, mail):
    _send("quotation", "q-1")
    before = sales_cycle.quotation_sends("q-1", client_id=CLIENT, current_user=USER)["data"]
    assert before["send_to"] == "buy@bharat.test" and before["cannot_send"] is None and before["cannot_print"] is None
    assert [(s["sent_to"], s["status"], s["differs_now"]) for s in before["sends"]] == [("buy@bharat.test", "sent", False)]
    held.rows("sales_quotations")[0].update(total_paise=9_000_00)
    assert sales_cycle.quotation_sends("q-1", client_id=CLIENT, current_user=USER)["data"]["sends"][0]["differs_now"] is True
    held.rows("purchase_orders")[0].update(status="draft")
    assert "Approve the order first" in purchase_cycle.order_sends("po-1", client_id=CLIENT, current_user=USER)["data"]["cannot_print"]


@pytest.mark.parametrize("status, offered", [
    ("draft", ["sent", "accepted", "declined", "cancelled"]), ("sent", ["accepted", "declined", "cancelled"]), ("accepted", ["cancelled"]), ("declined", []), ("converted", []), ("cancelled", []),
])
def test_what_may_be_recorded_about_an_offer(held, status, offered):
    held.rows("sales_quotations")[0].update(status=status)
    assert [m["status"] for m in sales_cycle.quotation_sends("q-1", client_id=CLIENT, current_user=USER)["data"]["moves"]] == offered
    assert purchase_cycle.order_sends("po-1", client_id=CLIENT, current_user=USER)["data"]["moves"] == []


def test_a_permanent_bounce_marks_the_send(held, mail, monkeypatch):
    _send("order", "po-1")
    monkeypatch.setattr(email_events_service, "privileged_for", lambda db: held)
    assert email_events_service._mark_deliveries_bounced(held, "msg-9") == 1
    assert held.rows("trade_document_deliveries")[0]["status"] == "bounced"
