"""The day an opening balance is as at is asked for where nothing gives it (POST-A-998).

A customer's, a supplier's and an imported trial balance's opening entry was posted on 1 April of the year the request arrived in where nobody had said a day, so a
client taken over in January had its opening position opened in the wrong year for every book kept from another date. The day the books already open on, or another
record's own, is a fact and is still used; where there is neither, the save is refused in words and nothing is written.
"""
import pytest

import routers.customers as cust
import routers.vendors as ven
import services.opening_balance_service as obs
import services.trial_balance_import_service as tb
from domain.accounting.trial_balance import TrialBalanceRow
from models.parties import CustomerIn, CustomerUpdateIn, VendorIn, VendorUpdateIn
from tests._route_answer import answer
from tests.e2e_harness import FakeDB, account_balance, coa_id, seed_standard_coa, wire_e2e

FIRM, CLIENT = "FIRM-A", "CLI"
CALLER = {"firm_id": FIRM, "id": "u-1", "auth_user_id": "a-1", "email": "ca@firma.test", "role": "Partner"}

KINDS = {
    "customer": (cust.create_customer, cust.update_customer, CustomerIn, CustomerUpdateIn, "customers", "ar", 1),
    "supplier": (ven.create_vendor, ven.update_vendor, VendorIn, VendorUpdateIn, "vendors", "ap", -1),
}


@pytest.fixture
def db(monkeypatch):
    held = FakeDB()
    wire_e2e(monkeypatch, held, [cust, ven, obs, tb])
    held.seed("clients", {"id": CLIENT, "firm_id": FIRM})
    seed_standard_coa(held, FIRM, CLIENT)
    held.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_name": "Opening Balance Equity", "is_active": True})
    return held


def _days(db, source="Opening"):
    return sorted({e["entry_date"] for e in db.rows("journal_entries") if e.get("source_type") == source})


@pytest.mark.parametrize("kind", KINDS)
def test_a_balance_with_no_day_is_refused_before_anything_is_written(db, kind):
    create, _, model, _, table, *_ = KINDS[kind]

    said = answer(create, model(client_id=CLIENT, name="Beta", opening_balance_paise=5_00_000), CALLER)

    assert (said["status_code"], said["error"]) == (422, obs.OPENING_DAY_NEEDED)
    assert db.rows(table) == [] and db.rows("journal_entries") == []


@pytest.mark.parametrize("kind", KINDS)
def test_a_party_that_owes_nothing_is_not_asked(db, kind):
    create, _, model, _, table, *_ = KINDS[kind]

    assert answer(create, model(client_id=CLIENT, name="Beta"), CALLER)["success"] is True
    assert len(db.rows(table)) == 1 and db.rows("journal_entries") == []


@pytest.mark.parametrize("kind", KINDS)
def test_the_first_day_given_is_the_day_of_the_books_and_the_next_party_need_not_repeat_it(db, kind):
    create, _, model, _, _, ledger, sign = KINDS[kind]

    assert answer(create, model(client_id=CLIENT, name="Beta", opening_balance_paise=5_00_000, opening_balance_date="2026-07-01"), CALLER)["success"] is True
    assert answer(create, model(client_id=CLIENT, name="Gamma", opening_balance_paise=2_00_000), CALLER)["success"] is True

    assert _days(db) == ["2026-07-01"]
    assert account_balance(db, coa_id(db, FIRM, ledger)) == sign * 7_00_000


@pytest.mark.parametrize("kind", KINDS)
def test_another_day_beside_the_one_the_books_open_on_is_said_and_not_replaced(db, kind):
    create, _, model, _, table, *_ = KINDS[kind]
    answer(create, model(client_id=CLIENT, name="Beta", opening_balance_paise=5_00_000, opening_balance_date="2026-07-01"), CALLER)

    said = answer(create, model(client_id=CLIENT, name="Gamma", opening_balance_paise=2_00_000, opening_balance_date="2026-04-01"), CALLER)

    assert said["status_code"] == 422 and "already open on 01 Jul 2026" in said["error"]
    assert [r["name"] for r in db.rows(table)] == ["Beta"]


@pytest.mark.parametrize("kind", KINDS)
def test_an_edit_asks_only_where_it_changes_the_balance(db, kind):
    create, update, model, patch, table, ledger, sign = KINDS[kind]
    made = answer(create, model(client_id=CLIENT, name="Beta"), CALLER)["data"]["id"]

    assert answer(update, made, patch(email="b@beta.test"), CALLER)["success"] is True
    said = answer(update, made, patch(opening_balance_paise=3_00_000), CALLER)
    assert (said["status_code"], said["error"]) == (422, obs.OPENING_DAY_NEEDED)
    assert not db.rows(table)[0].get("opening_balance_paise")

    assert answer(update, made, patch(opening_balance_paise=3_00_000, opening_balance_date="2026-07-01"), CALLER)["success"] is True
    assert _days(db) == ["2026-07-01"] and account_balance(db, coa_id(db, FIRM, ledger)) == sign * 3_00_000


@pytest.mark.parametrize("bulk,key,table", [(cust.bulk_create_customers, "customers", "customers"), (ven.create_vendors_bulk, "vendors", "vendors")])
def test_a_file_names_each_row_with_no_day_and_takes_the_rest(db, bulk, key, table):
    from inspect import signature
    body = next(iter(signature(bulk).parameters.values())).annotation

    said = answer(bulk, body(**{key: [{"client_id": CLIENT, "name": "Beta", "opening_balance_paise": 5_00_000},
                                      {"client_id": CLIENT, "name": "Gamma"}]}), CALLER)["data"]
    assert [(e["index"], e["error"]) for e in said["errors"]] == [(0, obs.OPENING_DAY_NEEDED)]
    assert [r["name"] for r in db.rows(table)] == ["Gamma"]

    # One row's day is the day of the rows that give none; a second day in the same file is said on its row.
    said = answer(bulk, body(**{key: [{"client_id": CLIENT, "name": "Beta", "opening_balance_paise": 5_00_000},
                                      {"client_id": CLIENT, "name": "Delta", "opening_balance_paise": 1_00_000, "opening_balance_date": "2026-07-01"},
                                      {"client_id": CLIENT, "name": "Omega", "opening_balance_paise": 1_00_000, "opening_balance_date": "2026-08-01"}]}), CALLER)["data"]
    assert [e["index"] for e in said["errors"]] == [2] and "01 Jul 2026" in said["errors"][0]["error"]
    assert sorted(r["name"] for r in db.rows(table)) == ["Beta", "Delta", "Gamma"] and _days(db) == ["2026-07-01"]


def test_a_day_on_another_record_or_an_imported_trial_balance_is_the_day(db):
    db.seed("bank_accounts", {"id": "B1", "firm_id": FIRM, "client_id": CLIENT, "opening_balance_paise": 0, "opening_balance_date": "2026-07-01", "is_active": True})
    assert answer(cust.create_customer, CustomerIn(client_id=CLIENT, name="Beta", opening_balance_paise=5_00_000), CALLER)["success"] is True
    assert _days(db) == ["2026-07-01"]


def test_a_trial_balance_asks_its_day_and_a_correction_stands_on_the_first_ones(db):
    def lines(paise):
        return [TrialBalanceRow(account_name="Plant", account_type="asset", debit_paise=paise, credit_paise=0),
                TrialBalanceRow(account_name="Capital", account_type="equity", debit_paise=0, credit_paise=paise)]

    def take(paise, **day):
        return tb.import_trial_balance(FIRM, CLIENT, lines(paise), created_by="u-1", **day)

    with pytest.raises(ValueError, match="Say what date this trial balance is as at"):
        take(9_00_000)
    assert db.rows("journal_entries") == []

    assert take(9_00_000, opening_date="2026-07-01")["opening_date"] == "2026-07-01"
    assert take(18_00_000)["opening_date"] == "2026-07-01"
    assert _days(db, "TrialBalance") == ["2026-07-01"]


def test_the_engine_itself_posts_nothing_it_has_no_day_for(db):
    db.seed("customers", {"firm_id": FIRM, "client_id": CLIENT, "is_active": True, "opening_balance_paise": 5_00_000})

    with pytest.raises(obs.HTTPException) as refused:
        obs.post_opening_balances(FIRM, CLIENT)

    assert refused.value.detail == obs.OPENING_DAY_NEEDED and db.rows("journal_entries") == []
