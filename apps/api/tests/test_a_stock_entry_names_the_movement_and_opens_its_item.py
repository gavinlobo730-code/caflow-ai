"""A stock adjustment, a write-down, opening stock and a currency revaluation say what they were posted for (POST-A-981).

The first three were stamped with a word that is not in the product's one list of sources and the fourth with nothing, so the sentence that refuses an edit could only
say "a source document" and a ledger row had nowhere to go. A stock adjustment and a write-down name their MOVEMENT, whose item's ledger the register opens; opening
stock and a revaluation name no row, and the entry is the record.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.inventory as inv
from domain.accounting import journal_source as JS
from models.inventory import NrvWritedownIn, StockAdjustmentIn
from services.inventory_service import post_opening_stock_journal_entry
from services.manual_journal_service import _not_manual_message
from tests import test_the_nrv_review_is_one_sheet_posted_through_the_single_door as stock
from tests import test_the_year_end_fx_revaluation_has_a_door as fx


@pytest.fixture
def db(monkeypatch):
    db = stock._setup(monkeypatch)
    stock._seed_register(db)
    return db


def _stamped(db, word: str) -> dict:
    [entry] = [e for e in db.rows("journal_entries") if e.get("source_type") == word]
    return entry


def _opened(entry: dict, client: str = "CLI") -> dict:
    return inv.find_stock_movement(entry["source_id"], client_id=client, current_user=stock.CALLER)["data"]


def test_an_adjustment_opens_the_ledger_of_the_item_it_moved(db):
    inv.adjust_stock("BOLT", StockAdjustmentIn(client_id="CLI", adjustment_date="2026-05-10", quantity=2, direction="decrease", reason="damage"), stock.CALLER)
    entry = _stamped(db, JS.STOCK_ADJUSTMENT)
    assert _opened(entry) == {"id": entry["source_id"], "service_catalogue_id": "BOLT", "movement_date": "2026-05-10"}
    assert "from a stock adjustment." in _not_manual_message(entry)


def test_a_write_down_opens_it_too(db):
    inv.writedown_stock_to_nrv("BOLT", NrvWritedownIn(client_id="CLI", writedown_date="2026-05-11", nrv_per_unit_paise=90_000), stock.CALLER)
    entry = _stamped(db, JS.STOCK_WRITEDOWN)
    assert _opened(entry)["service_catalogue_id"] == "BOLT"
    assert "from a write-down of stock to its realisable value." in _not_manual_message(entry)


def test_a_movement_of_another_client_and_one_that_is_not_there_say_the_same(db):
    theirs = next(r["id"] for r in db.rows("inventory_stock_ledger") if r["client_id"] == "OTHER")
    said = []
    for asked in (theirs, "00000000-0000-4000-8000-000000000000"):
        with pytest.raises(HTTPException) as refused:
            inv.find_stock_movement(asked, client_id="CLI", current_user=stock.CALLER)
        said.append((refused.value.status_code, refused.value.detail))
    assert said == [(404, "Stock movement not found.")] * 2


def test_the_stock_ledgers_own_rows_keep_their_own_words(db):
    inv.adjust_stock("BOLT", StockAdjustmentIn(client_id="CLI", adjustment_date="2026-05-10", quantity=2, direction="decrease", reason="damage"), stock.CALLER)
    assert [r["source_type"] for r in db.rows("inventory_stock_ledger") if r.get("movement_type") == "adjustment"] == ["adjustment"]


def test_opening_stock_is_its_own_record(db):
    db.seed("chart_of_accounts", {"firm_id": stock.FIRM, "client_id": "CLI", "account_name": "Opening Balance Equity", "is_active": True})
    assert post_opening_stock_journal_entry(db, firm_id=stock.FIRM, client_id="CLI", movement_date="2026-04-01", value_paise=50_000, item_count=2, created_by="u")
    entry = _stamped(db, JS.OPENING_STOCK)
    assert entry.get("source_id") is None and JS.OPENING_STOCK in JS.ENTRY_IS_THE_RECORD
    assert "from an opening stock" in _not_manual_message(entry)


def test_a_currency_revaluation_and_its_taking_back_are_named(monkeypatch):
    fxr, db = fx._exposed(monkeypatch)
    [done] = fxr.run_revaluation(client_id="CLI", payload={"period_end": "2026-03-31", "closing_rates": {"USD": "84.00"}}, current_user=fx.CALLER)["data"]["adjustments"]
    by_id = {e["id"]: e for e in db.rows("journal_entries")}
    assert {by_id[done[k]]["source_type"] for k in ("journal_entry_id", "reversal_entry_id")} == {JS.FX_REVALUATION}
    assert "from a revaluation of foreign currency balances." in _not_manual_message(by_id[done["journal_entry_id"]])
