"""A belated, revised or updated return is filed on the form of its OWN year (POST-A-609).

The keying sheet and the filing walk-through held one year's boxes, AY 2026-27's, and withheld them for the two years before it, which the
computation has offered since POST-A-721. The Department's schemas of those two years are committed now. What this file holds:

  * every box the sheet names is in THAT year's own schema, as an integer field;
  * the boxes that are spelled differently are exactly the ones the module says, so a year is never answered from another's file by luck;
  * the profit and loss, the balance sheet and the depreciation schedules use the same rows in all three years, but for the row for futures and
    options, which is new in AY 2026-27, and one box's least figure;
  * a year whose schema is not held is still told so.
"""
from __future__ import annotations

import json
import re
from dataclasses import fields, is_dataclass
from pathlib import Path

import pytest

from domain.income_tax import (
    books_profit_loss, books_schedules as books, books_schedules_ind_as as ind_as, itr_depreciation_rows as rows, itr_heads as heads, itr_json, itr_schema,
    keying_sheet as ks,
)
from tests.test_the_books_schedules_place_every_line_once import _statements
from tests.test_the_return_is_filled_from_the_heads_the_accounts_are_given import account, statements_of

EARLIER = ("2025-26", "2024-25")
FORMS = itr_json.ITR_FORMS
HP_OF_THE_SIMPLE_FORMS = {("ITR-1", "house_property"), ("ITR-4", "house_property")}


# ── the seven files of each year ──────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("year", itr_schema.SCHEMA_FILES_BY_YEAR)
@pytest.mark.parametrize("form", FORMS)
def test_each_file_is_the_form_and_the_year_it_is_filed_under(form, year):
    """The file says which form and which year it is, inside. A file put under the wrong year would validate the wrong return."""
    schema = itr_schema.load_schema(form, year)
    facts = schema["definitions"][f"Form_{form.replace('-', '')}"]["properties"]
    said = {k: v.get("pattern") or "".join(v.get("enum") or []) for k, v in facts.items()}     # ITR-3 writes the first two as a list of one
    assert (said["FormName"], said["AssessmentYear"]) == (form, year[:4])
    assert said["SchemaVer"] == itr_json.mapping_for(form, year).schema_version


def test_every_schema_file_in_the_folder_is_named_for_a_year():
    named = {name for files in itr_schema.SCHEMA_FILES_BY_YEAR.values() for name in files.values()}
    assert named == {p.name for p in itr_schema.SCHEMA_DIR.glob("*.json")}


# ── the keying sheet's boxes ──────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("year", EARLIER)
@pytest.mark.parametrize("form", FORMS)
def test_every_mapped_path_is_an_integer_field_of_that_years_own_schema(form, year):
    mapping = itr_json.mapping_for(form, year)
    assert mapping.assessment_year == year and mapping.schema_file == itr_schema.SCHEMA_FILES_BY_YEAR[year][form]
    wrong = {k: p for k, p in mapping.paths.items() if not itr_schema.is_integer_field(form, p, year)}
    assert not wrong, wrong


@pytest.mark.parametrize("year", EARLIER)
def test_the_boxes_spelled_differently_are_the_two_and_no_others(year):
    """This year's path must be ABSENT from the older schema where the module says so (else the overlay is dead), and present everywhere else."""
    absent = {(form, key) for form in FORMS for key, path in itr_json.FIELD_MAPPINGS[form].paths.items() if itr_schema.resolve(form, path, year) is None}
    assert absent == HP_OF_THE_SIMPLE_FORMS
    assert itr_schema.resolve("ITR-1", itr_json.mapping_for("ITR-1", year).paths["house_property"], year)["description"] == "House Property income"


@pytest.mark.parametrize("year", EARLIER)
@pytest.mark.parametrize("form", FORMS)
def test_a_figure_has_a_box_or_a_reason_in_every_year(form, year):
    payload = itr_json.build_itr_payload(form=form, assessment_year=year, income_heads_paise=dict.fromkeys(itr_json.INCOME_HEAD_KEYS, 0),
                                         chapter_vi_a_paise=dict.fromkeys(itr_json.CHAPTER_VI_A_KEYS, 0))
    placed = itr_json.itr_field_placements(payload)
    assert payload.schema_is_verified and not any("No verified schema" in n for n in payload.notes)
    assert not [p["key"] for p in placed if p["not_mapped"]]
    assert all((p["json_path"] is None) is p["not_on_this_form"] for p in placed)


def test_the_simple_forms_take_no_capital_gain_before_ay_2025_26():
    for form in ("ITR-1", "ITR-4"):
        for year in ("2024-25", "2025-26", "2026-27"):
            has_block = "LTCG112A" in json.dumps(itr_schema.load_schema(form, year))
            said = itr_json.absences_of(form, year)["capital_gains_long_term"]
            assert has_block is (year != "2024-25")
            assert ("LTCG112A" in said) is has_block and ("takes no capital gain at all" in said) is not has_block, (form, year, said)


def test_a_year_whose_schema_is_not_held_is_still_told_so():
    payload = itr_json.build_itr_payload(form="ITR-3", assessment_year="2023-24")
    assert payload.schema_is_verified is False and any("No verified schema mapping exists" in n for n in payload.notes)
    assert all(p["json_path"] is None for p in itr_json.itr_field_placements(payload))
    with pytest.raises(itr_schema.SchemaUnavailable):
        itr_schema.load_schema("ITR-3", "2023-24")


@pytest.mark.parametrize("year", EARLIER)
def test_a_house_property_loss_is_a_minus_figure_in_that_years_box(year):
    computation = {"current_year": {"lines": [{"head": ks.HEAD_WORDS["house_property"], "against": [{"amount_paise": 2_00_000_00}], "left_paise": 0}]}}
    own_box, said = ks.losses_of_the_year_in_their_own_box("ITR-1", computation, year)
    assert own_box == {"house_property": -2_00_000_00} and "minus figure" in said[0]
    box = itr_schema.resolve("ITR-1", itr_json.mapping_for("ITR-1", year).paths["house_property"], year)
    assert box["minimum"] == -200000, "the older schema lets the box go no lower than what section 71(3A) sets off"


# ── Part A: the same rows in all three years, and what is not ─────────────────────────────────────────────────────────────────
def _strings(value, out: set[str]) -> set[str]:
    if isinstance(value, str):
        out.add(value)
    elif isinstance(value, dict):
        for k, v in value.items():
            _strings(k, out), _strings(v, out)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for v in value:
            _strings(v, out)
    elif is_dataclass(value) and not isinstance(value, type):
        for f in fields(value):
            _strings(getattr(value, f.name), out)
    return out


def _paths_used(form: str) -> set[str]:
    """Every box of this form the Part A modules can name: their plans, the heads, and every column of the depreciation rows."""
    named: set[str] = set()
    for reserves in (False, True):
        _strings(books.plan_for(form, reserves), named)
    for h in heads.HEADS:
        if form in h.forms and h.box:
            named |= {p for p in (heads.box_of(h, form), heads.total_of(h, form), heads.list_total_of(h, form)) if p}
    if form == ind_as.FORM:
        _strings([ind_as.LIABILITY_SLOTS, ind_as.ASSET_SLOTS, ind_as.PL_SLOTS], named)
    for module in (books_profit_loss, books):
        named |= set(_paths_in_the_source(module))
    out = {p for p in named if "." in p and " " not in p and itr_schema.resolve(form, books.root_path(form, p))}
    return out | {r.path(box) for r in rows.rows_for(form) for box in r.boxes}


def _paths_in_the_source(module) -> list[str]:
    return re.findall(r'"((?:TradingAccount|ManufacturingAccount|PARTA_\w+|Schedule\w+)\.[\w.]+)"', Path(module.__file__).read_text(encoding="utf-8"))


@pytest.mark.parametrize("year", EARLIER)
@pytest.mark.parametrize("form", books.FORMS)
def test_every_box_of_part_a_is_in_the_older_form_but_the_row_for_futures(form, year):
    used = _paths_used(form)
    assert len(used) > 150, f"only {len(used)} boxes found: this test is not reading the plans"
    gone = {p for p in used if itr_schema.resolve(form, books.root_path(form, p), year) is None}
    assert gone == {h.box for h in heads.HEADS if h.since > year} == {"TradingAccount.IncomeFutureTrd"}


@pytest.mark.parametrize("year", EARLIER)
@pytest.mark.parametrize("form", books.FORMS)
def test_the_only_box_with_another_least_figure_is_any_other_income_of_itr_6(form, year):
    def least(p, y):
        return (itr_schema.resolve(form, books.root_path(form, p), y) or {}).get("minimum")
    differ = {p for p in _paths_used(form) if least(p, year) != least(p, "2026-27") and p != "TradingAccount.IncomeFutureTrd"}
    assert differ == ({"PARTA_PL.CreditsToPL.OthIncome.MiscOthIncome"} if form == "ITR-6" else set())


@pytest.mark.parametrize("form", books.FORMS)
def test_the_depreciation_rows_are_the_same_rows(form):
    def leaves(node, defs, trail=""):
        node = defs[node["$ref"].split("/")[-1]] if "$ref" in node else node
        if not node.get("properties"):
            return {trail}
        return {leaf for k, v in node["properties"].items() for leaf in leaves(v, defs, f"{trail}.{k}")}
    found = {}
    for year in itr_schema.SCHEMA_FILES_BY_YEAR:
        defs = itr_schema.load_schema(form, year)["definitions"]
        found[year] = {leaf for s in ("ScheduleDPM", "ScheduleDOA", "ScheduleDEP") for leaf in leaves(defs[s], defs, s)}
    assert found["2026-27"] == found["2025-26"] == found["2024-25"] and len(found["2026-27"]) > 100


@pytest.mark.parametrize("year", EARLIER)
@pytest.mark.parametrize("form", books.FORMS)
def test_an_earlier_years_part_a_says_what_its_placing_rests_on(form, year):
    fy = f"{int(year[:4]) - 1}-{year[2:4]}"
    sheet = books.assemble(form=form, assessment_year=year, financial_year=fy, statements=_statements())
    assert sheet["mapping_confirmed"] is True and sheet["mapping_basis"] not in sheet["gaps"] and sheet["tie_out"]["ok"] is True
    assert f"The printed forms for AY {year} were not read" in sheet["mapping_basis"] and "as for AY 2026-27" in sheet["mapping_basis"]


@pytest.mark.parametrize("year,placed", [("2026-27", True), ("2025-26", False), ("2024-25", False)])
def test_futures_and_options_are_not_placed_in_a_box_the_form_of_the_year_does_not_have(year, placed):
    accounts = [account("Futures", "revenue_from_operations", 40_000, "futures_and_options"), account("Sales", "revenue_from_operations", 60_000, "sale_of_goods")]
    pl = books_profit_loss.profit_loss("ITR-3", statements_of(accounts), accounts, None, year)
    boxes = [b["json_path"] for s in pl["slots"] for b in [s, *s["parts"]]]
    assert any(p.endswith("IncomeFutureTrd") for p in boxes) is placed
    assert any(f"Futures is marked as a head ITR-3 does not have for AY {year}" in g for g in pl["gaps"]) is not placed
    assert pl["reconciliation"]["boxes_difference_paise"] == 0, "not placed is still counted"
    if not placed:
        assert [u["accounts"][0]["name"] for u in pl["unplaced"] if u["line"] == "revenue_from_operations"] == ["Futures"]


@pytest.mark.parametrize("year,refused", [("2026-27", True), ("2025-26", False), ("2024-25", False)])
def test_a_minus_figure_in_any_other_income_is_refused_only_where_the_years_schema_refuses_it(year, refused):
    accounts = [account("Loss on scrap", "other_income", -5_000, "other_income_by_nature"), account("Sales", "revenue_from_operations", 60_000, "sale_of_goods")]
    pl = books_profit_loss.profit_loss("ITR-6", statements_of(accounts), accounts, None, year)
    box = books._box("ITR-6", "PARTA_PL.CreditsToPL.OthIncome.MiscOthIncome", "Any other income", -5_000_00, year)
    assert ("below_form_minimum" in box) is refused and pl["reconciliation"]["boxes_difference_paise"] == 0


def test_the_walk_through_asks_the_filings_own_year():
    from services.filing_demo.itr import _return_file_stage

    def said(form, year):
        return _return_file_stage(form, year)["rows"][0][1]["text"]
    assert "ITR3_2025_Main_V1.4.json" in said("ITR-3", "2025-26") and "ITR3_2026_Main_V1.1.json" in said("ITR-3", "2026-27")
    assert said("ITR-3", "2027-28").startswith("Not held for this form and year")
