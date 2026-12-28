"""An advance in a foreign currency is put against the bill or invoice recorded after it (POST-A-957): the shares, what the screen is told, and who may ask.

What the database makes of it, with the entry, the statements and the reversal, is `test_955_..._pg.py`, where the same service runs over the real functions.
"""
from __future__ import annotations

import datetime

import pytest
from fastapi import HTTPException

from domain.currency.advance_share import shares
from services import foreign_advance_service as service
from tests.e2e_harness import FakeDB

FIRM, CLIENT, VENDOR, CUSTOMER = "F1", "C1", "V1", "K1"


# ── the shares ───────────────────────────────────────────────────────────────

def test_the_last_of_the_foreign_money_takes_the_last_of_the_rupees():
    assert shares(100_00, 3, [1, 1, 1]) == [33_33, 33_34, 33_33] and sum(shares(100_00, 3, [1, 1, 1])) == 100_00
    assert shares(84_000_00, 1_000_00, [1_000_00]) == [84_000_00]
    assert shares(84_000_00, 1_000_00, [250_00, 250_00]) == [21_000_00, 21_000_00]
    assert shares(0, 10, [10]) == [0]


@pytest.mark.parametrize("carried, left, used", [(100, 0, [1]), (100, 10, [11]), (100, 10, [6, 5]), (100, 10, [0]), (-1, 10, [1])])
def test_an_advance_gives_no_more_than_is_left_of_it(carried, left, used):
    with pytest.raises(ValueError):
        shares(carried, left, used)


# ── what is there, and what it would do ──────────────────────────────────────

@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    monkeypatch.setenv("MULTI_CURRENCY_ENABLED", "true")
    monkeypatch.setattr(service, "ist_today", lambda: datetime.date(2026, 6, 30))
    db.seed("firms", {"id": FIRM, "multi_currency_entitled": True})
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "functional_currency": "INR", "multi_currency_enabled": True})
    db.seed("currencies", {"code": "USD", "symbol": "$", "display_name": "US Dollar", "minor_unit": 2, "is_active": True})
    db.seed("purchase_payments", {"id": "P1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "payment_no": "VPMT-1", "payment_date": "2026-04-05",
                                  "txn_currency": "USD", "exchange_rate": 84, "txn_amount": 1_000_00, "amount_paise": 84_000_00, "unallocated_paise": 84_000_00})
    db.seed("purchase_payments", {"id": "P-INR", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "payment_no": "VPMT-2", "payment_date": "2026-04-05",
                                  "txn_currency": "INR", "txn_amount": None, "amount_paise": 100_00, "unallocated_paise": 100_00})
    base = {"firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "txn_currency": "USD", "exchange_rate": 80, "deleted_at": None, "paid_paise": 0, "paid_txn": 0,
            "debited_paise": 0, "credit_note_paise": 0}
    db.seed("purchase_bills", {**base, "id": "B1", "bill_no": "US-1", "bill_date": "2026-04-20", "status": "received", "txn_net_payable": 600_00, "net_payable_paise": 48_000_00})
    db.seed("purchase_bills", {**base, "id": "B2", "bill_no": "US-2", "bill_date": "2026-05-01", "status": "received", "txn_net_payable": 900_00, "net_payable_paise": 72_000_00})
    for no, change in (("paid", {"status": "paid", "paid_txn": 600_00}), ("draft", {"status": "draft"}), ("euros", {"txn_currency": "EUR"}), ("another", {"vendor_id": "V2"})):
        db.seed("purchase_bills", {**base, "id": no, "bill_no": no, "bill_date": "2026-04-20", "status": "received", "txn_net_payable": 600_00, "net_payable_paise": 48_000_00} | change)
    return db


def _payment(db, paid_id="P1"):
    return service.paid_row(db, FIRM, service.SIDES["payment"], paid_id)


def test_the_screen_is_offered_the_open_documents_of_that_party_in_that_currency(world):
    got = service.position(world, FIRM, service.SIDES["payment"], _payment(world))
    assert [d["document_no"] for d in got["documents"]] == ["US-1", "US-2"] and [d["left"] for d in got["documents"]] == [600_00, 900_00]
    assert (got["left"], got["carried_paise"], got["currency"], got["minor_unit"], got["paid_no"]) == (1_000_00, 84_000_00, "USD", 2, "VPMT-1")


def test_the_plan_is_said_in_words_and_a_loss_is_called_one(world):
    side = service.SIDES["payment"]
    said = service.said(side, service.plan(world, FIRM, side, _payment(world), [{"document_id": "B1", "amount": 600_00}, {"document_id": "B2", "amount": 100_00}], "2026-05-10"))
    assert said["difference_paise"] == 700_00 * 80 - 700_00 * 84 and (said["left_after"], said["carried_after_paise"]) == (300_00, 25_200_00)
    assert said["why"] == ("The bills were booked at ₹56,000.00 and this part of the advance is carried at ₹58,800.00. The ₹2,800.00 between them is an exchange loss on 10 May 2026.")
    assert [(ln["document_no"], ln["booked_paise"], ln["advance_paise"]) for ln in said["lines"]] == [("US-1", 48_000_00, 50_400_00), ("US-2", 8_000_00, 8_400_00)]


def test_what_was_applied_already_is_no_longer_left_and_a_voided_part_is(world):
    world.seed("purchase_payment_allocations", {"id": "A1", "purchase_payment_id": "P1", "purchase_bill_id": "B2", "allocated_paise": 1, "allocated_txn": 400_00, "is_voided": False})
    world.seed("purchase_payment_allocations", {"id": "A2", "purchase_payment_id": "P1", "purchase_bill_id": "B2", "allocated_paise": 1, "allocated_txn": 500_00, "is_voided": True})
    assert service.position(world, FIRM, service.SIDES["payment"], _payment(world))["left"] == 600_00


@pytest.mark.parametrize("change, status, words", [
    ({"is_reversed": True}, 409, "has been reversed"), ({"purchase_bill_id": "B1"}, 422, "Nothing is left of this payment"), ({"txn_amount": 0}, 422, "Nothing is left of this payment"),
])
def test_a_payment_with_nothing_to_apply_says_so(world, change, status, words):
    with pytest.raises(HTTPException) as e:
        service.position(world, FIRM, service.SIDES["payment"], _payment(world) | change)
    assert e.value.status_code == status and words in e.value.detail and "Nothing was changed" in e.value.detail


def test_a_rupee_payment_is_sent_to_its_own_row(world):
    with pytest.raises(HTTPException) as e:
        service.position(world, FIRM, service.SIDES["payment"], _payment(world, "P-INR"))
    assert e.value.status_code == 422 and "is in rupees" in e.value.detail


# ── the statement ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind, carried, booked, debit, credit", [
    ("payment", 84_00, 80_00, 0, 4_00), ("payment", 80_00, 84_00, 4_00, 0), ("receipt", 84_00, 80_00, 4_00, 0), ("receipt", 80_00, 84_00, 0, 4_00)])
def test_the_difference_is_an_event_of_the_partys_statement_on_the_day_it_was_applied(world, monkeypatch, kind, carried, booked, debit, credit):
    monkeypatch.setattr(service, "privileged_for", lambda db: db)
    side = service.SIDES[kind]
    if kind == "receipt":
        world.seed("receipts", {"id": "P1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": CUSTOMER, "receipt_no": "RCPT-1", "txn_currency": "USD", "exchange_rate": 84})
    party = VENDOR if kind == "payment" else CUSTOMER
    row = {side.paid_fk: "P1", "allocated_paise": booked, "advance_paise": carried, "applied_on": "2026-05-02", "is_voided": False}
    world.seed(side.allocations, {**row, "id": "A1"})
    world.seed(side.allocations, {**row, "id": "A2", "is_voided": True})
    world.seed(side.allocations, {**row, "id": "A3", "applied_on": None, "advance_paise": None})
    world.seed(side.allocations, {**row, "id": "A4", "advance_paise": booked})

    def asked(start, end):
        return service.statement_events(world, FIRM, CLIENT, side, party, start, end)
    (event,) = asked("2026-05-01", "2026-05-31")
    assert (event["date"], event["debit_paise"], event["credit_paise"], event["txn_amount"], event["txn_currency"]) == ("2026-05-02", debit, credit, 0, "USD")
    assert asked(None, None) == [event] and asked("2026-04-01", "2026-05-01") == [] and asked("2026-05-03", "2026-05-31") == []


# ── who may ask ──────────────────────────────────────────────────────────────

def test_a_payment_of_another_client_answers_as_a_missing_one(world, monkeypatch):
    import core.supabase_client as sc
    import routers.foreign_advances as router
    monkeypatch.setattr(sc, "get_supabase", lambda: world)
    asked = []

    def assert_client_access(user, client_id, detail=None):
        asked.append(client_id)
        raise HTTPException(status_code=404, detail=detail or "Client not found")
    monkeypatch.setattr(router, "assert_client_access", assert_client_access)
    monkeypatch.setattr(router, "_USE_MOCK", False)
    said = []
    for paid_id in ("P1", "nobody's"):
        with pytest.raises(HTTPException) as e:
            router.apply_foreign_advance("payment", paid_id, router.ApplyIn(allocations=[{"document_id": "B1", "amount": 1}]), {"firm_id": FIRM, "role": "Manager", "id": "u"})
        said.append((e.value.status_code, e.value.detail))
    assert said[0] == said[1] == (404, "Payment not found") and asked == [CLIENT]
