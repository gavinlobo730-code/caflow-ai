"""What the product posts by itself, the ledger it finds for each, and a CA saying which one it is (POST-B-174).

WHAT WAS WRONG
    Most postings looked for their ledger by its name. Rename "Purchases" and every bill was refused; keep "HDFC Bank" and "SBI Bank" and the
    posting took whichever the database listed first; and nothing on a screen said which ledger a posting would use, or let anybody say so.

WHAT IS HELD
    * the choice: the marked ledger whatever it is called, else the one of the right kind whose name fits, else the one that bears the standard
      name, and never a guess between two; a ledger for one thing is not taken for another's ("Accumulated Depreciation - Plant & Machinery");
    * the list says, for each use, the ledger, that two could be it, or which other ledger takes it;
    * a mark is refused on the wrong kind of ledger, on one already for something else, and where a balance would be left behind;
    * the two doors are the caller's own firm's.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import routers.accounting as ac
from domain.accounting import control_accounts as C
from domain.accounting import ledger_choice
from models.accounting import LedgerUseIn
from services import control_ledger_service as svc
from services.coa_seed_service import STANDARD_COA
from services.phase2_journal_service import phase2_journal_service as K

FIRM, OTHER, CLIENT = "firm-1", "firm-2", "client-1"


class _Query:
    def __init__(self, rows, log):
        self.rows, self.log, self.tests, self.new, self.cut = rows, log, [], None, None

    def select(self, *_a, **_k): return self
    def order(self, *_a, **_k): return self
    def eq(self, col, v): self.tests.append(lambda r: r.get(col) == v); return self
    def is_(self, col, _v): self.tests.append(lambda r: r.get(col) is None); return self
    def in_(self, col, vs): self.tests.append(lambda r: r.get(col) in vs); return self
    def gt(self, col, v): self.tests.append(lambda r: r[col] > v); return self
    def ilike(self, col, pattern): self.tests.append(lambda r: ledger_choice.matches(r[col], pattern)); return self
    def limit(self, n): self.cut = (0, n); return self
    def range(self, a, b): self.cut = (a, b + 1); return self

    def or_(self, said):
        whose = said.split("client_id.eq.")[1].split(",")[0]
        self.tests.append(lambda r: r.get("client_id") in (None, whose)); return self

    def update(self, new): self.new = new; return self

    def execute(self):
        found = [r for r in self.rows if all(t(r) for t in self.tests)]
        if self.new is not None:
            for r in found:
                r.update(self.new)
                self.log.append((r["id"], self.new))
        found = sorted(found, key=lambda r: r["id"])
        return SimpleNamespace(data=[dict(r) for r in (found[slice(*self.cut)] if self.cut else found)])


class _Db:
    def __init__(self, *accounts, lines=()):
        self.tables = {"chart_of_accounts": list(accounts), "journal_lines": [{"id": f"l{i}", "account_id": a} for i, a in enumerate(lines)]}
        self.writes: list = []

    def table(self, name): return _Query(self.tables[name], self.writes)


def _account(id_, name, kind, *, key=None, firm=FIRM, client=None, active=True, code=None):
    return {"id": id_, "firm_id": firm, "client_id": client, "account_code": code or id_, "account_name": name, "account_type": kind, "system_account_key": key, "is_active": active}


def _standard():
    keyed = {code: ledger.key for code, ledger in C.BY_CODE.items()}
    return [_account(code, name, kind, key=keyed.get(code)) for code, name, kind, _sub in STANDARD_COA]


def _use(db, key):
    return next(u for u in svc.uses(db, FIRM) if u["key"] == key)


# ---- the choice -----------------------------------------------------------------------------------------------------------------------------

def test_a_marked_ledger_is_found_whatever_it_is_called_and_a_name_is_asked_only_where_none_is_marked():
    db = _Db(_account("a", "Goods for resale", "Expense", key="purchases"), _account("b", "Purchases", "Expense"))
    assert K._find_account(db, FIRM, CLIENT, "%Purchase%") == "a"
    assert K._find_account(_Db(_account("b", "Local Purchases", "Expense")), FIRM, CLIENT, "%Purchase%") == "b"


def test_two_that_could_be_it_are_named_and_neither_is_taken():
    db = _Db(_account("a", "HDFC Bank", "Asset"), _account("b", "SBI Bank", "Asset"), _account("c", "Bank Charges", "Expense"))
    with pytest.raises(ledger_choice.LedgerAmbiguous) as two:
        K._find_account(db, FIRM, CLIENT, "%Bank%", system_key="bank")
    assert "HDFC Bank" in str(two.value) and "SBI Bank" in str(two.value) and "Bank Charges" not in str(two.value) and "Account Groups" in str(two.value)
    assert _use(db, "bank")["problem"] == str(two.value) and _use(db, "bank")["account"] is None


def test_of_several_that_fit_the_one_with_the_standard_name_is_it():
    db = _Db(_account("a", "Purchase Returns Suspense", "Expense"), _account("b", "Purchases", "Expense"), _account("c", "Advance for Purchases", "Asset"))
    assert K._find_account(db, FIRM, CLIENT, "%Purchase%") == "b"


def test_a_cost_ledger_is_never_the_ledger_its_depreciation_is_kept_in():
    db = _Db(_account("a", "Accumulated Depreciation - Plant & Machinery", "Asset"), _account("b", "Plant & Machinery - Unit 2", "Asset"))
    assert _use(db, "asset_plant")["account"]["id"] == "b"


def test_stock_written_off_is_never_booked_as_a_loss_on_selling_an_asset():
    db = _Db(_account("a", "Loss on Asset Disposal", "Expense"), _account("b", "General Expenses", "Expense"))
    use = _use(db, "stock_written_off")
    assert use["account"] is None and use["goes_to"] == C.GENERAL_EXPENSES.what
    assert K._find_account(db, FIRM, CLIENT, "%Write%off%") == "b"


def test_a_database_that_fails_is_not_read_as_a_missing_ledger():
    class _Down:
        def table(self, _n): raise ConnectionError("down")
    with pytest.raises(ConnectionError):
        K._find_account(_Down(), FIRM, CLIENT, "%Purchase%")


# ---- the list --------------------------------------------------------------------------------------------------------------------------------

def test_the_standard_chart_has_a_ledger_for_every_use_or_says_where_it_goes():
    listed = svc.uses(_Db(*_standard()), FIRM)
    assert len(listed) == len({u["key"] for u in listed}) == len(svc.EVERY_USE)
    unsettled = [u["key"] for u in listed if u["problem"] or (u["account"] is None and u["goes_to"] is None)]
    assert unsettled == []


def test_a_clients_own_ledger_and_another_firms_are_not_on_the_list():
    db = _Db(_account("a", "Purchases", "Expense", client=CLIENT), _account("b", "Purchases", "Expense", firm=OTHER), _account("c", "Purchases", "Expense", active=False))
    assert _use(db, "purchases")["account"] is None


# ---- saying which one it is -----------------------------------------------------------------------------------------------------------------

def test_the_ca_settles_two_that_could_be_it():
    db = _Db(_account("a", "HDFC Bank", "Asset"), _account("b", "SBI Bank", "Asset"), lines=["a"])
    svc.say_what_it_is_for(db, firm_id=FIRM, account_id="b", key="bank")
    assert _use(db, "bank") | {"what": ""} == {"key": "bank", "what": "", "name": "Bank Account", "account_type": "Asset", "problem": None, "marked": True, "goes_to": None,
                                               "account": {"id": "b", "account_code": "b", "account_name": "SBI Bank"}}
    assert db.writes == [("b", {"system_account_key": "bank"})]


@pytest.mark.parametrize("account, key, said", [
    ("exp", "ar", '"Misc" is an Expense ledger, and the one for what customers owe is an Asset ledger.'),
    ("held", "purchases", '"Goods" is already the ledger for'),
    ("nowhere", "bank", "not an active ledger of the practice's chart"),
    ("bank2", "made_up", "not something the product posts by itself"),
])
def test_what_cannot_be_is_refused_in_words_and_writes_nothing(account, key, said):
    db = _Db(_account("exp", "Misc", "Expense"), _account("held", "Goods", "Expense", key="cogs"), _account("bank2", "HDFC", "Asset"), _account("nowhere", "X Bank", "Asset", firm=OTHER))
    with pytest.raises(svc.CannotBeThatLedger) as why:
        svc.say_what_it_is_for(db, firm_id=FIRM, account_id=account, key=key)
    assert said in str(why.value) and db.writes == []


def test_a_balance_that_holds_entries_stays_where_it_is_and_an_expense_may_move():
    db = _Db(_account("ar", "Trade Receivables", "Asset", key="ar"), _account("ar2", "Debtors", "Asset"), _account("p", "Purchases", "Expense", key="purchases"),
             _account("p2", "Raw material", "Expense"), lines=["ar", "p"])
    with pytest.raises(svc.CannotBeThatLedger, match="holds entries, so it stays the one"):
        svc.say_what_it_is_for(db, firm_id=FIRM, account_id="ar2", key="ar")
    assert db.writes == []
    svc.say_what_it_is_for(db, firm_id=FIRM, account_id="p2", key="purchases")
    assert db.writes == [("p", {"system_account_key": None}), ("p2", {"system_account_key": "purchases"})], "the old mark goes first"
    assert K._find_account(db, FIRM, CLIENT, "%Purchase%") == "p2"


def test_a_balance_with_no_entries_may_move_and_a_mark_already_there_changes_nothing():
    db = _Db(_account("ar", "Trade Receivables", "Asset", key="ar"), _account("ar2", "Debtors", "Asset"))
    svc.say_what_it_is_for(db, firm_id=FIRM, account_id="ar2", key="ar")
    assert _use(db, "ar")["account"]["id"] == "ar2"
    db.writes.clear()
    svc.say_what_it_is_for(db, firm_id=FIRM, account_id="ar2", key="ar")
    assert db.writes == []


# ---- the doors -----------------------------------------------------------------------------------------------------------------------------

def _caller(firm=FIRM):
    return {"id": "u", "firm_id": firm, "auth_user_id": "a", "email": "p@f.in", "role": "Partner"}


def test_the_doors_answer_for_the_callers_own_firm(monkeypatch):
    db = _Db(_account("a", "HDFC Bank", "Asset"), _account("b", "SBI Bank", "Asset"))
    monkeypatch.setattr(ac, "_prod_db", lambda: db)
    monkeypatch.setattr(ac, "can_access_client", lambda *_a: True)
    assert next(u for u in ac.list_ledger_uses(_caller())["data"] if u["key"] == "bank")["problem"]
    answer = ac.say_what_a_ledger_is_for(LedgerUseIn(key="bank", account_id="a"), _caller())["data"]
    assert next(u for u in answer if u["key"] == "bank")["account"]["id"] == "a"
    with pytest.raises(HTTPException) as gone:
        ac.say_what_a_ledger_is_for(LedgerUseIn(key="bank", account_id="b"), _caller(OTHER))
    assert gone.value.status_code == 404
    with pytest.raises(HTTPException) as wrong:
        ac.say_what_a_ledger_is_for(LedgerUseIn(key="purchases", account_id="b"), _caller())
    assert wrong.value.status_code == 422 and "an Asset ledger" in wrong.value.detail
