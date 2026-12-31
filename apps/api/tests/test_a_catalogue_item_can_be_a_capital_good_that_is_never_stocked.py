"""A catalogue item can be a capital good: bought to keep, never stocked, capitalised from its bill (POST-A-662, migration 816).

Found by the nightly robot CA (POST-A-648) buying a manufacturer's cutting machine: every bill line names a catalogue item, and a
'good' is stock, so the machine could only go into stock. These tests hold:
  * the catalogue takes the third kind, in either spelling, refuses an unknown one naming all three, and refuses a capital good
    an opening stock, a reorder level or a second unit, at the create door and at the edit door;
  * receiving a bill for a capital good puts nothing into stock and posts no receipt journal, while the same bill for a good
    does (so the rule is the kind and nothing else);
  * capitalising a bill whose every line is a stocked good is refused in words, and a bill for a capital good is not;
  * the database's check takes the new word (read from the migration, so it cannot drift from the model).
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.inventory.capital_goods import CAPITAL_GOOD, is_capital_good
from services.inventory_service import apply_purchase_to_inventory
from models.service_catalogue import ServiceCatalogueIn
from routers.fixed_assets import _refuse_a_bill_that_went_into_stock
from tests.e2e_harness import FakeDB

API = Path(__file__).resolve().parents[1]
FIRM, CLIENT = "firm-cap", "client-cap"


@pytest.mark.parametrize("word", ["capital_good", "Capital goods", " capital good "])
def test_the_catalogue_takes_a_capital_good_in_either_spelling(word):
    item = ServiceCatalogueIn(client_id=CLIENT, name="CNC plasma cutting machine", kind=word, hsn_sac="8456", unit="NOS")
    assert item.kind == CAPITAL_GOOD and is_capital_good(word)


def test_an_unknown_kind_is_refused_naming_the_three():
    with pytest.raises(ValidationError) as e:
        ServiceCatalogueIn(client_id=CLIENT, name="Machine", kind="asset")
    assert "'good'" in str(e.value) and "'service'" in str(e.value) and "'capital_good'" in str(e.value)


@pytest.mark.parametrize("field, value, words", [
    ("opening_qty_units", 1, "opening stock"),
    ("opening_cost_paise", 100, "opening cost"),
    ("reorder_level_units", 2, "reorder level"),
])
def test_a_capital_good_has_no_stock_to_open_or_reorder(field, value, words):
    with pytest.raises(ValidationError) as e:
        ServiceCatalogueIn(client_id=CLIENT, name="Machine", kind="capital_good", unit="NOS", **{field: value})
    assert words in str(e.value) and "never stocked" in str(e.value)
    # The same figure on a stocked good is still taken.
    ServiceCatalogueIn(client_id=CLIENT, name="Steel", kind="good", unit="KGS", **{field: value})


def test_the_edit_door_refuses_the_same_on_a_capital_good():
    from routers.service_catalogue import _refuse_stock_on_a_capital_good as refuse
    for key, words in (("opening_qty_units", "opening stock"), ("opening_cost_paise", "opening cost"),
                       ("reorder_level_units", "reorder level"), ("alternate_unit", "second unit")):
        with pytest.raises(HTTPException) as e:
            refuse({"kind": "capital_good"}, {key: 1 if key != "alternate_unit" else "SET"})
        assert e.value.status_code == 422 and words in e.value.detail
    refuse({"kind": "good"}, {"opening_qty_units": 5})
    refuse({"kind": "capital_good"}, {"name": "Cutter"})
    src = (API / "routers/service_catalogue.py").read_text(encoding="utf-8")
    assert "_refuse_stock_on_a_capital_good(owned_row, patch)" in src, "the edit door no longer asks"


def _seed(db, kind):
    item = str(uuid.uuid4())
    db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "system_account_key": "inventory",
                                  "account_name": "Inventory", "is_active": True})
    db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "system_account_key": None,
                                  "account_name": "Purchases", "is_active": True})
    db.seed("service_catalogue", {"id": item, "firm_id": FIRM, "client_id": CLIENT, "name": f"Item {kind}", "kind": kind,
                                  "stock_qty_units": "0", "avg_cost_paise": 0})
    bill_id = str(uuid.uuid4())
    db.seed("purchase_bill_lines", {"bill_id": bill_id, "description": "Machine", "quantity": "1",
                                    "taxable_amount_paise": 9_50_000_00, "expense_account_id": None,
                                    "service_catalogue_id": item, "itc_eligible": True,
                                    "cgst_paise": 85_500_00, "sgst_paise": 85_500_00, "igst_paise": 0, "cess_paise": 0})
    return bill_id


@pytest.mark.parametrize("kind, stocked", [("capital_good", False), ("good", True)])
def test_receiving_a_capital_goods_bill_puts_nothing_into_stock(kind, stocked):
    db = FakeDB()
    bill_id = _seed(db, kind)
    apply_purchase_to_inventory(db, firm_id=FIRM, client_id=CLIENT,
                                bill={"id": bill_id, "bill_no": "MT/CAP/251006", "bill_date": "2025-10-06",
                                      "client_id": CLIENT})
    assert bool(db.rows("inventory_stock_ledger")) is stocked
    assert bool(db.rows("journal_entries")) is stocked, "a capital good's bill posted a stock receipt journal"


def test_capitalising_a_bill_that_went_wholly_into_stock_is_refused_and_a_capital_goods_bill_is_not():
    db = FakeDB()
    stocked = _seed(db, "good")
    with pytest.raises(HTTPException) as e:
        _refuse_a_bill_that_went_into_stock(db, FIRM, stocked)
    assert e.value.status_code == 422 and "count them twice" in e.value.detail and "capital good" in e.value.detail
    _refuse_a_bill_that_went_into_stock(db, FIRM, _seed(db, "capital_good"))


def test_the_databases_check_takes_the_three_words_the_model_takes():
    sql = (API / "migrations/816_a_catalogue_item_can_be_a_capital_good_that_is_never_stocked.sql").read_text(encoding="utf-8")
    words = set(re.findall(r"'(\w+)'", re.search(r"CHECK \(kind IN \(([^)]*)\)\)", sql).group(1)))
    assert words == {"good", "service", CAPITAL_GOOD}
    for word in words:
        ServiceCatalogueIn(client_id=CLIENT, name="x", kind=word)
