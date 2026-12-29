"""A client's sales invoice carries the client's own logo, bank account, UPI ID, colour and footer, and its mail the client's own words (POST-B-207).

And the practice's own invoices, which are sales invoices of its internal client, carry the practice's: until 29-12-2026 they printed with none of what Settings said they
carried, because only the earlier fee engine's page had been given it.
"""
import io
import re

import pytest
from fastapi import HTTPException

import core.supabase_client as sc
from domain.branding import client_invoice as rule
from models.client_invoice_look import ClientInvoiceLookIn
from routers import client_invoice_look as route
from services import client_invoice_look_service as looks
from services import invoice_pdf_service as pdf
from tests.e2e_harness import FakeDB

FIRM, CLIENT, OTHER, PRACTICE = "firm-1", "client-1", "client-2", "client-own"
USER = {"id": "user-1", "auth_user_id": "auth-1", "firm_id": FIRM, "email": "partner@gupta-ca.test", "role": "Partner"}
SAID = {"tagline": "Bolts since 1994", "accent_colour": "#1F4E79", "bank_account_id": "acc-1", "upi_id": "acmetraders@okhdfcbank", "footer_text": "Goods once sold are not taken back.",
        "mail_opening": "Dear {{customer_name}},\nInvoice {{invoice_number}} for {{invoice_amount}} is here. Thank you <3"}


def _read(body: bytes) -> str:
    from pypdf import PdfReader
    return re.sub(r"\s+", " ", " ".join(p.extract_text() for p in PdfReader(io.BytesIO(body)).pages))


def _png() -> bytes:
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (60, 30), (31, 78, 121)).save(out, "PNG")
    return out.getvalue()


class _Folder:
    kept: dict = {}

    def upload(self, path, content, content_type, *, upsert=False):
        self.kept[path] = content

    def download(self, path):
        return self.kept[path]

    def remove(self, paths):
        for p in paths:
            self.kept.pop(p)


@pytest.fixture
def books(monkeypatch):
    db = FakeDB()
    for cid, name, own in ((CLIENT, "Acme Traders Private Limited", False), (OTHER, "Beta Limited", False), (PRACTICE, "Gupta & Associates", True)):
        db.seed("clients", {"id": cid, "firm_id": FIRM, "client_name": name, "legal_name": name, "gstin": "27AABCU9603R1ZN", "address_line1": "12 Mill Road", "is_internal": own})
        db.seed("customers", {"id": f"cust-{cid}", "firm_id": FIRM, "client_id": cid, "name": "Bharat Stores"})
        db.seed("client_sales_invoices", {
            "id": f"inv-{cid}", "firm_id": FIRM, "client_id": cid, "customer_id": f"cust-{cid}", "customers": {"name": "Bharat Stores"}, "invoice_no": "INV-1", "invoice_date": "2026-06-01",
            "status": "issued", "taxable_amount_paise": 10_000_00, "cgst_paise": 900_00, "sgst_paise": 900_00, "igst_paise": 0, "total_paise": 11_800_00, "supply_state_code": "27", "currency": "INR"})
    db.seed("bank_accounts", {"id": "acc-1", "firm_id": FIRM, "client_id": CLIENT, "bank_name": "HDFC Bank", "account_no": "50200012345678", "ifsc": "HDFC0001234", "is_active": True})
    db.seed("bank_accounts", {"id": "acc-9", "firm_id": FIRM, "client_id": OTHER, "bank_name": "Axis Bank", "account_no": "99900099990000", "ifsc": "UTIB0000001", "is_active": True})
    monkeypatch.setattr(sc, "get_supabase", lambda: db)
    monkeypatch.setattr(looks, "privileged_for", lambda _db: db)
    monkeypatch.setattr(looks, "storage_folder", lambda *a: _Folder())
    monkeypatch.setattr(_Folder, "kept", {})
    db.logged = []
    monkeypatch.setattr(looks, "log_event", lambda *a, **k: db.logged.append((a, k)))
    monkeypatch.setattr(pdf, "_load_branding", lambda firm_id: {"bank_name": "ICICI Bank", "account_number": "777788889999", "tagline": "The practice's own line"})
    monkeypatch.setattr(route, "_db", lambda: db)
    monkeypatch.setattr(route, "_mock", lambda: False)
    monkeypatch.setattr(route, "assert_client_access", lambda *a, **k: None)
    return db


def _save(client=CLIENT, **over):
    return route.save_invoice_look(ClientInvoiceLookIn(**{**SAID, **over}), client_id=client, current_user=USER)["data"]


def _page(client):
    return _read(pdf.get_sales_invoice_pdf(f"inv-{client}", FIRM)[0])


# ── whose look is on the page ───────────────────────────────────────────────

def test_a_client_that_keeps_nothing_prints_as_before(books):
    page = _page(CLIENT)
    assert "TAX INVOICE" in page and "Payment Details" not in page and "The practice's own line" not in page and "ICICI" not in page


def test_a_clients_invoice_asks_for_payment_into_the_clients_account(books):
    _save()
    page = _page(CLIENT)
    for words in ("Bolts since 1994", "Payment Details", "Account Name: Acme Traders Private Limited", "Bank: HDFC Bank", "A/c No: 50200012345678", "IFSC: HDFC0001234",
                  "UPI: acmetraders@okhdfcbank", "Goods once sold are not taken back.", "TAX INVOICE", "Place of Supply"):
        assert words in page, words
    assert "ICICI" not in page and "The practice's own line" not in page
    assert "Payment Details" not in _page(OTHER), "another client's invoice took this one's look"


def test_the_practices_own_invoice_carries_what_settings_says_it_does(books):
    page = _page(PRACTICE)
    assert "The practice's own line" in page and "Bank: ICICI Bank" in page and "A/c No: 777788889999" in page


def test_the_logo_is_the_clients_own_file_and_a_new_one_takes_its_place(books):
    from core.uploads import accept_upload

    class _File:
        def __init__(self, name, body):
            self.filename, self.file = name, io.BytesIO(body)
    before = pdf.get_sales_invoice_pdf(f"inv-{CLIENT}", FIRM)[0]
    looks.keep_logo(books, USER, CLIENT, accept_upload(_File("logo.png", _png()), allowed=looks.LOGO_TYPES))
    (first,) = _Folder.kept
    assert first.startswith(f"{FIRM}/{CLIENT}/invoice-logo/") and first.endswith("logo.png")
    after = pdf.get_sales_invoice_pdf(f"inv-{CLIENT}", FIRM)[0]
    assert b"/Subtype /Image" in after and b"/Subtype /Image" not in before
    looks.keep_logo(books, USER, CLIENT, accept_upload(_File("new.png", _png()), allowed=looks.LOGO_TYPES))
    (second,) = _Folder.kept
    assert second != first
    assert looks.keep_logo(books, USER, CLIENT, None)["has_logo"] is False and _Folder.kept == {}
    with pytest.raises(HTTPException):
        accept_upload(_File("logo.svg", b"<svg/>"), allowed=looks.LOGO_TYPES)


def test_a_logo_or_a_look_that_cannot_be_read_does_not_cost_the_invoice(books, monkeypatch):
    _save()
    books.rows("client_invoice_looks")[0]["logo_path"] = f"{FIRM}/{CLIENT}/invoice-logo/gone.png"
    assert "Bank: HDFC Bank" in _page(CLIENT)
    monkeypatch.setattr(looks, "held_look", lambda *a: (_ for _ in ()).throw(RuntimeError("the database is away")))
    assert "TAX INVOICE" in _page(CLIENT)


# ── what may be kept ────────────────────────────────────────────────────────

def test_an_account_of_another_client_is_refused_and_a_stored_one_prints_nothing(books):
    with pytest.raises(HTTPException) as refused:
        _save(bank_account_id="acc-9")
    assert refused.value.status_code == 422 and "own bank accounts" in refused.value.detail and books.rows("client_invoice_looks") == []
    _save()
    books.rows("client_invoice_looks")[0]["bank_account_id"] = "acc-9"
    assert "Axis" not in _page(CLIENT) and "UPI: acmetraders@okhdfcbank" in _page(CLIENT)


def test_an_account_switched_off_on_banking_is_said_and_not_printed(books):
    assert _save()["account_switched_off"] is False
    next(a for a in books.rows("bank_accounts") if a["id"] == "acc-1")["is_active"] = False
    said = route.read_invoice_look(client_id=CLIENT, current_user=USER)["data"]
    assert said["account_switched_off"] is True and said["accounts"] == [] and "HDFC" not in _page(CLIENT)


@pytest.mark.parametrize("over, says", [
    ({"accent_colour": "blue"}, "Choose the colour again"), ({"upi_id": "not a upi id"}, "A UPI ID is"), ({"mail_opening": "Dear {{client_name}}"}, "{{client_name}} is not a field"),
    ({"footer_text": "x" * 401}, "400 characters"), ({"mail_opening": "x" * 2001}, "2,000 characters"),
])
def test_what_is_typed_wrong_is_said_and_nothing_is_kept(books, over, says):
    with pytest.raises(HTTPException) as refused:
        _save(**over)
    assert refused.value.status_code == 422 and says in refused.value.detail and books.rows("client_invoice_looks") == []


def test_a_blank_box_takes_it_away_and_each_change_is_logged_with_what_it_was(books):
    _save()
    said = _save(tagline="  ", bank_account_id=None, upi_id="")
    assert said["look"]["tagline"] is None and said["look"]["bank_account_id"] is None and said["look"]["footer_text"]
    assert "Payment Details" not in _page(CLIENT)
    (args, kw) = books.logged[-1]
    assert args[1:4] == ("client_invoice_look", CLIENT, "update") and kw["old_data"]["bank_account_id"] == "acc-1" and kw["new_data"]["bank_account_id"] is None
    assert len(books.rows("client_invoice_looks")) == 1


def test_the_practices_own_books_are_sent_to_settings(books):
    with pytest.raises(HTTPException) as refused:
        _save(client=PRACTICE)
    assert refused.value.detail == looks.THE_PRACTICE
    assert route.read_invoice_look(client_id=PRACTICE, current_user=USER)["data"]["practice"] == looks.THE_PRACTICE


def test_an_account_is_shown_by_its_last_four_digits(books):
    assert route.read_invoice_look(client_id=CLIENT, current_user=USER)["data"]["accounts"] == [{"id": "acc-1", "label": "HDFC Bank, account ending 5678", "has_ifsc": True}]


def test_only_a_partner_says_whom_the_customer_pays():
    from core.permissions import PERMISSIONS, Role
    assert set(PERMISSIONS["branding"]["write"]) == {Role.PARTNER}
    source = open(route.__file__, encoding="utf-8").read()
    assert source.count('rbac("branding", "write")') == 3 and source.count('rbac("invoice", "read")') == 2


def test_the_sample_wears_the_look_and_says_it_is_no_invoice(books):
    _save()
    page = _read(route.sample_invoice(client_id=CLIENT, current_user=USER).body)
    assert "SAMPLE" in page and "This is not an invoice." in page and "TAX INVOICE" not in page and "Bank: HDFC Bank" in page and "Bolts since 1994" in page


# ── the mail ────────────────────────────────────────────────────────────────

def test_the_mail_opens_with_the_clients_own_words_and_a_gap_gives_way_to_the_usual_ones(books, monkeypatch):
    from services import email_service
    sent = []
    monkeypatch.setattr(email_service, "send_with_attachments", lambda to, subject, html, files, **kw: sent.append(html) or (True, "m-1"))
    _save()
    values = {"customer_name": "Bharat Stores", "business_name": "Acme", "invoice_number": "INV-1", "invoice_amount": "₹11,800.00", "due_date": None}
    letter = dict(to="b@b.test", customer_name="Bharat Stores", firm_name="Acme", invoice_no="INV-1", invoice_date="2026-06-01", due_date=None, total_paise=11_800_00, pdf_bytes=b"x", pdf_filename="i.pdf")
    email_service.send_invoice_to_customer(**letter, opening=looks.wording_of(books, FIRM, CLIENT, values))
    assert "Dear Bharat Stores,<br/>Invoice INV-1 for ₹11,800.00 is here. Thank you &lt;3" in sent[0] and "Please find attached" not in sent[0]
    assert "₹11,800.00" in sent[0].split("<table")[1] and "Acme" in sent[0].split("Regards")[1]
    _save(mail_opening="Pay by {{due_date}}.")
    assert looks.wording_of(books, FIRM, CLIENT, values) is None
    email_service.send_invoice_to_customer(**letter, opening=None)
    assert "Please find attached Invoice" in sent[1]


def test_every_field_the_screen_offers_is_one_the_send_fills():
    from routers import sales_invoices
    source = open(sales_invoices.__file__, encoding="utf-8").read()
    call = source[source.index("opening = wording_of("):source.index("success, provider_id = send_invoice_to_customer(")]
    assert {name for name in rule.MAIL_FIELDS if f'"{name}":' in call} == set(rule.MAIL_FIELDS)
