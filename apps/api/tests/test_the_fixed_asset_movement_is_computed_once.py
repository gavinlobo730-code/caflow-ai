"""One movement, two screens (FA-05, FA-15).

WHAT WAS WRONG, ON BOTH SIDES

  FA-05  `routers/year_end_notes.py` computed the Schedule III fixed-assets
         movement correctly — opening, additions, deductions, closing, per
         asset class — and it reached nobody. The year-end PDF renders only
         top-level `note_data` keys ending in `_paise` that are `int`, so
         `classes` (a list) and `totals` (a dict) were dropped; the notes
         screen renders `note.content`, which carries no movement. The CA still
         rebuilt the schedule by hand.

  FA-15  The fixed-asset Reports tab took a `financialYear` and used it in two
         string literals. Its only fetch had no year on it — and no route in
         `routers/fixed_assets.py` accepted one — so "Assets by Category — FY
         2025-26" was every asset the client had ever owned and "No disposals
         this year." was printed over every disposal ever recorded. It then
         re-derived the gross block and accumulated depreciation in the
         BROWSER.

WHY THIS FILE IS ABOUT ONE MODULE AND NOT TWO SCREENS

    The temptation was an FY-aware movement in the FA router beside the one in
    the note. Two implementations of one Schedule III disclosure, over the same
    register, for the same client, in the same year — differing by whichever
    was fixed last, on a table whose entire purpose is that this year's opening
    ties to last year's closing. `domain/reporting/fixed_asset_movement.py` is
    the one implementation; these tests hold it, and hold both callers to it.
"""
from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest

from domain.reporting import fixed_asset_movement as fam
from services import depreciation_in_the_books
from tests._split_screens import read_screen

WEB = Path(__file__).resolve().parents[3] / "apps" / "web"
FA_PAGE = WEB / "components" / "fixed-assets" / "FixedAssetsWorkspace.tsx"

FY = "2025-26"
FY_END = "2026-03-31"


def _strip_comments(src: str) -> str:
    """`//` lines out, so a rule is never satisfied by prose describing it."""
    return "\n".join(l for l in src.splitlines() if not l.strip().startswith("//"))


def _asset(**kw) -> dict:
    base = {
        "asset_category": "Plant & Machinery",
        "purchase_cost_paise": 100_000_00,
        "accumulated_depreciation_paise": 0,
        "purchase_date": "2024-06-01",
        "is_disposed": False,
        "disposal_date": None,
        "depreciation_fy": FY,
        "depreciation_fy_start_accum_paise": 0,
    }
    base.update(kw)
    return base


# ── the label the whole thing hangs off ─────────────────────────────────────

@pytest.mark.parametrize("label,expected", [
    ("2025-26", "2026-03-31"),
    ("2025-2026", "2026-03-31"),
    ("2026-27", "2027-03-31"),
])
def test_a_financial_year_label_becomes_its_last_day(label, expected):
    assert fam.fy_end_for_label(label) == expected


@pytest.mark.parametrize("junk", [None, "", "2025", "FY2025-26", "not-a-year", "abcd-ef"])
def test_a_label_that_is_not_one_is_refused_rather_than_guessed(junk):
    """A report dated to the wrong financial year is worse than one that says
    it has no period — the second is visible."""
    assert fam.fy_end_for_label(junk) is None


def test_the_window_is_april_to_march():
    assert fam.fy_window("2026-03-31") == ("2025-04-01", "2026-03-31")


# ── the movement itself ─────────────────────────────────────────────────────

def test_the_columns_tie_opening_to_closing():
    """The whole reason Schedule III asks for a movement: closing gross must be
    opening plus additions less deductions, or the reader cannot check it
    against last year's statement."""
    rows = [
        _asset(purchase_date="2024-06-01"),                       # held at open
        _asset(purchase_date="2025-09-01", purchase_cost_paise=50_000_00),  # added
        _asset(purchase_date="2022-04-01", purchase_cost_paise=80_000_00,
               is_disposed=True, disposal_date="2025-12-15",
               accumulated_depreciation_paise=40_000_00,
               depreciation_fy_start_accum_paise=35_000_00),      # deducted
    ]
    m = fam.movement_from_rows(rows, FY_END)
    t = m.totals
    assert t["opening_gross_paise"] == 180_000_00
    assert t["additions_paise"] == 50_000_00
    assert t["deductions_paise"] == 80_000_00
    assert t["closing_gross_paise"] == (t["opening_gross_paise"]
                                        + t["additions_paise"]
                                        - t["deductions_paise"])
    assert t["closing_accum_paise"] == (t["opening_accum_paise"]
                                        + t["charge_paise"]
                                        - t["accum_on_deductions_paise"])
    assert t["opening_net_paise"] == t["opening_gross_paise"] - t["opening_accum_paise"]
    assert t["closing_net_paise"] == t["closing_gross_paise"] - t["closing_accum_paise"]


def test_an_asset_sold_in_the_year_is_a_DEDUCTION_and_does_not_vanish():
    """It used to be filtered out as `is_disposed = False`, so last year's
    closing did not tie to this year's opening and the reader had no way to see
    why."""
    m = fam.movement_from_rows([
        _asset(purchase_date="2022-04-01", is_disposed=True,
               disposal_date="2025-12-15", accumulated_depreciation_paise=30_000_00),
    ], FY_END)
    t = m.totals
    assert t["opening_gross_paise"] == 100_000_00
    assert t["deductions_paise"] == 100_000_00
    assert t["accum_on_deductions_paise"] == 30_000_00
    assert t["closing_gross_paise"] == 0


def test_an_asset_sold_AFTER_the_year_is_still_held_at_its_close():
    m = fam.movement_from_rows([
        _asset(purchase_date="2022-04-01", is_disposed=True, disposal_date="2026-08-01"),
    ], FY_END)
    assert m.totals["opening_gross_paise"] == 100_000_00
    assert m.totals["deductions_paise"] == 0
    assert m.totals["closing_gross_paise"] == 100_000_00


def test_an_asset_bought_after_the_year_ends_is_in_neither_column():
    m = fam.movement_from_rows([_asset(purchase_date="2026-07-01")], FY_END)
    assert m.totals["opening_gross_paise"] == 0
    assert m.totals["additions_paise"] == 0
    assert m.totals["closing_gross_paise"] == 0


def test_the_movement_is_per_asset_class():
    m = fam.movement_from_rows([
        _asset(asset_category="Vehicles", purchase_cost_paise=80_000_00),
        _asset(asset_category="Plant & Machinery"),
    ], FY_END)
    assert [c["asset_class"] for c in m.classes] == ["Plant & Machinery", "Vehicles"]
    assert m.totals["opening_gross_paise"] == 180_000_00


def test_an_asset_with_no_category_lands_in_Other_rather_than_being_dropped():
    m = fam.movement_from_rows([_asset(asset_category=None)], FY_END)
    assert [c["asset_class"] for c in m.classes] == ["Other"]


# ── what it refuses ─────────────────────────────────────────────────────────

def test_with_no_financial_year_it_reports_the_register_as_it_stands():
    """Not a zero movement, and not every asset dated into a year nobody
    named. Closing figures only, and it says so."""
    m = fam.movement_from_rows([
        _asset(accumulated_depreciation_paise=20_000_00),
    ], None)
    assert m.windowed is False and m.financial_year is None
    assert m.totals["closing_gross_paise"] == 100_000_00
    assert m.totals["closing_accum_paise"] == 20_000_00
    assert m.totals["opening_gross_paise"] == 0
    assert m.totals["additions_paise"] == 0
    gaps = " ".join(fam.movement_gaps(m, None))
    assert "as it stands" in gaps


def test_an_asset_charged_since_makes_the_split_unknown_unless_the_ledger_was_read():
    """`accumulated_depreciation_paise` less `depreciation_fy_start_accum_paise`
    speaks only for the asset's CURRENT depreciation FY. For an earlier year the
    row cannot say how much of its accumulated depreciation belongs here, and a
    class split that quietly omits it is a wrong disclosure. The ledger's own
    entries of the asset can (POST-B-222): a year end is prepared after the next
    year's first months are charged, so without them last year's note had no
    charge by class and a closing figure with this year's months in it."""
    later = _asset(depreciation_fy="2026-27", accumulated_depreciation_paise=40_000_00, depreciation_fy_start_accum_paise=30_000_00)
    m = fam.movement_from_rows([later], FY_END)
    assert m.split_known is False
    assert "is not on record here" in " ".join(fam.movement_gaps(m, None))
    assert m.totals["closing_accum_paise"] == 30_000_00, "what was charged since is not in the year's closing figure"
    m = fam.movement_from_rows([later], FY_END, None, {str(later.get("id")): {2025: 12_000_00, 2026: 10_000_00}})
    assert m.split_known is True
    assert (m.totals["opening_accum_paise"], m.totals["charge_paise"], m.totals["closing_accum_paise"]) == (18_000_00, 12_000_00, 30_000_00)


def test_a_year_two_before_the_last_one_charged_is_read_the_same_way():
    row = _asset(depreciation_fy="2027-28", accumulated_depreciation_paise=60_000_00, depreciation_fy_start_accum_paise=50_000_00)
    m = fam.movement_from_rows([row], FY_END, None, {str(row.get("id")): {2025: 12_000_00, 2026: 20_000_00, 2027: 10_000_00}})
    assert (m.totals["opening_accum_paise"], m.totals["charge_paise"], m.totals["closing_accum_paise"], m.split_known) == (18_000_00, 12_000_00, 30_000_00, True)


def test_nothing_charged_in_the_year_is_nil_and_not_unknown_where_the_register_says_so():
    """Every posting moves the row's own year on, so an asset last charged BEFORE this year was charged nothing in it."""
    idle = _asset(depreciation_fy="2023-24", accumulated_depreciation_paise=40_000_00, depreciation_fy_start_accum_paise=30_000_00)
    m = fam.movement_from_rows([idle], FY_END)
    assert (m.split_known, m.totals["charge_paise"], m.totals["opening_accum_paise"], m.totals["closing_accum_paise"]) == (True, 0, 40_000_00, 40_000_00)
    # Depreciation on the row with no year and no day it was brought over: nothing says when it was charged.
    assert fam.movement_from_rows([_asset(depreciation_fy=None, accumulated_depreciation_paise=40_000_00)], FY_END).split_known is False


def test_the_year_an_asset_was_brought_over_or_split_in_takes_the_opening_the_row_kept():
    """Some of that year's charge is on no entry of its own: the old books', or the asset's before it was split."""
    came = _asset(depreciation_fy="2026-27", accumulated_depreciation_paise=40_000_00, depreciation_fy_start_accum_paise=30_000_00, opening_position_date="2025-12-31",
                  opening_year_accumulated_paise=20_000_00)
    of = str(came.get("id"))
    got = fam.movement_from_rows([came], FY_END, None, {of: {2025: 3_000_00, 2026: 10_000_00}})
    assert (got.totals["opening_accum_paise"], got.totals["charge_paise"], got.totals["closing_accum_paise"], got.split_known) == (20_000_00, 10_000_00, 30_000_00, True)
    assert fam.movement_from_rows([{**came, "opening_year_accumulated_paise": None}], FY_END, None, {of: {2025: 3_000_00}}).split_known is False
    assert fam.movement_from_rows([came], "2025-03-31", None, {of: {2025: 3_000_00, 2026: 10_000_00}}).split_known is False, "a year before it came is not on record"
    cut = _asset(depreciation_fy="2026-27", accumulated_depreciation_paise=40_000_00, depreciation_fy_start_accum_paise=30_000_00, split_through="2025-09-30", split_year_opening_paise=21_000_00)
    got = fam.movement_from_rows([cut], FY_END, None, {str(cut.get("id")): {2025: 50_000_00, 2026: 10_000_00}})
    assert (got.totals["opening_accum_paise"], got.totals["charge_paise"], got.split_known) == (21_000_00, 9_000_00, True), "its entries before the split were for the asset as one"


def test_a_part_split_later_out_of_an_asset_of_another_class_makes_the_split_unknown():
    whole = {**_asset(asset_category="Buildings", depreciation_fy="2026-27", accumulated_depreciation_paise=30_000_00, depreciation_fy_start_accum_paise=24_000_00, split_through="2026-06-30"), "id": "w"}
    part = {**whole, "id": "p", "component_of": "w", "carved_out": {"through": "2026-06-30"}, "accumulated_depreciation_paise": 10_000_00, "depreciation_fy_start_accum_paise": 6_000_00}
    ledger = {"w": {2025: 10_000_00, 2026: 9_000_00}, "p": {2026: 1_000_00}}
    same = fam.movement_from_rows([whole, part], FY_END, None, ledger)
    assert (same.split_known, same.totals["opening_accum_paise"], same.totals["charge_paise"], same.totals["closing_accum_paise"]) == (True, 20_000_00, 10_000_00, 30_000_00)
    assert fam.movement_from_rows([whole, {**part, "asset_category": "Plant & Machinery"}], FY_END, None, ledger).split_known is False


@pytest.mark.parametrize("on, opening, revalued, closing", [
    ("2024-09-30", 15_00_000_00, 0, 15_00_000_00), ("2025-09-30", 10_00_000_00, 5_00_000_00, 15_00_000_00), ("2026-09-30", 10_00_000_00, 0, 10_00_000_00)])
def test_a_revaluation_is_in_the_year_it_was_made_in_and_in_no_figure_of_an_earlier_one(on, opening, revalued, closing):
    """The row holds the asset as it is after all of them (POST-B-222)."""
    row = {**_asset(purchase_date="2020-04-01", purchase_cost_paise=10_00_000_00, depreciation_fy=None, accumulated_depreciation_paise=0), "id": "a", "revaluation_paise": 5_00_000_00}
    entry = {"kind": "revaluation", "valued_on": on, "gross_paise": 5_00_000_00, "accumulated_paise": 0, "impairment_paise": 0}
    t = fam.movement_from_rows([row], FY_END, {"a": [entry]}).totals
    assert (t["opening_gross_paise"], t["revaluation_paise"], t["closing_gross_paise"]) == (opening, revalued, closing)


def test_an_asset_that_enters_none_of_this_years_figures_does_not_make_its_split_unknown():
    """A vehicle sold before the year began keeps its accumulated depreciation on the row, last depreciated in the year it was sold. It is
    in no figure of this year (it is not held at the start, added or removed), so what it was depreciated in says nothing about how
    much of anything belongs to this year; flagging it withheld the register from every return of a client who had ever sold an asset
    (POST-A-344). One that is in the year and was charged in a later one, with the ledger not read, still makes the split unknown."""
    live = _asset(depreciation_fy=FY, accumulated_depreciation_paise=30_000_00, depreciation_fy_start_accum_paise=10_000_00)
    gone = _asset(asset_category="Vehicles", purchase_date="2022-05-01", is_disposed=True, disposal_date="2024-01-10",
                  depreciation_fy="2023-24", accumulated_depreciation_paise=40_000_00)
    m = fam.movement_from_rows([live, gone], FY_END)
    assert m.split_known is True
    vehicles = next(c for c in m.classes if c["asset_class"] == "Vehicles")
    assert vehicles["closing_gross_paise"] == 0 and vehicles["closing_accum_paise"] == 0 and vehicles["closing_net_paise"] == 0
    assert m.totals["closing_accum_paise"] == 30_000_00
    during = {**gone, "disposal_date": "2025-09-01", "depreciation_fy": "2026-27"}    # in this year, charged in a later one
    assert fam.movement_from_rows([live, during], FY_END).split_known is False
    held = {**gone, "is_disposed": False, "disposal_date": None, "depreciation_fy": "2026-27"}
    assert fam.movement_from_rows([live, held], FY_END).split_known is False
    bought_later = {**live, "purchase_date": "2026-06-01", "depreciation_fy": "2026-27"}  # bought after this year ends: in none of it
    assert fam.movement_from_rows([live, bought_later], FY_END).split_known is True
    # An asset that DOES enter the year, in any of the three ways, and was last depreciated in another year, makes the split unknown.
    added = {**live, "purchase_date": "2025-08-01", "depreciation_fy": "2026-27"}      # bought this year: what it stood at when the year ended was charged in it
    assert fam.movement_from_rows([added], FY_END).totals["charge_paise"] == 10_000_00
    assert fam.movement_from_rows([{**added, "depreciation_fy": "2027-28"}], FY_END).split_known is False, "with a year in between, the ledger is needed"
    removed_undated = {**gone, "purchase_date": None, "disposal_date": "2025-09-01", "depreciation_fy": "2026-27"}   # sold this year, no purchase date on the row
    assert fam.movement_from_rows([removed_undated], FY_END).split_known is False


def test_a_ledger_that_disagrees_with_the_register_is_STATED():
    m = fam.movement_from_rows([
        _asset(accumulated_depreciation_paise=30_000_00,
               depreciation_fy_start_accum_paise=10_000_00),
    ], FY_END)
    assert m.totals["charge_paise"] == 20_000_00
    gaps = " ".join(fam.movement_gaps(m, 25_000_00))
    assert "25,000.00" in gaps and "20,000.00" in gaps and "5,000.00" in gaps


# ── an empty register is not a ledger problem (apex-bank-assets-inventory-12a) ─

def test_a_client_with_zero_assets_is_told_so_not_warned_about_the_ledger():
    """`movement_gaps` used to reach the "could not be read from the ledger"
    sentence whenever `posted_charge_paise is None`, with no check for whether
    the register itself held anything — so a client who genuinely has no
    fixed assets, whose Depreciation Expense account naturally resolves to
    nothing cached for the period, was told their ledger might be broken."""
    m = fam.movement_from_rows([], FY_END)
    assert m.classes == []
    gaps = fam.movement_gaps(m, None)
    assert gaps == ["No assets are recorded for this client."]
    assert not any("ledger" in g for g in gaps), (
        "an empty register must not blame the ledger for having nothing to say")


def test_an_asset_on_the_register_still_gets_the_real_ledger_caveat():
    """The register-is-empty gate must not swallow the genuine caveat once
    there is at least one asset to be uncertain about."""
    m = fam.movement_from_rows([_asset(accumulated_depreciation_paise=20_000_00)], FY_END)
    assert m.classes != []
    gaps = fam.movement_gaps(m, None)
    assert any("could not be read from the ledger" in g for g in gaps)


def test_a_ledger_that_agrees_says_nothing():
    m = fam.movement_from_rows([
        _asset(accumulated_depreciation_paise=30_000_00,
               depreciation_fy_start_accum_paise=10_000_00),
    ], FY_END)
    assert fam.movement_gaps(m, 20_000_00) == []


def test_a_ledger_that_could_not_be_read_is_a_GAP_and_never_a_ZERO():
    """A zero would be a claim that nothing was charged."""
    m = fam.movement_from_rows([_asset()], FY_END)
    gaps = " ".join(fam.movement_gaps(m, None))
    assert "could not be read from the ledger" in gaps


def test_the_caveat_does_not_call_itself_a_note():
    """It is rendered on the fixed-asset Reports tab too, which is not one.
    Wording shared between two screens cannot describe only one of them."""
    m = fam.movement_from_rows([_asset(depreciation_fy_start_accum_paise=0,
                                       accumulated_depreciation_paise=1)], FY_END)
    assert "this note" not in " ".join(fam.movement_gaps(m, 999))


# ── one implementation, and both callers on it ──────────────────────────────

def test_the_year_end_note_does_not_carry_its_own_movement():
    import routers.year_end_notes as yen
    src = inspect.getsource(yen._compute_fixed_assets_note_data)
    assert "fixed_asset_note_service.movement_of(" in src
    assert "fa_movement.movement_gaps(" in src
    for own in ("held_at_open", "accum_on_deductions_paise +=", "by_class"):
        assert own not in src, (
            f"the note is building the movement itself again ({own!r}) — it will "
            f"drift from the Reports tab exactly as the Reports tab drifted from it")


def test_the_fixed_asset_route_does_not_carry_its_own_either():
    import routers.fixed_assets as fa
    src = inspect.getsource(fa.fixed_asset_movement)
    assert "fixed_asset_note_service.movement_of(" in src
    assert "fa_movement.movement_gaps(" in src
    for own in ("held_at_open", "by_class", "opening_gross_paise +="):
        assert own not in src, f"a second movement implementation ({own!r})"


def test_the_route_reads_disposed_assets_too():
    """Filtering them out is defect (2) all over again, and it is one keyword."""
    import routers.fixed_assets as fa
    src = inspect.getsource(fa.fixed_asset_movement)
    assert '.eq("is_disposed"' not in src, (
        "an asset sold during the year is a DEDUCTION; excluding it makes this "
        "year's opening fail to tie to last year's closing")
    from services import fixed_asset_note_service
    read = inspect.getsource(fixed_asset_note_service.movement_of)
    assert '.eq("is_disposed"' not in read
    assert 'is_("deleted_at", "null")' in read, (
        "a soft-deleted row was created by mistake (migration 351) and was "
        "never in the register")


def test_the_route_pages_its_read():
    from services import fixed_asset_note_service
    assert "fetch_all(" in inspect.getsource(fixed_asset_note_service.movement_of)


def test_the_route_takes_a_validated_financial_year():
    """CLAUDE.md: `fy: FYLabel = Query(...)` validates NOTHING — FastAPI builds
    the field from `Query()` in the default position and discards the Annotated
    metadata carrying the validator, silently."""
    import routers.fixed_assets as fa
    src = inspect.getsource(fa.fixed_asset_movement)
    assert "Annotated[Optional[FYLabel], Query()]" in src


def test_the_ledger_read_moved_with_the_movement():
    """A router importing another router's private function is not a shared
    implementation, it is a shortcut to one."""
    import routers.fixed_assets as fa
    src = inspect.getsource(fa.fixed_asset_movement)
    assert "depreciation_in_the_books.posted_depreciation_paise(" in src
    assert "from routers.year_end_notes import" not in src
    assert callable(depreciation_in_the_books.posted_depreciation_paise)


# ── and the screen reads it rather than deriving it ─────────────────────────

def test_the_reports_tab_asks_for_the_year_it_is_titled_with():
    src = read_screen(FA_PAGE)
    assert "/api/fixed-assets/movement?client_id=" in src
    assert "financial_year=${encodeURIComponent(financialYear)}" in src


def test_the_reports_tab_no_longer_derives_the_block_in_the_browser():
    """`grossBlock`/`accumDep` were `active.reduce(...)` over the asset list —
    a Schedule III figure computed in the frontend, over every asset the client
    ever owned, under a heading naming one financial year."""
    src = read_screen(FA_PAGE)
    for derived in ("const grossBlock = active.reduce",
                    "const accumDep   = active.reduce",
                    "const byCategory = active.reduce"):
        assert derived not in src, f"still deriving in the browser: {derived}"


def test_the_reports_tab_renders_the_movement_columns():
    src = read_screen(FA_PAGE)
    for col in ("opening_gross_paise", "additions_paise", "deductions_paise",
                "closing_gross_paise", "charge_paise", "closing_net_paise"):
        assert col in src, f"the movement's {col} column is not rendered"


def test_the_reports_tab_renders_the_caveats_it_is_given():
    """Showing the figures without the sentence is how a CA comes to trust a
    number the note itself qualifies.

    Asserted on the RENDERING, not on the word. The first version checked
    `"statutory_gaps" in src` and passed with the rendering deleted, because
    the type declaration and the length guard both still spell it — the
    money-parser mistake in miniature, inside a guard written to prevent it.

    The SECOND version asserted `statutory_gaps.map(`, which is one spelling
    of "rendered" and broke on 18 September when the panel became
    `<GapList gaps={movement?.statutory_gaps ?? []}>` — a component that
    renders each sentence and returns null for an empty list. That is the
    eleventh time in this repository a guard has named a spelling instead of
    its rule (CLAUDE.md records the earlier ones). What the rule needs is that
    the array reaches SOMETHING that renders it.
    """
    src = _strip_comments(read_screen(FA_PAGE))
    assert "statutory_gaps: string[]" in src, "the field must be declared"
    assert re.search(r"gaps=\{movement\??\.?!?\.statutory_gaps|statutory_gaps\.map\(", src), (
        "the tab declares the caveats and renders none of them — the figures "
        "then read as unqualified")


def test_the_disposal_panel_is_scoped_to_the_year_it_names():
    """It said "No disposals this year." over every disposal ever recorded."""
    src = read_screen(FA_PAGE)
    assert "No disposals in this financial year." in src
    assert "fyRangeFor" in src, (
        "the year's window must come from lib/dates/periods, not be parsed "
        "out of the label a second time")


def test_the_movement_keys_are_one_tuple():
    """`year_end_notes._FA_MOVEMENT_KEYS` is the domain module's, aliased.

    A second LITERAL is how a column goes missing from one of the two
    renderings, so the assertion is on the source text and not on `is`:
    `tuple(t)` returns `t` itself for a tuple in CPython, so an identity check
    passes against a copy that was never made. What it cannot pass against is
    somebody typing the names out again.
    """
    import inspect
    import routers.year_end_notes as yen
    assert yen._FA_MOVEMENT_KEYS is fam.MOVEMENT_KEYS
    src = inspect.getsource(yen)
    # A LIST ELEMENT is `"key",`; an index read is `totals["key"]`, which the
    # note legitimately does to build the four figures it has always carried.
    # Only the first shape is a second key list.
    listed = [k for k in fam.MOVEMENT_KEYS if f'"{k}",' in src]
    assert not listed, (
        f"these are spelled out as a list in year_end_notes as well as in the "
        f"domain module — that is a second key list, and the two diverge the "
        f"first time a column is added: {listed}")
    assert len(fam.MOVEMENT_KEYS) == 14


# ── and the year-end PDF prints it (FA-05's other half) ─────────────────────

_PDF_NOTE = {
    "title": "Fixed Assets", "content": "Movement during the year.",
    "sequence_no": 1,
    "note_data": {
        "gross_block_paise": 150_000_00,
        "classes": [{
            "asset_class": "Plant & Machinery",
            "opening_gross_paise": 100_000_00, "additions_paise": 50_000_00,
            "deductions_paise": 0, "closing_gross_paise": 150_000_00,
            "opening_accum_paise": 10_000_00, "charge_paise": 25_000_00,
            "accum_on_deductions_paise": 0, "closing_accum_paise": 35_000_00,
            "opening_net_paise": 90_000_00, "closing_net_paise": 115_000_00,
        }],
        "totals": {
            "opening_gross_paise": 100_000_00, "additions_paise": 50_000_00,
            "deductions_paise": 0, "closing_gross_paise": 150_000_00,
            "opening_accum_paise": 10_000_00, "charge_paise": 25_000_00,
            "accum_on_deductions_paise": 0, "closing_accum_paise": 35_000_00,
            "opening_net_paise": 90_000_00, "closing_net_paise": 115_000_00,
        },
        "statutory_gaps": ["The ledger carries Rs 20,000.00 of depreciation for "
                           "the year and the register accounts for Rs 25,000.00."],
    },
}


def test_the_pdf_renders_the_movement_rather_than_dropping_it():
    """The generic renderer emits top-level keys ending `_paise` that are
    `int`. `classes` is a list and `totals` a dict, so the movement was on the
    floor and the PDF printed the same four closing figures it always had."""
    from services import year_end_pdf_service as pdf
    tbl = pdf._movement_table(_PDF_NOTE["note_data"])
    assert tbl is not None
    header = [str(c) for c in tbl._cellvalues[0]]
    for col in ("Opening", "Additions", "Deductions", "Closing", "Depn charge"):
        assert any(col in h for h in header), header
    assert str(tbl._cellvalues[-1][0]) == "Total"


def test_the_pdf_prints_what_was_revalued_or_impaired_in_a_table_of_its_own_and_nothing_where_nothing_was():
    from services import year_end_pdf_service as pdf
    st = pdf._styles()
    zero = {k: 0 for k in fam.VALUE_KEYS}
    note = {"classes": [{"asset_class": "Buildings", **zero, "revaluation_paise": 6_00_000_00}, {"asset_class": "Vehicles", **zero}], "totals": {**zero, "revaluation_paise": 6_00_000_00},
            "disclosures": ["Buildings was revalued as on 31 Mar 2026."]}
    out = pdf._value_changes(note, st)
    table = next(x for x in out if hasattr(x, "_cellvalues"))
    assert [str(r[0]) for r in table._cellvalues] == ["Class", "Buildings", "Total"], "a class nothing was done to is not in it"
    assert "6,00,000" in str(table._cellvalues[1][1]) and "Buildings was revalued as on 31 Mar 2026." in out[-1].text
    assert pdf._value_changes({"classes": [{"asset_class": "Buildings", **zero}], "totals": zero, "disclosures": []}, st) == pdf._value_changes({}, st) == []


def test_a_note_with_no_movement_gets_no_table():
    from services import year_end_pdf_service as pdf
    for empty in ({}, {"gross_block_paise": 1}, {"classes": []},
                  {"classes": [{"asset_class": "X"}]}):
        assert pdf._movement_table(empty) is None


def test_the_pdf_prints_the_caveats_beside_the_figures():
    from services import year_end_pdf_service as pdf
    st = {"note": pdf.getSampleStyleSheet()["Normal"]}
    out = pdf._note_qualifications(_PDF_NOTE["note_data"], st)
    assert out, "statutory_gaps is a list, so the generic renderer never saw it"
    text = " ".join(getattr(p, "text", "") for p in out)
    assert "20,000.00" in text and "25,000.00" in text


def test_both_year_end_pdfs_call_the_same_two_helpers():
    """Two renderers of one note is how the pack and the notes PDF come to
    disagree about the same client's fixed assets."""
    import inspect
    from services import year_end_pdf_service as pdf
    for fn in (pdf.generate_notes_pdf, pdf.generate_complete_pack_pdf):
        src = inspect.getsource(fn)
        assert "_movement_table(" in src, fn.__name__
        assert "_note_qualifications(" in src, fn.__name__


def test_the_notes_pdf_actually_builds_with_a_movement_in_it():
    from services import year_end_pdf_service as pdf
    out = pdf.generate_notes_pdf(
        {"client_name": "Acme Pvt Ltd", "financial_year": "2025-26", "status": "draft"},
        [_PDF_NOTE])
    assert out[:4] == b"%PDF" and len(out) > 2000
