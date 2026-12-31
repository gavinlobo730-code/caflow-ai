"""A finished project becomes an asset with a kind and a method (POST-A-977).

`fixed_assets.asset_category` and `depreciation_method` may not be empty. The screen asked for neither and the service wrote an empty method over the column's own
default, so in production every capitalisation was refused by the database, whatever the CA typed, while the tests' double kept the row. These tests read what is WRITTEN
against the columns the production snapshot says may not be empty.
"""
import pytest

from domain.fixed_assets import schedule_ii
from routers.cwip import CapitaliseIn
from services import cwip_service as svc
from tests import production_types
from tests.e2e_harness import FakeDB

FIRM, CLIENT = "f1", "c1"
REQUIRED = {c for c, spec in production_types._SCHEMA["fixed_assets"].items() if spec.get("nullable") == "NO"}


def _finished(category=None):
    db = FakeDB()
    db.seed("capital_work_in_progress", {"id": "p1", "firm_id": FIRM, "client_id": CLIENT, "project_name": "New factory", "asset_category": category,
                                         "started_on": "2024-04-01", "status": "in_progress"})
    db.seed("cwip_additions", {"id": "a1", "firm_id": FIRM, "client_id": CLIENT, "cwip_id": "p1", "incurred_on": "2025-06-01", "description": "Bill",
                               "amount_paise": 50_00_000, "igst_paise": 0, "cgst_paise": 0, "sgst_paise": 0, "itc_eligible": True})
    return db


def _capitalise(db, **sent):
    asked = CapitaliseIn(client_id=CLIENT, put_to_use_date="2026-01-15", **sent)
    return svc.capitalise(db, firm_id=FIRM, client_id=CLIENT, cwip_id="p1", put_to_use_date=asked.put_to_use_date, asset_category=asked.asset_category,
                          useful_life_years=asked.useful_life_years, depreciation_method=asked.depreciation_method.value, wdv_rate_percent=asked.wdv_rate_percent)


def test_no_column_the_register_needs_is_written_empty():
    assert {"asset_category", "depreciation_method", "purchase_cost_paise"} <= REQUIRED, "the snapshot was not read"
    db = _finished()
    assert _capitalise(db, asset_category="Building")["ok"] is True
    asset = db.rows("fixed_assets")[0]
    assert [c for c in REQUIRED if c in asset and asset[c] is None] == []
    assert (asset["asset_category"], asset["depreciation_method"]) == ("Building", "WDV")
    assert asset["wdv_rate_percent"] == float(schedule_ii.default_class("Building")["wdv_rate_percent"]) and asset["useful_life_years"] == 60


def test_a_project_with_no_kind_is_refused_in_words_and_nothing_is_written():
    db = _finished()
    out = _capitalise(db)
    assert out["ok"] is False and "Choose what kind of asset" in out["refusal"]
    assert db.rows("fixed_assets") == [] and db.rows("capital_work_in_progress")[0]["status"] == "in_progress"


def test_the_kind_recorded_on_the_project_stands_where_none_is_sent():
    db = _finished("Plant & Machinery")
    assert _capitalise(db)["ok"] is True and db.rows("fixed_assets")[0]["asset_category"] == "Plant & Machinery"


@pytest.mark.parametrize("sent, words", [({"asset_category": "Intangibles"}, "a WDV rate"), ({"asset_category": "Intangibles", "depreciation_method": "SL"}, "a useful life")])
def test_a_kind_schedule_ii_gives_no_life_waits_for_the_ca(sent, words):
    db = _finished()
    out = _capitalise(db, **sent)
    assert out["ok"] is False and words in out["refusal"] and db.rows("fixed_assets") == []


def test_what_the_ca_records_is_kept():
    db = _finished()
    assert _capitalise(db, asset_category="Other", depreciation_method="SL", useful_life_years=12)["ok"] is True
    asset = db.rows("fixed_assets")[0]
    assert (asset["depreciation_method"], asset["useful_life_years"], asset["wdv_rate_percent"]) == ("SL", 12, None)
    db = _finished()
    assert _capitalise(db, asset_category="Building", wdv_rate_percent=9.5)["ok"] is True and db.rows("fixed_assets")[0]["wdv_rate_percent"] == 9.5


def test_a_method_the_register_does_not_know_is_refused_at_the_door():
    with pytest.raises(ValueError):
        CapitaliseIn(client_id=CLIENT, put_to_use_date="2026-01-15", asset_category="Building", depreciation_method="reducing")
