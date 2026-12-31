"""The reads and the one write behind the heads of the return (POST-A-343): whose accounts may be marked, what is refused in words, and when the stock is split."""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import routers.itr_workspace as iw
from domain.income_tax import itr_workflow
from main import app
from services import clause_40_service, return_heads_service
from tests.e2e_harness import FakeDB

FIRM, CLIENT, OTHER = "firm-1", "client-1", "client-2"
ITS_CLIENTS = {FIRM: [CLIENT]}
YEAR = (date(2025, 4, 1), date(2026, 3, 31))


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    monkeypatch.setattr(return_heads_service, "privileged_for", lambda _db: d)
    monkeypatch.setattr(clause_40_service, "privileged_for", lambda _db: d)
    monkeypatch.setattr(clause_40_service.stock_position_service, "movement_totals", lambda *_a: {"movements": []})
    for aid, client, name, kind in (("rent", None, "Rent", "Expense"), ("sales", CLIENT, "Sales", "Income"), ("theirs", OTHER, "Rent", "Expense"), ("bank", CLIENT, "Bank", "Asset")):
        d.seed("chart_of_accounts", {"id": aid, "firm_id": FIRM, "client_id": client, "account_code": aid, "account_name": name, "account_type": kind, "itr_head": None})
    d.seed("chart_of_accounts", {"id": "elsewhere", "firm_id": "firm-2", "client_id": None, "account_name": "Rent", "account_type": "Expense"})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "clause_40_concern": None})
    return d


def _heads(d):
    return {r["id"]: r.get("itr_head") for r in d.rows("chart_of_accounts")}


def test_the_firms_shared_account_and_the_clients_own_are_marked_and_a_mark_is_taken_away(db):
    assert return_heads_service.save(db, FIRM, CLIENT, {"rent": "rents", "sales": "sale_of_goods"}) == 2
    assert _heads(db)["rent"] == "rents" and _heads(db)["sales"] == "sale_of_goods"
    assert return_heads_service.save(db, FIRM, CLIENT, {"rent": None, "sales": "sale_of_goods"}) == 1 and _heads(db)["rent"] is None


@pytest.mark.parametrize("account", ["theirs", "elsewhere", "nobody"])
def test_an_account_of_another_client_or_firm_is_not_found_and_nothing_else_is_written(db, account):
    with pytest.raises(HTTPException) as e:
        return_heads_service.save(db, FIRM, CLIENT, {"rent": "rents", account: "rents"})
    assert e.value.status_code == 404 and _heads(db)["rent"] is None


@pytest.mark.parametrize("account, head, words", [("sales", "rents", "Sales: Rents is an expense on the return"), ("bank", "rents", "Only an income or an expense account"),
                                                  ("rent", "petty", "not a head of the income-tax return")])
def test_a_head_the_account_cannot_be_is_refused_by_the_accounts_name(db, account, head, words):
    with pytest.raises(HTTPException) as e:
        return_heads_service.save(db, FIRM, CLIENT, {"rent": "rents", account: head} if account != "rent" else {account: head})
    assert e.value.status_code == 422 and words in e.value.detail and _heads(db)["rent"] is None


def _statements(opening, closing):
    return {"accounts": [{"account_id": "stock", "schedule_line": "inventories", "opening_paise": opening, "balance_paise": closing}]}


def _stock(db, opening=100, closing=150):
    return return_heads_service.stock_of(db, FIRM, CLIENT, _statements(opening, closing), *YEAR)


def _concern(d, value):
    next(r for r in d.rows("clients"))["clause_40_concern"] = value


def _runs(monkeypatch, start, end, **made):
    made = {"materials": [{"item_id": "flour", "value_paise": 70}, {"item_id": "dough", "value_paise": 5}], "absorbed": [{"account_id": "wages", "paise": 20}],
            "used_items": ["flour", "dough"], "made_items": ["dough", "bread"], "runs_in_flight": 0, **made}
    monkeypatch.setattr(clause_40_service, "production_totals", lambda *_a: made)
    monkeypatch.setattr(clause_40_service.stock_position_service, "position", lambda _db, _f, _c, day: {"items": [
        {"service_catalogue_id": i, "value_paise": v} for i, v in (start if day == "2025-03-31" else end).items()]})


def test_a_trader_s_stock_is_the_balance_sheets_and_a_client_with_none_is_asked_nothing(db):
    assert _stock(db, 0, 0) == return_heads_service.Stock()
    assert "has not been recorded" in _stock(db).withheld
    _concern(db, "trading")
    assert (_stock(db).opening_finished, _stock(db).closing_finished, _stock(db).makes_goods) == (100, 150, False)


def test_a_maker_s_stock_is_split_by_what_its_runs_use_and_make(db, monkeypatch):
    _concern(db, "manufacturing")
    _runs(monkeypatch, {"flour": 60, "dough": 10, "bread": 30}, {"flour": 80, "dough": 5, "bread": 65})
    s = _stock(db)
    assert (s.opening_material, s.opening_in_process, s.opening_finished) == (60, 10, 30) and (s.closing_material, s.closing_in_process, s.closing_finished) == (80, 5, 65)
    assert s.material_used == 70 and s.taken_in == {"wages": 20} and s.makes_goods, "dough one run made and another used is not bought material"


def _opened(d, eid, day, paise, **kw):
    entry = {"id": eid, "firm_id": FIRM, "client_id": CLIENT, "entry_type": "Opening", "entry_date": day, "status": "posted", "is_reversed": False, "deleted_at": None, **kw}
    d.seed("journal_entries", entry)
    d.seed("journal_lines", {"id": f"l-{eid}", "journal_entry_id": eid, "account_id": "stock", "debit_paise": paise, "credit_paise": 0, "journal_entries": entry})


def test_stock_brought_over_as_an_opening_balance_is_opening_stock_and_not_the_years_purchases(db):
    _concern(db, "trading")
    _opened(db, "e1", "2025-04-01", 40)
    _opened(db, "gone", "2025-04-01", 900, is_reversed=True)
    _opened(db, "before", "2025-03-31", 900)
    assert (_stock(db, 0, 150).opening_finished, _stock(db, 0, 150).note) == (40, None)
    _opened(db, "e2", "2025-08-10", 15)
    assert _stock(db, 0, 150).opening_finished == 55 and "10 Aug 2025" in _stock(db, 0, 150).note


def test_a_maker_s_brought_over_stock_is_split_item_by_item(db, monkeypatch):
    _concern(db, "manufacturing")
    _runs(monkeypatch, {"flour": 60}, {"flour": 80, "bread": 70})
    _opened(db, "e1", "2025-04-01", 40)
    monkeypatch.setattr(clause_40_service.stock_position_service, "movement_totals", lambda *_a: {"movements": [
        {"service_catalogue_id": "flour", "movement_type": "opening", "value_paise": 10}, {"service_catalogue_id": "bread", "movement_type": "opening", "value_paise": 30},
        {"service_catalogue_id": "flour", "movement_type": "purchase", "value_paise": 500}]})
    s = _stock(db, 60, 150)
    assert s.withheld is None and (s.opening_material, s.opening_finished) == (70, 30)


@pytest.mark.parametrize("change, words", [({"used_items": []}, "No production run is posted"), ({"runs_in_flight": 1}, "part-way through")])
def test_a_maker_whose_runs_cannot_say_is_told_which_way(db, monkeypatch, change, words):
    _concern(db, "manufacturing")
    _runs(monkeypatch, {"flour": 100}, {"flour": 150}, **change)
    assert words in _stock(db).withheld


def test_a_stock_ledger_that_does_not_agree_with_the_balance_sheet_splits_nothing(db, monkeypatch):
    _concern(db, "manufacturing")
    _runs(monkeypatch, {"flour": 100}, {"flour": 149})
    assert "at the end of the year" in _stock(db).withheld and "₹1.49" in _stock(db).withheld


def test_the_list_puts_what_is_not_marked_first_and_offers_no_head_of_another_form(db):
    db.rows("chart_of_accounts")[0]["itr_head"] = "rents"
    st = {"accounts": [{"account_id": a, "schedule_line": line, "balance_paise": n, "opening_paise": 0} for a, line, n in
                       (("rent", "other_expenses", 500), ("sales", "revenue_from_operations", 900), ("bank", "cash_and_bank", 40))]}
    said = return_heads_service.listed(return_heads_service.accounts_of(db, FIRM, st), "ITR-6")
    assert [(a["account_id"], a["head"], a["shared"]) for a in said["accounts"]] == [("sales", None, False), ("rent", "rents", True)]
    assert "remuneration_to_partners" not in {c["key"] for c in said["choices"]} and {"rents", "sale_of_goods"} <= {c["key"] for c in said["choices"]}


@pytest.mark.usefixtures("dev_header_auth")
def test_the_door_asks_the_permission_that_edits_the_chart_and_the_filing_says_whose(db, monkeypatch):
    client = TestClient(app, raise_server_exceptions=False)
    monkeypatch.setattr(itr_workflow, "get_filing", lambda firm, fid: {"id": "f1", "firm_id": firm, "client_id": CLIENT, "itr_form": "ITR-6", "financial_year": "2025-26"} if fid == "f1" else None)
    monkeypatch.setattr(iw.db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(iw.db_provider, "service_db", lambda: db)
    monkeypatch.setattr("core.authz.assert_client_access", lambda *_a, **_k: None)

    def put(role, filing="f1", **body):
        return client.put(f"/api/itr/filings/{filing}/return-heads", json=body, headers={"X-User-Role": role, "X-Firm-Id": FIRM, "X-User-Id": "u1"})
    assert put("Partner", heads={"rent": "rents"}).json()["data"] == {"changed": 1} and _heads(db)["rent"] == "rents"
    assert put("Reviewer", heads={"rent": None}).status_code == 403 and _heads(db)["rent"] == "rents"
    assert put("Partner", filing="gone", heads={"rent": None}).status_code == 404 and put("Partner", heads={}).status_code == 422
