"""What a revaluation or an impairment reaches after it is recorded (POST-B-222): the year-end note and its words, the accounting policies, the register's checks, the income-tax
bridge and return, the cash flow and the exports.

The movement read the row as it stands, so an asset revalued in June would have opened the year at its new value and shown no reason for closing at it.
"""
from __future__ import annotations

import pytest

import routers.fixed_assets as fa
import routers.year_end_notes as yen
from domain.fixed_assets import integrity, register_tie_out, value_disclosure
from domain.income_tax import bridge_fixed_assets, itr_heads
from domain.reporting import fixed_asset_movement as fam
from services import book_to_tax_service, fixed_asset_note_service, register_tie_out_service
from services import fixed_asset_valuation_service as V
from tests.test_a_fixed_asset_is_revalued_or_impaired import CALLER, FIRM, FOUND, LAKH, _create, _impair, _post, _record, _revalue, _row, db  # noqa: F401

THIS, NEXT = "2025-26", "2026-27"


def _note(books, fy):
    return fixed_asset_note_service.movement_of(books, FIRM, "CLI", fam.fy_end_for_label(fy), label="t")


def _of(movement, category="Plant & Machinery"):
    return next(c for c in movement.classes if c["asset_class"] == category)


def _machine(_books):
    from models.accounting import FixedAssetUpdateIn
    made = _create(cost=12 * LAKH, date="2025-04-01", depreciation_method="SL")["id"]
    fa.correct_asset(made, FixedAssetUpdateIn(useful_life_years=10), CALLER)
    _post(made, "2025-04", "2026-03")
    return made


# ── The movement ────────────────────────────────────────────────────────────

def test_a_revaluation_is_a_figure_of_its_own_in_its_year_and_the_next_opens_where_it_left_off(db):  # noqa: F811
    machine = _machine(db)
    _revalue("2026-03-31", {machine: 18 * LAKH})
    row = _of(_note(db, THIS)[0])
    assert (row["opening_gross_paise"], row["additions_paise"], row["revaluation_paise"], row["closing_gross_paise"]) == (0, 12 * LAKH, 6 * LAKH, 18 * LAKH)
    # The year's own 1,20,000 was charged, and went when the machine was revalued.
    assert (row["charge_paise"], row["accum_on_revaluation_paise"], row["closing_accum_paise"], row["closing_net_paise"]) == (1_20_000_00, -1_20_000_00, 0, 18 * LAKH)
    _post(machine, "2026-04", "2026-06")
    row, charged = _of(_note(db, NEXT)[0]), 18 * LAKH * 3 // 108
    assert (row["opening_gross_paise"], row["opening_accum_paise"], row["additions_paise"], row["revaluation_paise"]) == (18 * LAKH, 0, 0, 0)
    assert (row["charge_paise"], row["closing_accum_paise"], row["closing_net_paise"]) == (charged, charged, 18 * LAKH - charged)


def test_last_years_note_says_the_same_once_this_years_months_are_charged(db):  # noqa: F811
    """A year end is prepared in the year after it, when that year's first months are usually charged."""
    machine = _machine(db)
    _impair("2026-03-31", machine, 5_40_000_00)
    before = _note(db, THIS)[0]
    _post(machine, "2026-04", "2026-08")
    after = _note(db, THIS)[0]
    assert (after.classes, after.totals, after.split_known) == (before.classes, before.totals, True)
    assert _of(after)["charge_paise"] == 1_20_000_00 and fam.movement_gaps(after, 1_20_000_00) == []
    # A month taken back is off the ledger's own answer too.
    fa.reverse_depreciation(machine, period="2026-08", current_user=CALLER)
    assert _note(db, THIS)[0].classes == before.classes
    # It was bought in the year, so the register says all of it by itself. Held since before, it takes the ledger, and with that unread the note says so.
    db.rpc = lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("the ledger did not answer"))
    assert _note(db, THIS)[0].classes == before.classes
    _row(db, machine)["purchase_date"] = "2024-06-01"
    unread = _note(db, THIS)[0]
    assert unread.split_known is False and _of(unread)["closing_net_paise"] == _of(before)["closing_net_paise"], "the closing figure is still the year's own"
    assert "is not on record here" in " ".join(fam.movement_gaps(unread, 1_20_000_00))


def test_an_impairment_is_with_the_depreciation_and_has_its_own_figure_and_one_made_later_is_not_in_an_earlier_year(db):  # noqa: F811
    machine = _machine(db)
    before, said = _note(db, THIS)
    assert all(before.totals[k] == 0 for k in fam.VALUE_KEYS) and said == []
    _impair("2026-03-31", machine, 5_40_000_00)
    this, _ = _note(db, THIS)
    row = _of(this)
    assert (row["impairment_paise"], row["closing_impairment_paise"], row["closing_accum_paise"], row["closing_net_paise"]) == (5_40_000_00, 5_40_000_00, 6_60_000_00, 5_40_000_00)
    _post(machine, "2026-04", "2026-04")
    row = _of(_note(db, NEXT)[0])
    assert (row["opening_net_paise"], row["impairment_paise"], row["closing_impairment_paise"]) == (5_40_000_00, 0, 5_40_000_00)
    # A second one, in the next year, moves no figure of the first year's.
    _record("impairment", "2026-04-30", [{"asset_id": machine, "selling_price_paise": 1 * LAKH}], **FOUND)
    assert _of(_note(db, THIS)[0]) == _of(this)
    assert _of(_note(db, NEXT)[0])["closing_net_paise"] == 1 * LAKH


# ── The words ─────────────────────────────────────────────────────────

def test_the_note_says_what_the_standards_ask_of_a_revaluation_and_of_an_impairment(db):  # noqa: F811
    machine = _machine(db)
    _revalue("2026-03-31", {machine: 18 * LAKH}, independent_valuer=False, from_market_prices=False)
    said = " ".join(_note(db, THIS)[1])
    for words in ("Plant & Machinery was revalued as on 31 Mar 2026, Rs 7,20,000.00 more than it stood at (Rs 10,80,000.00 to Rs 18,00,000.00), which is 10% or more of that.",
                  "S. Rao valued it, who is not independent of the entity but a registered valuer under rule 2 of the Companies (Registered Valuers and Valuation) Rules, 2017.",
                  "The fair values were estimated by other ways than market prices or recent sales. How they were found: Prices of like machines in the last qua",
                  "Rs 0.00 at the start of the year, Rs 7,20,000.00 added, Rs 7,20,000.00 at the end.", "no part of its free reserves (section 2(43) of the Companies Act, 2013)"):
        assert words in said, (words, said)
    _post(machine, "2026-04", "2026-06")
    _impair("2026-06-30", machine, 9 * LAKH)
    after = _note(db, NEXT)[1]
    joined = " ".join(after)
    for words in ("Lathe: as on 30 Jun 2026 written down by Rs 8,50,000.00 to Rs 9,00,000.00. Why: A fire in the shed.", "Rs 1,30,000.00 was charged to profit and loss and Rs 7,20,000.00 was taken from "
                  "the revaluation surplus.", "What can be recovered is the net selling price: A buyer's written offer.", "Rs 7,20,000.00 at the start of the year, Rs 7,20,000.00 taken by later falls, "
                  "Rs 0.00 at the end."):
        assert words in joined, (words, joined)
    # The earlier year's revaluation is said for the five years after it (Schedule III, note I(iv)), its amount and its day and no more.
    assert after[-1] == "Plant & Machinery was revalued as on 31 Mar 2026, Rs 7,20,000.00 more than it stood at (Rs 10,80,000.00 to Rs 18,00,000.00)."
    assert any("revalued as on 31 Mar 2026" in s for s in _note(db, "2030-31")[1]) and not any("revalued as on" in s for s in _note(db, "2031-32")[1])


@pytest.mark.parametrize("day, years, after", [("2026-03-31", 5, "2031-03-31"), ("2024-02-29", 5, "2029-02-28")])
def test_five_years_on(day, years, after):
    assert value_disclosure.years_on(day, years) == after


def test_the_policies_say_how_each_class_is_carried(db):  # noqa: F811
    machine = _machine(db)
    policy = lambda: yen._accounting_policies_text(yen._compute_accounting_policies_data(db, FIRM, "CLI", "2026-03-31", fy_start="2025-04-01"))      # noqa: E731
    assert "fixed assets are stated at cost less accumulated depreciation. Depreciation is provided on the Straight Line method" in policy()
    _impair("2026-03-31", machine, 5_40_000_00)
    assert "stated at cost less accumulated depreciation and impairment losses." in policy()
    assert value_disclosure.measured_at(["Land", "Buildings"], False) == "stated at cost, and Buildings and Land at a revalued amount, less accumulated depreciation"


# ── What reads the register or the ledger beside it ────────────────────────────────────────────

def test_the_registers_checks_count_a_value_change_on_both_sides(db):  # noqa: F811
    machine = _machine(db)
    _revalue("2026-03-31", {machine: 18 * LAKH})
    _post(machine, "2026-04", "2026-06")
    _impair("2026-06-30", machine, 9 * LAKH)
    row = _row(db, machine)
    ledgers = [register_tie_out.LedgerBalance("1503", "Plant & Machinery", 18 * LAKH), register_tie_out.LedgerBalance("1590", "Accumulated Depreciation", 9 * LAKH - 18 * LAKH)]
    tie = register_tie_out.compare([row], ledgers)
    assert (tie["cost"]["difference_paise"], tie["accumulated"]["difference_paise"]) == (0, 0), tie
    # The same impairment posted by hand leaves the register behind, and the sentence says where it belongs.
    by_hand = register_tie_out.compare([{**row, "impairment_paise": 0}], ledgers)
    assert by_hand["accumulated"]["difference_paise"] == 8_50_000_00 and "record it under Value changes" in " ".join(by_hand["sentences"])
    assert "revaluation_paise" in integrity.COLUMNS and "impairment_paise" in integrity.COLUMNS
    import inspect
    assert "revaluation_paise, impairment_paise" in inspect.getsource(register_tie_out_service)


def test_the_bridge_adds_back_a_write_down_and_takes_out_a_reversal_and_a_sale():
    lines = lambda act_2025=False, **moved: [(ln.direction, ln.amount_paise, ln.reference) for ln in bridge_fixed_assets.lines(moved, act_2025)]      # noqa: E731
    assert lines(asset_value_loss=5) == [("add", 5, "IT Act 1961, §37(1)")]
    assert lines(True, asset_value_loss=5, asset_value_loss_reversed=2) == [("add", 5, "Income-tax Act 2025, §34(1)"), ("deduct", 2, "Income-tax Act 2025, §38(1)(a)")]
    assert lines(asset_disposal_loss=7, asset_disposal_profit=3) == [("add", 7, "IT Act 1961, §43(6)(c)"), ("deduct", 3, "IT Act 1961, §43(6)(c)")]
    assert lines(asset_value_loss=-4) == [("deduct", 4, "IT Act 1961, §41(1)")], "a write-down taken back in a later year is that year's reversal"
    assert lines() == lines(asset_value_loss=0) == []


def test_the_bridge_reads_each_of_them_off_its_own_ledger(db):  # noqa: F811
    keyed = {a["system_account_key"]: a["id"] for a in db.rows("chart_of_accounts") if a.get("system_account_key")}
    for key, month, debit, credit in (("asset_value_loss", "2026-03-01", 5_40_000_00, 0), ("asset_value_loss", "2026-04-01", 9, 0), ("asset_value_loss_reversed", "2025-06-01", 0, 80_000_00)):
        db.seed("account_period_balances", {"firm_id": FIRM, "client_id": "CLI", "account_id": keyed[key], "period_month": month, "debit_paise": debit, "credit_paise": credit})
    got = book_to_tax_service.fixed_assets_in_the_profit(db, FIRM, "CLI", "2025-04-01", "2026-03-31")
    assert {k: d.value for k, d in got.items()} == {"asset_value_loss": 5_40_000_00, "asset_value_loss_reversed": 80_000_00, "asset_disposal_loss": 0, "asset_disposal_profit": 0}
    assert all(d.derived for d in got.values())


def test_a_ledger_that_could_not_be_read_is_said_and_is_not_nil(monkeypatch):
    def gone(*_a, **_k):
        raise RuntimeError("the ledger did not answer")
    monkeypatch.setattr(book_to_tax_service.fixed_asset_note_service, "through_the_profit", gone)
    got = book_to_tax_service.fixed_assets_in_the_profit(None, FIRM, "CLI", "2025-04-01", "2026-03-31")
    assert {d.value for d in got.values()} == {None} and "could not be read, so nothing is taken out for it" in got["asset_disposal_profit"].source


def test_the_two_ledgers_have_their_head_on_the_return():
    assert itr_heads.suggested("Expense", "Anything", "asset_value_loss") == "other_expense_by_nature"
    assert itr_heads.suggested("Revenue", "Anything", "asset_value_loss_reversed") == "other_income_by_nature"


def test_an_entry_in_full_says_what_the_years_note_will(db):  # noqa: F811
    machine = _machine(db)
    done = _revalue("2026-03-31", {machine: 18 * LAKH})
    header = V.value_change_of_firm(db, FIRM, done["id"])
    full = V.value_change_in_full(db, header)
    assert full["said"][0] in _note(db, THIS)[1] and full["assets"][0]["stands_at_paise"] == 18 * LAKH
