"""A production run makes goods from their components (POST-B-217, the third slice of manufacturing; migration 813).

WHAT IS HELD (no database; the real-Postgres half is `test_813_a_production_run_makes_goods_from_their_components_pg.py`)
    * the rule, in a person's words, each refusal naming its line; a recipe scaled to a run, rounded lines said to be rounded;
      a shortfall named with both figures, at the run's date and today;
    * a draft is saved with the next number of the client's PRD- series, edited while it is a draft and deleted only then;
    * posting, against the test double and the real stock engine: each component goes out at the client's own cost formula
      (weighted average here, FIFO in its own test), the finished good comes in at their value plus the conversion recorded
      (AS-2 paragraph 6), and the conversion is ONE journal, Dr Inventory and Cr each expense account (paragraphs 8 and 9);
      the Inventory account moves by exactly the conversion, so the stock ledger and the general ledger still tie;
    * every refusal comes before the first movement: another client's item, a service, an account that is not an expense
      account, a component short in stock;
    * a posting that stopped is finished by posting again and moves nothing twice, including a movement written whose id was
      not recorded; a posted run answers as it stands and moves nothing more;
    * another client's run is "not found" in the words a missing one gets; the routes ask `accounting` and the client first.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from fastapi import HTTPException

import services.inventory_service as inv
from domain.day_text import day_text
from domain.inventory import production as D
from services import production_service as svc
from tests.e2e_harness import FakeDB

FIRM, CLIENT, OTHER = "firm-production", "client-production", "client-production-other"
ACTOR = {"id": "u-prod-1", "auth_user_id": "auth-prod-1", "firm_id": FIRM, "role": "Partner"}
DAY = "2026-06-15"


# ═════════════════════════════════════════════════════════════════════════════
# THE RULE (pure)
# ═════════════════════════════════════════════════════════════════════════════

def _problems(**kw):
    base = dict(production_date=DAY, finished_item_id="TABLE", quantity_produced="2", notes=None,
                components=[{"component_item_id": "TOP", "quantity": "2"}, {"component_item_id": "LEG", "quantity": "8"}],
                costs=[{"account_id": "WAGES", "description": "Direct labour", "amount_paise": 50_000}])
    return D.problems(**{**base, **kw})


def test_a_complete_run_has_no_problem():
    assert _problems() == []


@pytest.mark.parametrize("kw,words", [
    ({"production_date": ""}, "Give the date the goods were made"),
    ({"finished_item_id": " "}, "Choose the item this run makes"),
    ({"quantity_produced": "0"}, "The quantity made must be more than zero"),
    ({"quantity_produced": "1.0005"}, "kept to 3 decimals"),
    ({"components": []}, "at least one component"),
    ({"components": [{"component_item_id": "TABLE", "quantity": "1"}]}, "Component line 1 is the item the run makes"),
    ({"components": [{"component_item_id": "TOP", "quantity": "1"}, {"component_item_id": "top", "quantity": "1"}]},
     "Component lines 1 and 2 name the same item"),
    ({"costs": [{"account_id": "WAGES", "description": "", "amount_paise": 1}]}, "Conversion cost 1 needs a description"),
    ({"costs": [{"account_id": "", "description": "Power", "amount_paise": 1}]}, "Conversion cost 1 names no account"),
    ({"costs": [{"account_id": "W", "description": "Power", "amount_paise": 0}]}, "Conversion cost 1's amount must be more than zero"),
    ({"costs": [{"account_id": "W", "description": "Power", "amount_paise": 10.5}]}, "a whole number of paise"),
    ({"costs": [{"account_id": "W", "description": "Power", "amount_paise": True}]}, "a whole number of paise"),
])
def test_a_run_that_cannot_be_kept_says_why(kw, words):
    assert any(words in p for p in _problems(**kw)), _problems(**kw)


def test_a_recipe_is_scaled_to_the_run_and_a_rounded_line_says_so():
    got = D.scaled_components("3", [{"component_item_id": "A", "quantity": "1"}, {"component_item_id": "B", "quantity": "2.5"}],
                              "2")
    assert [(g["component_item_id"], g["quantity"], g["rounded"]) for g in got] == [("A", "0.667", True), ("B", "1.667", True)]
    exact = D.scaled_components("1", [{"component_item_id": "A", "quantity": "4"}], "3")
    assert (exact[0]["quantity"], exact[0]["rounded"]) == ("12", False)


def test_a_shortfall_is_named_with_both_figures():
    comps = [{"component_item_id": "A", "quantity": "5"}, {"component_item_id": "B", "quantity": "2"}]
    got = D.shortfalls(comps, {"A": Decimal("3"), "B": Decimal("9")}, {"A": Decimal("9"), "B": Decimal("1")},
                       {"A": "Steel", "B": "Paint"}, "2026-06-15", "2026-07-01")
    assert got == ["Steel: the run takes 5 and 3 was in stock on 15 Jun 2026.",
                   "Paint: the run takes 2 and 1 is in stock today (01 Jul 2026); taking it would leave later movements "
                   "without the stock they used."]


def test_the_finished_good_costs_the_components_plus_the_conversion():
    assert D.output_value(30_000, 5_000) == 35_000
    assert D.unit_cost_paise(35_000, "3") == 11_667
    assert D.unit_cost_paise(1, "0") is None


# ═════════════════════════════════════════════════════════════════════════════
# THE SERVICE, against the test double and the real stock engine
# ═════════════════════════════════════════════════════════════════════════════

def _book(method=None):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "inventory_costing_method": method})
    db.seed("clients", {"id": OTHER, "firm_id": FIRM})
    ids = {}
    for key, name, kind in (("inventory", "Inventory", "Asset"), (None, "Factory wages", "Expense"),
                            (None, "Power and fuel", "Expense"), (None, "Bank Account", "Asset")):
        ids[name] = db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "system_account_key": key,
                                                  "account_name": name, "account_type": kind, "is_active": True})["id"]
    ids["their wages"] = db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": OTHER, "account_name": "Their wages",
                                                       "account_type": "Expense", "is_active": True})["id"]
    for name in ("Table", "Top", "Leg", "Screw"):
        ids[name] = _good(db, name)
    ids["Polishing"] = db.seed("service_catalogue", {"id": str(uuid.uuid4()), "firm_id": FIRM, "client_id": CLIENT,
                                                     "name": "Polishing", "kind": "service"})["id"]
    ids["their leg"] = db.seed("service_catalogue", {"id": str(uuid.uuid4()), "firm_id": FIRM, "client_id": OTHER,
                                                     "name": "Their leg", "kind": "good"})["id"]
    return db, ids


def _good(db, name):
    item = str(uuid.uuid4())
    db.seed("service_catalogue", {"id": item, "firm_id": FIRM, "client_id": CLIENT, "name": name, "kind": "good",
                                  "unit": "NOS", "stock_qty_units": "0", "avg_cost_paise": 0})
    return item


def _stock(db, item, units, cost, day="2026-04-01"):
    inv.record_stock_in(db, firm_id=FIRM, client_id=CLIENT, service_catalogue_id=item, movement_date=day,
                        quantity=units, total_cost_paise=cost, movement_type="opening")


def _payload(ids, **kw):
    base = {"production_date": DAY, "finished_item_id": ids["Table"], "quantity_produced": "2", "notes": None,
            "bill_of_materials_id": None,
            "components": [{"component_item_id": ids["Top"], "quantity": "2"}, {"component_item_id": ids["Leg"], "quantity": "8"}],
            "costs": [{"account_id": ids["Factory wages"], "description": "Direct labour", "amount_paise": 40_000},
                      {"account_id": ids["Power and fuel"], "description": "Power", "amount_paise": 10_000}]}
    return {**base, **kw}


def _draft(db, ids, **kw):
    return svc.save_draft(db, FIRM, CLIENT, _payload(ids, **kw), ACTOR)


def _ready(method=None):
    db, ids = _book(method)
    _stock(db, ids["Top"], 10, 100_000)      # ₹100 a top
    _stock(db, ids["Leg"], 40, 80_000)       # ₹20 a leg
    return db, ids


def _rows(db, run_id, kind=None):
    return [r for r in db.rows("inventory_stock_ledger") if r.get("source_type") == "production_voucher"
            and r.get("source_id") == run_id and (kind is None or r.get("movement_type") == kind)]


def test_a_draft_takes_the_next_number_and_is_read_back_in_order():
    db, ids = _ready()
    first, second = _draft(db, ids), _draft(db, ids)
    assert (first["voucher_no"], second["voucher_no"]) == ("PRD-0001", "PRD-0002")
    assert first["status"] == "draft" and first["conversion_paise"] == 50_000
    assert [(c["line_no"], c["component_item_name"], c["quantity"]) for c in first["components"]] == [(1, "Top", "2"), (2, "Leg", "8")]
    assert [(c["description"], c["account_name"], c["amount_paise"]) for c in first["costs"]] == [
        ("Direct labour", "Factory wages", 40_000), ("Power", "Power and fuel", 10_000)]
    assert _rows(db, first["id"]) == [], "a draft moves no stock"


def test_posting_takes_the_components_out_at_their_cost_and_puts_the_goods_in_at_that_plus_conversion():
    db, ids = _ready()
    run = _draft(db, ids)
    posted = svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    # 2 tops at ₹100 and 8 legs at ₹20 = ₹360 of components; ₹500 of conversion; 2 tables = ₹860, ₹430 each.
    assert (posted["status"], posted["components_value_paise"], posted["conversion_paise"], posted["output_value_paise"]) == (
        "posted", 36_000, 50_000, 86_000)
    assert posted["unit_cost_paise"] == 43_000
    assert [c["value_paise"] for c in posted["components"]] == [20_000, 16_000]
    out, = _rows(db, run["id"], "production_output")
    assert (Decimal(str(out["quantity_delta"])), out["value_delta_paise"]) == (Decimal("2"), 86_000)
    used = _rows(db, run["id"], "production_consumption")
    assert sorted(-r["value_delta_paise"] for r in used) == [16_000, 20_000]


def test_the_conversion_is_one_journal_and_the_inventory_account_moves_by_exactly_it():
    db, ids = _ready()
    run = _draft(db, ids)
    posted = svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    entry, = [e for e in db.rows("journal_entries") if e.get("reference_no") == "PRD-0001-CONV"]
    assert posted["journal_entry_id"] == entry["id"]
    lines = [ln for ln in db.rows("journal_lines") if ln.get("journal_entry_id") == entry["id"]]
    by_account = {ln["account_id"]: (ln["debit_paise"], ln["credit_paise"]) for ln in lines}
    assert by_account == {ids["Inventory"]: (50_000, 0), ids["Factory wages"]: (0, 40_000), ids["Power and fuel"]: (0, 10_000)}
    stock_delta = sum(r["value_delta_paise"] for r in _rows(db, run["id"]))
    assert stock_delta == 50_000, "the stock ledger moves by the conversion too, so the two still tie"
    out, = _rows(db, run["id"], "production_output")
    assert out["journal_entry_id"] == entry["id"]


def test_a_run_with_no_conversion_posts_no_journal():
    db, ids = _ready()
    run = _draft(db, ids, costs=[])
    posted = svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    assert posted["output_value_paise"] == 36_000 and posted["journal_entry_id"] is None
    assert not [e for e in db.rows("journal_entries") if str(e.get("reference_no", "")).startswith("PRD-")]


def test_a_fifo_client_costs_the_components_from_the_oldest_layers():
    db, ids = _book("fifo")
    _stock(db, ids["Top"], 2, 20_000, "2026-04-01")      # ₹100
    _stock(db, ids["Top"], 2, 30_000, "2026-05-01")      # ₹150
    _stock(db, ids["Leg"], 8, 16_000)
    run = _draft(db, ids, costs=[], components=[{"component_item_id": ids["Top"], "quantity": "3"},
                                                {"component_item_id": ids["Leg"], "quantity": "8"}])
    posted = svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    assert posted["components"][0]["value_paise"] == 20_000 + 15_000, "two at ₹100 then one at ₹150"


def test_a_component_short_in_stock_is_refused_before_anything_moves():
    db, ids = _ready()
    run = _draft(db, ids, components=[{"component_item_id": ids["Top"], "quantity": "11"},
                                      {"component_item_id": ids["Leg"], "quantity": "8"}])
    with pytest.raises(HTTPException) as e:
        svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    assert e.value.status_code == 422 and f"Top: the run takes 11 and 10 was in stock on {day_text(DAY)}." in e.value.detail
    assert _rows(db, run["id"]) == [] and svc.get_run(db, FIRM, CLIENT, run["id"])["status"] == "draft"


def test_stock_received_after_the_run_date_does_not_cover_it():
    db, ids = _book()
    _stock(db, ids["Top"], 10, 100_000, "2026-07-01")
    _stock(db, ids["Leg"], 40, 80_000, "2026-04-01")
    run = _draft(db, ids)
    with pytest.raises(HTTPException) as e:
        svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    assert f"Top: the run takes 2 and 0 was in stock on {day_text(DAY)}." in e.value.detail


@pytest.mark.parametrize("change,words", [
    ("their_item", "Component line 2 names an item that is not in this client's catalogue."),
    ("service", "Component line 2 names Polishing, which is a service."),
    ("asset_account", "Conversion cost 1 names Bank Account, which is not an expense account."),
    ("their_account", "Conversion cost 1 names an account that is not this client's or the firm's."),
])
def test_a_draft_naming_what_is_not_the_clients_or_not_right_is_refused_in_words(change, words):
    db, ids = _ready()
    comps = [{"component_item_id": ids["Top"], "quantity": "2"}, {"component_item_id": ids["Leg"], "quantity": "8"}]
    costs = [{"account_id": ids["Factory wages"], "description": "Direct labour", "amount_paise": 1}]
    if change == "their_item":
        comps[1]["component_item_id"] = ids["their leg"]
    elif change == "service":
        comps[1]["component_item_id"] = ids["Polishing"]
    elif change == "asset_account":
        costs[0]["account_id"] = ids["Bank Account"]
    else:
        costs[0]["account_id"] = ids["their wages"]
    with pytest.raises(HTTPException) as e:
        _draft(db, ids, components=comps, costs=costs)
    assert e.value.status_code == 422 and words in e.value.detail
    assert db.rows("production_vouchers") == []


def test_a_draft_is_edited_and_deleted_only_while_it_is_a_draft():
    db, ids = _ready()
    run = _draft(db, ids)
    edited = svc.save_draft(db, FIRM, CLIENT, _payload(ids, quantity_produced="1", costs=[]), ACTOR, run_id=run["id"])
    assert (edited["voucher_no"], edited["quantity_produced"], edited["conversion_paise"]) == ("PRD-0001", "1", 0)
    svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    with pytest.raises(HTTPException) as e:
        svc.save_draft(db, FIRM, CLIENT, _payload(ids), ACTOR, run_id=run["id"])
    assert e.value.status_code == 409 and "no longer edited" in e.value.detail
    with pytest.raises(HTTPException) as e:
        svc.delete_draft(db, FIRM, CLIENT, run["id"])
    assert e.value.status_code == 409
    other = _draft(db, ids)
    assert svc.delete_draft(db, FIRM, CLIENT, other["id"])["deleted"] is True
    assert [r["id"] for r in db.rows("production_vouchers")] == [run["id"]]


def test_posting_a_posted_run_again_moves_nothing_more():
    db, ids = _ready()
    run = _draft(db, ids)
    svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    before = len(db.rows("inventory_stock_ledger")), len(db.rows("journal_entries"))
    again = svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    assert again["status"] == "posted" and (len(db.rows("inventory_stock_ledger")), len(db.rows("journal_entries"))) == before


def test_a_posting_that_stopped_is_finished_by_posting_again_and_moves_nothing_twice(monkeypatch):
    db, ids = _ready()
    run = _draft(db, ids)
    real = inv.record_stock_in

    def stop(*a, **k):
        raise RuntimeError("the connection dropped")
    monkeypatch.setattr(inv, "record_stock_in", stop)
    with pytest.raises(HTTPException) as e:
        svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    assert e.value.status_code == 500 and "Posting stopped at the finished goods" in e.value.detail
    stopped = svc.get_run(db, FIRM, CLIENT, run["id"])
    assert stopped["status"] == "posting" and "post the run again" in stopped["posting_stopped"]
    assert len(_rows(db, run["id"], "production_consumption")) == 2 and _rows(db, run["id"], "production_output") == []

    monkeypatch.setattr(inv, "record_stock_in", real)
    finished = svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    assert finished["status"] == "posted" and finished["posting_stopped"] is None
    assert len(_rows(db, run["id"], "production_consumption")) == 2, "the components were not taken out twice"
    assert finished["output_value_paise"] == 86_000 and len(_rows(db, run["id"], "production_output")) == 1


def test_a_movement_written_whose_id_was_not_recorded_is_adopted_not_written_again():
    db, ids = _ready()
    run = _draft(db, ids)
    # The request died after the first component's movement was written and before its id reached the line.
    inv.record_stock_out(db, firm_id=FIRM, client_id=CLIENT, service_catalogue_id=ids["Top"], movement_date=DAY, quantity="2",
                         movement_type="production_consumption", source_type="production_voucher", source_id=run["id"],
                         reference_no="PRD-0001")
    head, = db.rows("production_vouchers")
    head["status"] = "posting"
    posted = svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)
    assert posted["status"] == "posted" and len(_rows(db, run["id"], "production_consumption")) == 2
    assert posted["components"][0]["value_paise"] == 20_000


@pytest.mark.parametrize("call", ["get", "post", "delete", "edit"])
def test_another_clients_run_is_not_found_in_the_words_a_missing_one_gets(call):
    db, ids = _ready()
    run = _draft(db, ids)
    for client, run_id in ((OTHER, run["id"]), (CLIENT, "no-such-run")):
        with pytest.raises(HTTPException) as e:
            if call == "get":
                svc.get_run(db, FIRM, client, run_id)
            elif call == "post":
                svc.post_run(db, FIRM, client, run_id, ACTOR)
            elif call == "delete":
                svc.delete_draft(db, FIRM, client, run_id)
            else:
                svc.save_draft(db, FIRM, CLIENT, _payload(ids), ACTOR, run_id=run_id) if client == CLIENT else \
                    svc.save_draft(db, FIRM, client, _payload(ids), ACTOR, run_id=run_id)
        assert e.value.status_code in (404, 422), e.value.detail
        if e.value.status_code == 404:
            assert e.value.detail == "That production run was not found for this client."


def test_the_list_is_a_window_latest_first():
    db, ids = _ready()
    a = _draft(db, ids, production_date="2026-06-01")
    b = _draft(db, ids, production_date="2026-06-20")
    first = svc.list_runs(db, FIRM, CLIENT, limit=1)
    assert [r["id"] for r in first["runs"]] == [b["id"]] and first["has_more"] is True
    assert [r["id"] for r in svc.list_runs(db, FIRM, CLIENT, limit=5, offset=1)["runs"]] == [a["id"]]


def test_a_recipe_fills_the_run_scaled_to_the_quantity_made():
    from services import bill_of_materials_service as boms
    db, ids = _ready()
    recipe = boms.save_recipe(db, FIRM, CLIENT, {"finished_item_id": ids["Table"], "name": "Standard", "output_quantity": "1",
                                                  "components": [{"component_item_id": ids["Top"], "quantity": "1"},
                                                                 {"component_item_id": ids["Leg"], "quantity": "4"}]}, ACTOR)
    got = svc.recipe_lines(db, FIRM, CLIENT, recipe["id"], "3")
    assert [(c["component_item_name"], c["quantity"], c["rounded"]) for c in got["components"]] == [("Top", "3", False),
                                                                                                   ("Leg", "12", False)]
    assert got["rounded_note"] is None
    with pytest.raises(HTTPException) as e:
        _draft(db, ids, finished_item_id=ids["Top"], bill_of_materials_id=recipe["id"],
               components=[{"component_item_id": ids["Leg"], "quantity": "1"}])
    assert "The recipe named makes another item" in e.value.detail


def test_the_routes_ask_accounting_and_the_client_first_and_are_mounted_with_the_staff_guards():
    import ast
    import inspect
    import pathlib

    import routers.production as r
    tree = ast.parse(inspect.getsource(r))
    routes = {f.name: f for f in tree.body if isinstance(f, ast.FunctionDef) and f.decorator_list}
    assert len(routes) == 8
    for name, fn in routes.items():
        src = ast.unparse(fn).replace("'", '"')
        want = '"read"' if name.startswith(("list_", "get_", "production_recipe")) else '"write"'
        assert f'rbac("accounting", {want})' in src, name
        first = fn.body[1] if isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant) else fn.body[0]
        assert ast.unparse(first).startswith("assert_client_access("), name
    main = (pathlib.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    assert "app.include_router(production.router, dependencies=_STAFF)" in main


def test_a_run_dated_after_today_is_refused():
    from datetime import timedelta

    from core.ist_clock import ist_today
    db, ids = _ready()
    tomorrow = (ist_today() + timedelta(days=1)).isoformat()
    with pytest.raises(HTTPException) as e:
        _draft(db, ids, production_date=tomorrow)
    assert e.value.status_code == 422 and f"{day_text(tomorrow)} has not come yet" in e.value.detail


# ═════════════════════════════════════════════════════════════════════════════
# REVERSING A POSTED RUN
# ═════════════════════════════════════════════════════════════════════════════

def _held(db, item):
    rows = [r for r in db.rows("inventory_stock_ledger") if r.get("service_catalogue_id") == item]
    return (sum(Decimal(str(r["quantity_delta"])) for r in rows), sum(int(r["value_delta_paise"]) for r in rows))


def _posted(db, ids):
    run = _draft(db, ids)
    return svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)


def test_a_reversal_undoes_the_run_at_exactly_the_values_it_moved_in_both_ledgers():
    db, ids = _ready()
    before = {k: _held(db, ids[k]) for k in ("Top", "Leg", "Table")}
    run = _posted(db, ids)
    reversed_ = svc.reverse_run(db, FIRM, CLIENT, run["id"], "Recorded against the wrong item", ACTOR)
    assert (reversed_["status"], reversed_["reversal_reason"]) == ("reversed", "Recorded against the wrong item")
    assert {k: _held(db, ids[k]) for k in ("Top", "Leg", "Table")} == before, "every item is back where it was"
    assert sum(r["value_delta_paise"] for r in _rows(db, run["id"])) == 0, "the run and its reversal net to nothing"
    rev = [e for e in db.rows("journal_entries") if e.get("reversal_of") == run["journal_entry_id"]]
    assert len(rev) == 1 and reversed_["reversal_journal_entry_id"] == rev[0]["id"]
    lines = {ln["account_id"]: (ln["debit_paise"], ln["credit_paise"]) for ln in db.rows("journal_lines")
             if ln.get("journal_entry_id") == rev[0]["id"]}
    assert lines == {ids["Inventory"]: (0, 50_000), ids["Factory wages"]: (40_000, 0), ids["Power and fuel"]: (10_000, 0)}


def test_a_reversal_needs_a_reason_and_a_posted_run():
    db, ids = _ready()
    draft = _draft(db, ids)
    with pytest.raises(HTTPException) as e:
        svc.reverse_run(db, FIRM, CLIENT, draft["id"], "why", ACTOR)
    assert e.value.status_code == 409 and "A draft is deleted" in e.value.detail
    run = svc.post_run(db, FIRM, CLIENT, draft["id"], ACTOR)
    with pytest.raises(HTTPException) as e:
        svc.reverse_run(db, FIRM, CLIENT, run["id"], "  ", ACTOR)
    assert e.value.status_code == 422 and "Say why" in e.value.detail
    assert svc.get_run(db, FIRM, CLIENT, run["id"])["status"] == "posted"


def test_a_run_whose_goods_have_gone_is_not_reversed_and_says_which():
    db, ids = _ready()
    run = _posted(db, ids)
    inv.record_stock_out(db, firm_id=FIRM, client_id=CLIENT, service_catalogue_id=ids["Table"], movement_date=DAY, quantity="1",
                         movement_type="sale", source_type="sales_invoice", source_id="inv-1", reference_no="INV-1")
    with pytest.raises(HTTPException) as e:
        svc.reverse_run(db, FIRM, CLIENT, run["id"], "Wrong item", ACTOR)
    assert e.value.status_code == 422 and "Table: reversing takes back the 2 the run made, and 1" in e.value.detail
    assert svc.get_run(db, FIRM, CLIENT, run["id"])["status"] == "posted"
    assert [r for r in _rows(db, run["id"]) if r["movement_type"] == "production_reversal"] == []


def test_a_reversal_that_stopped_is_finished_by_asking_again_and_undoes_nothing_twice(monkeypatch):
    db, ids = _ready()
    run = _posted(db, ids)
    real = inv.record_stock_in

    def stop(*a, **k):
        raise RuntimeError("the connection dropped")
    monkeypatch.setattr(inv, "record_stock_in", stop)
    with pytest.raises(HTTPException) as e:
        svc.reverse_run(db, FIRM, CLIENT, run["id"], "Wrong item", ACTOR)
    assert "Reversing stopped at component line 1" in e.value.detail
    assert svc.get_run(db, FIRM, CLIENT, run["id"])["status"] == "reversing"
    monkeypatch.setattr(inv, "record_stock_in", real)
    done = svc.reverse_run(db, FIRM, CLIENT, run["id"], None, ACTOR)
    assert done["status"] == "reversed" and done["reversal_reason"] == "Wrong item", "the reason given first is kept"
    assert len([r for r in _rows(db, run["id"]) if r["movement_type"] == "production_reversal"]) == 3
    assert sum(r["value_delta_paise"] for r in _rows(db, run["id"])) == 0


def test_a_reversed_run_is_neither_posted_nor_reversed_again():
    db, ids = _ready()
    run = _posted(db, ids)
    svc.reverse_run(db, FIRM, CLIENT, run["id"], "Wrong item", ACTOR)
    count = len(db.rows("inventory_stock_ledger")), len(db.rows("journal_entries"))
    assert svc.post_run(db, FIRM, CLIENT, run["id"], ACTOR)["status"] == "reversed"
    assert svc.reverse_run(db, FIRM, CLIENT, run["id"], "again", ACTOR)["status"] == "reversed"
    assert (len(db.rows("inventory_stock_ledger")), len(db.rows("journal_entries"))) == count


def test_a_reversal_shortfall_sentence_is_said_at_the_date_and_today():
    assert D.reversal_shortfall("Table", "2", Decimal("1"), Decimal("5"), "2026-06-15", "2026-07-01").startswith(
        "Table: reversing takes back the 2 the run made, and 1 was in stock on 15 Jun 2026.")
    assert "is in stock today (01 Jul 2026)" in D.reversal_shortfall("Table", "2", Decimal("5"), Decimal("1"), "2026-06-15",
                                                                    "2026-07-01")
    assert D.reversal_shortfall("Table", "2", Decimal("2"), Decimal("2"), "2026-06-15", "2026-07-01") is None
