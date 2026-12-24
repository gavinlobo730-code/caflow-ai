"""A reversal of input tax credit is prepared from its working, checked by the CA, and posted and registered in one step (POST-B-101).

WHAT WAS MISSING
    The Rule 37, 37A, 42 and 43 workings said what to give back and stopped. The CA typed the journal by hand and then typed its id into the
    register, and a journal nobody registered is a movement the return does not declare.

WHAT THIS HOLDS
    * every refusal comes BEFORE the posting: a date outside the return's month, more than the bill or the months carry, a second reversal
      nobody said was one, a debit that puts the credit back where it came from;
    * the entry is posted by the manual journal's own door and registered with its ground, and only a Rule 37 one names a bill;
    * a register write that fails after the posting says the entry is on the books and must not be posted again;
    * the debit is the CA's: a ledger is offered only where this client's last reversal under the same ground used one.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

from domain.gst import itc_reversal_entry as rule
from services import itc_register_service, itc_reversal_entry_service as svc, supplier_return_check_service as checks
from services.manual_journal_service import manual_journal_service

ZERO = dict.fromkeys(rule.HEADS, 0)
USER = {"id": "u-1", "auth_user_id": "a-1", "firm_id": "F1"}
CHART = [{"id": "gst-in", "account_name": "GST Input", "account_code": "1400", "account_type": "asset", "system_account_key": "gst_input"},
         {"id": "cost", "account_name": "GST Credit Reversed", "account_code": "5900", "account_type": "expense"},
         {"id": "old", "account_name": "Closed ledger", "account_code": "5999", "account_type": "expense", "is_active": False}]


# ── the rule ─────────────────────────────────────────────────────────────────
def test_the_entry_is_dated_inside_the_returns_own_month():
    assert rule.date_problem(date(2026, 9, 1), "092026") is None and rule.date_problem(date(2026, 9, 30), "092026") is None
    assert "01 Sep 2026 to 30 Sep 2026" in rule.date_problem(date(2026, 10, 1), "092026")
    assert rule.default_date("092026", date(2026, 10, 8)) == date(2026, 9, 30)
    assert rule.default_date("092026", date(2026, 9, 12)) == date(2026, 9, 12), "the month is still running"
    assert rule.month_of("022028")[1] == date(2028, 2, 29)


def test_each_ground_goes_to_the_box_migration_362_puts_it_in():
    for ground in rule.GROUNDS:
        assert (rule.table_of(ground) == "4(B)(2)") == itc_register_service.is_reclaimable(ground), ground
        assert ground in itc_register_service.ALL_REASONS


def test_more_than_there_is_names_the_head_and_the_two_figures():
    limit = {**ZERO, "cgst_paise": 900_00, "sgst_paise": 900_00}
    assert rule.over_the_limit(limit, limit, what="the bill") is None
    said = rule.over_the_limit({**limit, "cgst_paise": 900_01}, limit, what="the credit left on this bill")
    assert "CGST ₹900.01 against ₹900.00" in said and "SGST" not in said


# ── posting ──────────────────────────────────────────────────────────────────
@pytest.fixture
def books(monkeypatch):
    """The service with the working, the chart and the two writers replaced; what each writer was handed is kept."""
    kept: dict = {"journals": [], "register": []}
    about = {"label": "bill S-19", "worked": {**ZERO, "cgst_paise": 900_00, "sgst_paise": 900_00}, "done": dict(ZERO),
             "limit": {**ZERO, "cgst_paise": 900_00, "sgst_paise": 900_00}, "what": "the credit left on this bill", "notes": []}
    monkeypatch.setattr(svc, "_about", lambda *a, **k: about)
    monkeypatch.setattr(svc.register, "ledgers_open_to_the_client", lambda *a: CHART)
    monkeypatch.setattr(svc, "_last_debit", lambda *a: None)
    monkeypatch.setattr(svc, "_credit_lines", lambda db, f, c, amounts, text: [
        {"account_id": "gst-in", "debit_paise": 0, "credit_paise": sum(amounts.values()), "narration": text}])

    def _create(db, firm_id, entry, actor_id=None):
        kept["journals"].append(entry)
        return {"id": "je-1", "reference_no": "JV/26-27/0009"}

    def _record(db, firm_id, client_id, **row):
        kept["register"].append(row)
        return {"id": "r-1"}

    monkeypatch.setattr(manual_journal_service, "create", _create)
    monkeypatch.setattr(svc.register, "record_reversal", _record)
    kept["about"] = about
    return kept


def _post(**over):
    ask = dict(client_id="C1", ground="rule_37", period="092026", entry_date=date(2026, 9, 30), debit_account_id="cost",
               amounts={"cgst_paise": 900_00, "sgst_paise": 900_00}, purchase_bill_id="bill-1")
    return svc.post_reversal(object(), object(), USER, **{**ask, **over})


def test_one_press_posts_a_balanced_entry_and_registers_it_under_its_ground(books):
    out = _post()
    (entry,), (row,) = books["journals"], books["register"]
    assert sum(l["debit_paise"] for l in entry["lines"]) == sum(l["credit_paise"] for l in entry["lines"]) == 1_800_00
    assert entry["lines"][0]["account_id"] == "cost" and entry["entry_date"] == "2026-09-30" and entry["status"] == "posted"
    assert "Rule 37" in entry["narration"] and "bill S-19" in entry["narration"] and "09/2026" in entry["narration"]
    assert (row["journal_entry_id"], row["reason_code"], row["period"], row["purchase_bill_id"]) == ("je-1", "rule_37", "092026", "bill-1")
    assert row["amounts"] == {**ZERO, "cgst_paise": 900_00, "sgst_paise": 900_00} and row["supplier_gstin"] is None
    assert out["table"] == "4(B)(2)"


def test_a_rule_37a_entry_carries_its_supplier_and_year_and_no_bill(books):
    _post(ground="rule_37a", supplier_gstin=" 27aapfu0939f1zv ", financial_year="2025-26")
    (row,) = books["register"]
    assert (row["supplier_gstin"], row["availed_in_fy"], row["purchase_bill_id"]) == ("27AAPFU0939F1ZV", "2025-26", None)


@pytest.mark.parametrize("over,says", [
    ({"entry_date": date(2026, 10, 1)}, "dated in that month"),
    ({"amounts": {}}, "no credit to give back"),
    ({"amounts": {"cgst_paise": 900_01}}, "more than the credit left on this bill"),
    ({"debit_account_id": "gst-in"}, "would move nothing"),
    ({"debit_account_id": "old"}, "Choose a ledger"),
    ({"debit_account_id": "another-clients"}, "Choose a ledger"),
])
def test_a_refusal_comes_before_anything_is_posted(books, over, says):
    with pytest.raises(HTTPException) as e:
        _post(**over)
    assert e.value.status_code == 422 and says in e.value.detail
    assert books["journals"] == [] and books["register"] == []


def test_a_second_reversal_waits_for_the_ca_to_say_it_is_one(books):
    books["about"]["done"] = {**ZERO, "cgst_paise": 100_00}
    with pytest.raises(HTTPException) as e:
        _post()
    assert "₹100.00 is already registered" in e.value.detail and books["journals"] == []
    _post(in_addition=True)
    assert len(books["journals"]) == 1


def test_a_register_write_that_fails_says_the_entry_is_on_the_books(books, monkeypatch):
    def _refused(*a, **k):
        raise RuntimeError("the database went away")
    monkeypatch.setattr(svc.register, "record_reversal", _refused)
    with pytest.raises(HTTPException) as e:
        _post()
    assert e.value.status_code == 500
    assert "JV/26-27/0009" in e.value.detail and "Do not post it again" in e.value.detail


def test_the_prepared_entry_offers_no_debit_and_no_input_ledger(books):
    got = svc.prepare_reversal(object(), "F1", "C1", ground="rule_37", period="092026", amounts={}, purchase_bill_id="bill-1")
    assert got["suggested_debit_account_id"] is None
    assert [a["id"] for a in got["debit_accounts"]] == ["cost"], "an input ledger or a closed one is offered as the debit"
    assert got["total_paise"] == 1_800_00 and got["credit_lines"] == [{"account_id": "gst-in", "account_name": "GST Input", "credit_paise": 1_800_00}]
    assert got["debit_hint"] == rule.DEBIT_HINT_COMES_BACK and rule.INTEREST_IS_SEPARATE in got["notes"]
    assert books["journals"] == [], "preparing an entry posted one"


# ── recording what the CA found ──────────────────────────────────────────────
class _Table:
    def __init__(self, db, name):
        self.db, self.name, self.rows = db, name, list(db.tables.get(name, []))

    def select(self, *_a, **_k):
        return self

    order = limit = select

    def eq(self, col, val):
        self.rows = [r for r in self.rows if r.get(col) == val]
        return self

    def gt(self, col, val):
        self.rows = [r for r in self.rows if str(r.get(col)) > str(val)]
        return self

    def in_(self, col, vals):
        self.rows = [r for r in self.rows if r.get(col) in vals]
        return self

    def upsert(self, row, on_conflict=None):
        self.db.upserts.append((self.name, row, on_conflict))
        return self

    def delete(self):
        self.db.deletes.append((self.name, self))
        return self

    def execute(self):
        return type("R", (), {"data": self.rows})()


class _DB:
    def __init__(self, **tables):
        self.tables, self.upserts, self.deletes = tables, [], []

    def table(self, name):
        return _Table(self, name)


GSTIN = "27AAPFU0939F1ZV"


def _db(monkeypatch):
    db = _DB(gstr2a_records=[{"id": "g1", "firm_id": "F1", "client_id": "C1", "supplier_gstin": GSTIN, "return_period": "062025"}])
    monkeypatch.setattr(checks, "privileged_for", lambda d: d)
    return db


def test_an_answer_is_the_firms_and_names_who_and_when(monkeypatch):
    db = _db(monkeypatch)
    out = checks.record_check(db, "F1", "C1", supplier_gstin=GSTIN.lower(), periods=["062025", "062025"], filed=False, actor_id="u-1")
    ((table, row, conflict),) = db.upserts          # a month named twice is one answer
    assert table == "supplier_return_checks" and conflict == "firm_id,supplier_gstin,return_period"
    assert (row["firm_id"], row["supplier_gstin"], row["return_period"], row["gstr3b_filed"], row["checked_by"]) == ("F1", GSTIN, "062025", False, "u-1")
    assert "client_id" not in row and out["checked_on"] == row["checked_on"]


def test_nobody_records_a_supplier_their_client_has_no_business_with(monkeypatch):
    db = _db(monkeypatch)
    for client, months in (("C1", ["062025", "072025"]), ("C2", ["062025"])):
        with pytest.raises(HTTPException) as e:
            checks.record_check(db, "F1", client, supplier_gstin=GSTIN, periods=months, filed=True, actor_id="u-1")
        assert e.value.status_code == 404
    assert db.upserts == []


def test_clearing_an_answer_removes_it_because_not_checked_is_not_an_answer(monkeypatch):
    db = _db(monkeypatch)
    out = checks.record_check(db, "F1", "C1", supplier_gstin=GSTIN, periods=["062025"], filed=None, actor_id="u-1")
    assert out["checked_on"] is None and db.upserts == [] and [t for t, _ in db.deletes] == ["supplier_return_checks"]
