"""Form 3CD clause 40's five ratios, each taken as the ICAI Guidance Note on Tax Audit (Revised 2023) takes it (POST-A-750).

Paragraphs 78.1 to 78.9, read from the file recorded in docs/compliance/sources/icai/README.md: which ratios a trader and a service provider
give (78.1), net profit before tax (78.3), stock-in-trade as finished goods only (78.4), and material consumed over the value of goods
produced (78.5, 78.6) with its working (78.7). What the business is and which ledgers are manufacturing ones are the CA's to record; nothing
is taken from a caption.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from domain.income_tax import form_3cd_clause_40 as c40
from domain.reporting import builders
from domain.reporting.model import Account, ProjectedLine
from services import clause_40_service as svc
from services import stock_position_service
from tests._schema_checked_db import SchemaCheckedDB

FIRM, CLIENT = "firm-1", "client-1"
USER = {"firm_id": FIRM, "id": "u1", "role": "Partner"}
L = 1_00_000_00                                     # one lakh, in paise

MARKS = {"wages": c40.WAGES, "power": c40.OTHER, "spares": c40.STORES}
NAMES = {"wages": "Factory wages", "power": "Power and fuel", "spares": "Machine spares", "yarn": "Yarn purchases", "yarn-stock": "Stock of yarn",
         "wip": "Work in progress", "rent": "Office rent"}


def _line(account, paise, caption="Other expenses"):
    return {"account_id": account, "amount_paise": paise, "schedule_iii_caption": caption}


def _stock(*rows):
    return {"items": [{"service_catalogue_id": i, "name": n, "value_paise": v} for i, n, v in rows]}


def _runs(**kw):
    return {"materials": [], "absorbed": [], "used_items": [], "made_items": [], "runs_in_flight": 0, **kw}


def _ratio(**kw):
    given = {"lines": [_line("wages", 3 * L), _line("power", 1 * L), _line("spares", 1 * L), _line("rent", 9 * L)], "marks": MARKS, "names": NAMES,
             "production": _runs(materials=[{"item_id": "yarn-item", "value_paise": 5 * L}], used_items=["yarn-item"], made_items=["cloth"]),
             "opening_position": _stock(), "closing_position": _stock(), "stocks": {}, **kw}
    return c40.material_ratio(**given)


# ── material consumed / finished goods produced ──────────────────────────────

def test_the_ratio_is_the_guidance_notes_own_formula():
    out = _ratio(stocks={"wip": (2 * L, 1 * L)}, marks={**MARKS, "wip": c40.IN_PROCESS})
    # Materials 5 (from runs) and stores 1 over 5 + 1 + wages 3 + other 1, plus opening 2 less closing 1.
    assert out["material_consumed_paise"] == 6 * L and out["finished_goods_produced_paise"] == 11 * L
    assert out["material_to_goods_produced_bps"] == 6 * 10_000 // 11 and out["gaps"] == []
    said = "\n".join(out["working"])
    for words in ("Raw materials consumed: ₹5,00,000.00 (used by production runs ₹5,00,000.00)", "Wages: ₹3,00,000.00 (Factory wages ₹3,00,000.00)",
                  "Add opening stock in process: ₹2,00,000.00", "Less closing stock in process: ₹1,00,000.00", "Finished goods produced: ₹11,00,000.00"):
        assert words in said, words
    assert "Office rent" not in said


def test_material_bought_on_a_purchase_ledger_is_what_was_bought_plus_the_fall_in_its_stock():
    out = _ratio(lines=[_line("yarn", 10 * L), _line("wages", 3 * L)], production=_runs(), stocks={"yarn-stock": (1 * L, 2 * L)},
                 marks={"yarn": c40.RAW, "yarn-stock": c40.RAW, "wages": c40.WAGES})
    assert out["material_consumed_paise"] == 9 * L and out["finished_goods_produced_paise"] == 12 * L


def test_what_runs_took_into_the_goods_is_put_back_on_the_ledger_it_came_from():
    # Wages of 3 were booked, 2 of them were taken into goods by production runs, so the ledger shows 1 and the wages are still 3.
    out = _ratio(lines=[_line("wages", 1 * L)], production=_runs(materials=[{"item_id": "y", "value_paise": 5 * L}], used_items=["y"], made_items=["c"],
                                                                 absorbed=[{"account_id": "wages", "paise": 2 * L}, {"account_id": "power", "paise": 1 * L}]),
                 marks={"wages": c40.WAGES})
    assert out["finished_goods_produced_paise"] == 8 * L
    assert any("took costs from Power and fuel, which is not marked" in g for g in out["gaps"])


def test_an_item_one_run_makes_and_another_uses_is_stock_in_process_and_named():
    out = _ratio(production=_runs(materials=[{"item_id": "yarn-item", "value_paise": 5 * L}, {"item_id": "grey", "value_paise": 7 * L}],
                                  used_items=["yarn-item", "grey"], made_items=["cloth", "grey"]),
                 opening_position=_stock(("grey", "Grey cloth", 1 * L), ("cloth", "Cloth", 8 * L)),
                 closing_position=_stock(("grey", "Grey cloth", 3 * L), ("cloth", "Cloth", 6 * L)))
    # The 7 of grey cloth used is not raw material again, and its stock is in process: 5 + 1 + 3 + 1 + 1 - 3.
    assert out["material_consumed_paise"] == 6 * L and out["finished_goods_produced_paise"] == 8 * L
    assert any("counted as stock in process: Grey cloth" in g for g in out["gaps"])


@pytest.mark.parametrize("marks", [{}, {"spares": c40.STORES}, {"yarn": c40.RAW}])
def test_with_no_wages_or_expense_marked_there_is_no_ratio(marks):
    assert _ratio(marks=marks) == {"gaps": [c40.NOTHING_MARKED]}


def test_a_part_nobody_marked_is_named_and_not_called_nil():
    gaps = " ".join(_ratio(marks={"wages": c40.WAGES})["gaps"])
    assert "Other manufacturing expenses (not depreciation): no ledger is marked" in gaps and "No ledger is marked as stock in process" in gaps


def test_unread_production_and_a_run_part_way_are_said():
    assert "could not be read" in _ratio(production=None)["gaps"][0]
    assert any("1 production run is part-way" in g for g in _ratio(production=_runs(runs_in_flight=1))["gaps"])


def test_a_value_that_does_not_come_to_a_figure_has_its_working_and_no_ratio():
    out = _ratio(lines=[], production=_runs(), marks={**MARKS, "wip": c40.IN_PROCESS}, stocks={"wip": (0, 4 * L)})
    assert "material_to_goods_produced_bps" not in out and out["working"] and "does not come to a figure" in out["gaps"][-1]


# ── stock-in-trade and net profit ────────────────────────────────────────────

def test_stock_in_trade_leaves_out_what_production_uses():
    held = _stock(("yarn-item", "Yarn", 4 * L), ("cloth", "Cloth", 6 * L))
    value, said = c40.stock_in_trade(held, _runs(used_items=["yarn-item"], made_items=["cloth"]), c40.MANUFACTURING)
    assert value == 6 * L and "₹4,00,000.00 of stock that production runs use is left out (Yarn)" in said
    assert c40.stock_in_trade(held, _runs(), c40.TRADING) == (10 * L, None)


def test_a_manufacturer_with_no_run_posted_has_no_stock_ratio():
    value, said = c40.stock_in_trade(_stock(("a", "A", L)), _runs(), c40.MANUFACTURING)
    assert value is None and "does not show which items are raw materials" in said


def test_net_profit_is_before_tax():
    assert c40.net_profit_before_tax(7 * L, [_line("rent", L), _line("tax", 3 * L, "Tax expense")]) == 10 * L


# ── through the service ──────────────────────────────────────────────────────

ACCOUNTS = {"sales": Account("sales", "4000", "Sales", "Revenue", "Sales"),
            "wages": Account("wages", "5100", "Factory wages", "Expense", "Wages"),
            "tax": Account("tax", "7000", "Income tax", "Expense", "Income Tax")}


class _Reporting:
    def profit_loss(self, _firm, _client, start, end, basis="accrual"):
        lines = [ProjectedLine("sales", 0, 20 * L), ProjectedLine("wages", 3 * L, 0), ProjectedLine("tax", 2 * L, 0)]
        return builders.profit_loss(lines, ACCOUNTS, start, end, basis)

    def trial_balance(self, _firm, _client, _day, start_date=None):
        return {"lines": [{"account_id": "wip", "opening_debit_paise": 2 * L, "opening_credit_paise": 0, "total_debit_paise": 1 * L, "total_credit_paise": 0}]}


@pytest.fixture
def books(monkeypatch):
    chart = [("wages", "5100", "Factory wages", "Expense", "Wages", None), ("power", "5200", "Power", "Expense", "Direct Expenses", None),
             ("dep", "6000", "Depreciation", "Expense", "Depreciation", None), ("wip", "1210", "Work in progress", "Asset", "Inventory", None),
             ("stock", "1202", "Inventory", "Asset", "Inventory", "inventory"), ("cogs", "5000", "Cost of Goods Sold", "Expense", "Cost of Goods Sold", "cogs"),
             ("bank", "1000", "Bank", "Asset", "Bank", None), ("tax", "7000", "Income tax", "Expense", "Income Tax", None)]
    db = SchemaCheckedDB({
        "clients": [{"id": CLIENT, "firm_id": FIRM, "clause_40_concern": None}], "manufacturing_ledgers": [],
        "chart_of_accounts": [{"id": i, "firm_id": FIRM, "client_id": CLIENT, "account_code": c, "account_name": n, "account_type": t, "account_subtype": s,
                               "schedule_iii_mapping": None, "system_account_key": k, "is_active": True} for i, c, n, t, s, k in chart]})
    # The shared ledgers are asked for beside the client's own, which this double's filters cannot say in one call.
    monkeypatch.setattr(svc, "_accounts", lambda *_a: db.rows["chart_of_accounts"])
    monkeypatch.setattr(svc, "production_totals", lambda *_a: _runs(materials=[{"item_id": "y", "value_paise": 5 * L}], used_items=["y"], made_items=["c"]))
    monkeypatch.setattr(stock_position_service, "position", lambda *_a, **_k: _stock(("y", "Yarn", L), ("c", "Cloth", 4 * L)))
    # Its query reads the entry through the line, which this double does not follow; tests/test_the_head_of_an_account_is_the_cas_... drives it.
    monkeypatch.setattr(stock_position_service, "ledgers_opened_in", lambda *_a: ({}, None))
    monkeypatch.setattr("services.reporting_engine.scoped_reporting_service", lambda _user: _Reporting())
    return db


def _mark(db, account, part):
    return svc.record_ledger(db, firm_id=FIRM, client_id=CLIENT, account_id=account, part=part, recorded_by="u1")


def _this_year(db):
    return svc.answer(db, FIRM, CLIENT, "2025-26", USER)[0]["this_year"]


def test_a_manufacturer_with_its_ledgers_marked_gets_all_five_and_both_years(books):
    svc.record_concern(books, firm_id=FIRM, client_id=CLIENT, concern="manufacturing")
    assert _mark(books, "wages", "wages") == {"part": None} and _mark(books, "wip", "in_process") == {"part": None}
    value, note = svc.answer(books, FIRM, CLIENT, "2025-26", USER)
    this = value["this_year"]
    # 5 of yarn over 5 + 3 of wages + 2 opening - 1 closing in process.
    assert (this["material_consumed_paise"], this["finished_goods_produced_paise"]) == (5 * L, 9 * L)
    assert this["net_profit_before_tax_paise"] == 17 * L and this["stock_in_trade_paise"] == 4 * L
    assert value["preceding_year"]["material_to_goods_produced_bps"] == this["material_to_goods_produced_bps"]
    assert c40.PRECEDING_YEAR in value["gaps"] and "Guidance Note" in note
    assert any("₹3,00,000.00 of the ledgers marked as manufacturing costs after gross profit" in g for g in this["gaps"])


def test_work_in_progress_brought_over_as_an_opening_balance_is_opening_work_in_progress(books, monkeypatch):
    """A client who joined on 1 April holds nothing on the day before, so what it brought was in neither end and the goods made came out short of it."""
    svc.record_concern(books, firm_id=FIRM, client_id=CLIENT, concern="manufacturing")
    _mark(books, "wages", "wages"), _mark(books, "wip", "in_process")
    before = _this_year(books)["finished_goods_produced_paise"]
    monkeypatch.setattr(stock_position_service, "ledgers_opened_in", lambda *_a: ({"wip": 3 * L}, "2025-04-01"))
    assert _this_year(books)["finished_goods_produced_paise"] == before + 3 * L


def test_an_item_entered_as_opening_stock_in_the_year_is_in_the_opening_position(monkeypatch):
    monkeypatch.setattr(stock_position_service, "position", lambda *_a, **_k: {"as_of": "2025-03-31", "items": [
        {"service_catalogue_id": "y", "name": "Yarn", "qty_units": "2", "value_paise": 10}], "total_value_paise": 10, "total_items": 1})
    monkeypatch.setattr(stock_position_service, "movement_totals", lambda *_a: {"movements": [
        {"service_catalogue_id": "y", "movement_type": "opening", "qty": "1.5", "value_paise": 5}, {"service_catalogue_id": "g", "movement_type": "opening", "qty": "4", "value_paise": 40},
        {"service_catalogue_id": "g", "movement_type": "purchase", "qty": "9", "value_paise": 90}]})
    opened = stock_position_service.opening_position(None, FIRM, CLIENT, "2025-04-01", "2026-03-31")
    assert {r["service_catalogue_id"]: (r["qty_units"], r["value_paise"]) for r in opened["items"]} == {"y": ("3.5", 15), "g": ("4", 40)} and opened["total_value_paise"] == 55


def test_a_trader_is_not_asked_the_material_ratio_and_a_service_provider_only_two(books):
    svc.record_concern(books, firm_id=FIRM, client_id=CLIENT, concern="trading")
    this = _this_year(books)
    assert "gross_profit_paise" in this and "stock_in_trade_paise" in this and "working" not in this
    svc.record_concern(books, firm_id=FIRM, client_id=CLIENT, concern="services")
    assert set(_this_year(books)) == {"financial_year", "turnover_paise", "net_profit_before_tax_paise", "net_profit_to_turnover_bps", "gaps"}


def test_only_ledgers_that_can_be_a_part_are_offered_and_the_others_are_refused_with_why(books):
    offered = {r["account_id"]: r for r in svc.setup(books, FIRM, CLIENT)["ledgers"]}
    assert set(offered) == {"wages", "power", "wip"}
    for account, part, words in (("dep", "other_expenses", "Depreciation is left out"), ("cogs", "raw_materials", "cost of what was sold"),
                                 ("stock", "in_process", "every kind of stock together"), ("bank", "in_process", "Only an expense ledger or a stock ledger"),
                                 ("wages", "in_process", "Stock in process is an asset"), ("wip", "wages", "A stock ledger can be raw materials")):
        with pytest.raises(HTTPException) as said:
            _mark(books, account, part)
        assert said.value.status_code == 422 and words in said.value.detail, account
    # A chart nobody has keyed: the posting finds these two by their standard names, so the names answer here too.
    for row in books.rows["chart_of_accounts"]:
        row["system_account_key"] = None
    assert {r["account_id"] for r in svc.setup(books, FIRM, CLIENT)["ledgers"]} == {"wages", "power", "wip"}
    with pytest.raises(HTTPException) as said:
        _mark(books, "somebody-elses", "wages")
    assert said.value.status_code == 404


def test_a_mark_is_replaced_and_taken_away_and_what_it_was_is_returned(books):
    _mark(books, "wages", "wages")
    assert _mark(books, "wages", "other_expenses") == {"part": "wages"}
    assert [(r["account_id"], r["part"]) for r in books.rows["manufacturing_ledgers"]] == [("wages", "other_expenses")]
    assert _mark(books, "wages", None) == {"part": "other_expenses"} and books.rows["manufacturing_ledgers"] == []


def test_the_routes_ask_for_the_client_first_and_log_who_marked_what(books, monkeypatch):
    from routers import income_tax
    from models import income_tax_requests
    from tests import seams
    logged = []
    seams.put(monkeypatch, "income_tax", "_db", lambda: books)
    seams.put(monkeypatch, "income_tax", "log_event", lambda *a, **k: logged.append((a, k)))
    seams.put(monkeypatch, "income_tax", "assert_client_access", lambda *_a: None)
    who = {**USER, "auth_user_id": "auth-1", "email": "p@f.in"}
    out = income_tax.record_clause_40_concern(income_tax_requests.Clause40ConcernIn(client_id=CLIENT, concern="manufacturing"), who)
    assert out["data"]["concern"] == "manufacturing"
    out = income_tax.record_clause_40_ledger(income_tax_requests.Clause40LedgerIn(client_id=CLIENT, account_id="wages", part="wages"), who)
    assert next(r for r in out["data"]["ledgers"] if r["account_id"] == "wages")["part"] == "wages"
    assert [k["actor_id"] for _, k in logged] == ["auth-1", "auth-1"]
    assert logged[1][0] == (FIRM, "manufacturing_ledger", "wages", "update") and logged[1][1]["new_data"] == {"client_id": CLIENT, "part": "wages"}

    def refuse(*_a):
        raise HTTPException(status_code=404, detail="Client not found")
    seams.put(monkeypatch, "income_tax", "assert_client_access", refuse)
    for call in (lambda: income_tax.clause_40_setup(CLIENT, who),
                 lambda: income_tax.record_clause_40_ledger(income_tax_requests.Clause40LedgerIn(client_id=CLIENT, account_id="wages"), who)):
        with pytest.raises(HTTPException):
            call()
    assert books.rows["manufacturing_ledgers"][0]["part"] == "wages"
