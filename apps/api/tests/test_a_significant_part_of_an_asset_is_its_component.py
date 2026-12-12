"""A significant part of an asset is recorded as its component (POST-B-214, Schedule II to the Companies Act 2013, paragraph 4(a)).

Schedule II para 4(a): "where cost of a part of the asset is significant to total cost of the asset and useful life of that part is
different from the useful life of the remaining asset, useful life of that significant part shall be determined separately", mandatory
from financial years beginning 1 April 2015 (para 4(b)). A component is its own register row with its own cost, life and depreciation;
`component_of` names the whole asset. Migration 825 holds the shape in the database (its real-database test); this file holds the doors:
the parent is a live, undisposed whole asset of the same client, an asset with components is not made a component, and an asset is not
disposed of or deleted while a component of it is still in the register.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException

from services import fixed_asset_components as C

API = Path(__file__).resolve().parents[1]
FIRM, CLIENT, OTHER = "f1", "c1", "c2"


class _Q:
    def __init__(self, rows):
        self._rows, self._filters, self._null = rows, [], []

    def select(self, *a, **k): return self
    def limit(self, *a, **k): return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def is_(self, col, val):
        self._null.append(col)
        return self

    def execute(self):
        out = [r for r in self._rows if all(r.get(c) == v for c, v in self._filters) and all(r.get(c) is None for c in self._null)]

        class R:
            data = out
        return R()


class DB:
    def __init__(self, rows):
        self.rows = rows

    def table(self, name):
        assert name == "fixed_assets"
        return _Q(self.rows)


def _asset(id_, **kw):
    base = {"id": id_, "firm_id": FIRM, "client_id": CLIENT, "asset_code": f"FA-{id_}", "asset_name": id_.title(),
            "component_of": None, "is_disposed": False, "deleted_at": None}
    return {**base, **kw}


def test_a_live_whole_asset_of_the_client_can_be_the_parent():
    db = DB([_asset("plane"), _asset("engine")])
    assert C.parent_problem(db, FIRM, CLIENT, "plane") is None
    assert C.parent_problem(db, FIRM, CLIENT, "plane", asset_id="engine") is None
    assert C.parent_problem(db, FIRM, CLIENT, None) is None


@pytest.mark.parametrize("rows, parent, asset_id, words", [
    ([_asset("plane", client_id=OTHER)], "plane", None, "not found in this client's register"),
    ([_asset("plane", deleted_at="2026-12-01")], "plane", None, "not found in this client's register"),
    ([_asset("plane"), _asset("engine", component_of="plane")], "engine", None, "is itself a component"),
    ([_asset("plane", is_disposed=True)], "plane", None, "has been disposed of"),
    ([_asset("plane")], "plane", "plane", "cannot be a component of itself"),
    ([_asset("plane"), _asset("van"), _asset("wheel", component_of="van")], "plane", "van", "has components of its own"),
])
def test_a_parent_that_cannot_hold_a_part_is_refused_in_words(rows, parent, asset_id, words):
    problem = C.parent_problem(DB(rows), FIRM, CLIENT, parent, asset_id=asset_id)
    assert problem and words in problem
    with pytest.raises(HTTPException) as e:
        C.assert_parent(DB(rows), FIRM, CLIENT, parent, asset_id=asset_id)
    assert e.value.status_code == 422


def test_an_asset_is_disposed_of_after_its_components_and_a_disposed_component_does_not_hold_it():
    rows = [_asset("plane"), _asset("engine", component_of="plane"), _asset("seats", component_of="plane", is_disposed=True)]
    with pytest.raises(HTTPException) as e:
        C.refuse_disposal_with_live_components(DB(rows), FIRM, CLIENT, "plane")
    assert "FA-engine Engine" in e.value.detail and "Seats" not in e.value.detail
    rows[1]["is_disposed"] = True
    C.refuse_disposal_with_live_components(DB(rows), FIRM, CLIENT, "plane")


def test_an_asset_is_not_deleted_while_a_component_is_in_the_register_disposed_or_not():
    rows = [_asset("plane"), _asset("seats", component_of="plane", is_disposed=True)]
    with pytest.raises(HTTPException) as e:
        C.refuse_deletion_with_live_components(DB(rows), FIRM, CLIENT, "plane")
    assert "FA-seats Seats" in e.value.detail
    rows[1]["deleted_at"] = "2026-12-01"
    C.refuse_deletion_with_live_components(DB(rows), FIRM, CLIENT, "plane")


def _calls_in(func_name: str) -> set[str]:
    tree = ast.parse((API / "routers" / "fixed_assets.py").read_text())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == func_name)
    return {n.func.attr for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "fixed_asset_components"}


def test_every_door_that_can_break_the_link_asks_the_rule():
    assert "assert_parent" in _calls_in("create_asset")
    assert "assert_parent" in _calls_in("correct_asset")
    assert "refuse_disposal_with_live_components" in _calls_in("dispose_asset")
    assert "refuse_deletion_with_live_components" in _calls_in("delete_asset")


def test_the_link_is_a_classification_that_posts_nothing():
    from routers import fixed_assets as R
    assert "component_of" in R._TIER_A_FIELDS
    assert "component_of" not in R._TIER_B_FIELDS | R._TIER_C_FIELDS
    from models.accounting import FixedAssetIn, FixedAssetUpdateIn
    assert "component_of" in FixedAssetIn.model_fields and "component_of" in FixedAssetUpdateIn.model_fields
