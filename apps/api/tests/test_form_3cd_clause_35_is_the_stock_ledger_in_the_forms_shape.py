"""Form 3CD clause 35 is the stock ledger laid out in the form's shape (POST-B-217, migration 815).

Clause 35 (Form 3CD as printed under Rule 6G, read in docs/compliance/sources/income-tax/form-3cd.txt) asks a trading concern for
each principal item's opening stock, purchases, sales, closing stock and shortage or excess, and a manufacturing concern for its
raw materials (with consumption, the yield of finished products and the percentage of yield) and its finished products and
by-products (with the quantity manufactured). What these tests hold:

* the year's movements are totalled by item and kind (`domain/reporting/stock_movement_totals`, the Python twin of migration 815),
  increases and decreases apart, the yields over POSTED runs only, and a run part-way through counted;
* each row adds up: closing = opening + purchases - sales - consumption + manufactured - shortage + excess + other;
* an item is placed by what the ledger shows it did: used by a run, a raw material; made by one, a product; neither, traded;
* the percentage of yield is not computed and says so, and a client with no stock item gets no answer rather than a nil;
* the CA's own clause 35 answer is kept beside the figures in the register and on the printed working paper.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from domain.income_tax import form_3cd as f3cd
from domain.income_tax import form_3cd_clause_35 as c35
from domain.reporting import form_3cd_document
from domain.reporting import stock_movement_totals as smt

START, END = "2025-04-01", "2026-03-31"
STEEL, BRACKET, OFFCUT, PAINT, PANEL = "i-steel", "i-bracket", "i-offcut", "i-paint", "i-panel"
NAMES = {
    STEEL: ("Steel sheet", "kg"), BRACKET: ("Bracket", "Nos"), OFFCUT: ("Offcuts", "kg"),
    PAINT: ("Paint (traded)", "ltr"), PANEL: ("Panel", "Nos"),
}


def mv(item, day, kind, qty, value=0):
    return {"service_catalogue_id": item, "movement_date": day, "movement_type": kind,
            "quantity_delta": str(qty), "value_delta_paise": str(value)}


def _position(closing: dict[str, str]) -> dict:
    return {"as_of": END, "items": [
        {"service_catalogue_id": i, "name": NAMES[i][0], "unit": NAMES[i][1], "qty_units": q} for i, q in closing.items()]}


# The year: 500 kg of steel held at the start; 1,000 kg bought, 20 returned; 900 kg used by three runs making 300 brackets with
# 50 kg of offcuts; one run of 100 kg reversed (its components back, its 30 brackets out); 270 brackets sold, 5 returned; a count
# found 4 kg short and 2 brackets over; paint traded throughout. One movement BEFORE the year sets the opening stock.
MOVEMENTS = [
    mv(STEEL, "2025-03-31", "purchase", 500, 50_000_00),
    mv(PAINT, "2025-03-15", "purchase", 40, 8_000_00),
    mv(STEEL, "2025-05-01", "purchase", 1000, 1_00_000_00),
    mv(STEEL, "2025-05-03", "purchase_return", -20, -2_000_00),
    mv(STEEL, "2025-06-01", "production_consumption", -400, -40_000_00),
    mv(BRACKET, "2025-06-01", "production_output", 130, 52_000_00),
    mv(OFFCUT, "2025-06-01", "production_output", 20, 400_00),
    mv(STEEL, "2025-07-01", "production_consumption", -400, -40_000_00),
    mv(BRACKET, "2025-07-01", "production_output", 140, 52_000_00),
    mv(OFFCUT, "2025-07-01", "production_output", 30, 600_00),
    mv(STEEL, "2025-08-01", "production_consumption", -100, -10_000_00),
    mv(BRACKET, "2025-08-01", "production_output", 30, 12_000_00),
    mv(STEEL, "2025-08-01", "production_reversal", 100, 10_000_00),
    mv(BRACKET, "2025-08-01", "production_reversal", -30, -12_000_00),
    mv(BRACKET, "2025-09-01", "sale", -270, -1_00_000_00),
    mv(BRACKET, "2025-09-05", "sale_return", 5, 1_850_00),
    mv(STEEL, "2026-01-10", "adjustment", -4, -400_00),
    mv(BRACKET, "2026-01-10", "adjustment", 2, 740_00),
    mv(PAINT, "2025-10-01", "purchase", 60, 12_000_00),
    mv(PAINT, "2025-11-01", "sale", -70, -14_000_00),
    mv(STEEL, "2026-04-02", "purchase", 999, 99_900_00),      # after the year: not in it
]
RUNS = [
    {"id": "r1", "production_date": "2025-06-01", "finished_item_id": BRACKET, "quantity_produced": "130", "status": "posted"},
    {"id": "r2", "production_date": "2025-07-01", "finished_item_id": BRACKET, "quantity_produced": "140", "status": "posted"},
    {"id": "r3", "production_date": "2025-08-01", "finished_item_id": BRACKET, "quantity_produced": "30", "status": "reversed"},
    {"id": "r4", "production_date": "2025-12-01", "finished_item_id": BRACKET, "quantity_produced": "10", "status": "posting"},
    {"id": "r5", "production_date": "2025-12-02", "finished_item_id": BRACKET, "quantity_produced": "10", "status": "draft"},
]
COMPONENTS = [
    {"production_voucher_id": "r1", "component_item_id": STEEL, "quantity": "400"},
    {"production_voucher_id": "r2", "component_item_id": STEEL, "quantity": "400"},
    {"production_voucher_id": "r3", "component_item_id": STEEL, "quantity": "100"},
    {"production_voucher_id": "r4", "component_item_id": STEEL, "quantity": "30"},
    {"production_voucher_id": "r5", "component_item_id": STEEL, "quantity": "30"},
]


def _closing() -> dict[str, str]:
    """The position at the year end, as `stock_position_as_at` sums it: every delta on or before 31 March."""
    out: dict[str, Decimal] = {}
    for m in MOVEMENTS:
        if m["movement_date"] <= END:
            out[m["service_catalogue_id"]] = out.get(m["service_catalogue_id"], Decimal("0")) + Decimal(m["quantity_delta"])
    return {k: str(v) for k, v in out.items()}


def _answer() -> dict:
    totals = smt.totals(MOVEMENTS, RUNS, COMPONENTS, START, END)
    return c35.quantitative_details(totals, _position(_closing()), START, END)


def _row(part: str, name: str) -> dict:
    rows = [r for r in _answer()[part] if r["item"] == name]
    assert len(rows) == 1, f"{name} is listed once in {part}"
    return rows[0]


# ── the totals ───────────────────────────────────────────────────────────────

def test_the_totals_keep_increases_and_decreases_apart_and_leave_out_what_is_outside_the_year():
    t = smt.totals(MOVEMENTS, RUNS, COMPONENTS, START, END)
    by = {(m["service_catalogue_id"], m["movement_type"]): m for m in t["movements"]}
    assert (STEEL, "purchase") in by and Decimal(by[(STEEL, "purchase")]["qty"]) == 1000, "the 2 April purchase is next year's"
    rev_steel, rev_bracket = by[(STEEL, "production_reversal")], by[(BRACKET, "production_reversal")]
    assert Decimal(rev_steel["increase_qty"]) == 100 and Decimal(rev_steel["decrease_qty"]) == 0
    assert Decimal(rev_bracket["decrease_qty"]) == 30 and Decimal(rev_bracket["increase_qty"]) == 0
    assert by[(STEEL, "production_consumption")]["movements"] == 3
    assert by[(STEEL, "production_consumption")]["value_paise"] == -90_000_00


def test_the_yields_are_over_posted_runs_only_and_a_run_part_way_is_counted():
    t = smt.totals(MOVEMENTS, RUNS, COMPONENTS, START, END)
    assert t["yields"] == [{"component_item_id": STEEL, "finished_item_id": BRACKET, "component_qty": "800",
                            "finished_qty": "270", "runs": 2}]
    assert t["runs_in_flight"] == 1, "the run still posting; a draft and a reversed run are neither"


# ── the clause ───────────────────────────────────────────────────────────────

def test_each_item_is_placed_by_what_the_ledger_shows_it_did():
    a = _answer()
    assert [r["item"] for r in a["manufacturing_concern_raw_materials"]] == ["Steel sheet"]
    assert [r["item"] for r in a["manufacturing_concern_finished_products_and_by_products"]] == ["Bracket", "Offcuts"]
    assert [r["item"] for r in a["trading_concern_goods_traded"]] == ["Paint (traded)"]


def test_a_raw_materials_row_is_the_forms_eight_particulars_and_adds_up():
    r = _row("manufacturing_concern_raw_materials", "Steel sheet")
    assert list(r) == ["item", "unit", "opening_stock", "purchases_during_the_year", "consumption_during_the_year",
                       "sales_during_the_year", "closing_stock", "yield_of_finished_products", "percentage_of_yield",
                       "shortage", "excess"]
    assert r["unit"] == "kg" and r["opening_stock"] == "500"
    assert r["purchases_during_the_year"] == "980", "a purchase return comes off the purchases"
    assert r["consumption_during_the_year"] == "800", "the reversed run's 100 kg came back"
    assert r["sales_during_the_year"] == "0" and r["shortage"] == "4" and r["excess"] == "0"
    assert r["closing_stock"] == "676" == str(500 + 980 - 800 - 4)
    assert r["yield_of_finished_products"] == [
        "Bracket: 270 Nos made by 2 runs that used 800 kg of this material"]
    assert r["percentage_of_yield"] == c35.PERCENTAGE_OF_YIELD_NOT_COMPUTED


def test_a_products_row_counts_what_was_made_less_what_a_reversal_took_out():
    r = _row("manufacturing_concern_finished_products_and_by_products", "Bracket")
    assert list(r) == ["item", "unit", "opening_stock", "purchases_during_the_year", "quantity_manufactured_during_the_year",
                       "sales_during_the_year", "closing_stock", "shortage", "excess"]
    assert r["opening_stock"] == "0" and r["quantity_manufactured_during_the_year"] == "270"
    assert r["sales_during_the_year"] == "265", "a sale return comes off the sales"
    assert r["excess"] == "2" and r["closing_stock"] == "7" == str(0 + 270 - 265 + 2)
    by_product = _row("manufacturing_concern_finished_products_and_by_products", "Offcuts")
    assert by_product["quantity_manufactured_during_the_year"] == "50" and by_product["closing_stock"] == "50"


def test_a_traded_goods_row_has_the_five_particulars_of_part_a():
    r = _row("trading_concern_goods_traded", "Paint (traded)")
    assert list(r) == ["item", "unit", "opening_stock", "purchases_during_the_year", "sales_during_the_year", "closing_stock",
                       "shortage", "excess"]
    assert (r["opening_stock"], r["purchases_during_the_year"], r["sales_during_the_year"], r["closing_stock"]) == \
        ("40", "60", "70", "30")


@pytest.mark.parametrize("seed", range(6))
def test_every_row_adds_up_whatever_the_movements(seed):
    """The identity, over generated ledgers: nothing a movement does can leave a row that does not foot."""
    import random
    rnd = random.Random(seed)
    kinds = ["opening", "purchase", "purchase_return", "purchase_reversal", "sale", "sale_return", "sale_reversal", "adjustment",
             "production_consumption", "production_output", "production_reversal", "transfer", "nrv_writedown", "something_new"]
    rows = [mv(rnd.choice([STEEL, BRACKET, PAINT]), f"2025-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}"
               if rnd.random() < 0.8 else "2024-12-01", rnd.choice(kinds), rnd.choice([-1, 1]) * rnd.randint(1, 50))
            for _ in range(60)]
    closing: dict[str, Decimal] = {}
    for m in rows:
        closing[m["service_catalogue_id"]] = closing.get(m["service_catalogue_id"], Decimal("0")) + Decimal(m["quantity_delta"])
    totals = smt.totals(rows, [], [], START, END)
    kinds_by = c35._kinds_by_item(totals["movements"])
    for item, close in closing.items():
        f = c35._figures(kinds_by.get(item, {}), close)
        assert f["opening"] + f["purchases"] - f["sales"] - f["consumption"] + f["manufactured"] - f["shortage"] + f["excess"] \
            + f["other"] == f["closing"], (item, f)


def test_an_item_made_and_used_is_listed_in_both_parts_and_named():
    rows = [mv(PANEL, "2025-05-01", "production_output", 10), mv(PANEL, "2025-06-01", "production_consumption", -8)]
    totals = smt.totals(rows, [], [], START, END)
    a = c35.quantitative_details(totals, _position({PANEL: "2"}), START, END)
    assert [r["item"] for r in a["manufacturing_concern_raw_materials"]] == ["Panel"]
    assert [r["item"] for r in a["manufacturing_concern_finished_products_and_by_products"]] == ["Panel"]
    assert a["trading_concern_goods_traded"] == []
    assert c35.INTERMEDIATE_NOTE.format(name="Panel") in a["gaps"]


def test_the_percentage_of_yield_is_not_computed_and_the_notes_say_why():
    a = _answer()
    assert c35.YIELD_NOTE in a["gaps"] and c35.PRINCIPAL_ITEMS_NOTE in a["gaps"] and c35.SHORTAGE_NOTE in a["gaps"]
    assert any("part-way through posting or reversal" in g for g in a["gaps"])


def test_a_client_with_no_production_says_part_b_is_the_cas():
    rows = [mv(PAINT, "2025-05-01", "purchase", 5)]
    a = c35.quantitative_details(smt.totals(rows, [], [], START, END), _position({PAINT: "5"}), START, END)
    assert a["manufacturing_concern_raw_materials"] == [] and a["manufacturing_concern_finished_products_and_by_products"] == []
    assert c35.NO_PRODUCTION_NOTE in a["gaps"] and c35.YIELD_NOTE not in a["gaps"]


def test_no_stock_item_is_no_answer_and_an_item_idle_all_year_with_nothing_held_is_left_out():
    assert c35.quantitative_details({"movements": [], "yields": []}, {"items": []}, START, END) is None
    rows = [mv(PAINT, "2024-05-01", "purchase", 5), mv(PAINT, "2024-06-01", "sale", -5)]
    a = c35.quantitative_details(smt.totals(rows, [], [], START, END), _position({PAINT: "0"}), START, END)
    assert a["trading_concern_goods_traded"] == []


def test_opening_stock_entered_during_the_year_counts_as_opening_and_is_named():
    rows = [mv(PAINT, "2025-09-01", "opening", 12), mv(PAINT, "2025-10-01", "sale", -2)]
    a = c35.quantitative_details(smt.totals(rows, [], [], START, END), _position({PAINT: "10"}), START, END)
    r = a["trading_concern_goods_traded"][0]
    assert r["opening_stock"] == "12" and r["purchases_during_the_year"] == "0" and r["closing_stock"] == "10"
    assert any("entered here as opening stock during the year" in n for n in r["notes"])


def test_a_movement_of_a_kind_the_rule_does_not_know_is_named_and_not_read_as_a_shortage():
    rows = [mv(PAINT, "2025-05-01", "purchase", 10), mv(PAINT, "2025-06-01", "something_new", -3)]
    a = c35.quantitative_details(smt.totals(rows, [], [], START, END), _position({PAINT: "7"}), START, END)
    r = a["trading_concern_goods_traded"][0]
    assert r["shortage"] == "0" and any("'something_new'" in n for n in r["notes"])


def test_a_quantity_is_shown_without_trailing_zeros_or_an_exponent():
    assert c35._shown(Decimal("100.000")) == "100" and c35._shown(Decimal("12.500")) == "12.5"
    assert c35._shown(Decimal("1E+3")) == "1000" and c35._shown(Decimal("0.000")) == "0"


# ── the register, the CA's answer beside the figures, and the working paper ─────────────────────────────────────────────────

def test_clause_35_is_derived_and_takes_the_cas_answer_beside_its_figures():
    clause = next(c for c in f3cd.CLAUSES if c.code == "35")
    assert clause.derivable and clause.ca_completes
    assert [c.code for c in f3cd.CLAUSES if c.ca_completes] == ["35"], "only a clause the books answer in part"


def test_the_register_keeps_a_saved_clause_35_answer_beside_the_figures():
    figures = _answer()
    reg = f3cd.build_register(client_id="c1", financial_year="2025-26", derived={"35": (figures, "the stock ledger")},
                              manual={"35": "Principal items: Steel sheet, Bracket. Yield 33.75%."}).to_dict()
    c = next(x for x in reg["clauses"] if x["code"] == "35")
    assert c["derived"] is True and c["value"] == figures and c["ca_completes"] is True
    assert c["ca_answer"] == "Principal items: Steel sheet, Bracket. Yield 33.75%."
    other = next(x for x in reg["clauses"] if x["code"] == "40")
    assert other["ca_completes"] is False and other["ca_answer"] is None


def test_with_no_figures_the_cas_clause_35_answer_is_the_answer():
    reg = f3cd.build_register(client_id="c1", financial_year="2025-26", derived={"35": (None, "No item is kept")},
                              manual={"35": "Typed by the CA"}).to_dict()
    c = next(x for x in reg["clauses"] if x["code"] == "35")
    assert c["derived"] is False and c["value"] == "Typed by the CA" and "No item is kept" in c["note"]


def test_the_working_paper_prints_the_cas_answer_under_the_figures_as_the_cas():
    reg = f3cd.build_register(client_id="c1", financial_year="2025-26", derived={"35": (_answer(), "the stock ledger")},
                              manual={"35": "Yield 33.75%"}).to_dict()
    reg["checklist_status"] = "draft"
    doc = form_3cd_document.form_3cd_document(reg)
    rows = [r.cells for r in doc.tables[0].rows]
    start = next(i for i, cells in enumerate(rows) if cells[0] == "35")
    assert rows[start][3] == form_3cd_document.FROM_THE_BOOKS
    mine = [cells for cells in rows[start + 1:] if cells[2] == "Yield 33.75%"]
    assert mine and mine[0][3] == form_3cd_document.RECORDED_BY_THE_CA and mine[0][0] == ""


# ── the service: the database function first, the twin where there is none ────────────────────────────────────────────────

class _Res:
    def __init__(self, data):
        self.data = data


class _Rpc:
    def __init__(self, payload):
        self.payload, self.calls = payload, []

    def rpc(self, name, args):
        self.calls.append((name, args))
        payload = self.payload[name]
        return type("Q", (), {"execute": lambda _self: _Res(payload)})()


def test_the_service_asks_the_database_function_for_the_years_totals():
    from services import stock_position_service
    want = {"movements": [], "yields": [], "runs_in_flight": 0}
    db = _Rpc({"stock_movement_totals": want})
    assert stock_position_service.movement_totals(db, "f1", "c1", START, END) == want
    assert db.calls == [("stock_movement_totals", {"p_firm": "f1", "p_client": "c1", "p_from": START, "p_to": END})]


def test_clause_35_in_the_register_reads_the_position_at_the_year_end_and_the_years_totals(monkeypatch):
    from services import form_3cd_service as svc
    from services import stock_position_service
    seen = {}

    def position(db, firm, client, as_of=None, item_id=None):
        seen["as_of"] = as_of
        return _position(_closing())

    def totals(db, firm, client, start, end):
        seen["window"] = (start, end)
        return smt.totals(MOVEMENTS, RUNS, COMPONENTS, start, end)

    monkeypatch.setattr(stock_position_service, "position", position)
    monkeypatch.setattr(stock_position_service, "movement_totals", totals)
    value, note = svc._clause_35(object(), "f1", "c1", "2025-26")
    assert seen == {"as_of": END, "window": (START, END)}
    assert value == _answer() and "percentage of yield is not computed" in note


def test_clause_35_with_no_stock_item_names_why_and_answers_nothing(monkeypatch):
    from services import form_3cd_service as svc
    from services import stock_position_service
    monkeypatch.setattr(stock_position_service, "position", lambda *a, **k: {"items": []})
    monkeypatch.setattr(stock_position_service, "movement_totals",
                        lambda *a, **k: {"movements": [], "yields": [], "runs_in_flight": 0})
    value, note = svc._clause_35(object(), "f1", "c1", "2025-26")
    assert value is None and "No item is kept in the stock ledger" in note
