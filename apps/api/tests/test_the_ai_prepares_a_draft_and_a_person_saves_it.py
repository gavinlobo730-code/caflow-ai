"""
A plain sentence becomes an invoice, a reminder or a task to CHECK, and nothing is saved, sent or posted by it (POST-B-087).

WHAT IS HELD. The model may only point at words of the sentence: a figure, a name or a day nobody typed is dropped. The customer, the item and the overdue invoices are found among the client's own, on the server,
and the AI is sent none of them. The tax is the invoice's own rule, so what the card adds up to is what the invoice route stores. The module holds no write, and what the route makes from the card is a draft.
"""
from __future__ import annotations

import ast
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from core import db_provider
from domain.ai import draft_request
from routers import assistant as assistant_router
from routers import sales_invoices
from services.sales_invoices import invoice_creation
from services import ai_draft_service
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e
from tests.test_a_clients_ai_chat_is_kept_on_the_server_with_the_books import client, groq, store  # noqa: F401  (fixtures: the route, the provider answered here, a chat store of its own)

TODAY = date(2026, 12, 29)
FIRM, CLIENT = "firm-1", "client-1"


# ── what counts as asking ────────────────────────────────────────────────────

@pytest.mark.parametrize("said", ["Invoice Acme 50,000 for March retainer plus GST", "bill Acme Rs 5k", "remind Acme to pay", "Please raise an invoice on Mehta & Sons for 3 hours at 2,000", "Can you create a task for Priya to call the bank",
                                  "Remind me to file GSTR-1 by Friday", "send a reminder to Acme for INV-22"])
def test_a_sentence_that_asks_for_something_is_a_request(said):
    assert draft_request.is_a_request(said)


@pytest.mark.parametrize("said", ["How do I raise an invoice?", "Is invoice 12 paid?", "What is the bill total", "Who has not paid?", "Draft a reply to the notice", "invoice register", "When should I send a reminder?", "hello", ""])
def test_a_question_is_answered_and_not_prepared(said):
    assert not draft_request.is_a_request(said)


# ── the person's words read by rule ──────────────────────────────────────────

@pytest.mark.parametrize("said, paise", [("50,000", 5_000_000), ("Rs 50k", 5_000_000), ("1.5 lakh", 15_000_000), ("₹ 2 crore", 2_000_000_000), ("1,25,000", 12_500_000), ("125,000", 12_500_000), ("499.50", 49_950), ("50,000/-", 5_000_000),
                                         ("12,5000", None), ("12.345", None), ("five", None), ("0", None), ("50-60", None)])
def test_an_amount_is_read_as_amounts_are_written_or_not_at_all(said, paise):
    assert draft_request.read_amount(said) == paise


@pytest.mark.parametrize("said, forward, day", [("yesterday", False, "2026-12-28"), ("by Friday", True, "2027-01-01"), ("5 Jan", True, "2027-01-05"), ("28 Dec", False, "2026-12-28"), ("28 Dec", True, "2027-12-28"), ("in 10 days", True, "2027-01-08"),
                                                ("within two weeks", True, "2027-01-12"), ("end of the month", True, "2026-12-31"), ("28-12-2026", False, "2026-12-28"), ("31 February", True, None), ("soon", True, None)])
def test_a_day_is_the_one_a_person_means_or_unread(said, forward, day):
    assert draft_request.read_day(said, TODAY, forward=forward) == (date.fromisoformat(day) if day else None)


def _reply(kind="invoice", lines=None, **rest) -> str:
    line = {"what": None, "quantity": None, "amount": None, "amount_is": "not_said", "gst": "not_said", "gst_percent": None}
    return json.dumps({"kind": kind, "party": None, "day": None, "due": None, "number": None, "title": None, "who": None, "priority": None, "lines": [{**line, **ln} for ln in lines or []], **rest})


def test_a_word_or_a_figure_nobody_typed_is_dropped():
    typed = "Invoice Acme 50,000 for March retainer"
    asked = draft_request.read_reply(_reply(party="Zenith", number="INV-9", day="tomorrow", lines=[{"what": "April retainer", "amount": "5,000", "quantity": "50"}]), typed, TODAY)
    assert (asked.party, asked.number, asked.day, asked.lines[0].what, asked.lines[0].amount_paise, asked.lines[0].quantity) == ("", "", None, "", None, Decimal(1))
    # "50" stands inside "50,000" and is still not something that was typed.


def test_a_reply_that_is_not_one_is_refused_in_words_and_none_means_a_question():
    for reply in ("I cannot help with that.", "{}", '{"kind": "pay"}', "[1, 2]"):
        with pytest.raises(draft_request.CannotBeRead, match="nothing was prepared"):
            draft_request.read_reply(reply, "invoice Acme 5", TODAY)
    assert draft_request.read_reply(_reply(kind="none"), "invoice Acme 5", TODAY) is None


def test_a_tasks_title_may_be_reworded_but_brings_no_number_of_its_own():
    typed = "remind me to file GSTR-1 for October by Friday"
    assert draft_request.read_reply(_reply("task", title="File GSTR-1 for October", due="Friday"), typed, TODAY).title == "File GSTR-1 for October"
    assert draft_request.read_reply(_reply("task", title="File GSTR-3B for October"), typed, TODAY).title == "File GSTR-1 for October by Friday"


# ── the card ─────────────────────────────────────────────────────────────────

@pytest.fixture
def db(monkeypatch, store):  # noqa: F811
    fake = FakeDB()
    seed_standard_coa(fake, FIRM, CLIENT)
    fake.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Sharma Engineering", "legal_name": "Sharma Engineering Pvt Ltd", "gstin": "27AAAAA0000A1Z4", "state_code": "27", "email": "accounts@sharma.test"})
    for id_, name, state, more in [("c-acme", "Acme Traders Pvt Ltd", "27", {"email": "pay@acme.test"}), ("c-mehta", "Mehta & Sons", "24", {}), ("c-metro1", "Metro Steel", "27", {}), ("c-metro2", "Metro Cements", "27", {}),
                                   ("c-gone", "Acme Old", "27", {"is_active": False})]:
        fake.seed("customers", {"id": id_, "firm_id": FIRM, "client_id": CLIENT, "name": name, "state_code": state, "gstin": None, "email": None, "credit_days": 30, "is_active": True, **more})
    fake.seed("customers", {"id": "c-other", "firm_id": FIRM, "client_id": "client-2", "name": "Zenith of another client", "is_active": True})
    fake.seed("service_catalogue", {"id": "s-ret", "firm_id": FIRM, "client_id": CLIENT, "name": "Monthly retainer", "hsn_sac": "998222", "gst_rate_bps": 1800, "default_rate_paise": 4_000_000, "unit": "NOS", "kind": "service", "is_active": True})
    fake.seed("service_catalogue", {"id": "s-hour", "firm_id": FIRM, "client_id": CLIENT, "name": "Design hours", "hsn_sac": "998391", "gst_rate_bps": 1800, "default_rate_paise": None, "unit": "HRS", "kind": "service", "is_active": True})
    wire_e2e(monkeypatch, fake, [sales_invoices])
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: fake)
    monkeypatch.setattr(db_provider, "service_db_or_503", lambda _d: fake)
    monkeypatch.setattr("core.ist_clock.ist_today", lambda: TODAY)
    monkeypatch.setattr("services.collections_service._today", lambda: TODAY)
    return fake


def _says(text: str):
    return lambda request: httpx.Response(200, json={"choices": [{"message": {"content": text}}], "usage": {"total_tokens": 10}})


def _ask(client, groq, question: str, reply: str) -> dict:  # noqa: F811
    groq.respond = _says(reply)
    r = client.post("/api/assistant", json={"question": question, "client_id": CLIENT})
    assert r.status_code == 200, r.text
    return r.json()["data"]


INVOICE = ("Invoice Acme 50,000 for March retainer plus GST", _reply(party="Acme", lines=[{"what": "March retainer", "amount": "50,000", "gst": "extra"}]))


def test_an_invoice_is_laid_out_with_the_clients_own_customer_item_and_tax(groq, client, db):  # noqa: F811
    data = _ask(client, groq, *INVOICE)
    card = data["draft"]
    assert (card["customer_id"], card["invoice_date"], card["open"], card["notes"]) == ("c-acme", "2026-12-29", [], [])
    (line,) = card["lines"]
    assert (line["service_catalogue_id"], line["description"], line["rate_paise"], line["taxable_paise"], line["tax_paise"]) == ("s-ret", "March retainer", 5_000_000, 5_000_000, 900_000)
    assert (card["totals"]["cgst_paise"], card["totals"]["sgst_paise"], card["totals"]["igst_paise"], card["totals"]["total_paise"]) == (450_000, 450_000, 0, 5_900_000)
    assert "Nothing is saved until you press the button" in data["answer"]
    assert db.table("client_sales_invoices").select("*").execute().data == []


def test_only_the_sentence_goes_to_the_ai(groq, client, db):  # noqa: F811
    _ask(client, groq, *INVOICE)
    (sent,) = groq.sent
    assert [m["role"] for m in sent["messages"]] == ["system", "user"] and sent["messages"][1]["content"] == INVOICE[0]
    assert "Traders" not in json.dumps(sent) and "retainer" not in sent["messages"][0]["content"].lower() and "Metro" not in json.dumps(sent)


def test_what_the_card_adds_up_to_is_what_the_invoice_route_stores_and_it_is_a_draft(groq, client, db):  # noqa: F811
    card = _ask(client, groq, "Invoice Mehta & Sons 3 hours of design at 2,499.99 each plus GST", _reply(party="Mehta & Sons", lines=[{"what": "design", "quantity": "3 hours", "amount": "2,499.99", "amount_is": "each", "gst": "extra"}]))["draft"]
    assert card["totals"]["inter_state"] and card["totals"]["igst_paise"] > 0
    made = invoice_creation._create_invoice_core(invoice_creation.SalesInvoiceIn(**card["save"]).model_dump(), {"id": "u-1", "auth_user_id": "a-1", "firm_id": FIRM, "role": "Partner", "email": "p@f.test"})
    assert made["status"] == "draft"
    assert (made["total_paise"], made["igst_paise"], made["customer_id"]) == (card["totals"]["total_paise"], card["totals"]["igst_paise"], "c-mehta")
    assert db.table("journal_entries").select("*").execute().data == []


def test_a_price_that_has_the_gst_in_it_is_worked_back_by_the_invoice_forms_own_rule(groq, client, db):  # noqa: F811
    card = _ask(client, groq, "Invoice Acme 59,000 including GST for March retainer", _reply(party="Acme", lines=[{"what": "March retainer", "amount": "59,000", "gst": "included"}]))["draft"]
    assert card["lines"][0]["rate_paise"] == 5_000_000 and card["totals"]["total_paise"] == 5_900_000 and card["said"]


def test_what_was_not_said_is_said_and_never_filled_in(groq, client, db):  # noqa: F811
    card = _ask(client, groq, "Invoice Metro for 10 hours of design 2,500", _reply(party="Metro", lines=[{"what": "design", "quantity": "10 hours", "amount": "2,500"}]))["draft"]
    assert card["customer_id"] is None and {c["id"] for c in card["customers"]} == {"c-metro1", "c-metro2"} and card["save"] is None
    # Neither reading of the amount is taken: both are asked, no rate is shown, and the answer given on the card works it out (POST-A-998).
    assert card["open"] == ["Choose the customer.", "Line 1: say whether ₹2,500.00 is before GST or has GST in it.", "Line 1: say whether ₹2,500.00 is the price of one or of all 10."]
    assert (card["lines"][0]["rate_paise"], card["lines"][0]["includes_gst"], card["lines"][0]["for_one"]) == (None, None, None)
    line = {k: card["lines"][0][k] for k in ("service_catalogue_id", "quantity", "amount_paise")}
    answered = client.post("/api/assistant/draft-figures", json={"client_id": CLIENT, "customer_id": "c-metro1", "invoice_date": "2026-12-29", "invoice_no": "A-2",
                                                                "lines": [{**line, "includes_gst": False, "for_one": False}]}).json()["data"]
    assert answered["open"] == [] and answered["lines"][0]["rate_paise"] == 25_000
    # An amount nobody gave is the catalogue's price and says so, or is asked for where the catalogue has none.
    priced = _ask(client, groq, "Invoice Acme for 1 retainer", _reply(party="Acme", lines=[{"what": "retainer", "quantity": "1"}]))["draft"]
    assert priced["lines"][0]["rate_paise"] == 4_000_000 and "price in the catalogue" in priced["said"][0]
    asked = _ask(client, groq, "Invoice Acme for 2 design hours", _reply(party="Acme", lines=[{"what": "design hours", "quantity": "2"}]))["draft"]
    assert asked["open"] == ["Type the amount for line 1."] and asked["save"] is None


def test_the_catalogues_rate_is_charged_and_a_different_one_that_was_typed_is_named(groq, client, db):  # noqa: F811
    card = _ask(client, groq, "Invoice Acme 50,000 for March retainer plus 12% GST", _reply(party="Acme", lines=[{"what": "March retainer", "amount": "50,000", "gst": "extra", "gst_percent": "12%"}]))["draft"]
    assert card["totals"]["cgst_paise"] + card["totals"]["sgst_paise"] == 900_000 and "You said GST of 12%" in card["said"][0]


def test_another_clients_customer_and_an_inactive_one_are_not_found(groq, client, db):  # noqa: F811
    card = _ask(client, groq, "Invoice Zenith 500 for retainer", _reply(party="Zenith", lines=[{"what": "retainer", "amount": "500"}]))["draft"]
    assert card["customers"] == [] and card["customer_id"] is None and any("called anything like" in n for n in card["notes"])
    # A customer or an item of another client sent back by the page is no customer and no item here.
    r = client.post("/api/assistant/draft-figures", json={"client_id": CLIENT, "customer_id": "c-other", "invoice_date": "2026-12-29", "lines": [{"service_catalogue_id": "s-none", "amount_paise": 100}]})
    assert r.status_code == 200 and r.json()["data"]["customer_id"] is None and r.json()["data"]["save"] is None


def test_a_change_on_the_card_is_worked_out_by_the_server_with_no_ai(groq, client, db):  # noqa: F811
    r = client.post("/api/assistant/draft-figures", json={"client_id": CLIENT, "customer_id": "c-mehta", "invoice_date": "2026-12-29", "invoice_no": "A-1", "lines": [{"service_catalogue_id": "s-ret", "amount_paise": 1_000_000, "quantity": "3", "for_one": False, "includes_gst": False}]})
    data = r.json()["data"]
    assert data["save"] is None and "does not divide into 3 equal prices" in data["open"][0]
    r = client.post("/api/assistant/draft-figures", json={"client_id": CLIENT, "customer_id": "c-mehta", "invoice_date": "2026-12-29", "invoice_no": "A-1", "lines": [{"service_catalogue_id": "s-ret", "amount_paise": 1_000_000, "quantity": "4", "for_one": False, "includes_gst": False}]})
    assert r.json()["data"]["lines"][0]["rate_paise"] == 250_000 and r.json()["data"]["totals"]["igst_paise"] == 180_000 and r.json()["data"]["save"]["invoice_no"] == "A-1"
    assert groq.sent == []
    assert client.post("/api/assistant/draft-figures", json={"client_id": CLIENT, "invoice_date": "2026-12-29", "lines": [{"quantity": "1.2345"}]}).status_code == 422


# ── a reminder ───────────────────────────────────────────────────────────────

def _an_invoice(db, id_, number, due, *, owed=100_000, status="issued", customer="c-acme", **more):
    db.seed("client_sales_invoices", {"id": id_, "firm_id": FIRM, "client_id": CLIENT, "customer_id": customer, "invoice_no": number, "invoice_date": "2026-10-01", "due_date": due, "status": status, "total_paise": owed, "paid_paise": 0,
                                      "credited_paise": 0, "debit_note_paise": 0, "outstanding_paise": owed, "deleted_at": None, "reminder_count": 0, **more})


def test_a_reminder_lists_what_is_overdue_with_the_words_that_would_go_and_sends_nothing(groq, client, db, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr("services.email_service.send_payment_reminder_to_customer", lambda **k: sent.append(k) or (True, "id"))
    _an_invoice(db, "i-1", "INV-21", "2026-11-01", reminder_count=1)
    _an_invoice(db, "i-2", "INV-22", "2027-01-31")
    _an_invoice(db, "i-3", "INV-23", "2026-11-01", status="draft")
    card = _ask(client, groq, "remind Acme to pay", _reply("reminder", party="Acme"))["draft"]
    (due,) = card["invoices"]
    assert (due["invoice_no"], due["days_overdue"], due["reminder_number"], card["customer_email"], card["from_name"]) == ("INV-21", 58, 2, "pay@acme.test", "Sharma Engineering Pvt Ltd")
    assert due["subject"] == "Second reminder: Invoice INV-21 is overdue" and due["opening"].startswith("We notice Invoice INV-21 remains unpaid.")
    assert sent == []


def test_a_reminder_that_cannot_go_says_why_and_offers_no_button(groq, client, db):  # noqa: F811
    _an_invoice(db, "i-9", "INV-30", "2026-11-01", customer="c-mehta")
    for question, reply, words in [("remind Acme to pay", _reply("reminder", party="Acme"), "has no overdue invoice"), ("remind Mehta to pay", _reply("reminder", party="Mehta"), "no email address"),
                                   ("remind Metro to pay", _reply("reminder", party="Metro"), "Say which one"), ("remind them to pay", _reply("reminder"), "Say which customer")]:
        data = _ask(client, groq, question, reply)
        assert data["draft"] is None and words in data["answer"]


# ── a task ───────────────────────────────────────────────────────────────────

def test_a_task_is_laid_out_for_the_person_named_who_can_open_the_client(groq, client, db, monkeypatch):  # noqa: F811
    people = [{"id": "u-2", "full_name": "Priya Nair", "role": "Executive"}, {"id": "u-3", "full_name": "Rahul Shah", "role": "Executive"}]
    monkeypatch.setattr(ai_draft_service.user_repo, "find_all", lambda firm_id: people)
    monkeypatch.setattr(ai_draft_service, "member_reaches_client", lambda m, c, f: m["id"] == "u-2")
    save = _ask(client, groq, "Create a task for Priya to call the bank by Friday, urgent", _reply("task", title="Call the bank", who="Priya", due="Friday", priority="urgent"))["draft"]["save"]
    assert save == {"client_id": CLIENT, "title": "Call the bank", "priority": "critical", "due_date": "2027-01-01", "assigned_to": "u-2"}
    card = _ask(client, groq, "Create a task for Rahul to call the bank", _reply("task", title="Call the bank", who="Rahul"))["draft"]
    assert card["save"]["assigned_to"] == "u-1" and "cannot open this client" in card["notes"][0]


# ── who may, and what this may never do ──────────────────────────────────────

def test_somebody_who_may_not_save_it_is_told_so_and_shown_nothing(groq, client, db, monkeypatch):  # noqa: F811
    monkeypatch.setattr("core.permissions.can_user", lambda user, resource, action: action == "read")
    data = _ask(client, groq, *INVOICE)
    assert data["draft"] is None and "Your access does not include this" in data["answer"]


def test_a_question_after_all_is_answered_as_one(groq, client, store):  # noqa: F811
    replies = iter([_reply(kind="none"), "An invoice is raised under Sales."])
    groq.respond = lambda request: _says(next(replies))(request)
    data = client.post("/api/assistant", json={"question": "Prepare me for the invoice audit", "client_id": CLIENT}).json()["data"]
    assert data["answer"] == "An invoice is raised under Sales." and "draft" not in data


def test_the_modules_that_prepare_hold_no_write():
    """No insert, update, upsert, delete, database function or mail call: what is saved is saved by the ordinary route, on a press."""
    for module in (ai_draft_service, draft_request):
        calls = {n.func.attr for n in ast.walk(ast.parse(Path(module.__file__).read_text(encoding="utf-8"))) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        assert not calls & {"insert", "update_row", "upsert", "delete", "rpc", "send_invoice_reminder", "send_payment_reminder_to_customer", "create"}, module.__name__
    source = Path(assistant_router.__file__).read_text(encoding="utf-8")
    assert "_create_invoice" not in source and "remind_invoice" not in source


def test_an_invoice_made_by_its_route_is_a_draft_whatever_the_body_says():
    """The guard the owner asked for: a document a request began has no way to be posted by it. The route's model has no status, and the row it writes says draft."""
    assert "status" not in invoice_creation.SalesInvoiceIn.model_fields
    source = Path(invoice_creation.__file__).read_text(encoding="utf-8")
    core = source[source.index("def _invoices_customer("):source.index("def bulk_create_invoices(")]             # `_create_invoice_core` and its steps
    assert "def _create_invoice_core(" in core
    assert '"status":' in core and all(line.split('"status":')[1].strip().startswith('"draft"') for line in core.splitlines() if '"status":' in line and "select" not in line)
