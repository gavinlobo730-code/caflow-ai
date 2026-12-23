"""An asset sold inside a month is charged depreciation up to the day of the sale (Schedule II Part C Note 2, POST-A-113).

WHAT WAS WRONG. The disposal charged whole months only and said, afterwards, that the days before the sale "were NOT charged". Note 2 charges them:
"calculated on a pro rata basis ... up to the date on which such asset has been sold". A month charged in full before a sale in it was recorded
kept the days after the sale. And an asset that charges nothing (land, or one at its residual) could never be sold: the refusal named months
that no posting can ever charge.

WHAT IS CHOSEN AND WHAT IS NOT. Whether the day of the sale is one of the days, the words "up to the date" do not settle: both figures are shown and
the CA's choice is recorded.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.fixed_assets as fa
import services.gst_return_service as grs
import services.phase2_journal_service as pjs
from domain.fixed_assets import disposal_month as dm
from models.accounting import DisposalIn
from tests.e2e_harness import FakeDB, wire_e2e, seed_standard_coa

FIRM, CLIENT = "FIRM-A", "CLI"
CALLER = {"firm_id": FIRM, "id": "u-int", "auth_user_id": "auth", "email": "ca@f.test", "role": "Partner"}
LAKH = 1_00_000_00
#: A straight-line machine of Rs 12,00,000 over ten years: Rs 1,20,000 a year, Rs 10,000 a month.
MONTH = 10_000_00


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [fa, grs, pjs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2025-04-01"})
    d.coa = seed_standard_coa(d, FIRM, CLIENT)
    for name in ("Plant & Machinery", "Land & Building", "Accumulated Depreciation", "Depreciation Expense", "Profit on Asset Disposal", "Loss on Asset Disposal"):
        d.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "system_account_key": None, "account_name": name, "is_active": True})
    monkeypatch.setattr(fa, "_db", lambda: d)
    monkeypatch.setattr(fa.timeline_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(fa.period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(fa.period_lock_service, "assert_open", lambda *a, **k: None)
    return d


def _machine(db, **kw):
    row = {"firm_id": FIRM, "client_id": CLIENT, "asset_name": "Lathe", "asset_code": "LTH-1", "asset_category": "Plant & Machinery",
           "is_disposed": False, "purchase_date": "2025-04-01", "purchase_cost_paise": 12 * LAKH, "salvage_value_paise": 0, "useful_life_years": 10,
           "depreciation_method": "SL", "accumulated_depreciation_paise": 0, "depreciation_posted_through": None, "disposal_day_counted": None,
           "itc_eligible": None, "deleted_at": None, "notes": None}
    row.update(kw)
    return db.seed("fixed_assets", row)


def _post(db, asset, *periods):
    for p in periods:
        fa._post_one_month(db, asset, p, FIRM)


def _live(db, asset):
    return next(a for a in db.rows("fixed_assets") if a["id"] == asset["id"])


def _dispose(asset, on, day_counted=None, proceeds=5 * LAKH):
    return fa.dispose_asset(asset["id"], DisposalIn(disposal_date=on, sale_proceeds_paise=proceeds, disposal_day_counted=day_counted), CALLER)["data"]


def _preview(asset, on, day_counted=None, proceeds=5 * LAKH):
    return fa.preview_disposal(asset["id"], proceeds_paise=proceeds, disposal_date=on, gst_rate_bps=None, is_interstate=False, is_supply=None,
                               disposal_day_counted=day_counted, current_user=CALLER)["data"]


def _balance(db, account):
    ids = {a["id"] for a in db.rows("chart_of_accounts") if a["account_name"] == account}
    return sum(int(l["debit_paise"]) - int(l["credit_paise"]) for l in db.rows("journal_lines") if l["account_id"] in ids)


# ── the days before the sale ─────────────────────────────────────────────────

@pytest.mark.parametrize("day_counted, days", [(True, 12), (False, 11)])
def test_the_days_up_to_the_sale_are_charged_and_leave_with_the_asset(db, day_counted, days):
    asset = _machine(db)
    _post(db, asset, "2025-04", "2025-05")
    out = _dispose(asset, "2025-06-12", day_counted)
    charge = MONTH * days // 30
    assert out["depreciation_to_the_sale"] == {"days": days, "day_counted": day_counted, "depreciation_paise": charge, "adjustment_paise": charge,
                                               "journal_entry_id": out["depreciation_to_the_sale"]["journal_entry_id"]}
    assert out["wdv_at_disposal"] == 12 * LAKH - 2 * MONTH - charge
    row = _live(db, asset)
    assert row["accumulated_depreciation_paise"] == 2 * MONTH + charge and row["disposal_day_counted"] is day_counted
    assert _balance(db, "Depreciation Expense") == 2 * MONTH + charge
    assert _balance(db, "Accumulated Depreciation") == 0, "all of it leaves with the asset"
    entry = next(e for e in db.rows("journal_entries") if e["id"] == out["depreciation_to_the_sale"]["journal_entry_id"])
    assert entry["entry_date"] == "2025-06-12" and entry["reference_no"] == "FA-DEPN-LTH-1-SALE"


def test_the_day_of_the_sale_is_asked_and_both_figures_are_named(db):
    asset = _machine(db, depreciation_posted_through="2025-05-31", accumulated_depreciation_paise=2 * MONTH)
    with pytest.raises(HTTPException) as refused:
        _dispose(asset, "2025-06-12")
    assert refused.value.status_code == 422
    for said in ("12 days, ₹4,000.00, with the day", "11 days, ₹3,666.66, without it", "Note 2"):
        assert said in refused.value.detail
    assert _live(db, asset)["is_disposed"] is False and not db.rows("journal_entries")


def test_the_preview_shows_both_readings_and_no_gain_until_one_is_chosen(db):
    asset = _machine(db, depreciation_posted_through="2025-05-31", accumulated_depreciation_paise=2 * MONTH)
    before = _preview(asset, "2025-06-12")
    assert before["gain_loss_paise"] is None and before["wdv_at_disposal"] is None
    with_day, without = before["month_of_sale"]["readings"]
    assert (with_day["days"], without["days"]) == (12, 11) and before["month_of_sale"]["choice_needed"] is True
    chosen = _preview(asset, "2025-06-12", True)
    assert chosen["gain_loss_paise"] == with_day["gain_loss_paise"] and chosen["wdv_at_disposal"] == with_day["wdv_at_disposal"]
    assert not db.rows("journal_entries")
    out = _dispose(asset, "2025-06-12", True)
    assert (out["gain_loss_paise"], out["wdv_at_disposal"]) == (chosen["gain_loss_paise"], chosen["wdv_at_disposal"])


def test_an_asset_bought_and_sold_in_one_month_is_charged_for_the_days_held(db):
    asset = _machine(db, purchase_date="2025-04-10")
    assert _dispose(asset, "2025-04-25", True)["depreciation_to_the_sale"]["depreciation_paise"] == MONTH * 16 // 30
    same_day = _machine(db, asset_code="LTH-2", purchase_date="2025-04-10")
    out = _dispose(same_day, "2025-04-10", False)
    assert out["depreciation_to_the_sale"]["days"] == 0 and out["depreciation_to_the_sale"]["journal_entry_id"] is None
    assert _live(db, same_day)["depreciation_posted_through"] is None


# ── what was charged after the sale ──────────────────────────────────────────

def test_a_month_already_charged_in_full_gives_back_the_days_after_the_sale(db):
    asset = _machine(db)
    _post(db, asset, "2025-04", "2025-05", "2025-06")
    out = _dispose(asset, "2025-06-12", True)
    assert out["depreciation_to_the_sale"]["adjustment_paise"] == MONTH * 12 // 30 - MONTH
    assert _balance(db, "Depreciation Expense") == 2 * MONTH + MONTH * 12 // 30
    assert _balance(db, "Accumulated Depreciation") == 0


def test_months_charged_after_the_sale_in_the_same_year_come_back_with_it(db):
    asset = _machine(db)
    _post(db, asset, "2025-04", "2025-05", "2025-06", "2025-07", "2025-08")
    _dispose(asset, "2025-06-12", False)
    assert _balance(db, "Depreciation Expense") == 2 * MONTH + MONTH * 11 // 30
    assert _live(db, asset)["accumulated_depreciation_paise"] == 2 * MONTH + MONTH * 11 // 30


def test_a_month_charged_in_the_next_year_is_reversed_there_first(db):
    asset = _machine(db)
    _post(db, asset, *[f"2025-{m:02d}" for m in range(4, 13)], "2026-01", "2026-02", "2026-03", "2026-04")
    with pytest.raises(HTTPException) as refused:
        _dispose(asset, "2026-02-10", True)
    assert "reverse 2026-04 first" in refused.value.detail and "in the financial year after this sale" in refused.value.detail
    assert "reverse 2026-04 first" in _preview(asset, "2026-02-10")["blocked"]


def test_a_sale_on_the_last_day_of_a_charged_month_with_the_day_counted_posts_nothing_more(db):
    asset = _machine(db)
    _post(db, asset, "2025-04", "2025-05")
    out = _dispose(asset, "2025-05-31", True)
    assert out["depreciation_to_the_sale"]["adjustment_paise"] == 0
    assert _balance(db, "Depreciation Expense") == 2 * MONTH


# ── assets that charge nothing ───────────────────────────────────────────────

def test_land_is_sold_without_a_month_to_post_first(db):
    land = _machine(db, asset_category="Land", useful_life_years=None, purchase_date="2023-04-10")
    out = _dispose(land, "2025-06-12", proceeds=20 * LAKH)
    assert out["depreciation_to_the_sale"] is None and out["gain_loss_paise"] == 8 * LAKH
    assert _balance(db, "Depreciation Expense") == 0


def test_an_asset_already_written_down_to_its_residual_is_sold_without_a_month_to_post_first(db):
    done = _machine(db, purchase_date="2010-04-01", accumulated_depreciation_paise=12 * LAKH, depreciation_posted_through="2020-03-31")
    out = _dispose(done, "2025-06-12", proceeds=LAKH)
    assert out["wdv_at_disposal"] == 0 and out["gain_loss_paise"] == LAKH and out["depreciation_to_the_sale"]["adjustment_paise"] == 0


def test_an_asset_with_a_charge_still_owed_is_asked_for_its_months(db):
    with pytest.raises(HTTPException) as refused:
        _dispose(_machine(db), "2025-06-12", True)
    assert "2025-04, 2025-05" in refused.value.detail


# ── what cannot be worked out ────────────────────────────────────────────────

def test_a_sale_before_the_asset_was_bought_or_before_the_day_it_was_brought_over_is_refused(db):
    with pytest.raises(HTTPException, match="was bought on 1 April 2025"):
        _dispose(_machine(db), "2025-03-20", True)
    brought = _machine(db, asset_code="LTH-2", purchase_date="2020-04-01", opening_position_date="2025-06-30", depreciation_posted_through="2025-06-30",
                       accumulated_depreciation_paise=5 * LAKH, opening_year_accumulated_paise=5 * LAKH - 3 * MONTH)
    with pytest.raises(HTTPException, match="stated as at 30 June 2025, after this date"):
        _dispose(brought, "2025-06-12", True)
    assert _dispose(brought, "2025-06-30")["depreciation_to_the_sale"] is None, "the position states it to that very day"


def test_a_sale_waits_for_a_reversal_that_has_not_finished(db):
    asset = _machine(db, depreciation_posted_through="2025-05-31", accumulated_depreciation_paise=2 * MONTH, depreciation_reversal_month="2025-05",
                     depreciation_reversal_claimed_at="2025-06-01T00:00:00+00:00")
    with pytest.raises(HTTPException) as refused:
        _dispose(asset, "2025-06-12", True)
    assert refused.value.status_code == 409 and "2025-05" in refused.value.detail


# ── a disposal that fails leaves nothing behind ──────────────────────────────

def test_a_disposal_entry_that_fails_takes_the_depreciation_back_with_it(db, monkeypatch):
    asset = _machine(db)
    _post(db, asset, "2025-04", "2025-05")
    before = dict(_live(db, asset))
    monkeypatch.setattr(fa._journal_svc, "journal_for_asset_disposal", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        _dispose(asset, "2025-06-12", True)
    row = _live(db, asset)
    assert {k: row.get(k) for k in before if k != "register_version"} == {k: v for k, v in before.items() if k != "register_version"}
    assert _balance(db, "Depreciation Expense") == 2 * MONTH, "the entry for the days is reversed"


def test_a_choice_that_changes_nothing_is_not_asked_and_not_recorded():
    nil = dm.work_out("2025-06-12", "2025-04-01", 0, lambda days, of: 0)
    assert nil.choice_needed is False and nil.settle(None).adjustment_paise == 0
