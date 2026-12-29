"""A client's own groups of accounts, to any depth, and the statements added up by them (POST-B-189, migration 996).

By hand: Current Assets holds Cash 5 itself, Bank under it holds HDFC 11, Sundry Debtors under it holds one debtor 3 and North under that another 7. So North 7, Debtors 10, Current Assets 26.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from hypothesis import given, settings, strategies as st

import services.chart_group_service as service
from domain.reporting import chart_groups as X
from routers import chart_groups as doors
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT = "F1", "C1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}
G = {g.id: g for g in [X.ChartGroup("ca", "Current Assets", "Asset"), X.ChartGroup("sd", "Sundry Debtors", "Asset", "ca"), X.ChartGroup("n", "North", "Asset", "sd"),
                       X.ChartGroup("b", "Bank", "Asset", "ca"), X.ChartGroup("e", "Indirect", "Expense"), X.ChartGroup("z", "Nothing in it", "Asset")]}
HOMES = {"cash": "ca", "north": "n", "hdfc": "b", "rent": "e", "one": "sd"}


def _line(account, kind="Asset", paise=0):
    return X.StatementLine(account, account, account.title(), kind, {"d": paise})


LINES = [_line("cash", paise=5), _line("north", paise=7), _line("hdfc", paise=11), _line("loose", paise=1), _line("rent", "Expense", 2), _line("one", paise=3)]


def _seen(rows):
    return [("  " * r["depth"] + r["name"], r["figures"]["d"]) for r in rows]


# ── Adding a statement up ────────────────────────────────────────────────────

def test_a_group_is_everything_in_it_and_under_it():
    assert _seen(X.by_group(LINES, G, HOMES)) == [
        ("Current Assets", 26), ("  Bank", 11), ("    Hdfc", 11), ("  Sundry Debtors", 10), ("    North", 7), ("      North", 7), ("    One", 3), ("  Cash", 5), ("Loose", 1),
        ("Indirect", 2), ("  Rent", 2)], "a group with nothing in it is left out and an account in no group follows the groups of its kind"


def test_an_account_whose_group_is_of_another_kind_is_shown_in_none():
    rows = X.by_group([_line("rent", "Expense", 2)], G, {"rent": "ca"})
    assert _seen(rows) == [("Rent", 2)] and rows[0]["under"] is None


@settings(max_examples=150, deadline=None)
@given(st.data())
def test_no_account_is_lost_or_counted_twice_whatever_the_groups_are(data):
    """Any parents at all, circles included: every account is on the statement once, and the rows at the top add up to the statement."""
    ids = [str(n) for n in range(data.draw(st.integers(0, 7)))]
    groups = {i: X.ChartGroup(i, f"g{i}", "Asset", data.draw(st.sampled_from([None, *ids]))) for i in ids}
    lines = [_line(f"a{n}", paise=data.draw(st.integers(-9, 9))) for n in range(data.draw(st.integers(0, 6)))]
    homes = {ln.account_id: data.draw(st.sampled_from(["gone", *ids])) for ln in lines}
    rows = X.by_group(lines, groups, homes)
    assert sorted(r["id"] for r in rows if r["row"] == "account") == sorted(ln.account_id for ln in lines)
    assert sum(r["figures"]["d"] for r in rows if r["under"] is None) == sum(ln.figures["d"] for ln in lines)


# ── Where a group may go ─────────────────────────────────────────────────────

@pytest.mark.parametrize("name,kind,parent,group,said", [
    ("  ", "Asset", None, None, "name"), ("x", "Asset", "zz", None, "own list"), ("x", "Expense", "ca", None, "holds assets, so a group of expenses cannot go under it"),
    ("x", "Asset", "n", "ca", "cannot also be above it"), ("x", "Asset", "ca", "ca", "cannot also be above it"), (" north ", "Asset", "sd", None, "already a group called north"),
    ("North", "Asset", None, None, None), ("Sundry Debtors", "Asset", "ca", "sd", None),
])
def test_where_a_group_can_go_and_what_it_can_be_called(name, kind, parent, group, said):
    problem = X.problem_with(name, kind, parent, G, group)
    assert (problem is None) if said is None else (said in problem)


def test_twelve_deep_is_the_most_counting_what_comes_with_the_one_moved():
    chain = {str(n): X.ChartGroup(str(n), str(n), "Asset", str(n - 1) if n else None) for n in range(11)}
    pair = {"p": X.ChartGroup("p", "p", "Asset"), "q": X.ChartGroup("q", "q", "Asset", "p")}
    assert X.problem_with("new", "Asset", "10", chain) is None
    assert "12 deep" in X.problem_with("p", "Asset", "10", {**chain, **pair}, "p"), "p brings q with it"
    assert X.problem_with("p", "Asset", "9", {**chain, **pair}, "p") is None


# ── Through the doors ────────────────────────────────────────────────────────

@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [])
    monkeypatch.setattr(doors, "_db", lambda: db)
    monkeypatch.setattr(service, "privileged_for", lambda _db: db)
    monkeypatch.setattr(doors, "assert_client_access", lambda _u, _c: None)
    said = []
    monkeypatch.setattr(doors, "log_event", lambda *a, **k: said.append((a[3], k)))
    db.said = said
    for account, code, name, kind, more in [
        ("cash", "1001", "Cash", "Asset", {"account_subtype": "Cash"}), ("hdfc", "1T0001", "HDFC", "Asset", {"parent_group": "Current Assets", "sub_group": "Bank Accounts"}),
        ("rent", "5001", "Rent", "Expense", {"account_subtype": "Rent"}), ("odd", "5002", "Odd", "Expense", {}),
    ]:
        db.seed("chart_of_accounts", {"id": account, "firm_id": FIRM, "client_id": None if account == "cash" else CLIENT, "account_code": code, "account_name": name, "account_type": kind, "is_active": True,
                                      "account_subtype": None, "parent_group": None, "sub_group": None, **more})
    db.seed("chart_of_accounts", {"id": "theirs", "firm_id": FIRM, "client_id": "C2", "account_code": "9", "account_name": "Theirs", "account_type": "Asset"})
    return db


def _add(name, kind="Asset", parent=None):
    return doors.add_chart_group(doors.ChartGroupIn(client_id=CLIENT, name=name, kind=kind, parent_id=parent), current_user=USER)["data"]["id"]


def _put(accounts, group):
    return doors.put_accounts_in_a_group(doors.AccountsInGroupIn(client_id=CLIENT, account_ids=accounts, group_id=group), current_user=USER)


def _screen():
    return doors.list_chart_groups(CLIENT, current_user=USER)["data"]


def _refused(work, status, said):
    with pytest.raises(HTTPException) as e:
        work()
    assert e.value.status_code == status and said in e.value.detail


def test_groups_are_made_moved_and_taken_away_and_no_account_is_touched(world):
    top = _add("Current  Assets")
    bank = _add("Banks", parent=top)
    south = _add("South", parent=bank)
    _put(["cash"], bank)
    assert [(g["name"], g["depth"], g["accounts"]) for g in _screen()["groups"]] == [("Current Assets", 0, 0), ("Banks", 1, 1), ("South", 2, 0)]
    _refused(lambda: doors.rename_or_move_a_chart_group(top, doors.ChartGroupChangeIn(client_id=CLIENT, name="Current Assets", parent_id=south), current_user=USER), 422, "cannot also be above it")
    before = [dict(r) for r in world.rows("chart_of_accounts")]
    doors.remove_a_chart_group(bank, CLIENT, current_user=USER)
    screen = _screen()
    assert [(g["name"], g["depth"], g["accounts"]) for g in screen["groups"]] == [("Current Assets", 0, 1), ("South", 1, 0)], "what was in it went to the group above"
    doors.remove_a_chart_group(top, CLIENT, current_user=USER)
    assert next(a for a in _screen()["accounts"] if a["id"] == "cash")["group_id"] is None, "at the top there is none above"
    assert world.rows("chart_of_accounts") == before
    assert [a for a, _k in world.said] == ["create", "create", "create", "place_accounts", "delete", "delete"]


def test_an_account_goes_only_in_a_group_of_its_kind_and_of_this_clients_chart(world):
    top = _add("Fixed", "Expense")
    _refused(lambda: _put(["rent", "cash"], top), 422, "Fixed holds expenses, and Cash is one of the assets")
    _refused(lambda: _put(["theirs"], top), 422, "own chart")
    _refused(lambda: _put(["rent"], "nowhere"), 404, "not found")
    assert world.rows("chart_group_accounts") == []
    _put(["rent", "odd"], top)
    _put(["rent"], None)
    assert [r["account_id"] for r in world.rows("chart_group_accounts")] == ["odd"]


def test_a_first_set_comes_from_the_charts_own_headings_and_moves_nobody(world):
    mine = _add("My rents", "Expense")
    _put(["rent"], mine)
    assert _screen()["from_headings"] == 2
    made = doors.start_from_the_charts_headings(doors.HeadingsIn(client_id=CLIENT), current_user=USER)["data"]
    assert made == {"groups": 3, "accounts": 2}
    screen = _screen()
    names = {g["id"]: g["name"] for g in screen["groups"]}
    assert {a["account_name"]: names.get(a["group_id"]) for a in screen["accounts"]} == {"Cash": "Cash", "HDFC": "Bank Accounts", "Rent": "My rents", "Odd": None}
    assert doors.start_from_the_charts_headings(doors.HeadingsIn(client_id=CLIENT), current_user=USER)["data"] == {"groups": 0, "accounts": 0}, "a second press adds nothing"


# ── The statements ───────────────────────────────────────────────────────────

class _Engine:
    """The reporting engine's own answers, for two months."""
    def profit_loss(self, _firm, _client, start, end, basis="accrual"):
        rent = {"2026-04-01": 40, "2026-05-01": 60}[start]
        part = lambda lines: {"lines": lines, "total_paise": sum(ln["amount_paise"] for ln in lines)}  # noqa: E731
        line = lambda a, n, p: {"account_id": a, "account_name": n, "account_code": a, "amount_paise": p}  # noqa: E731
        return {"start_date": start, "end_date": end, "revenue": part([line("sales", "Sales", 500)]), "cost_of_sales": part([]),
                "operating_expenses": part([line("rent", "Rent", rent)] + ([line("odd", "Odd", 9)] if start == "2026-05-01" else [])), "net_profit_paise": 1}

    def balance_sheet(self, _firm, _client, end, basis="accrual"):
        part = lambda a, t, p: [{"lines": [{"account_id": a, "account_name": a, "account_code": "", "account_type": t, "balance_paise": p}], "total_paise": p}]  # noqa: E731
        return {"as_of_date": end, "assets": part("cash", "Asset", 90), "liabilities": part("due", "Liability", 30), "equity": part("__retained__", "Equity", 60), "is_balanced": True}

    def trial_balance(self, _firm, _client, end, basis="accrual", start_date=None):
        return {"start_date": start_date, "as_of_date": end, "total_debit_paise": 90, "total_credit_paise": 90, "is_balanced": True,
                "lines": [{"account_id": "cash", "account_name": "Cash", "account_code": "1", "account_type": "Asset", "opening_debit_paise": 50, "period_debit_paise": 40, "total_debit_paise": 90}]}


def _statement(monkeypatch, what, columns):
    monkeypatch.setattr(doors, "scoped_reporting_service", lambda _u: _Engine())
    return doors.read_statement_by_group(CLIENT, what, columns, "accrual", current_user=USER)["data"]


def test_the_profit_and_loss_has_a_column_a_window_and_one_tree(world, monkeypatch):
    _put(["rent", "odd"], _add("Office", "Expense"))
    got = _statement(monkeypatch, "profit-loss", ["2026-04-01:2026-04-30", "2026-05-01:2026-05-31"])
    assert [(r["name"], r["figures"]) for r in got["rows"]] == [
        ("Sales", {"0": 500, "1": 500}), ("Office", {"0": 40, "1": 69}), ("Odd", {"1": 9}), ("Rent", {"0": 40, "1": 60})]
    assert [(t["Revenue"], t["Expense"]) for t in got["totals"]] == [(500, 40), (500, 69)], "the totals are the engine's own"


def test_the_balance_sheet_and_the_trial_balance_are_grouped_the_same_way(world, monkeypatch):
    _put(["cash"], _add("Current Assets"))
    sheet = _statement(monkeypatch, "balance-sheet", [":2026-09-30"])
    assert [(r["name"], r["kind"], r["figures"]) for r in sheet["rows"]] == [
        ("Current Assets", "Asset", {"0": 90}), ("cash", "Asset", {"0": 90}), ("due", "Liability", {"0": 30}), ("__retained__", "Equity", {"0": 60})]
    trial = _statement(monkeypatch, "trial-balance", ["2026-04-01:2026-09-30", "2026-04-01:2026-05-31"])
    assert len(trial["totals"]) == 1 and trial["rows"][0]["figures"]["opening_debit_paise"] == 50 and trial["rows"][0]["figures"]["total_debit_paise"] == 90


def test_with_no_groups_it_says_so_and_is_the_plain_list(world, monkeypatch):
    got = _statement(monkeypatch, "profit-loss", ["2026-04-01:2026-04-30"])
    assert got["has_groups"] is False and [r["row"] for r in got["rows"]] == ["account", "account"]


def test_a_day_that_is_not_one_is_refused(world, monkeypatch):
    with pytest.raises(HTTPException) as e:
        _statement(monkeypatch, "profit-loss", ["2026-02-30:2026-04-30"])
    assert e.value.status_code == 422
