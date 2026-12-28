"""ITR-6 of a company recorded as following Ind AS is laid out in the form's Ind AS parts, never in the Division I parts the portal closes to
it (POST-B-342; the portal's validation rules 13 and 14 for assessment year 2026-27).

Held here: every box is in the Department's own schema, every line of Division II is in one box or listed with its reason, the figures tie to
the ledger, and which of the two layouts a return gets is what is recorded of the company and the year.
"""
from __future__ import annotations

import pytest

from domain.income_tax import books_schedules as books, books_schedules_ind_as as B, itr_schema
from domain.reporting import ind_as, year_end_lines as ye
from services import ind_as_service, itr_books_schedules_service as service
from tests.e2e_harness import FakeDB

PATHS = [p for slot in (*B.LIABILITY_SLOTS, *B.ASSET_SLOTS, *B.PL_SLOTS) for p in (slot.path, *(part.path for part in slot.parts))]
GROUPS = [slot.group for slot in (*B.LIABILITY_SLOTS, *B.ASSET_SLOTS, *B.PL_SLOTS) if slot.group]

# (account, year-end line, balance): a sheet of 12,00,000 a side with every awkward line in it.
BOOKS = [
    ("Plant", "tangible_assets", 4_00_000_00), ("Software", "intangible_assets", 50_000_00), ("Bank", "cash_and_bank", 3_00_000_00),
    ("Debtors", "trade_receivables", 2_50_000_00), ("Prepaid Rent", "other_current_assets", 20_000_00), ("TDS Receivable", "other_current_assets", 80_000_00),
    ("Loans & Advances", "short_term_loans_and_advances", 1_00_000_00),
    ("Equity", "share_capital", 5_00_000_00), ("Bank Loan", "long_term_borrowings", 1_50_000_00), ("Creditors", "trade_payables", 90_000_00),
    ("Lease Liability", "other_current_liabilities", 60_000_00), ("GST Payable", "other_current_liabilities", 40_000_00),
    ("Sales", "revenue_from_operations", 10_00_000_00), ("Interest Received", "other_income", 30_000_00),
    ("Purchases", "purchases_of_stock_in_trade", 5_00_000_00), ("Salaries", "employee_benefit_expense", 1_50_000_00),
    ("Bank Interest", "finance_costs", 20_000_00), ("Depreciation", "depreciation_and_amortisation", 40_000_00), ("Rent", "other_expenses", 60_000_00),
    ("Fire Loss", "other_expenses", 25_000_00), ("Actuarial Gain", "other_income", 15_000_00), ("Closed Unit", "other_income", 35_000_00),
    ("Tax", "current_tax", 70_000_00), ("Tax on Gain", "current_tax", 5_000_00),
]
CHOSEN = {"Fire Loss": "exceptional_items", "Actuarial Gain": "oci_not_reclassified", "Tax on Gain": "oci_not_reclassified_tax",
          "Closed Unit": "discontinued_operations"}
PROFIT = 2_10_000_00                      # the ledger's: income 10,80,000 less costs 7,95,000 less tax 75,000


def _statements() -> dict:
    def of(lines):
        out = dict.fromkeys(lines, 0)
        for _, line, paise in BOOKS:
            if line in out:
                out[line] += paise
        return out
    funds, assets, income, expenses = (of(x) for x in (ye.BS_EQUITY_LIABILITY_LINES, ye.BS_ASSET_LINES, ye.PL_INCOME_LINES, ye.PL_EXPENSE_LINES))
    funds["reserves_and_surplus"] += PROFIT + 1_50_000_00
    tax = of(ye.PL_TAX_LINES)
    return {"fy_start": "2025-04-01", "fy_end": "2026-03-31", "trial_balance_hash": "h",
            "balance_sheet": {"equity_and_liabilities": funds, "assets": assets, "total_equity_and_liabilities_paise": sum(funds.values()),
                              "total_assets_paise": sum(assets.values()), "is_balanced": True},
            "profit_loss": {"income": income, "expenses": expenses, "current_tax_paise": tax["current_tax"], "deferred_tax_paise": 0,
                            "profit_before_tax_paise": sum(income.values()) - sum(expenses.values()),
                            "profit_after_tax_paise": sum(income.values()) - sum(expenses.values()) - tax["current_tax"]},
            "accounts": [{"account_id": a, "schedule_line": line, "balance_paise": p} for a, line, p in BOOKS]}


def _placed(statements: dict) -> ind_as.Placed:
    return ind_as.place_year(statements, {a: {"client_id": "c1", "account_code": "", "account_name": a, "account_subtype": "",
                                              "ind_as_line": CHOSEN.get(a)} for a, _, _ in BOOKS})


def _assemble(**kw) -> dict:
    statements = _statements()
    return B.assemble(assessment_year="2026-27", financial_year="2025-26", statements=statements, placed=_placed(statements), **kw)


def _boxes(out: dict) -> dict[str, int]:
    slots = out["balance_sheet"]["liability_slots"] + out["balance_sheet"]["asset_slots"] + out["profit_loss"]["slots"]
    return {s["key"]: s["amount_paise"] for s in slots}


# ── the boxes ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", PATHS)
def test_every_box_is_a_whole_number_in_the_departments_schema(path):
    node = itr_schema.resolve("ITR-6", books.root_path("ITR-6", path))
    assert node is not None and node.get("type") == "integer", path


@pytest.mark.parametrize("path", GROUPS)
def test_every_group_the_parts_are_keyed_under_is_an_object_in_the_schema(path):
    node = itr_schema.resolve("ITR-6", books.root_path("ITR-6", path))
    assert node is not None and node.get("properties"), path


def test_no_box_is_a_division_i_one_and_no_two_lines_share_a_box():
    assert all(p.startswith(("PARTA_BSIndAS.", "PARTA_PLIndAS.")) for p in PATHS)
    assert len(PATHS) == len(set(PATHS))


def test_every_line_of_division_ii_is_in_one_box_or_listed_with_its_reason():
    placed = [n for slot in (*B.LIABILITY_SLOTS, *B.ASSET_SLOTS, *B.PL_SLOTS) for n in slot.lines]
    listed = [u.line for u in (*B.BS_UNPLACED, *B.PL_UNPLACED)]
    assert sorted(placed + listed) == sorted(ind_as.CODES)
    assert all(u.question for u in (*B.BS_UNPLACED, *B.PL_UNPLACED))


# ── the figures ──────────────────────────────────────────────────────────────

def test_the_return_ties_to_the_ledger_and_shows_what_it_could_not_place():
    out = _assemble()
    assert out["tie_out"]["ok"] is True and out["tie_out"]["difference_paise"] == out["tie_out"]["lines_misplaced"] == 0
    assert out["framework"] == B.FRAMEWORK and out["balance_sheet"]["layout"] == B.LAYOUT
    boxes = _boxes(out)
    assert boxes["property_plant_and_equipment"] == 4_00_000_00 and boxes["current_tax_assets"] == 80_000_00
    assert boxes["other_current_assets"] == 20_000_00 and boxes["other_current_liabilities"] == 40_000_00
    assert boxes["other_equity"] == PROFIT + 1_50_000_00
    listed = {u["line"]: u["amount_paise"] for u in out["balance_sheet"]["unplaced"]}
    assert listed == {"non_current_lease_liabilities": 0, "current_lease_liabilities": 60_000_00, "open:short_term_loans_and_advances": 1_00_000_00}
    assert any("1 account is not placed" in g for g in out["gaps"])
    assert out["balance_sheet"]["reconciliation"]["difference_paise"] == 0


def test_the_forms_own_profit_figures_hold_what_it_has_no_row_for():
    out = _assemble()["profit_loss"]
    figures = {c["label"]: c["amount_paise"] for c in out["checks"]}
    # Item 53 is struck from the form's own heads, so the fire loss and the closed unit's income are inside it.
    assert figures["Profit before tax"] == 10_65_000_00 - 7_95_000_00
    assert figures["Profit after tax"] == 10_65_000_00 - 7_95_000_00 - 70_000_00
    assert figures["Total comprehensive income"] == PROFIT
    listed = {u["line"]: u["amount_paise"] for u in out["unplaced"]}
    assert listed["exceptional_items"] == 25_000_00 and listed["discontinued_operations"] == 35_000_00


def test_the_tax_on_other_comprehensive_income_is_keyed_with_the_sign_the_forms_total_needs():
    """Rule 159: the total (61A viii) is the sum of the rows, the tax row among them, so a charge is a minus figure."""
    slot = next(s for s in _assemble()["profit_loss"]["slots"] if s["key"] == "oci_not_reclassified")
    assert slot["amount_paise"] == 10_000_00
    assert [(p["amount_paise"], p["json_path"].split(".")[-1]) for p in slot["parts"]] == [(-5_000_00, "IncomeTaxNotPnL")]
    assert slot["not_split_paise"] == 15_000_00


def test_the_registers_cost_and_depreciation_are_used_only_where_each_line_ties():
    classes = [{"asset_class": "Plant", "closing_gross_paise": 5_00_000_00, "closing_accum_paise": 1_00_000_00, "closing_net_paise": 4_00_000_00},
               {"asset_class": "Software", "closing_gross_paise": 70_000_00, "closing_accum_paise": 20_000_00, "closing_net_paise": 50_000_00}]
    register = {"gross": 5_70_000_00, "accumulated": 1_20_000_00, "net": 4_50_000_00, "split_known": True, "classes": classes,
                "ledger_lines": {"Plant": "tangible_assets", "Software": "intangible_assets"}}
    parts = {p["json_path"].split(".")[-1]: p["amount_paise"] for s in _assemble(register=register)["balance_sheet"]["asset_slots"] for p in s["parts"]}
    assert parts == {"GrossBlock": 5_00_000_00, "Depreciation": 1_00_000_00, "OthIntAstGrossBlock": 70_000_00, "OthIntAstAmortisation": 20_000_00}
    off = _assemble(register={**register, "gross": 6_00_000_00, "net": 4_80_000_00})
    assert all(p["amount_paise"] is None for s in off["balance_sheet"]["asset_slots"] for p in s["parts"])


def test_a_line_left_out_of_the_boxes_fails_the_tie_out(monkeypatch):
    monkeypatch.setattr(B, "ASSET_SLOTS", tuple(s for s in B.ASSET_SLOTS if s.key != "trade_receivables"))
    tie = _assemble()["tie_out"]
    assert tie["ok"] is False and tie["lines_misplaced"] == 1 and tie["difference_paise"] > 0


# ── the heads of the return (POST-A-956) ───────────────────────────────────────

HEADS = {"Sales": "sale_of_goods", "Interest Received": "interest_income", "Salaries": "salaries_and_wages", "Rent": "rents", "Bank Interest": None}


def _by_head(heads: dict, stock=None) -> dict:
    statements = _statements()
    placed = _placed(statements)
    accounts = [{**a, "name": a["account_id"], "itr_head": heads.get(a["account_id"])} for a in statements["accounts"]]
    given = B.profit_loss_by_head(placed, accounts, stock, "2026-27")
    return B.assemble(assessment_year="2026-27", financial_year="2025-26", statements=statements, placed=placed, by_head=given)


def _everything(pl: dict) -> dict[str, int]:
    found = {}
    for s in pl["slots"]:
        for b in [s, *s["parts"]]:
            found[b["json_path"].split("ITR6.")[-1]] = b["amount_paise"]
    return found


def test_a_head_fills_its_box_on_the_ind_as_accounts_and_the_books_still_tie():
    out = _by_head(HEADS)
    pl = out["profit_loss"]
    boxes = _everything(pl)
    assert boxes["TradingAccountIndAS.SaleOfGoods"] == 10_00_000_00
    assert boxes["PARTA_PLIndAS.CreditsToPL.OthIncome.InterestInc"] == 30_000_00
    assert boxes["PARTA_PLIndAS.DebitsToPL.DebitPlAcnt.RentExpdr"] == 60_000_00
    assert out["tie_out"]["ok"] is True, out["tie_out"]
    assert pl["by_head"] is True and pl["reconciliation"]["boxes_difference_paise"] == 0


def test_no_box_filled_by_a_head_is_a_division_i_one_and_each_is_in_the_schema():
    for path in _everything(_by_head(HEADS)["profit_loss"]):
        assert path.split(".")[0].endswith("IndAS"), path
        assert itr_schema.resolve("ITR-6", f"ITR.ITR6.{path}") is not None, path


def test_what_the_ca_put_in_other_comprehensive_income_or_a_closed_unit_is_in_no_head():
    given = _by_head({**HEADS, "Actuarial Gain": "interest_income", "Closed Unit": "rent_income"})["profit_loss"]
    boxes = _everything(given)
    assert boxes["PARTA_PLIndAS.CreditsToPL.OthIncome.InterestInc"] == 30_000_00 and "PARTA_PLIndAS.CreditsToPL.OthIncome.RentInc" not in boxes
    assert {u["line"]: u["amount_paise"] for u in given["unplaced"]}["discontinued_operations"] == 35_000_00
    assert next(s for s in given["slots"] if s["key"] == "oci_not_reclassified")["amount_paise"] == 10_000_00


def test_an_expense_moved_to_exceptional_items_keeps_its_figure_there():
    listed = {u["line"]: u["amount_paise"] for u in _by_head(HEADS)["profit_loss"]["unplaced"]}
    assert listed["exceptional_items"] == 25_000_00


def test_the_stock_at_the_two_ends_of_the_year_is_shown_as_the_form_asks():
    from domain.income_tax.books_profit_loss import Stock
    out = _by_head({**HEADS, "Purchases": "cost_of_goods_sold"}, Stock(opening_finished=1_00_000_00, closing_finished=1_50_000_00))
    boxes = _everything(out["profit_loss"])
    assert boxes["TradingAccountIndAS.OpngStckOfFinishedStcks"] == 1_00_000_00 and boxes["TradingAccountIndAS.ClsngStckOfFinishedStcks"] == 1_50_000_00
    assert boxes["TradingAccountIndAS.Purchases"] == 5_50_000_00 and out["tie_out"]["ok"] is True
    assert {c["label"]: c["amount_paise"] for c in out["profit_loss"]["checks"]}["Gross profit, from what is placed so far"] == 5_00_000_00


def test_the_list_of_other_income_takes_the_names_of_the_ind_as_part():
    given = _by_head({"Interest Received": "other_income_by_nature"})["profit_loss"]
    lists = [b for s in given["slots"] for b in [s, *s["parts"]] if b.get("named_by")]
    assert [b["named_by"] for b in lists] == [["OthersDesc", "OthersAmount"]]
    rows = itr_schema.resolve("ITR-6", lists[0]["json_path"])["items"]
    schema = itr_schema.load_schema("ITR-6", "2026-27")
    assert set(_object(schema, rows)) == {"OthersDesc", "OthersAmount"}


def test_the_two_accounts_have_the_same_boxes_but_for_the_list_of_other_income_and_oci():
    """The premise of filling one by the other's rule: read from the schema, so a year that parts them fails here."""
    def leaves(node, path=""):
        while "$ref" in node:
            node = schema["definitions"][node["$ref"].split("/")[-1]]
        if node.get("type") == "array":
            return leaves(node.get("items", {}), path)
        if not node.get("properties"):
            return {path}
        return {x for k, v in node["properties"].items() for x in leaves(v, f"{path}.{k}")}
    schema = itr_schema.load_schema("ITR-6", "2026-27")
    top = schema["properties"]["ITR"]
    parts = {k: v for k, v in _object(schema, _object(schema, top)["ITR6"]).items()}
    for name in ("TradingAccount", "ManufacturingAccount"):
        assert leaves(parts[name]) == leaves(parts[f"{name}IndAS"]), name
    ordinary, ind = leaves(parts["PARTA_PL"]), leaves(parts["PARTA_PLIndAS"])
    apart = {p for p in ordinary - ind if not p.startswith((".GoodsDtlsUs44AE", ".NatOfBus44AE", ".NoBooksOfAcc", ".TotalPrsumptvIncUs44E", ".TotalNumOfMonths"))}
    assert apart == {".CreditsToPL.OthIncome.OtherIncDtls.NatureOfIncome", ".CreditsToPL.OthIncome.OtherIncDtls.Amount"}, apart
    assert {p for p in ind - ordinary if not p.startswith(".OtherComprnsvInc")} == {".CreditsToPL.OthIncome.OtherIncDtls.OthersDesc", ".CreditsToPL.OthIncome.OtherIncDtls.OthersAmount"}


def _object(schema: dict, node: dict) -> dict:
    while "$ref" in node:
        node = schema["definitions"][node["$ref"].split("/")[-1]]
    return node["properties"]


# ── which layout a return gets ───────────────────────────────────────────────

FILING = {"itr_form": "ITR-6", "client_id": "c1", "financial_year": "2025-26", "assessment_year": "2026-27"}


def _served(monkeypatch, form: str, recorded: dict) -> dict:
    monkeypatch.setattr("services.year_end_financial_service.generate_financial_statements", lambda *a, **k: _statements())
    monkeypatch.setattr(service, "_register", lambda *a, **k: None)
    monkeypatch.setattr(service.section_32_service, "assemble", lambda *a, **k: {
        "blocks": [], "allowance_paise": 0, "short_term_capital_gain_paise": 0, "statutory_gaps": [], "unclassified_assets": [],
        "blocks_without_opening_wdv": []})
    client = {"id": "c1", "entity_type": "Private Limited", "accounting_framework": None, "ind_as_from_fy": None, **recorded}
    monkeypatch.setattr(ind_as_service, "for_return", lambda firm, cid, fy: ind_as_service.view(client, fy))
    monkeypatch.setattr(ind_as_service, "placed_year", lambda *a, **k: _placed(_statements()))
    db = FakeDB()
    for name, line, _ in BOOKS:
        db.seed("chart_of_accounts", {"id": name, "firm_id": "f1", "client_id": "c1", "account_code": None, "account_name": name, "itr_head": HEADS.get(name),
                                      "system_account_key": None, "account_type": "Income" if line in books.PL_INCOME_LINES else "Expense"})
    return service.for_filing(db, firm_id="f1", filing={**FILING, "itr_form": form})


def test_a_company_that_follows_ind_as_gets_the_ind_as_parts(monkeypatch):
    out = _served(monkeypatch, "ITR-6", {"accounting_framework": "ind_as", "ind_as_from_fy": "2025-26"})
    assert out["framework"] == B.FRAMEWORK
    assert any("that answer is Yes" in g for g in out["gaps"])
    # And the accounts it may give a head to are offered, each with the one it has; what the CA put elsewhere on Division II is not.
    heads = {a["account_id"]: a["head"] for a in out["return_heads"]["accounts"]}
    assert heads["Sales"] == "sale_of_goods" and heads["Bank Interest"] is None and "Actuarial Gain" not in heads
    assert _everything(out["profit_loss"])["TradingAccountIndAS.SaleOfGoods"] == 10_00_000_00 and out["tie_out"]["ok"] is True


@pytest.mark.parametrize("recorded,words", [
    ({}, "No standards are recorded for this company"),
    ({"accounting_framework": "as"}, "the standards recorded for this company"),
    ({"accounting_framework": "ind_as", "ind_as_from_fy": "2026-27"}, "this return is for an earlier year"),
])
def test_any_other_company_gets_division_i_and_is_told_why(monkeypatch, recorded, words):
    out = _served(monkeypatch, "ITR-6", recorded)
    assert out["framework"] == books.FRAMEWORK and any(words in g for g in out["gaps"])


@pytest.mark.parametrize("form", ["ITR-3", "ITR-5"])
def test_a_form_with_no_ind_as_parts_does_not_ask(monkeypatch, form):
    out = _served(monkeypatch, form, {"accounting_framework": "ind_as", "ind_as_from_fy": "2025-26"})
    assert out["framework"] == books.FRAMEWORK and not any("Ind AS" in g for g in out["gaps"])
