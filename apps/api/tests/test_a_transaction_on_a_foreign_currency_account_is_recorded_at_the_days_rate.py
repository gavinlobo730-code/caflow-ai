"""A client's dollar account had no way to record a transaction (POST-A-617).

A statement of it is refused, because a statement line is posted in rupees at the figure printed, and the refusal sent the CA to a manual
journal "which takes a currency and a rate". It takes neither. So bank charges, interest and money brought home from a dollar account could not
be recorded at all. AS 11, paragraph 9: at the rate on the day. Paragraph 13: the difference on settlement is income or expense.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException

from core.ist_clock import ist_today
from domain.accounting import journal_source as JS
from domain.banking import foreign_entry as F
from domain.currency.fx_revaluation_service import fx_revaluation_service
from services import foreign_bank_entry_service as svc
from services.banking_service import assert_bank_account_is_inr
from services.phase2_journal_service import phase2_journal_service as K
from tests.e2e_harness import account_balance, coa_id
from tests.test_multi_currency_phase4 import CALLER, FIRM, _setup


@pytest.fixture()
def db(monkeypatch):
    db = _setup(monkeypatch)[-1]
    monkeypatch.setattr(svc.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    for key, name, kind, sub in (("usd", "HDFC USD (EEFC)", "Asset", "Bank"), ("usd2", "ICICI USD", "Asset", "Bank"), ("eur", "EUR account", "Asset", "Bank"),
                                 ("charges", "Bank Charges", "Expense", "Indirect Expenses"), ("other", "Somebody else's", "Expense", "Indirect Expenses")):
        db.seed("chart_of_accounts", {"id": f"L-{key}", "firm_id": FIRM, "client_id": "CLI" if key != "other" else "OTHER", "account_name": name,
                                      "account_code": f"X-{key}", "account_type": kind, "account_subtype": sub, "is_active": True})
    for key, ccy in (("usd", "USD"), ("usd2", "USD"), ("eur", "EUR")):
        db.seed("bank_accounts", {"id": f"B-{key}", "firm_id": FIRM, "client_id": "CLI", "currency": ccy, "coa_account_id": f"L-{key}",
                                  "bank_name": "HDFC", "is_active": True})
    db.seed("bank_accounts", {"id": "B-inr", "firm_id": FIRM, "client_id": "CLI", "currency": "INR", "coa_account_id": coa_id(db, FIRM, "bank"),
                              "bank_name": "HDFC", "is_active": True})
    return db


def _entry(**kw):
    return {"entry_date": "2025-06-10", "direction": "in", "amount_minor": 100_000, "exchange_rate": Decimal("83"), "counter_account_id": "L-charges",
            "rupees_paise": None, "narration": None, **kw}


def _record(db, account="B-usd", **kw):
    return svc.record(db, FIRM, account, _entry(**kw), actor=CALLER)


def _lines(db, entry_id):
    return [r for r in db.rows("journal_lines") if r["journal_entry_id"] == entry_id]


def test_a_charge_is_booked_at_the_days_rate_and_the_account_keeps_its_dollars(db):
    done = _record(db, direction="out", amount_minor=2_550, narration="Wire charge")
    bank, charge = _lines(db, done["journal_entry_id"])
    assert (bank["account_id"], bank["credit_paise"], bank["txn_currency"], bank["txn_credit"], str(bank["exchange_rate"])) == ("L-usd", 211_650, "USD", 2_550, "83")
    assert (charge["account_id"], charge["debit_paise"], charge["txn_currency"], charge["txn_debit"], str(charge["exchange_rate"])) == ("L-charges", 211_650, "INR", 211_650, "1")
    head = next(e for e in db.rows("journal_entries") if e["id"] == done["journal_entry_id"])
    assert (head["entry_type"], head["source_type"], head["narration"], head.get("source_id")) == ("Payment", JS.FOREIGN_BANK_ENTRY, "Wire charge", None)
    assert done["difference_paise"] == 0


@pytest.mark.parametrize("direction, rupees, difference", [("out", 8_310_000, 10_000), ("out", 8_250_000, -50_000), ("in", 8_320_000, -20_000), ("in", 8_300_000, 0)])
def test_money_moved_to_or_from_a_rupee_account_books_the_rupees_that_moved_and_the_difference(db, direction, rupees, difference):
    """USD 1,000 at 83 is ₹83,000. What the bank gave or took in rupees is its own rate, and the difference is the exchange gain or loss."""
    rupee_bank = coa_id(db, FIRM, "bank")
    done = _record(db, direction=direction, counter_account_id=rupee_bank, rupees_paise=rupees)
    assert done["difference_paise"] == difference
    assert account_balance(db, "L-usd") == (8_300_000 if direction == "in" else -8_300_000)
    assert account_balance(db, rupee_bank) == (-rupees if direction == "in" else rupees)
    assert account_balance(db, coa_id(db, FIRM, "fx_realized")) == -difference, "a gain is a credit"
    assert next(e for e in db.rows("journal_entries") if e["id"] == done["journal_entry_id"])["entry_type"] == "Contra"


def test_money_moved_between_two_dollar_accounts_is_dollars_on_both(db):
    done = _record(db, direction="out", counter_account_id="L-usd2")
    assert [(l["account_id"], l["txn_currency"], l["txn_debit"], l["txn_credit"]) for l in _lines(db, done["journal_entry_id"])] == [
        ("L-usd", "USD", 0, 100_000), ("L-usd2", "USD", 100_000, 0)]


def test_the_revaluation_reads_what_was_recorded_and_a_reversal_takes_the_dollars_back(db):
    """The balance in dollars counts dollar lines. A reversal written in rupees alone left the dollars standing, and the year end retranslated
    money that was no longer there."""
    kept, undone = _record(db), _record(db, amount_minor=40_000)
    assert ("USD", "L-usd", 140_000, 11_620_000) in fx_revaluation_service._open_bank_balances(db, FIRM, "CLI", "2026-03-31")
    K.reverse_entry(db, FIRM, undone["journal_entry_id"], "2025-06-11", created_by="u1")
    assert ("USD", "L-usd", 100_000, 8_300_000) in fx_revaluation_service._open_bank_balances(db, FIRM, "CLI", "2026-03-31")
    assert kept["journal_entry_id"] != undone["journal_entry_id"]


def test_an_entry_in_rupees_is_reversed_as_it_always_was(db):
    entry = K._create_journal(db, firm_id=FIRM, client_id="CLI", entry_date="2025-06-01", reference_no="J1", narration="x", entry_type="Journal",
                              lines=[{"account_id": "L-charges", "debit_paise": 500, "credit_paise": 0},
                                     {"account_id": coa_id(db, FIRM, "bank"), "debit_paise": 0, "credit_paise": 500}])
    back = K.reverse_entry(db, FIRM, entry, "2025-06-02")
    assert {(l["txn_currency"], l["txn_debit"], l["txn_credit"]) for l in _lines(db, back)} == {("INR", 0, 500), ("INR", 500, 0)}


@pytest.mark.parametrize("change, account, says", [
    ({}, "B-inr", "in rupees"),
    ({"counter_account_id": "L-other"}, "B-usd", "not a ledger of this client"),
    ({"counter_account_id": "L-usd"}, "B-usd", "this same account"),
    ({"counter_account_id": "L-eur"}, "B-usd", "two foreign currencies"),
    ({"rupees_paise": 100}, "B-usd", "only where the other side is a rupee"),
    ({"counter_account_id": "INR-BANK"}, "B-usd", "Give the rupees that left"),
    ({"counter_account_id": "AR"}, "B-usd", "Sales, Receipts"),
    ({"counter_account_id": "AP", "direction": "out"}, "B-usd", "Purchases, Payments"),
    ({"exchange_rate": None}, "B-usd", "No exchange rate available"),
    ({"entry_date": "2099-01-01"}, "B-usd", "has not come yet"),
    ({"amount_minor": 1, "exchange_rate": Decimal("0.001")}, "B-usd", "less than one paisa"),
])
def test_what_cannot_be_recorded_here_is_refused_in_words_and_writes_nothing(db, change, account, says):
    change = {k: ({"INR-BANK": coa_id(db, FIRM, "bank"), "AR": coa_id(db, FIRM, "ar"), "AP": coa_id(db, FIRM, "ap")}.get(v, v) if k == "counter_account_id" else v)
              for k, v in change.items()}
    with pytest.raises(HTTPException) as refused:
        _record(db, account, **change)
    assert refused.value.status_code == 422 and says in refused.value.detail, refused.value.detail
    assert not db.rows("journal_entries")


def test_another_firms_account_is_not_found_and_a_client_without_the_feature_is_refused(db):
    with pytest.raises(HTTPException) as missing:
        svc.record(db, "FIRM-X", "B-usd", _entry(), actor=CALLER)
    assert missing.value.status_code == 404
    db.rows("clients")
    next(c for c in db.rows("clients") if c["id"] == "CLI")["multi_currency_enabled"] = False
    with pytest.raises(HTTPException, match="not enabled"):
        _record(db)


@pytest.mark.parametrize("ledger, refused", [
    ({"account_name": "Output IGST", "account_type": "Liability"}, True), ({"account_name": "Taxes held", "account_type": "Asset", "system_account_key": "gst_input_cgst"}, True),
    ({"account_name": "GST consultant's fees", "account_type": "Expense"}, False)])
def test_a_gst_ledger_is_not_the_other_side_of_an_entry_that_reaches_no_return(db, ledger, refused):
    db.rows("chart_of_accounts").append({"id": "L-GST", "firm_id": FIRM, "client_id": None, "is_active": True, "account_subtype": "", "system_account_key": None, **ledger})
    if not refused:
        svc.preview(db, FIRM, "B-usd", _entry(direction="out", counter_account_id="L-GST"))
        return
    with pytest.raises(HTTPException) as e:
        svc.record(db, FIRM, "B-usd", _entry(direction="out", counter_account_id="L-GST"), actor=CALLER)
    assert e.value.status_code == 422 and "is a GST ledger" in e.value.detail and not db.rows("journal_entries")


def test_the_preview_is_what_is_posted_and_says_what_it_does_not_do(db):
    data = _entry(direction="out", counter_account_id=coa_id(db, FIRM, "bank"), rupees_paise=8_310_000)
    shown = svc.preview(db, FIRM, "B-usd", data)
    assert not db.rows("journal_entries")
    done = svc.record(db, FIRM, "B-usd", data, actor=CALLER)
    assert shown["lines"] == done["lines"]
    assert [(l["account_id"], l["debit_paise"], l["credit_paise"]) for l in shown["lines"]] == [
        (l["account_id"], l["debit_paise"], l["credit_paise"]) for l in _lines(db, done["journal_entry_id"])]
    assert any("revaluation" in n for n in shown["notes"]) and any("GSTR-3B" in n for n in shown["notes"])


def test_the_statement_refusal_names_the_way_that_exists(db):
    with pytest.raises(HTTPException) as refused:
        assert_bank_account_is_inr(db, FIRM, "B-usd", client_id="CLI")
    assert "manual journal" not in refused.value.detail and "Record a transaction" in refused.value.detail


@pytest.mark.parametrize("minor, amount, rate, paise", [(2, 100, "83.25", 8_325), (0, 1_000, "0.5551", 55_510), (3, 1_000, "270.5", 27_050)])
def test_the_amount_is_read_in_the_currencys_own_decimals(minor, amount, rate, paise):
    assert F.work_out(direction="in", amount_minor=amount, minor_unit=minor, rate=Decimal(rate), rupees_paise=None).base_paise == paise


def test_today_is_a_day_that_has_come(db):
    assert _record(db, entry_date=ist_today().isoformat())["entry_date"] == ist_today().isoformat()
