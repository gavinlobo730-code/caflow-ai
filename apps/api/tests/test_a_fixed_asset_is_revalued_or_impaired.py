"""A fixed asset revalued or impaired, and charged from then on what it stands at (POST-B-222). AS 10 paragraphs 32 to 44 and AS 28 paragraphs 57 to 61 and 87 to
111, in the Companies (Accounting Standards) Rules, 2021. Neither could be recorded: a CA posted a journal by hand, and the register went on charging the cost."""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from pydantic import TypeAdapter, ValidationError

import routers.fixed_asset_splits as splits_router
import routers.fixed_asset_valuations as route
import routers.fixed_assets as fa
from domain.fixed_assets import charge, value
from models.accounting import DepreciationIn, DisposalIn, FixedAssetUpdateIn
from models.fixed_asset_valuation import ValuationIn
from services import fixed_asset_valuation_service as V
from tests.e2e_harness import wire_e2e
from tests.test_an_asset_can_be_corrected import CALLER, FIRM, OTHER, _create, _row, _setup

BODY = TypeAdapter(ValuationIn)
LAKH = 1_00_000_00
REVALUED = {"valuer_name": "S. Rao", "independent_valuer": True, "registered_valuer": True, "from_market_prices": True, "method": "Prices of like machines in the last quarter"}
FOUND = {"reason": "A fire in the shed", "selling_price_basis": "A buyer's written offer"}


@pytest.fixture
def db(monkeypatch):
    db = _setup(monkeypatch)
    wire_e2e(monkeypatch, db, [fa, route, splits_router])
    for name, kind, code, key in (("Revaluation Reserve", "Equity", "3005", "revaluation_reserve"), ("Impairment & Revaluation Loss on Assets", "Expense", "5902", "asset_value_loss"),
                                  ("Impairment & Revaluation Loss Reversed", "Revenue", "4902", "asset_value_loss_reversed"), ("Retained Earnings", "Equity", "3002", None),
                                  ("Intangible Assets", "Asset", "1506", None), ("Land & Building", "Asset", "1505", None), ("Profit on Asset Disposal", "Revenue", "4901", None),
                                  ("Loss on Asset Disposal", "Expense", "5901", None)):
        db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": None, "account_name": name, "account_type": kind, "account_code": code, "system_account_key": key, "is_active": True})
    return db


def _asked(kind, on, assets, **more):
    return BODY.validate_python({"kind": kind, "client_id": "CLI", "valued_on": on, "assets": assets, **more})


def _record(kind, on, assets, **more):
    return route.record_valuation(_asked(kind, on, assets, **more), CALLER)["data"]


def _revalue(on, amounts, category="Plant & Machinery", **more):
    return _record("revaluation", on, [{"asset_id": i, "fair_value_paise": n} for i, n in amounts.items()], asset_category=category, **{**REVALUED, **more})


def _impair(on, asset_id, to, **more):
    return _record("impairment", on, [{"asset_id": asset_id, "selling_price_paise": to, **more}], **FOUND)


def _refused(status, words, work):
    with pytest.raises(HTTPException) as e:
        work()
    assert (e.value.status_code, words in str(e.value.detail)) == (status, True), (e.value.status_code, e.value.detail)
    return str(e.value.detail)


def _post(asset_id, first, last):
    for month in charge.months_in_range(first, last):
        fa.post_depreciation(asset_id, DepreciationIn(period=month), current_user=CALLER)


def _machine(db, cost=12 * LAKH, life=10, **kw):
    """A straight-line machine bought on 1 April 2025 and charged for the year to March 2026."""
    asset = _create(cost=cost, date="2025-04-01", depreciation_method="SL", **kw)
    fa.correct_asset(asset["id"], FixedAssetUpdateIn(useful_life_years=life), CALLER)
    _post(asset["id"], "2025-04", "2026-03")
    return asset["id"]


def _ledger(db, name) -> int:
    """What a ledger holds, as a debit."""
    account = next(a["id"] for a in db.rows("chart_of_accounts") if a["account_name"] == name)
    return sum(int(ln.get("debit_paise") or 0) - int(ln.get("credit_paise") or 0) for ln in db.rows("journal_lines") if ln["account_id"] == account)


def _ties(db):
    """The asset's own ledger is what the register carries, and the ledger behind it is its depreciation and its impairment."""
    live = [a for a in db.rows("fixed_assets") if not a.get("is_disposed") and a["asset_category"] == "Plant & Machinery"]
    assert _ledger(db, "Plant & Machinery") == sum(value.gross_paise(a) for a in live)
    assert -_ledger(db, "Accumulated Depreciation") == sum(value.gross_paise(a) - value.stands_at(a) for a in db.rows("fixed_assets") if not a.get("is_disposed"))
    assert sum(int(ln.get("debit_paise") or 0) for ln in db.rows("journal_lines")) == sum(int(ln.get("credit_paise") or 0) for ln in db.rows("journal_lines"))


# ── Revalued ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_revalued_machine_is_charged_on_what_it_is_carried_at_over_the_life_that_is_left(db):
    machine = _machine(db)
    row = _row(db, machine)
    assert (value.stands_at(row), charge.month_charge(row, "2026-04")[0]) == (10_80_000_00, 10_000_00)
    done = _revalue("2026-03-31", {machine: 18 * LAKH})
    assert (done["valuation_no"], done["charges_from"]) == ("FAV-0001", "2026-04-01")
    # Its depreciation is taken off the cost (AS 10 paragraph 38(b)), and 7,20,000 more than it stood at is surplus.
    assert (row["purchase_cost_paise"], row["revaluation_paise"], row["accumulated_depreciation_paise"], row["current_wdv_paise"]) == (12 * LAKH, 6 * LAKH, 0, 18 * LAKH)
    assert (row["revaluation_surplus_paise"], row["revalued_on"], -_ledger(db, "Revaluation Reserve")) == (7_20_000_00, "2026-03-31", 7_20_000_00)
    _ties(db)
    # 18,00,000 over the 108 months left, and the year to March 2026 still shows the 1,20,000 it charged.
    assert charge.month_charge(row, "2026-04")[0] == 18 * LAKH // 108
    assert (row["depreciation_fy"], row["accumulated_depreciation_paise"] - row["depreciation_fy_start_accum_paise"]) == ("2025-26", 1_20_000_00)
    _post(machine, "2026-04", "2026-09")
    assert row["accumulated_depreciation_paise"] == 18 * LAKH * 6 // 108
    _ties(db)
    entry = next(e for e in db.rows("journal_entries") if e["reference_no"] == "FAV-0001")
    assert (entry["entry_date"], entry["source_type"], entry["source_id"]) == ("2026-03-31", "asset_valuation", done["id"])


def test_cost_and_depreciation_can_be_restated_in_proportion_instead(db):
    machine = _machine(db)
    _revalue("2026-03-31", {machine: 18 * LAKH}, treatment="proportionate")
    row = _row(db, machine)
    # 12,00,000 and 1,20,000 become 20,00,000 and 2,00,000: the same tenth is behind it (AS 10 paragraph 38(a)).
    assert (value.gross_paise(row), row["accumulated_depreciation_paise"], value.stands_at(row)) == (20 * LAKH, 2 * LAKH, 18 * LAKH)
    assert charge.month_charge(row, "2026-04")[0] == 18 * LAKH // 108
    _ties(db)


def test_a_fall_is_taken_from_the_assets_own_surplus_and_the_rest_is_a_loss_which_a_later_rise_reverses_first(db):
    machine = _machine(db)
    _revalue("2026-03-31", {machine: 12 * LAKH})                                             # a rise of 1,20,000
    _post(machine, "2026-04", "2026-06")
    row = _row(db, machine)
    stood = value.stands_at(row)
    _revalue("2026-06-30", {machine: stood - 2 * LAKH})
    assert (row["revaluation_surplus_paise"], row["revaluation_loss_paise"]) == (0, 80_000_00)
    assert (_ledger(db, "Revaluation Reserve"), _ledger(db, "Impairment & Revaluation Loss on Assets")) == (0, 80_000_00)
    _post(machine, "2026-07", "2026-07")
    stood = value.stands_at(row)
    _revalue("2026-07-31", {machine: stood + 1 * LAKH})
    # 80,000 of the rise is income, because it reverses the loss (AS 10 paragraph 42), and 20,000 is surplus.
    assert (row["revaluation_surplus_paise"], row["revaluation_loss_paise"]) == (20_000_00, 0)
    assert (-_ledger(db, "Impairment & Revaluation Loss Reversed"), -_ledger(db, "Revaluation Reserve")) == (80_000_00, 20_000_00)
    _ties(db)


def test_a_class_is_revalued_whole_or_says_by_when_the_rest_will_be(db):
    machine, lathe = _machine(db), _machine(db, cost=6 * LAKH)
    said = _refused(422, "every asset of its class is", lambda: _revalue("2026-03-31", {machine: 18 * LAKH}))
    assert "FA-0002" in said and not db.rows("fixed_asset_valuations")
    _refused(422, "has to be after this one", lambda: _revalue("2026-03-31", {machine: 18 * LAKH}, rest_by="2026-03-31"))
    shown = route.preview_valuation(_asked("revaluation", "2026-03-31", [{"asset_id": machine, "fair_value_paise": 18 * LAKH}], asset_category="Plant & Machinery", rest_by="2026-06-30",
                                           **REVALUED), CALLER)["data"]
    assert "on a rolling basis" in shown["notes"][0] and "FA-0002" in shown["notes"][0] and not db.rows("fixed_asset_valuations")
    _revalue("2026-03-31", {machine: 18 * LAKH, lathe: 5 * LAKH})
    assert (_row(db, lathe)["revaluation_loss_paise"], len(db.rows("fixed_asset_valuation_lines"))) == (40_000_00, 2)
    assert (-_ledger(db, "Revaluation Reserve"), _ledger(db, "Impairment & Revaluation Loss on Assets")) == (7_20_000_00, 40_000_00), "one asset's surplus never takes another's fall"


def test_the_day_is_the_edge_of_a_month_with_the_depreciation_posted_exactly_to_it(db):
    machine = _machine(db)
    for on, words in (("2026-03-15", "Choose the last or the first day of a month"), ("2026-04-30", "posted only up to Mar 2026"), ("2026-02-28", "posted up to Mar 2026, past that day"),
                      ("2025-03-31", "bought on 01 Apr 2025, after that day"), ("2099-03-31", "The day has not come yet")):
        _refused(422, words, lambda on=on: _revalue(on, {machine: 18 * LAKH}))
    _revalue("2026-04-01", {machine: 18 * LAKH})
    assert _row(db, machine)["estimate_from"] == "2026-04-01", "the first day of April and the last of March come to the same"


def test_land_takes_any_day_and_nothing_is_charged_on_it(db):
    land = _create(cost=50 * LAKH, category="Land", date="2025-04-05")["id"]
    done = _revalue("2026-02-11", {land: 80 * LAKH}, category="Land")
    row = _row(db, land)
    assert (done["charges_from"], value.stands_at(row), row["revaluation_surplus_paise"], row.get("estimate_from")) == (None, 80 * LAKH, 30 * LAKH, None)
    assert _ledger(db, "Land & Building") == 80 * LAKH
    _refused(422, "no life, residual or rate to revise", lambda: _record("revaluation", "2026-03-11", [{"asset_id": land, "fair_value_paise": 90 * LAKH, "useful_life_years": 9}],
                                                                         asset_category="Land", **REVALUED))


def test_what_is_not_revalued(db):
    patent = _create(cost=5 * LAKH, category="Intangibles", date="2025-04-01", depreciation_method="SL")["id"]
    _refused(422, "carried at its cost less amortisation and impairment (AS 26 paragraph 62)", lambda: _revalue("2026-03-31", {patent: 9 * LAKH}, category="Intangibles"))
    machine = _machine(db)
    _refused(422, "Not of this class (Land)", lambda: _revalue("2026-03-31", {machine: 9 * LAKH}, category="Land"))
    _refused(404, "Asset not found", lambda: _revalue("2026-03-31", {"nobody": 9 * LAKH}))
    next(c for c in db.rows("clients") if c["id"] == "CLI").update(accounting_framework="ind_as", ind_as_from_fy="2025-26")
    _refused(422, "follow Ind AS", lambda: _revalue("2026-03-31", {machine: 18 * LAKH}))


def test_a_life_that_is_over_has_to_be_given_afresh(db):
    old = _machine(db, life=1)
    row = _row(db, old)
    assert value.stands_at(row) == 0
    _refused(422, "its life of 1 year ended on 31 Mar 2026", lambda: _revalue("2026-03-31", {old: 3 * LAKH}))
    _record("revaluation", "2026-03-31", [{"asset_id": old, "fair_value_paise": 3 * LAKH, "useful_life_years": 4}], asset_category="Plant & Machinery", **REVALUED)
    assert (row["useful_life_years"], charge.month_charge(row, "2026-04")[0]) == (4, 3 * LAKH // 36)


def test_a_reducing_balance_goes_on_at_its_rate_and_the_rate_that_would_reach_the_residual_is_shown(db):
    asset = _create(cost=10 * LAKH, date="2025-04-01", depreciation_method="WDV", wdv_rate_percent=18.1)["id"]
    _post(asset, "2025-04", "2026-03")
    body = _asked("revaluation", "2026-03-31", [{"asset_id": asset, "fair_value_paise": 12 * LAKH}], asset_category="Plant & Machinery", **REVALUED)
    notes = route.preview_valuation(body, CALLER)["data"]["assets"][0]["notes"]
    assert notes[0].startswith("At 18.1% a year it will stand at") and "a year would bring it to its residual of ₹50,000.00" in notes[1]
    route.record_valuation(body, CALLER)
    assert charge.month_charge(_row(db, asset), "2026-04")[1] == 12 * LAKH * 181 // 1000


# ── Impaired, and an impairment undone ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _as_it_would_stand(row, years):
    """A register row carried on by the postings' own arithmetic, for `years` from 1 April 2019."""
    end = 2019 + years
    sim = charge.carried_through(dict(row), charge.next_unposted_month(row) or "2019-04", f"{end}-03")
    row.update({k: sim[k] for k in ("accumulated_depreciation_paise", "depreciation_fy", "depreciation_fy_start_accum_paise")}, depreciation_posted_through=f"{end}-03-31")
    if not row.get("impairment_paise"):
        row["current_wdv_paise"] = value.stands_at(row)


def test_the_standards_own_example_of_a_group_with_goodwill_impaired_and_reversed(db):
    """AS 28 Illustrations 2 and 4 (in lakhs of rupees): assets of 2,000 over 15 years and goodwill of 1,000 over 5 stand at 1,467 and 200 after four years. What can be recovered is
    1,360, so 307 is lost: the goodwill's 200 first and 107 of the assets. Two years on the assets stand at 1,113, and with 1,710 to be recovered they are raised by 87, to the 1,200
    they would have stood at. The goodwill is not raised."""
    made = {"firm_id": FIRM, "client_id": "CLI", "purchase_date": "2019-04-01", "depreciation_method": "SL", "salvage_value_paise": 0, "accumulated_depreciation_paise": 0,
            "is_disposed": False, "deleted_at": None, "register_version": 1}
    assets = db.seed("fixed_assets", {**made, "asset_code": "A", "asset_name": "Country A assets", "asset_category": "Plant & Machinery", "purchase_cost_paise": 2000 * LAKH, "useful_life_years": 15})
    goodwill = db.seed("fixed_assets", {**made, "asset_code": "G", "asset_name": "Goodwill", "asset_category": "Intangibles", "purchase_cost_paise": 1000 * LAKH, "useful_life_years": 5})
    for row in (assets, goodwill):
        _as_it_would_stand(row, 4)
    group = [{"asset_id": assets["id"], "goodwill": False}, {"asset_id": goodwill["id"], "goodwill": True}]
    how = {"together": True, "unit_name": "The operations in Country A", "discount_rate_percent": 15}
    done = _record("impairment", "2023-03-31", group, reason="A law that restricts exports", value_in_use_paise=1360 * LAKH, **how)
    lakhs = lambda paise: round(paise / LAKH)                                                # noqa: E731
    assert (lakhs(done["totals"]["loss_paise"]), value.stands_at(goodwill), value.stands_at(assets)) == (307, 0, 1360 * LAKH)
    assert (lakhs(goodwill["impairment_paise"]), lakhs(assets["impairment_paise"])) == (200, 107)
    for row in (assets, goodwill):
        _as_it_would_stand(row, 6)
    assert (lakhs(value.stands_at(assets)), lakhs(charge.annual_charge_for(assets, "2024-04")[0])) == (1113, 124)
    group = [{"asset_id": assets["id"]}, {"asset_id": goodwill["id"], "goodwill": True}]
    better = {"reason": "The law bears less hard than was feared", "value_in_use_paise": 1710 * LAKH, **how}
    _refused(422, "Say what they were, or leave it out", lambda: _record("impairment_reversal", "2025-03-31", group, **better))
    done = _record("impairment_reversal", "2025-03-31", group[:1] + [{"asset_id": _spare(db, made)["id"]}], **better)
    assert (lakhs(done["totals"]["gain_paise"]), lakhs(value.stands_at(assets)), value.stands_at(goodwill)) == (87, 1200, 0)
    assert abs(value.stands_at(assets) - 1200 * LAKH) <= 15, "to within the paise the months' shares are rounded by"


def _spare(db, made):
    """A second asset of the group with no impairment to reverse."""
    row = db.seed("fixed_assets", {**made, "asset_code": "S", "asset_name": "A cart", "asset_category": "Plant & Machinery", "purchase_cost_paise": 1 * LAKH, "useful_life_years": 15})
    _as_it_would_stand(row, 6)
    return row


def test_goodwill_is_raised_only_with_the_event_that_took_it_down_undone():
    unit = [value.InTheUnit("a", 100, bound_paise=150), value.InTheUnit("g", 0, bound_paise=80, goodwill=True)]
    assert value.allocate_rise(unit, 250) == {"a": 50, "g": 0}
    assert value.allocate_rise(unit, 250, goodwill_too=True) == {"a": 50, "g": 80}
    assert value.allocate_rise(unit, 160, goodwill_too=True) == {"a": 50, "g": 10}, "the other assets first (paragraph 106)"


def test_no_asset_of_a_group_goes_below_what_it_would_itself_fetch():
    unit = [value.InTheUnit("a", 600, bound_paise=580), value.InTheUnit("b", 300), value.InTheUnit("c", 100)]
    parts, left = value.allocate_loss(unit, 800)
    assert (parts, left) == ({"a": 20, "b": 135, "c": 45}, 0), "what the first cannot take goes to the others in proportion (paragraph 88)"
    assert value.allocate_loss([value.InTheUnit("a", 600, bound_paise=580)], 500) == ({"a": 20}, 80)


def test_an_impairment_is_charged_to_profit_and_loss_and_kept_with_the_depreciation(db):
    machine = _machine(db)
    row = _row(db, machine)
    _refused(422, "so it is not impaired (AS 28 paragraph 5)", lambda: _impair("2026-03-31", machine, 10_80_000_00))
    done = _impair("2026-03-31", machine, 5_40_000_00)
    assert (row["impairment_paise"], row["accumulated_depreciation_paise"], row["current_wdv_paise"], row["revalued_on"]) == (5_40_000_00, 1_20_000_00, 5_40_000_00, None)
    assert (_ledger(db, "Impairment & Revaluation Loss on Assets"), -_ledger(db, "Accumulated Depreciation"), _ledger(db, "Plant & Machinery")) == (5_40_000_00, 6_60_000_00, 12 * LAKH)
    assert charge.month_charge(row, "2026-04")[0] == 5_40_000_00 // 108
    assert (done["totals"]["loss_paise"], row["depreciation_fy_start_accum_paise"]) == (5_40_000_00, 0)
    _ties(db)


def test_an_impairment_is_undone_no_further_than_had_it_never_been_made(db):
    machine = _machine(db)
    row = _row(db, machine)
    _impair("2026-03-31", machine, 5_40_000_00)
    _post(machine, "2026-04", "2026-05")
    better = lambda to: _record("impairment_reversal", "2026-05-31", [{"asset_id": machine, "selling_price_paise": to}], **FOUND)      # noqa: E731
    _refused(422, "not more than that, so nothing is reversed", lambda: better(5_00_000_00))
    done = better(20 * LAKH)
    # 10,80,000 less two months of 10,000 (AS 28 paragraph 101). What is above it would be a revaluation.
    assert (value.stands_at(row), row["impairment_paise"], done["totals"]["gain_paise"]) == (10_60_000_00, 10_000_00, 5_30_000_00)
    assert _ledger(db, "Impairment & Revaluation Loss Reversed") == -5_30_000_00
    kept = route.one_valuation(done["id"], CALLER)["data"]
    assert kept["assets"][0]["basis"] == ("Had it never been impaired it would stand at ₹10,60,000.00 on this day: what it stood at before impairment FAV-0001 of 31 Mar 2026, charged "
                                          "month by month since.")
    assert kept["particulars"] == {"reason": "A fire in the shed", "selling_price_basis": "A buyer's written offer"} and kept["assets"][0]["how"] == {"selling_price_paise": 20 * LAKH}
    _ties(db)


def test_a_life_changed_after_an_impairment_is_followed_and_the_ca_may_give_the_figure(db):
    asset = _create(cost=12 * LAKH, date="2024-04-01", depreciation_method="SL")
    machine = asset["id"]
    fa.correct_asset(machine, FixedAssetUpdateIn(useful_life_years=10), CALLER)
    _post(machine, "2024-04", "2025-03")
    _impair("2025-03-31", machine, 5_40_000_00)
    _post(machine, "2025-04", "2026-03")
    fa.correct_asset(machine, FixedAssetUpdateIn(useful_life_years=5), CALLER)
    _post(machine, "2026-04", "2026-04")
    asked = lambda **more: route.preview_valuation(_asked("impairment_reversal", "2026-04-30", [{"asset_id": machine, "selling_price_paise": 20 * LAKH, **more}], **FOUND), CALLER)["data"]["assets"][0]      # noqa: E731,E501
    # Never impaired: 9,60,000 after two years on a life of ten, and from April 2026 over the 36 months a life of five leaves.
    assert asked()["stands_at_paise"] == 9_60_000_00 - 9_60_000_00 // 36
    given = asked(unimpaired_paise=7 * LAKH)
    assert given["stands_at_paise"] == 7 * LAKH and "the figure given here" in given["notes"][0]


def test_revaluing_an_impaired_asset_first_undoes_the_impairment(db):
    machine = _machine(db)
    _impair("2026-03-31", machine, 5_40_000_00)
    done = _revalue("2026-03-31", {machine: 12 * LAKH})
    row = _row(db, machine)
    assert (done["totals"]["gain_paise"], done["totals"]["surplus_paise"], row["impairment_paise"]) == (5_40_000_00, 1_20_000_00, 0)
    assert (value.stands_at(row), value.gross_paise(row)) == (12 * LAKH, 12 * LAKH)
    _ties(db)


def test_an_impairment_of_a_revalued_asset_is_taken_from_its_surplus_first(db):
    machine = _machine(db)
    _revalue("2026-03-31", {machine: 12 * LAKH})
    _impair("2026-03-31", machine, 10 * LAKH)
    row = _row(db, machine)
    assert (row["revaluation_surplus_paise"], row["revaluation_loss_paise"], row["impairment_paise"]) == (0, 80_000_00, 2 * LAKH)
    _record("impairment_reversal", "2026-03-31", [{"asset_id": machine, "selling_price_paise": 11 * LAKH}], **FOUND)
    # 80,000 was charged to profit and loss and comes back through it; 20,000 goes back to the surplus (AS 28 paragraph 104).
    assert (row["revaluation_surplus_paise"], row["revaluation_loss_paise"], row["impairment_paise"]) == (20_000_00, 0, 1 * LAKH)
    _ties(db)


def test_goodwill_is_not_tested_alone_and_an_intangible_says_whether_it_is_one(db):
    asset = _create(cost=5 * LAKH, category="Intangibles", date="2026-04-01", depreciation_method="SL")["id"]
    _refused(422, "Say whether", lambda: _impair("2026-04-01", asset, 1 * LAKH))
    _refused(422, "tested with the group it belongs to", lambda: _impair("2026-04-01", asset, 1 * LAKH, goodwill=True))
    _impair("2026-04-01", asset, 1 * LAKH, goodwill=False)
    assert value.stands_at(_row(db, asset)) == 1 * LAKH


@pytest.mark.parametrize("body, words", [
    ({"kind": "impairment", "reason": "x", "assets": [{"asset_id": "a"}]}, "what selling would bring"),
    ({"kind": "impairment", "reason": "x", "assets": [{"asset_id": "a", "selling_price_paise": 1}]}, "how the selling price was found"),
    ({"kind": "impairment", "reason": "x", "assets": [{"asset_id": "a", "value_in_use_paise": 1}]}, "the discount rate"),
    ({"kind": "impairment", "reason": "x", "together": True, "value_in_use_paise": 1, "discount_rate_percent": 9, "assets": [{"asset_id": "a"}]}, "two assets or more"),
    ({"kind": "surplus_transfer", "assets": [{"asset_id": "a"}, {"asset_id": "a"}]}, "given twice"),
    ({"kind": "impairment", "reason": "x", "assets": [{"asset_id": "a", "selling_price_paise": 1, "unimpaired_paise": 2}], "selling_price_basis": "y"}, "Extra inputs"),
])
def test_what_an_entry_has_to_say(body, words):
    with pytest.raises(ValidationError) as e:
        BODY.validate_python({"client_id": "CLI", "valued_on": "2026-03-31", **body})
    assert words in str(e.value)


# ── The surplus ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_surplus_an_assets_use_realises_is_the_difference_between_two_charges_and_the_rest_goes_when_it_is_sold(db):
    machine = _machine(db)
    row = _row(db, machine)
    _revalue("2026-03-31", {machine: 18 * LAKH})
    _post(machine, "2026-04", "2026-06")
    move = lambda on: _record("surplus_transfer", on, [{"asset_id": machine}])                # noqa: E731
    done = move("2026-06-30")
    # Three months on the revalued amount less three on what it cost (AS 10 paragraph 44), and never through profit and loss.
    used = 18 * LAKH * 3 // 108 - 30_000_00
    assert (done["totals"]["earnings_paise"], row["revaluation_surplus_paise"], -_ledger(db, "Retained Earnings")) == (used, 7_20_000_00 - used, used)
    _refused(422, "Nothing of this asset's surplus is to be moved", lambda: move("2026-06-30"))
    _post(machine, "2026-07", "2026-07")
    route.take_back_valuation(done["id"], CALLER)
    assert row["revaluation_surplus_paise"] == 7_20_000_00, "a month charged since does not stand in the way: moving the surplus changed no charge"
    fa.dispose_asset(machine, DisposalIn(disposal_date="2026-08-31", sale_proceeds_paise=20 * LAKH, disposal_day_counted=True), CALLER)
    stood = 18 * LAKH - 18 * LAKH * 5 // 108
    assert -_ledger(db, "Profit on Asset Disposal") == 20 * LAKH - stood, "the gain is measured on what it stood at, and the surplus is no part of it"
    assert (_ledger(db, "Plant & Machinery"), _ledger(db, "Accumulated Depreciation")) == (0, 0)
    _refused(422, "realised by the sale", lambda: move("2026-08-30"))
    assert move("2026-08-31")["totals"]["earnings_paise"] == 7_20_000_00 and _ledger(db, "Revaluation Reserve") == 0
    _refused(409, "was moved to retained earnings after the sale", lambda: fa.take_back_disposal(machine, CALLER))


def test_an_impaired_asset_is_sold_with_its_impairment_cleared_too(db):
    machine = _machine(db)
    _impair("2026-03-31", machine, 5_40_000_00)
    fa.dispose_asset(machine, DisposalIn(disposal_date="2026-04-01", sale_proceeds_paise=5 * LAKH, disposal_day_counted=False), CALLER)
    assert _ledger(db, "Loss on Asset Disposal") == 40_000_00
    assert (_ledger(db, "Plant & Machinery"), _ledger(db, "Accumulated Depreciation")) == (0, 0)


# ── Taking one back, and what waits until it is ────────────────────────────────────────────────────────────────────────────────────────────────

def test_an_entry_is_taken_back_whole_and_only_while_the_asset_stands_as_it_left_it(db):
    machine = _machine(db)
    row = _row(db, machine)
    kept = {k: row.get(k) for k in ("accumulated_depreciation_paise", "useful_life_years", "estimate_from", "estimate_accumulated_paise", "depreciation_fy_start_accum_paise")}
    first = _revalue("2026-03-31", {machine: 18 * LAKH})["id"]
    second = _impair("2026-03-31", machine, 17 * LAKH)["id"]
    _refused(409, "FAV-0002, dated 31 Mar 2026, was recorded on the same asset after this one", lambda: route.take_back_valuation(first, CALLER))
    route.take_back_valuation(second, CALLER)
    _refused(409, "FAV-0002 was already taken back", lambda: route.take_back_valuation(second, CALLER))
    _post(machine, "2026-04", "2026-04")
    _refused(409, "has changed since", lambda: route.take_back_valuation(first, CALLER))
    fa.reverse_depreciation(machine, "2026-04", current_user=CALLER)
    _refused(409, "was worked out on what this asset stood at once Mar 2026 was charged", lambda: fa.reverse_depreciation(machine, "2026-03", current_user=CALLER))
    route.take_back_valuation(first, CALLER)
    assert {k: row.get(k) for k in kept} == kept and value.stands_at(row) == 10_80_000_00
    assert (_ledger(db, "Revaluation Reserve"), _ledger(db, "Impairment & Revaluation Loss on Assets")) == (0, 0)
    _ties(db)
    listed = route.list_valuations("CLI", CALLER)["data"]["entries"]
    assert [(e["valuation_no"], e["taken_back"]) for e in listed] == [("FAV-0002", True), ("FAV-0001", True)]
    assert _revalue("2026-03-31", {machine: 18 * LAKH})["valuation_no"] == "FAV-0003", "a number once given is not given again"


def test_the_purchase_a_sale_a_split_and_a_deletion_wait_for_it(db):
    from routers.accounting import reverse_journal_entry
    from models.accounting import JournalReversalIn
    machine = _machine(db)
    done = _revalue("2026-03-31", {machine: 18 * LAKH})
    for work in (lambda: fa.correct_asset(machine, FixedAssetUpdateIn(purchase_cost_paise=9 * LAKH), CALLER), lambda: fa.delete_asset(machine, current_user=CALLER),
                 lambda: splits_router.split_asset(machine, splits_router.SplitIn(part_name="Motor", cost_paise=1 * LAKH, useful_life_years=5), CALLER)):
        _refused(409, "while its revaluation FAV-0001 of 31 Mar 2026 stands", work)
    _refused(422, "is dated after 30 Mar 2026", lambda: fa.dispose_asset(machine, DisposalIn(disposal_date="2026-03-30", sale_proceeds_paise=1), CALLER))
    assert fa.correct_asset(machine, FixedAssetUpdateIn(asset_name="Lathe, bay 2", useful_life_years=12), CALLER)["success"], "its name and its life still are"
    _refused(422, "Take the entry back under Fixed Assets, Value changes", lambda: reverse_journal_entry(done["journal_entry_id"], JournalReversalIn(reversal_date="2026-03-31"), CALLER))


def test_a_journal_that_fails_leaves_the_register_and_the_list_as_they_were(db, monkeypatch):
    machine = _machine(db)
    row = _row(db, machine)
    before = {k: v for k, v in row.items() if k != "register_version"}
    monkeypatch.setattr(V.phase2_journal_service, "journal_for_asset_valuation", lambda *a, **k: (_ for _ in ()).throw(HTTPException(status_code=422, detail="The year is locked")))
    _refused(422, "The year is locked", lambda: _revalue("2026-03-31", {machine: 18 * LAKH}))
    assert {k: row.get(k) for k in before} == before and not db.rows("fixed_asset_valuations")


def test_a_reversal_that_fails_puts_the_entry_on_again(db, monkeypatch):
    machine = _machine(db)
    done = _revalue("2026-03-31", {machine: 18 * LAKH})
    monkeypatch.setattr(V.phase2_journal_service, "reverse_entry", lambda *a, **k: (_ for _ in ()).throw(HTTPException(status_code=422, detail="The year is locked")))
    _refused(422, "The year is locked", lambda: route.take_back_valuation(done["id"], CALLER))
    assert value.stands_at(_row(db, machine)) == 18 * LAKH and not db.rows("fixed_asset_valuations")[0]["taken_back_at"]


def test_an_asset_that_moved_since_it_was_read_refuses_the_whole_entry(db, monkeypatch):
    machine = _machine(db)
    work_out = V.work_out

    def as_somebody_else_posts(d, firm_id, entry):
        plan = work_out(d, firm_id, entry)
        row = _row(db, machine)
        row["register_version"] = int(row.get("register_version") or 0) + 1
        return plan
    monkeypatch.setattr(V, "work_out", as_somebody_else_posts)
    _refused(409, "changed while this was being recorded", lambda: _revalue("2026-03-31", {machine: 18 * LAKH}))
    assert not db.rows("fixed_asset_valuations")


def test_a_closed_year_and_another_persons_client_are_refused(db, monkeypatch):
    machine = _machine(db)
    done = _revalue("2026-03-31", {machine: 18 * LAKH})
    monkeypatch.setattr(route, "can_access_client", lambda user, client_id: user is CALLER)
    for work in (lambda: route.one_valuation(done["id"], OTHER), lambda: route.take_back_valuation(done["id"], OTHER), lambda: route.one_valuation("nobody", CALLER)):
        _refused(404, "That entry was not found.", work)
    _refused(404, "Client not found", lambda: route.list_valuations("CLI", OTHER))
    next(f for f in db.rows("firms") if f["id"] == FIRM)["locked_financial_years"] = ["2025-26"]
    _refused(422, "2025-26", lambda: route.take_back_valuation(done["id"], CALLER))
