"""A finished good has a bill of materials (POST-B-217, the first slice of manufacturing; migration 812).

WHAT WAS MISSING
    The owner decided on 29-11-2026 that manufacturing is in scope. The inventory had items, godowns, batches and movements, and
    nothing that said what a finished good is made of, so no production run could be recorded against a recipe.

WHAT IS HELD (no database; the real-Postgres half is `test_812_a_finished_good_has_a_bill_of_materials_pg.py`)
    * the rule, in a person's words: a name, an item, a positive quantity the stock ledger keeps, at least one component, no
      component that is the finished item, no item on two lines, each refusal naming the line;
    * a loop through other recipes is found and named item by item, however deep, and a shared sub-assembly is not a loop;
    * the service, against the test double and its copy of `save_bill_of_materials`: a recipe is made, read back in the order
      written with names and units, listed as a window that says when more exist, edited (the components replaced, what it makes
      unchanged), archived (kept, readable, not edited, its name free again);
    * the catalogue's facts come back in words before anything is written: another client's item and a service are refused, and
      a recipe of another client is "not found" in the same words as a recipe that does not exist;
    * the catalogue's "is this item still used?" check names a recipe, archived or live;
    * the routes ask `accounting` read and write, check the client first, and are mounted with the staff guards.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException

from domain.inventory import bill_of_materials as D
from services import bill_of_materials_service as svc
from tests.e2e_harness import FakeDB

FIRM, CLIENT, OTHER = "FIRM-B", "CLI-B", "CLI-OTHER"
ITS_CLIENTS = {FIRM: [CLIENT]}
ACTOR = {"id": "u-bom-1", "auth_user_id": "auth-bom-1", "firm_id": FIRM, "role": "Partner"}


def _line(item, qty, notes=None):
    return {"component_item_id": item, "quantity": qty, "notes": notes}


def _problems(**kw):
    base = dict(name="Standard", finished_item_id="TABLE", output_quantity="1", notes=None,
                components=[_line("TOP", "1"), _line("LEG", "4")])
    return D.problems(**{**base, **kw})


# ═════════════════════════════════════════════════════════════════════════════
# THE RULE (pure)
# ═════════════════════════════════════════════════════════════════════════════

def test_a_complete_recipe_has_no_problem():
    assert _problems() == []


@pytest.mark.parametrize("kw,words", [
    ({"name": "  "}, "Give the recipe a name"),
    ({"name": "x" * 121}, "longer than 120"),
    ({"finished_item_id": ""}, "Choose the item this recipe makes"),
    ({"output_quantity": "0"}, "The quantity the recipe makes must be more than zero"),
    ({"output_quantity": "-2"}, "must be more than zero"),
    ({"output_quantity": "1.2345"}, "kept to 3 decimals"),
    ({"output_quantity": "10000000"}, "larger than the stock ledger keeps"),
    ({"output_quantity": None}, "The quantity the recipe makes is missing"),
    ({"output_quantity": True}, "is missing"),
    ({"components": []}, "at least one component"),
    ({"notes": "n" * 2001}, "notes are longer than 2000"),
])
def test_a_recipe_that_cannot_be_kept_says_why(kw, words):
    assert any(words in p for p in _problems(**kw)), _problems(**kw)


def test_each_line_is_named_by_its_position():
    got = _problems(components=[_line("TOP", "1"), _line("", "4"), _line("TABLE", "1"), _line("TOP", "2"),
                                _line("SCREW", "0.0001"), _line("GLUE", "0")])
    assert "Line 2 names no item." in got
    assert any(p.startswith("Line 3 is the item the recipe makes") for p in got)
    assert any(p.startswith("Lines 1 and 4 name the same item") and "total quantity" in p for p in got)
    assert any(p.startswith("Line 5's quantity:") and "3 decimals" in p for p in got)
    assert "Line 6's quantity must be more than zero." in got


def test_the_finished_item_is_compared_without_regard_to_case():
    assert any("is the item the recipe makes" in p for p in _problems(finished_item_id="abc", components=[_line("ABC", "1")]))


def test_more_than_five_hundred_components_is_refused_and_five_hundred_is_not():
    many = [_line(f"I{n}", "1") for n in range(501)]
    assert any("at most 500" in p for p in _problems(components=many))
    assert _problems(components=many[:500]) == []


def test_three_decimals_is_kept_and_the_largest_the_column_holds_is_allowed():
    assert _problems(output_quantity="9999999.999", components=[_line("TOP", "0.001")]) == []


def test_no_loop_when_the_components_have_no_recipe():
    assert D.cycle_through("TABLE", ["TOP", "LEG"], {}) is None


def test_a_direct_loop_is_found():
    assert D.cycle_through("A", ["B"], {"B": {"a"}}) == ["A", "B", "A"]


def test_a_deep_loop_is_found_and_named_item_by_item():
    chain = D.cycle_through("A", ["X", "B"], {"B": ["C"], "C": ["D"], "D": ["A"], "X": ["Y"]})
    assert chain == ["A", "B", "C", "D", "A"], "answered as given, compared without regard to case"
    names = {"A": "Table", "B": "Top", "C": "Board", "D": "Veneer"}
    assert D.cycle_sentence(chain, names) == ("This recipe would make Table out of itself: Table is made of Top, Top is made "
                                              "of Board, Board is made of Veneer, and Veneer is made of Table.")


def test_a_two_step_loop_reads_as_one_sentence():
    assert D.cycle_sentence(["a", "b", "a"], {"a": "Widget", "b": "Gear"}) == (
        "This recipe would make Widget out of itself: Widget is made of Gear, and Gear is made of Widget.")


def test_a_shared_sub_assembly_is_not_a_loop():
    # Two components both made of the same screw, and the screw made of steel: a diamond, not a loop.
    assert D.cycle_through("CHAIR", ["SEAT", "BACK"], {"SEAT": ["SCREW"], "BACK": ["SCREW"], "SCREW": ["STEEL"]}) is None


def test_a_loop_elsewhere_in_the_recipes_does_not_trap_the_walk():
    # B and C make each other (somebody else's problem, already saved); A uses B and is not in that loop.
    assert D.cycle_through("A", ["B"], {"B": ["C"], "C": ["B"]}) is None


def test_the_recipe_being_saved_replaces_what_its_item_was_made_of():
    # A was made of B, and B of A would loop; but the recipe being saved is A's own, so its old components do not count.
    assert D.cycle_through("A", ["C"], {"A": ["B"], "B": ["A"]}) is None


# ═════════════════════════════════════════════════════════════════════════════
# THE SERVICE, against the test double
# ═════════════════════════════════════════════════════════════════════════════

def _book() -> FakeDB:
    db = FakeDB()
    for cid in (CLIENT, OTHER):
        db.seed("clients", {"id": cid, "firm_id": FIRM})
    goods = [("TABLE", "Dining table", "NOS"), ("TOP", "Table top", "NOS"), ("LEG", "Table leg", "NOS"),
             ("SCREW", "Wood screw", "NOS"), ("GLUE", "Wood glue", "LTR")]
    for item, name, unit in goods:
        db.seed("service_catalogue", {"id": item, "firm_id": FIRM, "client_id": CLIENT, "name": name, "unit": unit,
                                      "kind": "good", "is_active": True})
    db.seed("service_catalogue", {"id": "POLISH-SVC", "firm_id": FIRM, "client_id": CLIENT, "name": "Polishing labour",
                                  "unit": "HRS", "kind": "service", "is_active": True})
    db.seed("service_catalogue", {"id": "THEIR-LEG", "firm_id": FIRM, "client_id": OTHER, "name": "Sibling's leg",
                                  "unit": "NOS", "kind": "good", "is_active": True})
    return db


def _payload(**kw):
    base = {"finished_item_id": "TABLE", "name": "Standard", "output_quantity": "1", "notes": None,
            "components": [_line("TOP", "1"), _line("LEG", "4"), _line("SCREW", "16"), _line("GLUE", "0.25")]}
    return {**base, **kw}


def _save(db, recipe_id=None, **kw):
    return svc.save_recipe(db, FIRM, CLIENT, _payload(**kw), ACTOR, recipe_id=recipe_id)


def test_a_recipe_is_made_and_read_back_in_the_order_written():
    db = _book()
    r = _save(db)
    assert (r["name"], r["finished_item_name"], r["finished_item_unit"], r["output_quantity"]) == (
        "Standard", "Dining table", "NOS", "1")
    assert [(c["line_no"], c["component_item_name"], c["quantity"], c["component_item_unit"]) for c in r["components"]] == [
        (1, "Table top", "1", "NOS"), (2, "Table leg", "4", "NOS"), (3, "Wood screw", "16", "NOS"), (4, "Wood glue", "0.25", "LTR")]
    assert r["component_count"] == 4
    head, = db.rows("bills_of_materials")
    assert (head["firm_id"], head["client_id"], head["created_by"]) == (FIRM, CLIENT, ACTOR["id"])
    assert all(c["firm_id"] == FIRM and c["client_id"] == CLIENT for c in db.rows("bill_of_materials_components"))


def test_a_quantity_is_answered_as_a_decimal_string_and_never_a_float():
    db = _book()
    r = _save(db, output_quantity="100.500", components=[_line("TOP", "2.125")])
    assert r["output_quantity"] == "100.5" and r["components"][0]["quantity"] == "2.125"
    assert isinstance(db.rows("bills_of_materials")[0]["output_quantity"], Decimal)


def test_an_edit_replaces_the_components_and_keeps_what_the_recipe_makes():
    db = _book()
    r = _save(db)
    r2 = _save(db, recipe_id=r["id"], name="Standard v2", output_quantity="2",
               components=[_line("LEG", "8"), _line("TOP", "2")])
    assert r2["id"] == r["id"] and r2["name"] == "Standard v2" and r2["output_quantity"] == "2"
    assert [(c["line_no"], c["component_item_id"], c["quantity"]) for c in r2["components"]] == [(1, "LEG", "8"), (2, "TOP", "2")]
    assert len(db.rows("bill_of_materials_components")) == 2, "the old lines are gone, not kept beside the new"


def test_what_a_recipe_makes_cannot_be_changed():
    db = _book()
    r = _save(db)
    with pytest.raises(HTTPException) as e:
        _save(db, recipe_id=r["id"], finished_item_id="TOP", components=[_line("LEG", "1")])
    assert e.value.status_code == 422 and "item cannot be changed" in e.value.detail


def test_a_refusal_writes_nothing_and_says_every_reason_at_once():
    db = _book()
    with pytest.raises(HTTPException) as e:
        _save(db, name="", components=[_line("TOP", "0"), _line("TOP", "1")])
    assert e.value.status_code == 422
    assert "Give the recipe a name" in e.value.detail and "Line 1's quantity" in e.value.detail
    assert "Lines 1 and 2 name the same item" in e.value.detail
    assert db.rows("bills_of_materials") == [] and db.rows("bill_of_materials_components") == []


def test_another_clients_item_and_a_service_are_refused_in_words_before_anything_is_written():
    db = _book()
    with pytest.raises(HTTPException) as e:
        _save(db, components=[_line("TOP", "1"), _line("THEIR-LEG", "4"), _line("POLISH-SVC", "1"), _line("NOPE", "1")])
    assert e.value.status_code == 422
    assert "Line 2 names an item that is not in this client's catalogue." in e.value.detail
    assert "Line 3 names Polishing labour, which is a service." in e.value.detail
    assert "Line 4 names an item that is not in this client's catalogue." in e.value.detail
    assert db.rows("bills_of_materials") == []


def test_a_service_cannot_be_what_a_recipe_makes():
    db = _book()
    with pytest.raises(HTTPException) as e:
        _save(db, finished_item_id="POLISH-SVC")
    assert "Polishing labour is a service. A recipe makes goods" in e.value.detail


def test_two_live_recipes_of_one_name_for_one_item_are_refused_and_another_name_is_not():
    db = _book()
    _save(db)
    with pytest.raises(HTTPException) as e:
        _save(db, name="  standard ")
    assert e.value.status_code == 409 and "already has a recipe called standard" in e.value.detail
    assert _save(db, name="Export pack")["name"] == "Export pack"


def test_a_loop_through_another_recipe_is_refused_and_named():
    db = _book()
    _save(db, finished_item_id="TOP", name="Top", components=[_line("SCREW", "4")])
    _save(db, finished_item_id="SCREW", name="Screw", components=[_line("GLUE", "1")])
    with pytest.raises(HTTPException) as e:
        _save(db, finished_item_id="GLUE", name="Glue", components=[_line("TOP", "1")])
    assert e.value.status_code == 422
    assert e.value.detail == ("This recipe would make Wood glue out of itself: Wood glue is made of Table top, Table top is made "
                              "of Wood screw, and Wood screw is made of Wood glue.")
    assert len(db.rows("bills_of_materials")) == 2


def test_an_archived_recipe_closes_no_loop():
    db = _book()
    top = _save(db, finished_item_id="TOP", name="Top", components=[_line("SCREW", "4")])
    svc.archive_recipe(db, FIRM, CLIENT, top["id"], ACTOR, "2026-12-06T10:00:00+00:00")
    assert _save(db, finished_item_id="SCREW", name="Screw", components=[_line("TOP", "1")])["name"] == "Screw"


def test_the_list_is_a_window_in_name_order_that_says_when_more_exist():
    db = _book()
    for name in ("Gamma", "Alpha", "Beta"):
        _save(db, name=name)
    first = svc.list_recipes(db, FIRM, CLIENT, limit=2, offset=0)
    assert [r["name"] for r in first["recipes"]] == ["Alpha", "Beta"] and first["has_more"] is True
    assert first["recipes"][0]["component_count"] == 4 and "components" not in first["recipes"][0]
    assert (first["limit"], first["max_limit"]) == (2, svc.RECIPE_LIST_MAX)
    rest = svc.list_recipes(db, FIRM, CLIENT, limit=2, offset=2)
    assert [r["name"] for r in rest["recipes"]] == ["Gamma"] and rest["has_more"] is False


def test_the_list_can_be_narrowed_to_one_item_and_leaves_archived_recipes_out_unless_asked():
    db = _book()
    a = _save(db, name="Standard")
    _save(db, finished_item_id="TOP", name="Top", components=[_line("SCREW", "4")])
    svc.archive_recipe(db, FIRM, CLIENT, a["id"], ACTOR, "2026-12-06T10:00:00+00:00")
    assert [r["name"] for r in svc.list_recipes(db, FIRM, CLIENT, limit=10)["recipes"]] == ["Top"]
    assert [r["name"] for r in svc.list_recipes(db, FIRM, CLIENT, finished_item_id="TABLE", include_archived=True,
                                                limit=10)["recipes"]] == ["Standard"]


def test_an_archived_recipe_is_kept_readable_not_edited_and_frees_its_name():
    db = _book()
    r = _save(db)
    out = svc.archive_recipe(db, FIRM, CLIENT, r["id"], ACTOR, "2026-12-06T10:00:00+00:00")
    assert out["archived_at"] == "2026-12-06T10:00:00+00:00" and len(out["components"]) == 4
    head, = db.rows("bills_of_materials")
    assert head["archived_by"] == ACTOR["id"]
    with pytest.raises(HTTPException) as e:
        _save(db, recipe_id=r["id"], name="Changed")
    assert e.value.status_code == 409 and "archived recipe is not edited" in e.value.detail
    assert _save(db)["name"] == "Standard", "an archived recipe's name is free for a new one"
    # Archiving twice answers the recipe as it is and changes nothing.
    again = svc.archive_recipe(db, FIRM, CLIENT, r["id"], ACTOR, "2026-12-07T10:00:00+00:00")
    assert again["archived_at"] == "2026-12-06T10:00:00+00:00"


@pytest.mark.parametrize("call", ["get", "edit", "archive"])
def test_another_clients_recipe_is_not_found_in_the_words_a_missing_one_gets(call):
    db = _book()
    r = _save(db)
    for client, recipe in ((OTHER, r["id"]), (CLIENT, "no-such-recipe")):
        with pytest.raises(HTTPException) as e:
            if call == "get":
                svc.get_recipe(db, FIRM, client, recipe)
            elif call == "edit":
                svc.save_recipe(db, FIRM, client, _payload(), ACTOR, recipe_id=recipe)
            else:
                svc.archive_recipe(db, FIRM, client, recipe, ACTOR, "2026-12-06T10:00:00+00:00")
        assert (e.value.status_code, e.value.detail) == (404, "That recipe was not found for this client.")


def test_the_catalogue_says_an_item_a_recipe_names_is_still_used():
    import routers.service_catalogue as sc
    db = _book()
    r = _save(db)
    assert "a recipe (bill of materials)" in sc._find_service_usage(db, FIRM, "TABLE")
    assert "a recipe (bill of materials)" in sc._find_service_usage(db, FIRM, "GLUE")
    assert "a recipe (bill of materials)" not in sc._find_service_usage(db, FIRM, "POLISH-SVC")
    svc.archive_recipe(db, FIRM, CLIENT, r["id"], ACTOR, "2026-12-06T10:00:00+00:00")
    assert "a recipe (bill of materials)" in sc._find_service_usage(db, FIRM, "LEG"), "an archived recipe still names it"
    assert svc.recipes_naming_item(db, FIRM, CLIENT, "LEG") == 0
    _save(db)
    assert svc.recipes_naming_item(db, FIRM, CLIENT, "LEG") == 1 and svc.recipes_naming_item(db, FIRM, CLIENT, "TABLE") == 1


# ═════════════════════════════════════════════════════════════════════════════
# THE ROUTES
# ═════════════════════════════════════════════════════════════════════════════

def test_the_routes_ask_accounting_read_and_write_and_the_client_first():
    import ast
    import inspect

    import routers.bills_of_materials as r
    tree = ast.parse(inspect.getsource(r))
    routes = {f.name: f for f in tree.body if isinstance(f, ast.FunctionDef) and f.decorator_list}
    assert set(routes) == {"list_bills_of_materials", "get_bill_of_materials", "create_bill_of_materials",
                           "update_bill_of_materials", "archive_bill_of_materials"}
    for name, fn in routes.items():
        src = ast.unparse(fn)
        want = '"read"' if name.startswith(("list_", "get_")) else '"write"'
        assert f'rbac("accounting", {want})' in src.replace("'", '"'), name
        first = fn.body[1] if isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant) else fn.body[0]
        assert ast.unparse(first).startswith("assert_client_access("), name


def test_the_router_is_mounted_with_the_staff_guards():
    import pathlib
    main = (pathlib.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    assert "app.include_router(bills_of_materials.router, dependencies=_STAFF)" in main


def test_without_a_database_the_routes_say_so_rather_than_answering_empty(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import routers.bills_of_materials as r
    from core.auth import get_current_user
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    app = FastAPI()
    app.include_router(r.router)
    app.dependency_overrides[get_current_user] = lambda: dict(ACTOR, email="p@f.test")
    res = TestClient(app).get("/api/bills-of-materials", params={"client_id": CLIENT})
    assert res.status_code == 503 and "unavailable without it" in res.text
