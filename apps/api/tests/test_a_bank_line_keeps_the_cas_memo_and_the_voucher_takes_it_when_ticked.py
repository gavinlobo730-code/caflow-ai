"""The CA's memo on a bank line, and the voucher's narration (POST-B-229, migration 875; the owner's decision of 1-12-2026)."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import services.bank_memo_service as memos
import services.bank_posting_service as bps
import services.bank_split_service as bss
import services.phase2_journal_service as pjs
from domain.banking import memo as rule
from tests.e2e_harness import FakeDB, wire_e2e, seed_standard_coa

FIRM, CLIENT = "FIRM-A", "CLI"
ACTOR = {"id": "u-int", "auth_user_id": "u-auth"}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [bps, bss, pjs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.log = []
    monkeypatch.setattr("services.audit_service.log_event", lambda *a, **k: d.log.append((a, k)), raising=False)
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2025-04-01"})
    d.coa = seed_standard_coa(d, FIRM, CLIENT)
    d.seed("chart_of_accounts", {"id": "ACC-RENT", "firm_id": FIRM, "client_id": CLIENT, "system_account_key": None,
                                 "account_name": "Rent", "account_type": "Expense", "is_active": True})
    d.seed("bank_transactions", {"id": "T", "firm_id": FIRM, "client_id": CLIENT, "transaction_date": "2025-06-14",
                                 "description": "NEFT-N0123-SHARMA", "debit_paise": 40_000_00, "credit_paise": 0, "category": "Expense",
                                 "match_status": "unmatched", "memo": None, "memo_is_narration": False, "posted_journal_id": None})
    return d


def _set(db, memo, tick):
    return memos.set_memo(db, FIRM, "T", memo=memo, use_as_narration=tick, actor=ACTOR)


def _post(db):
    return bps.bank_posting_service.post(db, FIRM, "T", bank_account_id=db.coa["bank"], account_id="ACC-RENT", actor_id="u-int")


@pytest.mark.parametrize("memo, tick, narration", [
    ("June rent,\n shop 4", True, "June rent, shop 4"),
    ("June rent, shop 4", False, "Bank: NEFT-N0123-SHARMA"),
    (None, True, "Bank: NEFT-N0123-SHARMA"),
])
def test_the_voucher_takes_the_memo_only_where_it_is_ticked_and_the_preview_says_the_same(db, memo, tick, narration):
    out = _set(db, memo, tick)
    assert out["voucher_narration"] == narration
    shown = bps.bank_posting_service.preview(db, FIRM, "T", bank_account_id=db.coa["bank"], account_id="ACC-RENT")
    _post(db)
    assert db.rows("journal_entries")[0]["narration"] == narration == shown["narration"]
    assert db.rows("bank_transactions")[0]["description"] == "NEFT-N0123-SHARMA", "the bank's own text was overwritten"


def test_on_a_line_in_the_books_the_memo_is_a_note_and_the_tick_does_not_move(db):
    _set(db, "June rent", True)
    _post(db)
    out = _set(db, "June rent, paid late", False)
    assert out["memo"] == "June rent, paid late" and out["memo_is_narration"] is True and out["note"] == memos.IN_THE_BOOKS
    assert out["voucher_narration"] is None
    assert db.rows("journal_entries")[0]["narration"] == "June rent"
    assert _set(db, "", False)["memo_is_narration"] is False, "a tick with no memo is refused by the table"


def test_the_change_is_logged_with_what_it_replaced_and_a_long_memo_is_refused(db):
    _set(db, "first", False)
    _set(db, "second", True)
    _args, kw = db.log[-1]
    assert kw["old_data"] == {"memo": "first", "memo_is_narration": False} and kw["new_data"] == {"memo": "second", "memo_is_narration": True}
    assert kw["actor_id"] == "u-auth"
    with pytest.raises(HTTPException) as e:
        _set(db, "x" * (rule.MEMO_MAX + 1), False)
    assert e.value.status_code == 422 and "at most 500" in e.value.detail
    with pytest.raises(HTTPException) as e:
        memos.set_memo(db, "ANOTHER-FIRM", "T", memo="x", use_as_narration=False, actor=ACTOR)
    assert e.value.status_code == 404
