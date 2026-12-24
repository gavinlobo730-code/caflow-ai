"""An asset brought over part-way through a year, the input credit it carries, and the register beside the ledger.

POST-B-219: a position inside a year is taken with what each asset had accumulated on 1 April, because a reducing balance is one annual figure
off the year's OPENING written-down value (Companies Act 2013 Schedule II).
POST-B-226: whether input credit was taken on the purchase is recorded, because CGST s.18(6) at a disposal and Rule 43 both turn on it.
POST-B-227: the register's totals are compared with the ledger's, and a difference is named and never netted.

The expected figures are worked out in the comments and not taken from the engine.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import routers.fixed_assets as fa
from domain.fixed_assets import opening_register as reg, register_tie_out as tie
from models.accounting import DepreciationIn, FixedAssetUpdateIn
from tests.test_opening_register_import import CALLER, FIRM, R, _import, _setup

SEPT = "30-09-2026"


@pytest.fixture()
def db(monkeypatch):
    return _setup(monkeypatch)


def _plan(row, as_at=date(2026, 9, 30)):
    [v] = reg.plan([row], {}, as_at=as_at)
    return v


def _asset(db, asset_id):
    return next(a for a in db.rows("fixed_assets") if a["id"] == asset_id)


def _post(asset_id, period):
    return fa.post_depreciation(asset_id, DepreciationIn(period=period), CALLER)["data"]["depreciation_paise"]


# ── a position inside a year ─────────────────────────────────────────────────

def test_a_position_inside_a_year_needs_what_had_accumulated_when_it_opened():
    v = _plan(R(1))
    assert v.status == reg.REJECTED
    assert "01 Apr 2026 is blank" in v.problems[0] and "FY 2026-27" in v.problems[0]
    more = _plan(R(1, year_opening_accumulated_paise=40_000_01))
    assert "is more than at 30 Sep 2026" in more.problems[0]
    assert "cannot be negative" in _plan(R(1, year_opening_accumulated_paise=-1)).problems[0]
    good = _plan(R(1, year_opening_accumulated_paise=33_000_00)).planned.as_row()
    assert good["depreciation_fy"] == "2026-27"
    assert good["depreciation_fy_start_accum_paise"] == good["opening_year_accumulated_paise"] == 33_000_00
    assert good["accumulated_depreciation_paise"] == 40_000_00 and str(good["depreciation_posted_through"]) == "2026-09-30"


def test_what_was_bought_in_the_year_or_is_land_opened_it_at_nil():
    bought_in_year = R(1, purchase_date="10-05-2026", accumulated_depreciation_paise=3_000_00)
    assert _plan(bought_in_year).planned.as_row()["depreciation_fy_start_accum_paise"] == 0
    said = R(1, purchase_date="10-05-2026", accumulated_depreciation_paise=3_000_00, year_opening_accumulated_paise=1_00)
    assert "bought after that day" in _plan(said).problems[0]
    land = R(1, asset_category="Land", depreciation_method="", accumulated_depreciation_paise=0)
    assert _plan(land).planned.as_row()["depreciation_fy_start_accum_paise"] == 0


def test_a_31_march_position_asks_for_no_such_figure():
    row = _plan(R(1), as_at=date(2026, 3, 31)).planned.as_row()
    assert (row["depreciation_fy"], row["depreciation_fy_start_accum_paise"], row["opening_year_accumulated_paise"]) == (None, None, None)


def test_the_rest_of_the_year_is_charged_off_the_years_opening_and_not_the_position(db):
    # Cost 1,00,000; 33,000 accumulated on 1 April, so the year opens at 67,000. At 15% the year is 10,050, a month 837.50.
    # Off the position's own 60,000 it would be 9,000 a year and 750 a month, which is the error this column prevents.
    out = _import([R(1, wdv_rate_percent="15", accumulated_depreciation_paise=38_025_00, year_opening_accumulated_paise=33_000_00)], as_at=SEPT)
    asset_id = out["rows"][0]["id"]
    assert out["next_depreciation_month"] == "2026-10"
    charged = [_post(asset_id, m) for m in ("2026-10", "2026-11", "2026-12", "2027-01", "2027-02", "2027-03")]
    assert charged == [837_50] * 6
    # Six months in the old books (5,025) and six here make the year's 10,050 in full.
    assert _asset(db, asset_id)["accumulated_depreciation_paise"] == 33_000_00 + 10_050_00
    # The next year re-bases on its own opening: 56,950 at 15% is 8,542.50, a month 711.87 or 711.88.
    assert _post(asset_id, "2027-04") in (711_87, 711_88)


# ── taking months back across a 1 April ──────────────────────────────────────

def test_a_reversal_back_into_the_positions_year_finds_the_stated_opening(db):
    out = _import([R(1, wdv_rate_percent="15", accumulated_depreciation_paise=38_025_00, year_opening_accumulated_paise=33_000_00)], as_at=SEPT)
    asset_id = out["rows"][0]["id"]
    for m in ("2026-10", "2026-11", "2026-12", "2027-01", "2027-02", "2027-03", "2027-04"):
        _post(asset_id, m)
    fa.reverse_depreciation(asset_id, "2027-04", CALLER)
    row = _asset(db, asset_id)
    assert (row["depreciation_fy"], row["depreciation_fy_start_accum_paise"]) == ("2026-27", 33_000_00)
    fa.reverse_depreciation(asset_id, "2027-03", CALLER)
    assert _post(asset_id, "2027-03") == 837_50


def test_a_reversal_back_into_a_year_charged_here_finds_that_years_opening(db):
    # 60,000 at 15% is 9,000 for 2026-27, 750 a month. April 2027 opens at 51,000.
    asset_id = _import([R(1, wdv_rate_percent="15")])["rows"][0]["id"]
    for m in range(4, 13):
        _post(asset_id, f"2026-{m:02d}")
    for m in ("2027-01", "2027-02", "2027-03", "2027-04"):
        _post(asset_id, m)
    fa.reverse_depreciation(asset_id, "2027-04", CALLER)
    row = _asset(db, asset_id)
    assert (row["depreciation_fy"], row["depreciation_fy_start_accum_paise"]) == ("2026-27", 40_000_00), "the note reads the year's charge from this"
    assert row["accumulated_depreciation_paise"] - row["depreciation_fy_start_accum_paise"] == 9_000_00
    fa.reverse_depreciation(asset_id, "2027-03", CALLER)
    # Cleared, as it was, March came back at 15% of 51,750 over twelve: 646.87.
    assert _post(asset_id, "2027-03") == 750_00
    assert _asset(db, asset_id)["accumulated_depreciation_paise"] == 49_000_00


def test_a_reversal_back_to_a_31_march_position_clears_the_year_as_before(db):
    asset_id = _import([R(1, wdv_rate_percent="15")])["rows"][0]["id"]
    _post(asset_id, "2026-04")
    fa.reverse_depreciation(asset_id, "2026-04", CALLER)
    row = _asset(db, asset_id)
    assert (row["depreciation_fy"], row["depreciation_fy_start_accum_paise"]) == (None, None)
    assert str(row["depreciation_posted_through"])[:10] == "2026-03-31" and _post(asset_id, "2026-04") == 750_00


# ── the input credit ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("over,words", [
    (dict(cgst_paise=9_000_00, sgst_paise=9_000_00), "without saying whether input credit was taken"),
    (dict(credit_taken="Yes"), "no CGST, SGST or IGST"),
    (dict(credit_taken="perhaps", igst_paise=1), "Yes or No"),
    (dict(credit_taken="Yes", igst_paise=-1), "IGST on the purchase"),
])
def test_a_tax_and_the_answer_about_its_credit_go_together(over, words):
    v = _plan(R(1, **over), as_at=date(2026, 3, 31))
    assert v.status == reg.REJECTED and any(words in p for p in v.problems), v.problems


def test_the_credit_is_stored_and_an_unanswered_one_is_named(db):
    out = _import([R(1, cgst_paise=9_000_00, sgst_paise=9_000_00, credit_taken="yes"), R(2, igst_paise=18_000_00, credit_taken="No"), R(3)])
    rows = {a["asset_code"]: a for a in db.rows("fixed_assets")}
    assert (rows["TAG-001"]["cgst_paise"], rows["TAG-001"]["sgst_paise"], rows["TAG-001"]["itc_eligible"]) == (9_000_00, 9_000_00, True)
    assert (rows["TAG-002"]["igst_paise"], rows["TAG-002"]["itc_eligible"]) == (18_000_00, False)
    assert rows["TAG-003"]["itc_eligible"] is None
    assert any("input credit" in g and g.startswith("1 asset") for g in out["gaps"]), out["gaps"]
    assert db.rows("journal_entries") == []


def test_the_credit_can_be_recorded_later_and_moves_nothing_in_the_books(db):
    asset_id = _import([R(1)])["rows"][0]["id"]
    res = fa.correct_asset(asset_id, FixedAssetUpdateIn(igst_paise=18_000_00, itc_eligible=True), CALLER)["data"]
    assert res["acquisition_reposted"] is False and db.rows("journal_entries") == []
    row = _asset(db, asset_id)
    assert (row["igst_paise"], row["itc_eligible"], row["purchase_cost_paise"]) == (18_000_00, True, 1_00_000_00)
    with pytest.raises(HTTPException) as exc:
        fa.correct_asset(asset_id, FixedAssetUpdateIn(igst_paise=0), CALLER)
    assert exc.value.status_code == 422 and "no CGST, SGST or IGST" in exc.value.detail
    # The cost beside it is still the opening balances' and still refused, and the credit sent with it is not written either.
    with pytest.raises(HTTPException) as exc:
        fa.correct_asset(asset_id, FixedAssetUpdateIn(purchase_cost_paise=2_00_000_00, igst_paise=1_00), CALLER)
    assert exc.value.status_code == 422 and _asset(db, asset_id)["igst_paise"] == 18_000_00


def test_the_credit_of_an_asset_already_sold_is_not_changed_under_the_sale(db):
    asset_id = _import([R(1)])["rows"][0]["id"]
    _asset(db, asset_id)["is_disposed"] = True
    with pytest.raises(HTTPException) as exc:
        fa.correct_asset(asset_id, FixedAssetUpdateIn(igst_paise=18_000_00, itc_eligible=True), CALLER)
    assert exc.value.status_code == 422 and not _asset(db, asset_id)["igst_paise"]


# ── the register beside the ledger ───────────────────────────────────────────

def _ledger(name, debit):
    return tie.LedgerBalance(account_code="1", account_name=name, debit_paise=debit)


ASSETS = [{"purchase_cost_paise": 1_00_000_00, "accumulated_depreciation_paise": 40_000_00, "is_disposed": False},
          {"purchase_cost_paise": 50_000_00, "accumulated_depreciation_paise": 0, "is_disposed": False},
          {"purchase_cost_paise": 9_00_000_00, "accumulated_depreciation_paise": 1_00, "is_disposed": True}]


def test_a_register_that_is_the_breakup_of_its_ledgers_agrees_and_a_sold_asset_is_in_neither():
    out = tie.compare(ASSETS, [_ledger("Plant & Machinery", 1_00_000_00), _ledger("Land", 50_000_00), _ledger("Accumulated Depreciation", -40_000_00)])
    assert out["agrees"] and out["sentences"] == [] and out["assets"] == 2
    assert out["net"] == {"register_paise": 1_10_000_00, "ledger_paise": 1_10_000_00, "difference_paise": 0}


def test_each_side_is_named_with_its_direction_and_never_netted():
    out = tie.compare(ASSETS, [_ledger("Plant & Machinery", 1_60_000_00), _ledger("Accumulated Depreciation", -35_000_00)])
    assert not out["agrees"] and out["cost"]["difference_paise"] == 10_000_00 and out["accumulated"]["difference_paise"] == -5_000_00
    assert len(out["sentences"]) == 2
    assert "₹10,000.00 more" in out["sentences"][0] and "₹5,000.00 less" in out["sentences"][1]


def test_books_kept_at_written_down_value_are_said_to_be_that():
    out = tie.compare(ASSETS, [_ledger("Plant & Machinery", 60_000_00), _ledger("Land", 50_000_00)])
    assert out["net"]["difference_paise"] == 0 and not out["agrees"]
    assert len(out["sentences"]) == 1 and out["sentences"][0].startswith("The net block agrees.")


def test_a_client_with_neither_is_not_told_that_anything_agrees_in_words():
    out = tie.compare([], [])
    assert out["agrees"] and out["assets"] == 0 and out["ledgers"] == [] and out["sentences"] == []


def test_the_comparison_reads_this_clients_fixed_asset_ledgers_only(db):
    accounts = {a["account_name"]: a["id"] for a in db.rows("chart_of_accounts")}
    for a in db.rows("chart_of_accounts"):
        if a["account_name"] in ("Plant & Machinery", "Accumulated Depreciation"):
            a["account_subtype"] = "Fixed Asset"
    _import([R(1)])
    for client, name, dr, cr in (("CLI", "Plant & Machinery", 1_00_000_00, 0), ("CLI", "Accumulated Depreciation", 0, 40_000_00),
                                 ("OTHER", "Plant & Machinery", 7_00_000_00, 0), ("CLI", "Depreciation Expense", 9_000_00, 0)):
        db.seed("account_period_balances", {"firm_id": FIRM, "client_id": client, "account_id": accounts[name], "period_month": "2026-04-01",
                                            "debit_paise": dr, "credit_paise": cr})
    out = fa.ledger_tie_out("CLI", CALLER)["data"]
    assert out["cost"] == {"register_paise": 1_00_000_00, "ledger_paise": 1_00_000_00, "difference_paise": 0}, out
    assert out["accumulated"]["ledger_paise"] == 40_000_00 and out["agrees"] is True
    assert db.rows("journal_entries") == []


@pytest.mark.parametrize("read", [fa.ledger_tie_out, fa.income_tax_blocks])
def test_both_reads_ask_for_the_client_in_reach(monkeypatch, db, read):
    asked = []

    def refuse(_user, client):
        asked.append(client)
        raise HTTPException(status_code=404, detail="Client not found")

    monkeypatch.setattr(fa, "assert_client_access", refuse)
    with pytest.raises(HTTPException):
        read("CLI", dict(CALLER, role="Executive"))
    assert asked == ["CLI"]
