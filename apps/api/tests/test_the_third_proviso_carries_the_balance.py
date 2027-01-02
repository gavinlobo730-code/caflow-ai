"""The second half of §32(1)(iia) additional depreciation is carried to the next year (POST-A-114).

The third proviso to §32(1) of the 1961 Act (read 19-12-2026, IST, from docs/compliance/sources/income-tax/ita-1961-pages-0101-0200.txt):
where an asset referred to in clause (iia) is acquired during the previous year and put to use for less than 180 days in it, "and the
deduction under this sub-section in respect of such asset is restricted to fifty per cent of the amount calculated at the percentage
prescribed ... under clause (iia) for that previous year, then, the deduction for the balance fifty per cent ... shall be allowed ... in
the immediately succeeding previous year in respect of such asset". The 2025 Act's s.33(9)(b) says the same: "10% of the actual cost
shall be allowed in the immediately succeeding tax year". The engine named the balance as a gap and the yearly working never took it in,
so a manufacturer lost 10 per cent of the cost of every machine put to use in the second half of a year, unless the CA remembered it.
"""
from __future__ import annotations

from datetime import date

from domain.income_tax import books_schedules as B
from domain.income_tax.section_32 import Addition, Block, Deletion, compute, compute_block

L = 100_000_00   # one lakh rupees, in paise
FY_END = date(2026, 3, 31)


def _block(**kw) -> Block:
    base = dict(key="plant", rate_percent=15, opening_wdv_paise=10 * L, assets_remain=True, transfer_expense_paise=0)
    base.update(kw)
    return Block(**base)


# ── the engine ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_half_year_addition_carries_the_other_half_out():
    got = compute_block(_block(additions=(Addition("Press", 10 * L, date(2026, 1, 15), additional_depreciation_eligible=True),)),
                        fy_end=FY_END)
    assert got.additional_depreciation_paise == 1 * L and got.additional_carried_forward_paise == 1 * L
    # A full-year addition carries nothing: its whole 20 per cent was allowed this year.
    full = compute_block(_block(additions=(Addition("Press", 10 * L, date(2025, 5, 1), additional_depreciation_eligible=True),)),
                         fy_end=FY_END)
    assert full.additional_depreciation_paise == 2 * L and full.additional_carried_forward_paise == 0


def test_the_balance_carried_in_is_allowed_and_comes_off_the_block():
    without = compute_block(_block(), fy_end=FY_END)
    got = compute_block(_block(brought_forward_additional_paise=1 * L), fy_end=FY_END)
    assert got.additional_brought_forward_paise == 1 * L
    assert got.total_allowance_paise == without.total_allowance_paise + 1 * L
    assert got.closing_wdv_paise == without.closing_wdv_paise - 1 * L
    assert got.gaps == ()


def test_a_balance_the_block_cannot_take_is_held_back_and_said():
    # Opening 1 lakh at 15%: 15,000 of depreciation leaves 85,000 of written-down value for a 1 lakh balance.
    got = compute_block(_block(opening_wdv_paise=1 * L, brought_forward_additional_paise=1 * L), fy_end=FY_END)
    assert got.additional_brought_forward_paise == 85_000_00 and got.closing_wdv_paise == 0
    assert any("goes no further" in g for g in got.gaps)


def test_a_block_closed_under_section_50_takes_and_carries_nothing_and_says_why():
    got = compute_block(_block(opening_wdv_paise=0, brought_forward_additional_paise=1 * L,
                               additions=(Addition("Press", 10 * L, date(2026, 1, 15), additional_depreciation_eligible=True),),
                               deletions=(Deletion("Sold", 15 * L),)), fy_end=FY_END)
    assert got.short_term_capital_gain_paise == 5 * L
    assert got.additional_brought_forward_paise == 0 and got.additional_carried_forward_paise == 0
    assert any("closed under §50" in g and "carried in" in g for g in got.gaps)
    assert any("not carried to next year" in g for g in got.gaps)


def test_the_result_adds_both_up_across_blocks():
    res = compute([_block(key="a", brought_forward_additional_paise=1 * L),
                   _block(key="b", additions=(Addition("X", 10 * L, date(2026, 2, 1), additional_depreciation_eligible=True),))],
                  fy_end=FY_END)
    assert res.additional_brought_forward_paise == 1 * L and res.additional_carried_forward_paise == 1 * L
    assert res.total_allowance_paise == res.depreciation_paise + res.additional_depreciation_paise + 1 * L


# ── the yearly working: last year's balance comes from last year's register ────────────────────────────────────────────────────

def _db(*, assets, block_years, business=True):
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    db.table("clients").insert({"id": "C1", "firm_id": "F1", "client_name": "Acme", "entity_type": "Private Limited", "section_32_1_iia_business": business}).execute()
    for i, fy in enumerate(block_years):
        db.table("income_tax_asset_blocks").insert({
            "id": f"B{i}", "firm_id": "F1", "client_id": "C1", "financial_year": fy, "block_key": "plant",
            "rate_percent": 15, "opening_wdv_paise": 10 * L, "assets_remain": True}).execute()
    for i, (bought, used) in enumerate(assets):
        db.table("fixed_assets").insert({"asset_category": "Plant & Machinery",
            "id": f"A{i}", "firm_id": "F1", "client_id": "C1", "asset_code": f"M{i}", "asset_name": f"Machine {i}",
            "purchase_cost_paise": 10 * L, "purchase_date": bought, "put_to_use_date": used, "it_block_key": "plant", "depreciation_method": "wdv",
            "additional_depreciation_eligible": True}).execute()
    return db


def _assemble(db, fy):
    from services.section_32_service import section_32_service
    return section_32_service.assemble(db, "F1", "C1", fy)


def test_last_years_half_year_machine_carries_its_balance_into_this_year():
    db = _db(assets=[("2025-01-10", "2025-02-01")], block_years=["2024-25", "2025-26"])
    out = _assemble(db, "2025-26")
    block = out["blocks"][0]
    assert block["additional_brought_forward_paise"] == 1 * L
    assert out["additional_brought_forward_paise"] == 1 * L
    assert out["allowance_paise"] == out["depreciation_paise"] + out["additional_depreciation_paise"] + 1 * L
    assert out["additional_brought_forward_transition"] is None
    assert any("this year's record of whether the assessee is within" in g for g in out["statutory_gaps"])


def test_a_balance_from_a_year_with_no_block_row_is_carried_and_says_survival_was_not_checked():
    db = _db(assets=[("2025-01-10", "2025-02-01")], block_years=["2025-26"])
    out = _assemble(db, "2025-26")
    assert out["additional_brought_forward_paise"] == 1 * L
    assert any("was not checked" in g and "2024-25" in g for g in out["statutory_gaps"])


def test_last_years_balance_waits_where_something_was_sold_and_nobody_said_whether_anything_remained():
    """A block that closed under §50 last year carries nothing, and one that survived carries its half, so until last year's answer is
    recorded none is added and the year to record it on is named (POST-A-998)."""
    db = _db(assets=[("2025-01-10", "2025-02-01")], block_years=["2024-25", "2025-26"])
    db.table("fixed_assets").insert({
        "asset_category": "Plant & Machinery", "id": "OLD", "firm_id": "F1", "client_id": "C1", "asset_code": "OLD", "asset_name": "Old machine",
        "purchase_cost_paise": 1 * L, "purchase_date": "2020-05-01", "put_to_use_date": "2020-05-01", "it_block_key": "plant", "depreciation_method": "wdv",
        "is_disposed": True, "disposal_date": "2024-09-01", "disposal_value_paise": 1 * L}).execute()
    db.table("income_tax_asset_blocks").update({"assets_remain": None}).eq("financial_year", "2024-25").execute()
    out = _assemble(db, "2025-26")
    assert out["additional_brought_forward_paise"] == 0
    assert any("Record the answer on 2024-25" in g for g in out["statutory_gaps"])


def test_the_assessee_not_within_the_section_carries_nothing():
    db = _db(assets=[("2025-01-10", "2025-02-01")], block_years=["2024-25", "2025-26"], business=False)
    assert _assemble(db, "2025-26")["additional_brought_forward_paise"] == 0


def test_this_years_half_year_machine_says_what_it_carries_to_next_year():
    db = _db(assets=[("2025-12-01", "2026-01-15")], block_years=["2025-26"])
    out = _assemble(db, "2025-26")
    assert out["additional_carried_forward_paise"] == 1 * L and out["blocks"][0]["additional_carried_forward_paise"] == 1 * L


def test_tax_year_2026_27_shows_the_balance_from_2025_26_both_ways_and_adds_it_to_nothing():
    """The first tax year under the 2025 Act takes a balance from a 1961 Act year: s.33(9)(b) speaks of "the relevant tax year" and
    s.536(2)(b) saves accrued rights without naming the deduction. Neither reading is chosen."""
    db = _db(assets=[("2025-12-01", "2026-01-15")], block_years=["2025-26", "2026-27"])
    out = _assemble(db, "2026-27")
    t = out["additional_brought_forward_transition"]
    assert t["from_financial_year"] == "2025-26" and t["balance_paise"] == 1 * L and t["by_block"] == {"plant": 1 * L}
    assert "s.536(2)(b)" in t["sentence"] and "The CA decides" in t["sentence"]
    assert out["additional_brought_forward_paise"] == 0 and out["blocks"][0]["additional_brought_forward_paise"] == 0
    assert t["sentence"] in out["statutory_gaps"] and out["is_complete"] is False
    # The other reading is the engine's, with the balance taken in, not a sum made on a screen.
    assert t["allowance_with_balance_paise"] == out["allowance_paise"] + 1 * L


def test_tax_year_2027_28_takes_a_balance_from_2026_27_under_the_same_act():
    db = _db(assets=[("2026-12-01", "2027-01-15")], block_years=["2026-27", "2027-28"])
    out = _assemble(db, "2027-28")
    assert out["additional_brought_forward_transition"] is None
    assert out["additional_brought_forward_paise"] == 1 * L


# ── the return's schedule: its own column, and in the total ────────────────────────────────────────────────────────────────────

def _schedule(form):
    from services.section_32_service import block_to_dict
    res = compute([_block(brought_forward_additional_paise=1 * L)], fy_end=FY_END)
    section_32 = {
        "blocks": [block_to_dict(b, "PlantMachinery.Rate15") for b in res.blocks],
        "depreciation_paise": res.depreciation_paise, "additional_depreciation_paise": res.additional_depreciation_paise,
        "allowance_paise": res.total_allowance_paise, "short_term_capital_gain_paise": res.short_term_capital_gain_paise,
        "statutory_gaps": [], "unclassified_assets": [], "blocks_without_opening_wdv": [],
    }
    return res, B.depreciation(form, section_32)["rows"][0]


def test_itr_3_fills_last_years_balance_in_its_own_column_and_the_total_includes_it():
    res, row = _schedule("ITR-3")
    boxes = {b["box"]: b["amount_paise"] for b in row["boxes"]}
    assert boxes["AddlnDeprOnAssetLessThan180Days"] == 1 * L
    assert boxes["TotalDepreciation"] == res.total_allowance_paise == row["allowance_paise"]
    assert "AddlnDeprOnAssetLessThan180Days" not in row["not_recorded"]


def test_itr_5_and_6_fill_last_years_balance_in_their_own_column_14():
    """The box is named for column 13 on ITR-3; its place in the row is what says which column it is (POST-A-657)."""
    for form in ("ITR-5", "ITR-6"):
        _res, row = _schedule(form)
        boxes = {b["box"]: b["amount_paise"] for b in row["boxes"]}
        assert boxes["AddlnDeprOnLessThan180DayAdditions"] == 1 * L and boxes["AddlnDeprDuringYearAdditions"] == 0
        assert row["to_key_by_hand"] == []


# ── found by the independent review of 19-12-2026 (IST) ───────────────────────────────────────────────────────────────────────────

def _db_with_sale(*, sold_label_asset: bool, block_years):
    """Last year: a 10 lakh eligible machine put to use on 01-02-2025, and an older machine of the block sold for 12 lakh."""
    db = _db(assets=[("2025-01-10", "2025-02-01")], block_years=block_years)
    db.table("fixed_assets").insert({"asset_category": "Plant & Machinery",
        "id": "OLD", "firm_id": "F1", "client_id": "C1", "asset_code": "OLD", "asset_name": "Old machine",
        "purchase_cost_paise": 5 * L, "purchase_date": "2019-04-01", "put_to_use_date": "2019-04-01", "it_block_key": "plant", "depreciation_method": "wdv",
        "is_disposed": True, "disposal_date": "2024-11-01", "disposal_value_paise": 12 * L}).execute()
    if sold_label_asset:
        db.table("fixed_assets").update({"is_disposed": True, "disposal_date": "2025-03-15",
                                         "disposal_value_paise": 1 * L}).eq("id", "A0").execute()
    return db


def test_a_year_with_no_block_row_is_worked_from_its_additions_alone_even_where_something_was_sold():
    """The review's first finding: with no block row last year, a sale against a zero opening value closed the block and dropped
    the balance without a word, and the answer said it was complete."""
    out = _assemble(_db_with_sale(sold_label_asset=False, block_years=["2025-26"]), "2025-26")
    assert out["additional_brought_forward_paise"] == 1 * L
    assert any("from that year's additions alone" in g for g in out["statutory_gaps"]) and out["is_complete"] is False


def test_a_machine_sold_in_the_year_it_was_put_to_use_is_named_and_not_added():
    """The review's third finding: §32(1) asks for an asset "owned ... and used"; whether a machine no longer owned keeps its
    balance is not settled by the text, so it is named with its amount and not added."""
    out = _assemble(_db_with_sale(sold_label_asset=True, block_years=["2024-25", "2025-26"]), "2025-26")
    assert out["additional_brought_forward_paise"] == 0
    assert any(g.startswith("M0:") and "sold in 2024-25" in g and "The CA decides" in g and "₹1,00,000.00" in g
               for g in out["statutory_gaps"])


def test_a_balance_carried_where_the_written_down_value_held_this_years_figure_down_is_said():
    """The review's fourth point: the full statutory balance is carried even where the cap cut this year's figure, and that is said."""
    got = compute_block(_block(opening_wdv_paise=0, additions=(
        Addition("Press", 10 * L, date(2026, 1, 15), additional_depreciation_eligible=True),),
        deletions=(Deletion("Old", 9 * L + 50_000_00),)), fy_end=FY_END)
    assert got.additional_carried_forward_paise == 1 * L
    assert got.additional_depreciation_paise < 1 * L
    assert any("held down by the block's written-down value" in g for g in got.gaps)


def test_a_block_that_closed_last_year_carries_nothing_and_says_so():
    """Last year's sales exceeded the block (opening 10 lakh, 10 lakh added, 21 lakh realised): §50 closed it, nothing was allowed,
    so nothing is carried, and the working says so rather than showing a silent nil."""
    db = _db_with_sale(sold_label_asset=False, block_years=["2024-25", "2025-26"])
    db.table("fixed_assets").update({"disposal_value_paise": 21 * L}).eq("id", "OLD").execute()
    out = _assemble(db, "2025-26")
    assert out["additional_brought_forward_paise"] == 0
    assert any("closed under §50 that year" in g for g in out["statutory_gaps"])
