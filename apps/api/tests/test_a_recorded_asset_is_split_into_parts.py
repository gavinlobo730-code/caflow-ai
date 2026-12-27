"""One recorded asset split into the whole and a significant part of it (POST-B-214). Schedule II, Part C, Note 4(a): "where cost of a part of the asset is
significant to total cost of the asset and useful life of that part is different from the useful life of the remaining asset, useful life of that significant part
shall be determined separately"; AS 10 paras 45, 46 and 48 have the cost allocated to the parts and the remainder depreciated separately too. What the database
function does is `tests/test_949_..._pg.py`; here are the shares, the doors and what a split asset may no longer do on its own."""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.fixed_assets import split
from models.accounting import DepreciationIn
from routers import fixed_asset_splits as door
from routers import fixed_assets as fa
from services import fixed_asset_split_service as svc
from tests.test_an_asset_can_be_corrected import CALLER, FIRM, OTHER, _create, _patch, _row, _setup

PLANT = {"id": "a", "asset_code": "FA-0001", "asset_category": "Plant & Machinery", "purchase_date": "2020-04-01", "purchase_cost_paise": 1_00_000_00,
         "salvage_value_paise": 5_000_01, "useful_life_years": 15, "depreciation_method": "WDV", "wdv_rate_percent": 18.10, "accumulated_depreciation_paise": 55_000_00,
         "depreciation_posted_through": "2024-11-30", "depreciation_fy": "2024-25", "depreciation_fy_start_accum_paise": 48_000_00, "igst_paise": 18_000_01,
         "cgst_paise": None, "register_version": 3}


def _plan(asset=PLANT, cost=30_000_33, life=8, **kw):
    return split.plan(asset, split.PartAsked("Motor", cost, life, **kw), year_of_through="2024-25", at="2026-12-28T00:00:00+00:00", by="u1")


def test_every_figure_is_shared_by_cost_and_the_two_add_up_to_what_there_was():
    plan = _plan()
    for column in split.SHARED + ("purchase_cost_paise",):
        if PLANT.get(column) is None:
            assert plan.whole[column] is None
        else:
            assert plan.whole[column] + (plan.part[column] or 0) == PLANT[column], column
    assert (plan.part["accumulated_depreciation_paise"], plan.part["current_wdv_paise"]) == (55_000_00 * 30_000_33 // 1_00_000_00, 30_000_33 - 16_500_18)
    assert plan.whole["split_through"] == plan.part["split_through"] == "2024-11-30"
    assert plan.whole["split_year_opening_paise"] + plan.part["split_year_opening_paise"] == 48_000_00


def test_the_part_is_on_its_own_life_and_the_rate_that_ends_it_there():
    plan = _plan()
    assert (plan.part["useful_life_years"], plan.part["estimate_from"], plan.part["estimate_accumulated_paise"]) == (8, "2024-12-01", 16_500_18)
    # 13,500.15 left, a residual of 5 per cent. of 30,000.33 and 40 months of the 96.
    assert plan.rate_worked_out and plan.part["wdv_rate_percent"] == float(round((1 - (Decimal("1500.01") / Decimal("13500.15")) ** (Decimal(12) / 40)) * 100, 2))
    part = {**PLANT, **plan.part}
    last = fa.project_remaining_life(part, "2024-12")["years"][-1]
    assert last["last_month"] == "2028-03" and last["closing_wdv_paise"] >= 1_500_01
    assert _plan(wdv_rate_percent=Decimal("40")).part["wdv_rate_percent"] == 40.0 and not _plan(wdv_rate_percent=Decimal("40")).rate_worked_out
    assert _plan(asset={**PLANT, "depreciation_method": "SL", "wdv_rate_percent": None}).part["wdv_rate_percent"] is None


def test_what_stays_on_the_asset_goes_on_as_it_was():
    was, rest = PLANT, {**PLANT, **_plan().whole}
    before = {y["financial_year"]: y["charge_paise"] for y in fa.project_remaining_life(was, "2024-12")["years"]}
    after = {y["financial_year"]: y["charge_paise"] for y in fa.project_remaining_life(rest, "2024-12")["years"]}
    for fy in ("2024-25", "2025-26", "2026-27"):
        assert abs(after[fy] - before[fy] * 69_999_67 // 1_00_000_00) <= 12, fy


def test_an_asset_never_depreciated_gives_a_part_charged_from_its_purchase():
    plan = split.plan({**PLANT, "accumulated_depreciation_paise": 0, "depreciation_posted_through": None, "depreciation_fy": None, "depreciation_fy_start_accum_paise": None},
                      split.PartAsked("Motor", 30_000_00, 8), year_of_through=None, at="x", by=None)
    assert (plan.part["estimate_from"], plan.part["split_through"], plan.part["wdv_rate_percent"]) == (None, None, 31.23), "Schedule II's own rate for eight years"


@pytest.mark.parametrize("change, cost, words", [
    ({"is_disposed": True}, 1, "disposed of"), ({"component_of": "x"}, 1, "itself a component"), ({"asset_category": "Land"}, 1, "Land is not depreciated"),
    ({"depreciation_reversal_month": "2024-11"}, 1, "being reversed"), ({}, 1_00_000_00, "cannot cost as much"), ({}, 0, "more than nil")])
def test_what_cannot_be_split_is_said_in_words(change, cost, words):
    assert words in split.why_not({**PLANT, **change}, cost)


def test_a_life_already_over_is_refused():
    with pytest.raises(HTTPException) as e:
        svc.work_out(PLANT, name="Motor", cost_paise=1, life_years=4, rate=None, code="FA-9", notes=None, by=None)
    assert e.value.status_code == 422 and "A life of 4 years from 01 Apr 2020 ended on 31 Mar 2024" in e.value.detail


# ── The doors ───────────────────────────────────────────────────────────────


@pytest.fixture
def world(monkeypatch):
    db = _setup(monkeypatch)
    monkeypatch.setattr(door.db_provider, "service_db_or_none", lambda: db)
    calls = []
    real = db.rpc

    class _Answer:
        def __init__(self, data): self.data = data
        def execute(self): return self

    def rpc(fn, params=None):
        if fn == "split_fixed_asset":
            calls.append(params)
            whole = _row(db, params["p_asset_id"])
            whole.update({k: v for k, v in params["p_whole"].items()})
            made = db.seed("fixed_assets", {**whole, "id": "part-1", **params["p_part"], "component_of": whole["id"], "purchase_bill_id": None})
            return _Answer(made["id"])
        return real(fn, params)
    monkeypatch.setattr(db, "rpc", rpc)
    monkeypatch.setattr(door, "log_event", lambda *a, **k: None)
    db.calls = calls
    return db


def _post(asset_id, caller=CALLER, **kw):
    return door.split_asset(asset_id, door.SplitIn(**{"part_name": "Motor", "cost_paise": 50_000_00, "useful_life_years": 8, **kw}), current_user=caller)


def _charged(db, months=("2025-04", "2025-05")):
    asset = _create(depreciation_method="SL")
    for month in months:
        fa.post_depreciation(asset["id"], DepreciationIn(period=month), current_user=CALLER)
    return asset


def test_the_preview_shows_all_three_and_writes_nothing(world):
    asset = _charged(world)
    shown = _post(asset["id"], preview=True)["data"]
    assert world.calls == [] and len(world.rows("fixed_assets")) == 1
    assert shown["first_month"] == "2025-06" and shown["asset_code"] == "FA-0002"
    assert shown["asset"]["cost_paise"] == shown["whole"]["cost_paise"] + shown["part"]["cost_paise"] == 1_50_000_00
    assert shown["asset"]["month_charge_paise"] < shown["whole"]["month_charge_paise"] + shown["part"]["month_charge_paise"], "the part lasts eight years and not fifteen"
    assert shown["part"]["life_ends_on"] == "2033-04-04"


def test_a_split_asset_and_its_part_go_on_being_charged_and_keep_the_entry_they_share(world):
    asset = _charged(world)
    entries = len(world.rows("journal_entries"))
    assert _post(asset["id"])["data"]["part_id"] == "part-1"
    assert len(world.rows("journal_entries")) == entries, "no journal moves"
    whole, part = _row(world, asset["id"]), _row(world, "part-1")
    assert part["journal_entry_id"] == whole["journal_entry_id"] and part["component_of"] == whole["id"]
    for row in (whole, part):
        assert fa.post_depreciation(row["id"], DepreciationIn(period="2025-06"), current_user=CALLER)["data"]["depreciation_paise"] > 0
        # June comes back off each, and lands on the months charged together and not on a register never depreciated.
        fa.reverse_depreciation(row["id"], "2025-06", current_user=CALLER)
        assert (str(row["depreciation_posted_through"]), row["depreciation_fy"]) == ("2025-05-31", "2025-26")
        with pytest.raises(HTTPException) as e:
            fa.reverse_depreciation(row["id"], "2025-05", current_user=CALLER)
        assert "in one entry for all of it" in e.value.detail


def test_taking_back_a_later_year_lands_on_the_opening_kept_at_the_split(world):
    asset = _charged(world)
    _post(asset["id"])
    part = _row(world, "part-1")
    moved = {**part, "depreciation_fy": "2026-27", "depreciation_fy_start_accum_paise": 9}
    assert fa._the_year_it_rolls_back_into(world, moved, "2026-03-31", 9) == {
        "depreciation_fy": "2025-26", "depreciation_fy_start_accum_paise": part["split_year_opening_paise"]}


def test_what_the_one_entry_carries_is_not_changed_on_either(world):
    asset = _charged(world)
    _post(asset["id"])
    for row_id, words in ((asset["id"], "FA-0002 was split out of this asset"), ("part-1", "This part was split out of another asset")):
        with pytest.raises(HTTPException) as e:
            _patch(row_id, purchase_cost_paise=1)
        assert e.value.status_code == 422 and words in e.value.detail
    with pytest.raises(HTTPException) as e:
        _patch("part-1", component_of=None)
    assert "stays its component" in e.value.detail
    with pytest.raises(HTTPException) as e:
        fa.delete_asset("part-1", current_user=CALLER)
    assert "it is not deleted on its own" in e.value.detail
    with pytest.raises(HTTPException) as e:
        fa._month_of_sale(world, _row(world, "part-1"), "2025-05-20")
    assert "charged before this asset was split" in e.value.detail
    _patch("part-1", asset_name="Drive motor")
    assert _row(world, "part-1")["asset_name"] == "Drive motor"


def test_somebody_elses_client_is_not_found_and_an_unusable_request_is_refused(world, monkeypatch):
    asset = _charged(world)
    # The harness runs in mock mode, where assignment scoping is off; that each door asks the check, on the row's own client, is what is under test.
    monkeypatch.setattr(door, "can_access_client", lambda user, client: client in (user.get("assigned_client_ids") or ["CLI"]))
    for call in (lambda: _post(asset["id"], caller=OTHER), lambda: door.how_it_was_split(asset["id"], current_user=OTHER), lambda: door.take_back_split(asset["id"], current_user=OTHER)):
        with pytest.raises(HTTPException) as e:
            call()
        assert (e.value.status_code, e.value.detail) == (404, "Asset not found")
    for bad in ({"part_name": "  "}, {"cost_paise": 0}, {"useful_life_years": 0}, {"wdv_rate_percent": "18.105"}, {"asset_code": "FA-0007"}):
        with pytest.raises(ValidationError):
            door.SplitIn(**{"part_name": "Motor", "cost_paise": 1, "useful_life_years": 8, **bad})


@pytest.mark.parametrize("code, status, words", [("P0002", 404, "Asset not found"), ("55000", 409, "changed while"), ("23514", 422, "changed while"), ("23505", 409, "'FA-9' is already used")])
def test_the_databases_refusal_is_answered_in_its_own_words(code, status, words):
    class _Refused(Exception):
        def __init__(self):
            super().__init__({"code": code, "message": "This asset changed while it was being split."})
            self.code, self.message = code, "This asset changed while it was being split."
    refused = svc._refused(_Refused(), "FA-9")
    assert refused.status_code == status and words in refused.detail
    with pytest.raises(RuntimeError):
        svc._refused(RuntimeError("the network went"), None)


def test_a_part_says_when_it_was_split_out_and_one_recorded_on_its_own_says_so(world):
    asset = _charged(world)
    assert door.how_it_was_split(asset["id"], current_user=CALLER)["data"] == {"split_out": False, "split_on": None, "charged_together_through": None}
    _post(asset["id"])
    said = door.how_it_was_split("part-1", current_user=CALLER)["data"]
    assert said["split_out"] and said["split_on"] and said["charged_together_through"] == "2025-05-31"
    assert FIRM == _row(world, "part-1")["firm_id"]
