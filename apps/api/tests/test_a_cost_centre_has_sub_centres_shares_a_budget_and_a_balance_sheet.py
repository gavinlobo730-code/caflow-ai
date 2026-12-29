"""A cost centre may be under another, share a cost by a rule, have a budget and show what it owns and owes (POST-B-182, migration 995).

Figures by hand. Shop A earns 60,000 in October and Shop B 20,000. Rent of 10,000 a month carries no centre. Shop A's wages are 7,000.
    By what each earned: A 7,500 and B 2,500. By 70 and 30 per cent.: 7,000 and 3,000. Equally: 5,000 each.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException
from hypothesis import given, settings, strategies as st

from domain.accounting import cost_centre as label
from domain.accounting import cost_centre_split as X
from routers import cost_centres as doors
from services import cost_centre_report_service as service, cost_centre_service
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT, FY = "F1", "C1", "2026-27"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}
NAMES = {"n": "North", "a": "Shop A", "b": "Shop B", "h": "Head office"}
UNDER = {"a": "n", "b": "n"}
M = X.Move
OCT = [M("a", "sales", "income", "2026-10", 60_000_00), M("b", "sales", "income", "2026-10", 20_000_00), M(None, "rent", "expense", "2026-10", 10_000_00), M("a", "wages", "expense", "2026-10", 7_000_00)]


# ── The tree ─────────────────────────────────────────────────────────────────

def test_the_centres_come_from_the_top_down_and_none_can_be_under_itself():
    assert X.in_order(NAMES, UNDER) == [("h", 0), ("n", 0), ("a", 1), ("b", 1)]
    assert "cannot also be above it" in X.parent_problem("n", "a", UNDER, NAMES) and "itself" in X.parent_problem("n", "n", UNDER, NAMES)
    assert X.parent_problem("h", "a", UNDER, NAMES) is None and "own list" in X.parent_problem("h", "zz", UNDER, NAMES)


def test_five_deep_is_the_most_counting_what_comes_with_the_one_moved():
    names = {str(i): str(i) for i in range(8)}
    chain = {"1": "0", "2": "1", "3": "2", "6": "5", "7": "6"}
    assert X.parent_problem("4", "3", chain, names) is None
    assert "5 deep" in X.parent_problem("5", "2", chain, names), "5 brings 6 and 7 with it: six deep"
    assert X.parent_problem("5", "1", chain, names) is None


def test_a_circle_in_stored_rows_does_not_hang_a_report():
    assert {c for c, _ in X.in_order({"a": "A", "b": "B"}, {"a": "b", "b": "a"})} == {"a", "b"}


# ── A shared cost ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("basis,shares,want", [
    ("income", {"a": 0, "b": 0}, (7_500_00, 2_500_00)), ("percent", {"a": 7000, "b": 3000}, (7_000_00, 3_000_00)), ("equal", {"a": 0, "b": 0}, (5_000_00, 5_000_00)),
])
def test_a_shared_cost_goes_where_the_rule_says_and_nothing_is_left_with_no_centre(basis, shares, want):
    year = X.the_year(OCT, [X.Rule("rent", "2026-04", basis, shares)], {"rent": "Rent"})
    assert (year.of("a", "rent"), year.of("b", "rent"), year.of(None, "rent")) == (*want, 0)
    assert year.of("a", "wages") == 7_000_00 and year.said == []


def test_a_line_somebody_put_a_centre_on_is_not_shared_out():
    year = X.the_year([*OCT, M("h", "rent", "expense", "2026-10", 900_00)], [X.Rule("rent", "2026-04", "equal", {"a": 0, "b": 0})], {})
    assert year.of("h", "rent") == 900_00 and year.of("a", "rent") == 5_000_00


def test_a_rule_runs_from_its_month_until_the_next():
    rent = [M(None, "rent", "expense", m, 10_000_00) for m in ("2026-04", "2026-09", "2026-10")]
    year = X.the_year(rent, [X.Rule("rent", "2026-10", "percent", {"a": 1000, "b": 9000}), X.Rule("rent", "2026-09", "equal", {"a": 0, "b": 0})], {})
    assert (year.of("a", "rent"), year.of("b", "rent"), year.of(None, "rent")) == (6_000_00, 14_000_00, 10_000_00), "April has no rule yet"


def test_an_income_rule_with_no_income_shares_nothing_and_says_so():
    year = X.the_year([M(None, "rent", "expense", "2026-10", 10_000_00)], [X.Rule("rent", "2026-04", "income", {"a": 0, "b": 0})], {"rent": "Rent"})
    assert year.of(None, "rent") == 10_000_00 and "Rent is shared by what each centre earned" in year.said[0]


@settings(max_examples=200, deadline=None)
@given(st.integers(-10**12, 10**12), st.dictionaries(st.sampled_from("abcdefg"), st.integers(-50, 10**9), min_size=1))
def test_the_parts_always_add_up_to_what_was_shared(paise, weights):
    parts = X.divide(paise, weights)
    assert sum(parts.values()) == (paise if any(w > 0 for w in weights.values()) else 0)
    assert all((v >= 0) == (paise >= 0) or v == 0 for v in parts.values())


@pytest.mark.parametrize("basis,shares,said", [
    ("percent", {"a": 5000, "b": 4000}, "add up to 100%"), ("percent", {"a": 10000, "b": 0}, "more than nil"), ("equal", {"a": 0}, "two centres"), ("equal", {"a": 0, "z": 0}, "own list"),
    ("floor", {"a": 0, "b": 0}, "how the cost is shared"),
])
def test_a_rule_that_cannot_be_is_refused(basis, shares, said):
    assert said in X.rule_problem(basis=basis, shares=shares, known=NAMES)


# ── A balance sheet ──────────────────────────────────────────────────────────

def test_a_centres_sheet_shows_what_the_rest_of_the_business_put_in_and_over_all_of_them_it_is_nil():
    S = X.Standing
    standings = [S("a", "stock", "asset", 50_000_00), S("a", "creditors", "liability", -20_000_00), S("a", "sales", "income", -60_000_00, -15_000_00), S("a", "wages", "expense", 7_000_00, 2_000_00),
                 S(None, "bank", "asset", 33_000_00), S(None, "capital", "equity", -10_000_00)]
    a, rest = X.balance_columns(standings, {"a": {"a"}, None: {None}})
    assert (a.assets, a.owed, a.result_earlier, a.result_year) == (50_000_00, 20_000_00, 13_000_00, 40_000_00)
    assert a.owed_to_the_rest_paise == -23_000_00 and rest.owed_to_the_rest_paise == 23_000_00


# ── The routes ───────────────────────────────────────────────────────────────

@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "A", "is_internal": False})
    for i, name in NAMES.items():
        db.seed("cost_centres", {"id": i, "firm_id": FIRM, "client_id": CLIENT, "code": name.upper(), "name": name, "is_active": True})
    for i, name, kind, client in (("sales", "Sales", "Revenue", CLIENT), ("rent", "Rent", "Expense", None), ("wages", "Wages", "Expense", CLIENT), ("bank", "Bank", "Asset", CLIENT)):
        db.seed("chart_of_accounts", {"id": i, "firm_id": FIRM, "client_id": client, "account_code": i, "account_name": name, "account_type": kind})
    wire_e2e(monkeypatch, db, [doors])
    monkeypatch.setattr(doors, "_db", lambda: db)
    monkeypatch.setattr(service, "privileged_for", lambda d: d)
    db.logged = []
    monkeypatch.setattr(doors, "log_event", lambda *a, **k: db.logged.append((a[1], a[3])))
    lines = [label.AllocatedLine(m.centre, NAMES.get(m.centre), m.account_id, m.account_id.title(), m.kind, 0 if m.kind == "income" else m.paise, m.paise if m.kind == "income" else 0, m.month) for m in OCT]
    monkeypatch.setattr(cost_centre_service, "allocation", lambda *a: label.allocate(lines, NAMES))
    return db


def _year():
    data = doors.cost_centre_allocation(CLIENT, FY, current_user=USER)["data"]
    return data, {r["cost_centre_id"]: r for r in data["tree"]["rows"]}


def test_the_tree_carries_shares_totals_with_sub_centres_and_a_budget(world):
    for child in ("a", "b"):
        doors.put_a_centre_under_another(child, doors.CentreParentIn(client_id=CLIENT, parent_id="n"), current_user=USER)
    doors.share_a_cost(doors.SharedCostIn(client_id=CLIENT, account_id="rent", from_month="2026-04", basis="percent",
                                          shares=[{"cost_centre_id": "a", "share_bps": 7000}, {"cost_centre_id": "b", "share_bps": 3000}]), current_user=USER)
    for who, account, paise in (("a", "rent", 6_000_00), ("a", "wages", 8_000_00), ("b", "wages", 0)):
        doors.set_a_centres_budget(who, doors.CentreBudgetIn(client_id=CLIENT, account_id=account, financial_year=FY, budget_paise=paise), current_user=USER)
    data, rows = _year()
    a, north = rows["a"], rows["n"]
    assert (a["income_paise"], a["expense_paise"], a["shared_paise"], a["result_paise"], a["depth"]) == (60_000_00, 14_000_00, 7_000_00, 46_000_00, 1)
    assert north["expense_paise"] == 0 and north["with_sub_centres"] == {"income_paise": 80_000_00, "expense_paise": 17_000_00, "shared_paise": 10_000_00, "result_paise": 63_000_00}
    assert north["budget"] == {"income_budget_paise": 0, "income_actual_paise": 0, "expense_budget_paise": 14_000_00, "expense_actual_paise": 14_000_00}
    assert {x["account_id"]: (x["budget_paise"], x["difference_paise"], x["own_paise"], x["shared_paise"]) for x in a["accounts"]} == {
        "rent": (6_000_00, 1_000_00, 0, 7_000_00), "wages": (8_000_00, -1_000_00, 7_000_00, 0), "sales": (None, None, 60_000_00, 0)}
    assert data["tree"]["no_centre"]["expense_paise"] == 0 and data["unallocated"]["expense_paise"] == 10_000_00, "the ledger's own lines are untouched"
    assert X.SHARES_NOTE in data["tree"]["said"] and ("cost_centre_rule", "create") in world.logged
    doors.set_a_centres_budget("a", doors.CentreBudgetIn(client_id=CLIENT, account_id="rent", financial_year=FY), current_user=USER)
    doors.put_a_centre_under_another("a", doors.CentreParentIn(client_id=CLIENT), current_user=USER)
    assert _year()[1]["a"]["depth"] == 0 and len(world.rows("cost_centre_budgets")) == 2


def test_a_rule_is_refused_in_words_listed_and_removed(world):
    ask = {"client_id": CLIENT, "from_month": "2026-04", "basis": "equal", "shares": [{"cost_centre_id": "a"}, {"cost_centre_id": "b"}]}
    with pytest.raises(HTTPException) as e:
        doors.share_a_cost(doors.SharedCostIn(account_id="bank", **ask), current_user=USER)
    assert e.value.status_code == 422 and "income or expense account" in e.value.detail
    kept = doors.share_a_cost(doors.SharedCostIn(account_id="rent", **ask), current_user=USER)["data"]
    with pytest.raises(HTTPException) as e:
        doors.share_a_cost(doors.SharedCostIn(account_id="rent", **ask), current_user=USER)
    assert "already has a rule from that month" in e.value.detail
    listed = doors.list_shared_costs(CLIENT, current_user=USER)["data"]
    assert [r["account_name"] for r in listed["rules"]] == ["Rent"] and [a["account_name"] for a in listed["accounts"]] == ["Rent", "Sales", "Wages"]
    assert doors.stop_sharing_a_cost(kept["id"], CLIENT, current_user=USER)["data"] == {"removed": 1}
    with pytest.raises(HTTPException) as e:
        doors.stop_sharing_a_cost(kept["id"], CLIENT, current_user=USER)
    assert e.value.status_code == 404


def test_the_sheet_has_a_column_for_each_top_centre_and_opens_into_the_ones_under_it(world, monkeypatch):
    for child in ("a", "b"):
        doors.put_a_centre_under_another(child, doors.CentreParentIn(client_id=CLIENT, parent_id="n"), current_user=USER)
    asked = []

    class _Answer:
        def __init__(self, data):
            self.data = data

        def execute(self):
            return self

    def rpc(name, params):
        asked.append((name, params))
        row = {"account_code": "1", "net_paise": 0, "earlier_paise": 0}
        return _Answer([{**row, "cost_centre_id": "a", "account_id": "stock", "account_name": "Stock", "account_type": "Asset", "net_paise": 5_000_00},
                        {**row, "cost_centre_id": "b", "account_id": "stock", "account_name": "Stock", "account_type": "Asset", "net_paise": 2_000_00},
                        {**row, "cost_centre_id": None, "account_id": "capital", "account_name": "Capital", "account_type": "Equity", "net_paise": -7_000_00}])

    monkeypatch.setattr(world, "rpc", rpc)
    top = doors.balance_sheet_by_centre(CLIENT, date(2026, 12, 31), None, current_user=USER)["data"]
    assert asked[0] == ("cost_centre_standings", {"p_firm": FIRM, "p_client": CLIENT, "p_as_at": "2026-12-31", "p_year_start": "2026-04-01"})
    assert [(c["name"], c["assets_paise"], c["owed_to_the_rest_paise"]) for c in top["columns"]] == [("Head office", 0, 0), ("North", 7_000_00, 7_000_00), (label.UNALLOCATED, 0, -7_000_00)]
    inside = doors.balance_sheet_by_centre(CLIENT, date(2026, 12, 31), "n", current_user=USER)["data"]
    assert [c["name"] for c in inside["columns"]] == ["Shop A", "Shop B", "North itself"] and inside["lines"][0]["amounts_paise"] == [5_000_00, 2_000_00, 0]
