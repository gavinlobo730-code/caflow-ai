"""An asset's Income-tax block is one of the blocks there are, under one spelling (POST-B-220).

IT Act 1961 s.2(11): a block is a class of assets at one prescribed percentage. The list is read from the return's own rows (Schedule DPM and
DOA) and held here to the rates Appendix I prints, from the stored Rules. `fixed_assets.it_block_key` and `income_tax_asset_blocks.block_key` are
matched to each other as text, so an asset typed "P&M 15%" against a block "Plant & Machinery 15%" used to fall out of the working.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.fixed_assets as fa
import routers.income_tax as it
from models import income_tax_requests
from tests import seams
from domain.income_tax import appendix_i, block_names
from models.accounting import FixedAssetIn, FixedAssetUpdateIn
from services import income_tax_block_names as svc
from tests.test_opening_register_import import CALLER, FIRM, R, _import, _setup

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
TEN = {"PlantMachinery": {15, 30, 40, 45}, "Building": {5, 10, 40}, "FurnitureFittings": {10}, "IntangibleAssets": {25}, "Ships": {20}}


# ── the list ─────────────────────────────────────────────────────────────────

def test_the_blocks_are_the_ten_the_return_has_and_land():
    got: dict = {}
    for b in block_names.blocks():
        got.setdefault(b.nature, set()).add(b.rate_percent)
    assert got == {**TEN, "Land": {None}} and len(block_names.blocks()) == 11
    assert [b.key for b in block_names.blocks()][:1] == ["Plant and machinery 15%"]


def _appendix_rates() -> dict:
    """Every percentage printed against a head of the New Appendix I, from the stored text: the last number of a line of column 2."""
    text = "\n".join((SOURCES / f"income-tax-rules-1962-part-{n}.txt").read_text(encoding="utf-8") for n in (6, 7))
    text = text[text.index("TABLE OF RATES AT WHICH DEPRECIATION IS ADMISSIBLE"):]
    heads = [("Building", r"^I\.\s+Building"), ("FurnitureFittings", r"^II\.\s+Furniture"), ("PlantMachinery", r"^III\.\s+Machinery and Plant"),
             ("Ships", r"^\s*IV\.\s+S(?:hips|HIPS)"), ("IntangibleAssets", r"INTANGIBLE ASSETS"), ("end", r"^\s*Notes")]
    at = [(name, re.search(pattern, text, re.M)) for name, pattern in heads]
    assert all(m for _n, m in at), [n for n, m in at if not m]
    out = {}
    for (name, m), (_next, n) in zip(at, at[1:], strict=False):
        out[name] = {int(x) for x in re.findall(r"\s{8,}\[?(\d{1,2})\]?\s*$", text[m.start():n.start()], re.M) if int(x) >= 5 and int(x) % 5 == 0}
    return out


def test_every_rate_on_the_list_is_one_appendix_i_prints_against_that_class():
    printed = _appendix_rates()
    for nature, rates in TEN.items():
        assert rates <= printed[nature], f"{nature}: the list has {rates}, the stored table prints {printed[nature]}"


def test_every_item_offered_names_the_block_of_its_own_rate():
    by_row = {b.itr_schedule_row: b for b in block_names.blocks()}
    for item in appendix_i.APPENDIX_I_BLOCKS:
        assert by_row[item["itr_schedule_row"]].rate_percent == item["rate_percent"], item["item"]
    forty = {i["block"] for i in appendix_i.APPENDIX_I_BLOCKS if i["itr_schedule_row"] == "PlantMachinery.Rate40"}
    assert any("Computers" in b for b in forty) and any("Books" in b for b in forty), "one class at one rate is one block"


# ── a typed name ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("typed,key", [
    ("Plant & Machinery 15%", "Plant and machinery 15%"), ("P&M @ 15%", "Plant and machinery 15%"),
    ("Machinery and plant (general), 15%", "Plant and machinery 15%"), ("computers 40 %", "Plant and machinery 40%"),
    ("Motor cars 30 per cent", "Plant and machinery 30%"), ("Buildings-10%", "Building 10%"), ("Furniture (10%)", "Furniture and fittings 10%"),
    ("Intangibles 25.0%", "Intangible assets 25%"), ("Ships 20%", "Ships 20%"), ("land", "Land"),
])
def test_a_name_and_a_rate_give_the_blocks_one_spelling(typed, key):
    assert block_names.settle(typed) == (key, None)


@pytest.mark.parametrize("typed", ["PM15", "Plant and machinery", "Plant and machinery 60%", "Goodwill 25%", "Furniture 15%", "15%", "Land 10%"])
def test_what_is_not_a_block_is_refused_with_the_list(typed):
    key, why = block_names.settle(typed)
    assert key is None and "is not an Income-tax block" in why and "Building 5%" in why and "Ships 20%" in why


def test_a_blank_asks_for_nothing():
    assert block_names.settle("  ") == (None, None) and block_names.settle(None) == (None, None)


def test_the_clients_own_name_for_a_block_wins_so_one_block_is_not_two():
    held = ["Plant & Machinery 15%", "Office kit"]
    assert block_names.settle("machinery and plant 15%", held) == ("Plant & Machinery 15%", None)
    assert block_names.settle("PLANT & machinery 15%", held) == ("Plant & Machinery 15%", None)
    assert block_names.settle("office kit", held) == ("Office kit", None), "a name already on file is not asked about again"
    assert "Office kit" in block_names.settle("PM15", held)[1]


# ── the doors ────────────────────────────────────────────────────────────────

def _asset(**over):
    return FixedAssetIn(**{**dict(client_id="CLI", asset_name="Lathe", asset_category="Plant & Machinery", purchase_date="2026-05-01",
                                  purchase_cost_paise=1_00_000_00), **over})


def test_an_asset_added_is_recorded_under_the_blocks_name_and_a_stranger_is_refused_before_anything_is_written(monkeypatch):
    db = _setup(monkeypatch)
    monkeypatch.setattr(fa._journal_svc, "journal_for_asset_acquisition", lambda *a, **k: None)
    with pytest.raises(HTTPException) as exc:
        fa.create_asset(_asset(it_block_key="PM15"), CALLER)
    assert exc.value.status_code == 422 and db.rows("fixed_assets") == []
    fa.create_asset(_asset(it_block_key="P&M 15%"), CALLER)
    assert db.rows("fixed_assets")[0]["it_block_key"] == "Plant and machinery 15%"


def test_a_correction_settles_a_changed_name_and_leaves_the_one_on_file_alone(monkeypatch):
    db = _setup(monkeypatch)
    asset_id = _import([R(1)])["rows"][0]["id"]
    row = db.rows("fixed_assets")[0]
    row["it_block_key"] = "PM15"                                     # typed before there was a list
    fa.correct_asset(asset_id, FixedAssetUpdateIn(it_block_key="PM15", asset_name="Lathe 2"), CALLER)
    assert row["it_block_key"] == "PM15" and row["asset_name"] == "Lathe 2"
    with pytest.raises(HTTPException) as exc:
        fa.correct_asset(asset_id, FixedAssetUpdateIn(it_block_key="Machines 15"), CALLER)
    assert exc.value.status_code == 422 and row["it_block_key"] == "PM15"
    fa.correct_asset(asset_id, FixedAssetUpdateIn(it_block_key="Computers 40%"), CALLER)
    assert row["it_block_key"] == "Plant and machinery 40%"
    fa.correct_asset(asset_id, FixedAssetUpdateIn(it_block_key=None), CALLER)
    assert row["it_block_key"] is None


def test_an_uploaded_register_uses_the_clients_own_name(monkeypatch):
    db = _setup(monkeypatch)
    db.seed("income_tax_asset_blocks", {"firm_id": FIRM, "client_id": "CLI", "financial_year": "2026-27", "block_key": "Plant & Machinery 15%",
                                        "rate_percent": 15, "opening_wdv_paise": 0})
    db.seed("income_tax_asset_blocks", {"firm_id": FIRM, "client_id": "OTHER", "financial_year": "2026-27", "block_key": "Factory 15%",
                                        "rate_percent": 15, "opening_wdv_paise": 0})
    out = _import([R(1, it_block_key="Machinery 15%"), R(2, it_block_key="Factory 15%")])
    assert db.rows("fixed_assets")[0]["it_block_key"] == "Plant & Machinery 15%"
    assert out["rejected"] == 1 and "Factory" in out["rows"][1]["problems"][0], "another client's name is not this client's"
    assert "Factory 15%)" not in out["rows"][1]["problems"][0]


def _block(key, rate, **over):
    return income_tax_requests.Section32BlockIn(**{**dict(client_id="CLI", financial_year="2026-27", block_key=key, rate_percent=rate, opening_wdv_paise=5_00_000_00), **over})


def test_a_block_is_recorded_under_its_name_at_its_own_rate_and_once_a_year(monkeypatch):
    db = _setup(monkeypatch)
    from tests.e2e_harness import wire_e2e
    wire_e2e(monkeypatch, db, [it])
    assert svc.for_a_block(db, FIRM, "CLI", "2026-27", "P&M 15%", 15) == "Plant and machinery 15%"
    with pytest.raises(HTTPException) as exc:
        svc.for_a_block(db, FIRM, "CLI", "2026-27", "P&M 15%", 40)
    assert "is a block at 15%, and the rate given is 40%" in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        svc.for_a_block(db, FIRM, "CLI", "2026-27", "Land", 10)
    assert "No rate of depreciation is prescribed for land" in exc.value.detail
    assert svc.for_a_block(db, FIRM, "CLI", "2026-27", "Land", 0) == "Land"
    db.seed("income_tax_asset_blocks", {"firm_id": FIRM, "client_id": "CLI", "financial_year": "2026-27", "block_key": "Plant & Machinery 15%",
                                        "rate_percent": 15, "opening_wdv_paise": 5_00_000_00})
    with pytest.raises(HTTPException) as exc:
        svc.for_a_block(db, FIRM, "CLI", "2026-27", "Machinery 15%", 15)
    assert exc.value.status_code == 422 and "already has this block for FY 2026-27" in exc.value.detail
    # The same name again is an edit of that block, and another year is another row under the same name.
    assert svc.for_a_block(db, FIRM, "CLI", "2026-27", "plant & machinery 15%", 15) == "Plant & Machinery 15%"
    assert svc.for_a_block(db, FIRM, "CLI", "2027-28", "Machinery 15%", 15) == "Plant & Machinery 15%"


def test_the_block_door_asks(monkeypatch):
    seams.put(monkeypatch, "income_tax", "assert_client_access", lambda *a, **k: None)
    ask = getattr(it.upsert_section_32_block, "__wrapped__", it.upsert_section_32_block)
    assert ask(_block("P&M 15%", 15), CALLER)["data"]["block_key"] == "Plant and machinery 15%"
    with pytest.raises(HTTPException):
        ask(_block("PM15", 15), CALLER)


def test_the_choice_is_served_with_what_each_block_holds_and_the_names_in_use(monkeypatch):
    db = _setup(monkeypatch)
    _import([R(1, it_block_key="P&M 15%")])
    db.rows("fixed_assets")[0]["it_block_key"] = "PM15"
    out = fa.income_tax_blocks("CLI", CALLER)["data"]
    forty = next(b for b in out["blocks"] if b["key"] == "Plant and machinery 40%")
    assert any("Computers" in x for x in forty["includes"]) and out["in_use"] == ["PM15"]
