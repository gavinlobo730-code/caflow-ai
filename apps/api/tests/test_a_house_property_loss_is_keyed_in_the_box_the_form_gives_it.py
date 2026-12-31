"""A house-property loss of the year is keyed where the Department's form takes it (POST-A-732, 25-12-2026).

WHAT WAS WRONG

    ITR-2, 3, 5 and 6 show each head at nil where it is a loss and take the loss of the year off on a line of its own below the
    heads (Part B-TI's `CurrentYearLoss`). ITR-1 and ITR-4 have no such line: their House Property field takes the loss itself,
    as a minus figure. The keying sheet treated all seven alike, so for the commonest loss there is (the interest on a home loan
    for the house the client lives in, on a salaried client's ITR-1) it showed "House Property: nil" and put the loss on a line the
    form does not have, under a sentence saying "ITR-1 and ITR-4 are for income without one". A CA keying the sheet left the
    loss out, and the utility's own total then came to more than the sheet's.

WHAT SETTLES IT

    The Department's schemas held in `domain/income_tax/schemas/` (AY 2026-27): `TotalIncomeChargeableUnHP` on ITR-1 and ITR-4
    carries no minimum, and `IncomeFromHP` in Part B-TI of ITR-2, 3, 5 and 6 carries "minimum": 0. And rule 12(1) of the
    Income-tax Rules 1962, stored: clause (a)(ii) gives SAHAJ to a person who "does not have any brought forward loss or loss to
    be carried forward under the head", and item (IH) of the proviso to clause (ca) shuts SUGAM to one who "has any brought
    forward loss or loss to be carried forward under any head of income". Both are read here, so a change to either fails.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("APP_ENV", "development")

from domain.income_tax import itr_json, keying_sheet as ks  # noqa: E402
from domain.income_tax.itr_schema import resolve  # noqa: E402

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
L = 1_00_000_00


def _rules_1962() -> str:
    text = " ".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted(SOURCES.glob("income-tax-rules-1962-part-*.txt")))
    return re.sub(r"\s+", " ", text)


def _computation(**kw):
    import routers.income_tax as it
    from models import income_tax_requests
    caller = {"firm_id": "F1", "id": "u1", "auth_user_id": "a1", "email": "ca@f.test", "role": "Partner"}
    body = {"fy": "2025-26", "use_new_regime": False}
    body.update(kw)
    return it.compute_itr(income_tax_requests.ComputeITRRequest(**body), caller)["data"]


def _sheet(form: str, **kw):
    sheet = ks.keying_sheet(form=form, assessment_year="2026-27", computation=_computation(**kw), snapshot={})
    return sheet, {p["key"]: p for p in sheet["placements"]}


# ── the two texts ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("form", ["ITR-1", "ITR-4"])
def test_the_departments_schema_lets_the_house_property_box_of_these_forms_go_below_nil(form):
    leaf = resolve(form, itr_json.FIELD_MAPPINGS[form].paths["house_property"])
    assert leaf["type"] == "integer" and "minimum" not in leaf
    assert "current_year_set_off" not in itr_json.FIELD_MAPPINGS[form].paths


@pytest.mark.parametrize("form", ["ITR-2", "ITR-3", "ITR-5", "ITR-6"])
def test_the_forms_with_a_line_for_the_years_losses_keep_the_head_at_nil_or_more(form):
    paths = itr_json.FIELD_MAPPINGS[form].paths
    assert resolve(form, paths["house_property"])["minimum"] == 0
    assert resolve(form, paths["current_year_set_off"])["type"] == "integer"


def test_rule_12_says_what_the_sheet_quotes():
    rules = _rules_1962()
    assert "does not have any brought forward loss 96 [or loss to be carried forward] under the head" in rules
    assert "has any brought forward loss or loss to be carried forward under any head of income" in rules
    # The stored print carries its amendment marks inside the sentence (` 96 [` ... `]`); they are taken out before a quotation is
    # looked for, and nothing else is.
    plain = re.sub(r"\s+", " ", re.sub(r"\d+[a-z]?\s*\[|\]", " ", rules))
    for form, said in ks._NO_LOSS_TO_CARRY.items():
        quoted = re.findall(r'"([^"]+)"', said)
        assert quoted, form
        for q in quoted:
            assert q in plain, (form, q)


def test_the_112a_exception_is_the_one_the_departments_form_carries():
    for form in ("ITR-1", "ITR-4"):
        root = "ITR.ITR1" if form == "ITR-1" else "ITR.ITR4"
        assert resolve(form, f"{root}.LTCG112A.LongCap112A")["maximum"] == 125000
    assert "₹1,25,000" in itr_json._NO_CAPITAL_GAINS_HEAD and "LTCG112A" in itr_json._NO_CAPITAL_GAINS_HEAD
    assert "Schedule 112A" not in itr_json._NO_CAPITAL_GAINS_HEAD


# ── the sheet ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("form", ["ITR-1", "ITR-4"])
def test_a_home_loan_loss_is_a_minus_figure_in_the_house_property_box(form):
    sheet, by_key = _sheet(form, gross_salary_paise=15 * L, house_property_income_paise=-2 * L)
    hp = by_key["house_property"]
    assert hp["amount_rupees"] == -2_00_000
    assert hp["json_path"].endswith("TotalIncomeChargeableUnHP") and not hp["not_on_this_form"]
    # the heads the form has now add up to the gross total income the sheet shows
    on_form = sum(by_key[k]["amount_rupees"] for k in ("salary", "house_property", "other_sources") if by_key[k]["json_path"])
    assert on_form == by_key["gross_total_income"]["amount_rupees"] == 12_50_000
    assert any("minus figure in the head's own box" in g and "₹2,00,000" in g for g in sheet["gaps"])
    assert by_key["current_year_set_off"]["not_on_this_form"]
    assert "minus figure" in by_key["current_year_set_off"]["absence_reason"]
    assert "are for income without one" not in by_key["current_year_set_off"]["absence_reason"]


@pytest.mark.parametrize("form", ["ITR-2", "ITR-3"])
def test_a_form_with_its_own_line_is_unchanged(form):
    sheet, by_key = _sheet(form, gross_salary_paise=15 * L, house_property_income_paise=-2 * L)
    assert by_key["house_property"]["amount_rupees"] == 0
    assert by_key["current_year_set_off"]["amount_rupees"] == 2_00_000
    assert by_key["current_year_set_off"]["json_path"].endswith("CurrentYearLoss")
    assert not any("minus figure" in g for g in sheet["gaps"])


def test_only_what_was_set_off_goes_in_the_box_and_what_is_left_is_named_with_the_rule():
    """Section 71(3A) lets Rs 2,00,000 of a house-property loss off against other heads; the rest is left."""
    sheet, by_key = _sheet("ITR-1", gross_salary_paise=15 * L, house_property_income_paise=-3 * L)
    assert by_key["house_property"]["amount_rupees"] == -2_00_000
    left = [g for g in sheet["gaps"] if "is left after the year's set-off" in g]
    assert len(left) == 1 and "₹1,00,000" in left[0] and "rule 12(1)(a)(ii)" in left[0]
    sheet4, _ = _sheet("ITR-4", gross_salary_paise=15 * L, house_property_income_paise=-3 * L)
    assert any("rule 12(1)(ca)" in g for g in sheet4["gaps"])


def test_a_client_with_no_loss_sees_nothing_new():
    sheet, by_key = _sheet("ITR-1", gross_salary_paise=15 * L, house_property_income_paise=2 * L)
    assert by_key["house_property"]["amount_rupees"] == 2_00_000
    assert not any("loss" in g and "set off this year" in g for g in sheet["gaps"])


def test_a_box_that_takes_no_minus_figure_is_never_given_one(monkeypatch):
    """The rule is the schema's: were the House Property field to gain a floor of nil, the loss is named and not placed."""
    monkeypatch.setattr(ks, "resolve", lambda form, path, year: {"type": "integer", "minimum": 0})
    sheet, by_key = _sheet("ITR-1", gross_salary_paise=15 * L, house_property_income_paise=-2 * L)
    assert by_key["house_property"]["amount_rupees"] == 0
    assert any("has no place on ITR-1" in g for g in sheet["gaps"])


def test_tax_collected_at_source_is_cited_to_its_own_chapter():
    payload = itr_json.build_itr_payload(form="ITR-2")
    ref = {v.key: v.reference for v in payload.values}["tds_tcs"]
    assert ref == "IT Act Chapter XVII-B and XVII-BB"
    act = re.sub(r"\s+", " ", " ".join(
        p.read_text(encoding="utf-8", errors="replace") for p in sorted(SOURCES.glob("ita-1961-pages-*.txt"))))
    assert "BB.—Collection at source" in act
