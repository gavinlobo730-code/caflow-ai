"""A disposal recorded by mistake is taken back whole: its entries, and the register it changed (POST-A-773).

WHAT WAS WRONG. Reversing the disposal's entry from the ledger put the cost back on the balance sheet and left the asset sold on the register. The
register's own check then told a CA to "un-dispose the asset", and nothing did.

WHAT IS HELD HERE. After it is taken back the asset stands exactly as it did before the sale (figures, note and GST treatment), every ledger the
sale touched is back where it was, and the asset can be depreciated and sold again. It is refused where the same locks would refuse the sale,
where a bank line answers for the entry, and where what stood before was never kept. A reversal that fails leaves the asset sold.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.fixed_assets as fa
from models.accounting import DisposalIn
from services import fixed_asset_disposal_undo as undo
from tests.test_a_sale_is_charged_to_its_day import CALLER, CLIENT, FIRM, LAKH, MONTH, _balance, _dispose, _live, _machine, _post, db  # noqa: F401  (db is the fixture)

TOUCHED = ("Plant & Machinery", "Accumulated Depreciation", "Depreciation Expense", "Profit on Asset Disposal", "Loss on Asset Disposal", "Bank Accounts")


@pytest.fixture(autouse=True)
def _open_year(monkeypatch, db):  # noqa: F811
    monkeypatch.setattr(undo.period_lock_service, "assert_not_closed", lambda *a, **k: None)
    monkeypatch.setattr(fa, "log_event", lambda *a, **k: None)


def _take_back(asset):
    return fa.take_back_disposal(asset["id"], CALLER)["data"]


def _figures(db):  # noqa: F811
    return {name: _balance(db, name) for name in TOUCHED}


@pytest.mark.parametrize("on, day_counted", [("2025-06-12", True), ("2025-05-20", False), ("2025-05-31", True)],
                         ids=["days charged to the sale", "days charged after it taken back", "a whole month"])
def test_the_register_and_the_ledger_stand_as_they_did(db, on, day_counted):  # noqa: F811
    asset = _machine(db, notes="Bought from Jyoti", accumulated_depreciation_paise=0)
    _post(db, asset, "2025-04", "2025-05")
    before, figures = dict(_live(db, asset)), _figures(db)
    fa.dispose_asset(asset["id"], DisposalIn(disposal_date=on, sale_proceeds_paise=5 * LAKH, disposal_day_counted=day_counted, notes="Sold to B"), CALLER)
    assert _live(db, asset)["notes"] == "Sold to B" and _figures(db) != figures
    out = _take_back(asset)
    after = _live(db, asset)
    changed = {k for k in {*before, *after} if before.get(k) != after.get(k)} - {"register_version", "updated_at"}
    assert not {k for k in changed if after.get(k) not in (None, False)}, "something of the sale is still on the row"
    assert after["notes"] == "Bought from Jyoti" and after["is_disposed"] is False and after["before_disposal"] is None
    assert _figures(db) == figures
    assert len(out["reversed_entry_ids"]) == out["entries_found"] == (1 if on == "2025-05-31" else 2)
    assert {e["entry_date"] for e in db.rows("journal_entries") if e["id"] in out["reversed_entry_ids"]} == {on}, "a reversal in another month leaves the sale in its own"


def test_it_can_be_depreciated_and_sold_again(db):  # noqa: F811
    asset = _machine(db)
    _post(db, asset, "2025-04", "2025-05")
    _dispose(asset, "2025-06-12", True)
    _take_back(asset)
    _post(db, _live(db, asset), "2025-06")
    assert _live(db, asset)["accumulated_depreciation_paise"] == 3 * MONTH
    assert _dispose(asset, "2025-06-30", True)["wdv_at_disposal"] == 12 * LAKH - 3 * MONTH
    assert _balance(db, "Accumulated Depreciation") == 0


def test_an_entry_already_reversed_from_the_ledger_is_work_done(db):  # noqa: F811
    asset = _machine(db)
    _post(db, asset, "2025-04", "2025-05")
    figures = _figures(db)
    sold = _dispose(asset, "2025-06-12", True)
    fa._journal_svc.reverse_entry(db, FIRM, sold["journal_entry_id"], "2025-06-12", narration="by hand", created_by="u-int")
    out = _take_back(asset)
    assert out["entries_found"] == 1 and _figures(db) == figures and _live(db, asset)["is_disposed"] is False


def test_a_reversal_that_fails_leaves_the_asset_sold_and_the_click_can_be_made_again(db, monkeypatch):  # noqa: F811
    asset = _machine(db)
    _post(db, asset, "2025-04", "2025-05")
    figures = _figures(db)
    _dispose(asset, "2025-06-12", True)
    sold = dict(_live(db, asset))
    real, seen = fa._reverse_tolerating_already_reversed, []

    def second_fails(*a, **k):
        seen.append(a)
        if len(seen) == 2:
            raise ValueError("the ledger did not answer")
        return real(*a, **k)
    monkeypatch.setattr(fa, "_reverse_tolerating_already_reversed", second_fails)
    with pytest.raises(HTTPException) as failed:
        _take_back(asset)
    assert failed.value.status_code == 502 and "still shows as disposed of" in failed.value.detail
    assert {k: v for k, v in _live(db, asset).items() if k not in ("register_version", "updated_at")} == {
        k: v for k, v in sold.items() if k not in ("register_version", "updated_at")}
    monkeypatch.setattr(fa, "_reverse_tolerating_already_reversed", real)
    _take_back(asset)
    assert _figures(db) == figures and _live(db, asset)["is_disposed"] is False


def test_what_refuses_it(db, monkeypatch):  # noqa: F811
    held = _machine(db, asset_code="HELD")
    with pytest.raises(HTTPException) as said:
        _take_back(held)
    assert said.value.status_code == 409 and "nothing to take back" in said.value.detail

    asset = _machine(db)
    _post(db, asset, "2025-04", "2025-05")
    entry = _dispose(asset, "2025-06-12", True)["journal_entry_id"]
    line = db.seed("bank_transactions", {"firm_id": FIRM, "client_id": CLIENT, "posted_journal_id": entry, "transaction_date": "2025-06-13"})
    with pytest.raises(HTTPException) as said:
        _take_back(asset)
    assert "13 Jun 2025 is tied to this sale" in said.value.detail and _live(db, asset)["is_disposed"] is True
    seen = []
    monkeypatch.setattr(undo, "privileged_for", lambda d: seen.append(d) or d)
    with pytest.raises(HTTPException):
        _take_back(asset)
    assert seen, "asked under the caller's sign-in, a member blocked from Banking is shown no line and the tie is missed"
    line_row = next(r for r in db.rows("bank_transactions") if r["id"] == line["id"])
    line_row["posted_journal_id"] = None

    # A sale recorded before the figures were kept: refused where its days changed them, and taken back where they did not.
    _live(db, asset)["before_disposal"] = None
    with pytest.raises(HTTPException) as said:
        _take_back(asset)
    assert said.value.status_code == 422 and "was not kept when it was recorded" in said.value.detail
    whole = _machine(db, asset_code="LTH-9")
    _post(db, whole, "2025-04")
    _dispose(whole, "2025-04-30", True)
    _live(db, whole)["before_disposal"] = None
    _take_back(whole)
    assert _live(db, whole)["is_disposed"] is False and _live(db, whole)["accumulated_depreciation_paise"] == MONTH

    # A component goes back after the asset it is part of.
    main = _machine(db, asset_code="MAIN", is_disposed=True, disposal_date="2025-05-31")
    part = _machine(db, asset_code="PART", is_disposed=True, disposal_date="2025-05-31", component_of=main["id"])
    with pytest.raises(HTTPException) as said:
        _take_back(part)
    assert "component of MAIN" in said.value.detail


@pytest.mark.parametrize("rate, asked", [(1800, "assert_open"), (None, "assert_not_closed")], ids=["a sale in the GST return", "one in none"])
def test_the_locks_are_the_ones_the_sale_met(db, monkeypatch, rate, asked):  # noqa: F811
    asset = _machine(db, is_disposed=True, disposal_date="2025-05-31", disposal_gst_rate_bps=rate)
    calls = []
    for name in ("assert_open", "assert_not_closed"):
        monkeypatch.setattr(undo.period_lock_service, name, lambda *a, _n=name: calls.append((_n, a[1:])))
    monkeypatch.setattr(undo.period_validation_service, "validate_posting_date", lambda *a, **k: calls.append(("year", a)))
    _take_back(asset)
    assert calls == [("year", (FIRM, "2025-05-31")), (asked, (FIRM, CLIENT, "2025-05-31"))]


def test_a_member_not_assigned_to_the_client_is_told_the_asset_is_not_there(db, monkeypatch):  # noqa: F811
    asset = _machine(db, is_disposed=True, disposal_date="2025-05-31")
    monkeypatch.setattr(fa, "can_access_client", lambda *a: False)
    with pytest.raises(HTTPException) as said:
        _take_back(asset)
    assert (said.value.status_code, said.value.detail) == (404, "Asset not found") and _live(db, asset)["is_disposed"] is True
