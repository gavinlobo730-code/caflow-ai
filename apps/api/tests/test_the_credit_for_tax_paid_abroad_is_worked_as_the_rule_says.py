"""The credit for tax a resident paid abroad (POST-C-103): rule 128 of the 1962 Rules, rule 76 of the 2026 Rules, sections 90, 90A and 91.

Every figure here is worked by hand from the rule's own words, which the docstring of the module quotes. The return's own checks on Schedules FSI and TR are
validation rules 887 to 900 of the Department's document for ITR-3, AY 2026-27 (stored)."""
from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from domain.income_tax import foreign_tax_credit as ftc
from domain.income_tax.itr_engine import ITRComputeRequest, ITREngine


SG = ftc.Country("65", "Singapore", ftc.TREATY, "S1234567D")
HK = ftc.Country("852", "Hong Kong", ftc.NO_TREATY, "A123")
#: Rs 20,00,000 of income and Rs 3,00,000 of tax: an average rate of 15 per cent.
YEAR = ftc.Year(20_00_000_00, 3_00_000_00, False)


def interest(**over) -> ftc.Income:
    base = ftc.Income("a", "65", "other_sources", "Interest, DBS", 1_00_000_00, "SGD", "200", date(2025, 11, 14), "66.50", None, None, None, "Article 11")
    return replace(base, **over)


def worked(*incomes, countries=(SG, HK), year=YEAR, fy="2025-26", **kw):
    return ftc.compute(list(countries), list(incomes), year, fy=fy, **kw)


def test_the_credit_is_the_lower_of_the_two_taxes():
    # 200 SGD at 66.50 is Rs 13,300; the tax here is 15% of Rs 1,00,000 = Rs 15,000.
    out = worked(interest())
    assert (out["incomes"][0]["tax_paid_paise"], out["incomes"][0]["indian_tax_paise"], out["credit_paise"]) == (13_300_00, 15_000_00, 13_300_00)
    out = worked(interest(foreign_tax="300"))
    assert out["credit_paise"] == 15_000_00 and out["incomes"][0]["tax_paid_paise"] == 19_950_00


def test_the_bank_rate_is_of_the_last_day_of_the_month_before():
    assert ftc.rate_day(date(2025, 11, 14)) == date(2025, 10, 31)
    assert ftc.rate_day(date(2026, 3, 1)) == date(2026, 2, 28)
    assert ftc.rate_day(date(2024, 3, 31)) == date(2024, 2, 29)
    out = worked(interest(rate=None))
    assert out["credit_paise"] == 0
    assert any("31 Oct 2025" in g and "telegraphic transfer buying rate" in g for g in out["gaps"])


def test_each_income_stands_alone_so_a_heavy_foreign_tax_does_not_help_a_light_one():
    """Sub-rule (5): worked separately for each source and added up. One pool would give min(13,300 + 33,250, 30,000) = 30,000."""
    light, heavy = interest(), interest(key="b", description="Royalty", foreign_tax="500")
    out = worked(light, heavy)
    assert [x["credit_paise"] for x in out["incomes"]] == [13_300_00, 15_000_00]
    assert out["credit_paise"] == 28_300_00


def test_what_was_paid_above_the_treatys_limit_is_ignored():
    # 15% of SGD 1,500 is SGD 225; SGD 300 was taken.
    out = worked(interest(foreign_tax="300", treaty_rate_bps=1500, gross_income="1500", income_paise=2_00_000_00))
    assert out["incomes"][0]["tax_counted_paise"] == 14_962_50 and out["credit_paise"] == 14_962_50
    assert any("the treaty allows SGD 225" in w for w in out["incomes"][0]["workings"])
    assert any("the part that counts" in c for c in out["caveats"])


def test_a_treaty_limit_nobody_entered_is_said():
    assert any("treaty's own limit is not entered" in g for g in worked(interest())["gaps"])
    assert not any("treaty's own limit" in g for g in worked(interest(country="852"))["gaps"])


def test_income_offered_over_two_years_shares_the_foreign_tax():
    out = worked(interest(income_all_years_paise=4_00_000_00, foreign_tax="800"))
    assert out["incomes"][0]["tax_counted_paise"] == 13_300_00 and out["incomes"][0]["tax_paid_paise"] == 53_200_00


def test_tax_in_dispute_gives_nothing_until_it_is_settled():
    out = worked(interest(disputed=True))
    assert out["credit_paise"] == 0 and "in dispute" in out["incomes"][0]["workings"][0]
    out = worked(interest(disputed=True, settled_on=date(2026, 5, 10)))
    assert out["credit_paise"] == 13_300_00
    assert "30 Nov 2026" in out["incomes"][0]["workings"][0]  # six months from the END of the month it was settled in


def test_a_country_with_no_treaty_is_worked_at_the_average_rate_and_only_that():
    out = worked(interest(country="852"))
    assert (out["relief_with_treaty_paise"], out["relief_without_treaty_paise"]) == (0, 13_300_00)
    assert out["schedule_tr"][0]["relief_under"] == "section 91"
    with pytest.raises(ftc.WorksheetRefused, match="the Act itself says the average rate"):
        worked(interest(country="852", basis=ftc.STATED, stated_tax_paise=1))
    with pytest.raises(ftc.WorksheetRefused, match="no treaty limit"):
        worked(interest(country="852", treaty_rate_bps=1000, gross_income="100"))


def test_the_tax_on_one_income_may_be_stated_for_a_treaty_country():
    gain = interest(key="g", head="capital_gains", description="Shares sold", income_paise=5_00_000_00, foreign_tax="2000", basis=ftc.STATED, stated_tax_paise=65_000_00)
    out = worked(gain)
    assert out["credit_paise"] == 65_000_00
    with pytest.raises(ftc.WorksheetRefused, match="more than the whole year's tax"):
        worked(replace(gain, stated_tax_paise=3_00_000_01))


def test_an_average_rate_needs_the_years_figures():
    out = worked(interest(), year=ftc.Year())
    assert out["credit_paise"] == 0 and any("total income and the tax on it" in g for g in out["gaps"])


@pytest.mark.parametrize("over,words", [
    ({"country": "1"}, "Add the country first"), ({"foreign_tax": "1,200"}, "such as 1250.50"), ({"rate": "0"}, "rupees for one unit"),
    ({"treaty_rate_bps": 1500}, "both the rate and the gross income"), ({"income_all_years_paise": 1}, "less than this year's part"),
    ({"income_paise": 21_00_000_00}, "more than the year's total income"), ({"basis": "stated"}, "enter the tax payable here"),
    ({"settled_on": date(2026, 1, 1)}, "not marked as disputed"),
])
def test_an_entry_that_cannot_be_right_is_refused_in_words(over, words):
    with pytest.raises(ftc.WorksheetRefused, match=words):
        worked(interest(**over))


def test_the_schedules_pass_the_returns_own_checks():
    """Rules 887, 889, 895 to 897, 899 and 900."""
    out = worked(interest(), interest(key="b", country="852", head="business", description="Fees", foreign_tax="500"),
                 interest(key="c", head="salary", description="Salary", foreign_tax="10"))
    for c, t in zip(out["schedule_fsi"], out["schedule_tr"], strict=True):
        for line in c["lines"]:
            assert line["relief"] == min(line["tax_outside"], line["tax_in_india"])
        for k in ("income", "tax_outside", "tax_in_india", "relief"):
            assert c["total"][k] == sum(x[k] for x in c["lines"])
        assert (t["tax_outside"], t["relief"]) == (c["total"]["tax_outside"], c["total"]["relief"])
    assert [x["label"] for x in out["schedule_fsi"][0]["lines"]] == ["Salary", "Other sources"]
    assert out["relief_with_treaty_paise"] + out["relief_without_treaty_paise"] == out["credit_paise"]


def test_a_line_that_the_returns_check_would_read_differently_is_named():
    """Two incomes under one head of one country, on different sides: Rs 28,300 by the rule and Rs 30,000 by the line's two totals."""
    out = worked(interest(), interest(key="b", description="Royalty", foreign_tax="500"))
    assert out["schedule_fsi"][0]["lines"][0]["relief"] == 28_300
    assert any("income by income" in g and "₹28,300" in g and "₹30,000" in g for g in out["gaps"])


def test_the_statement_and_its_last_day_are_the_years_own():
    old, new = worked(interest())["statement"], worked(interest(), fy="2026-27")["statement"]
    assert (old["form"], old["last_day"], old["accountant"]) == ("Form 67", "2027-03-31", None)
    assert (new["form"], new["last_day"], new["accountant"]) == ("Form 44", "2028-03-31", False)
    assert worked(interest(), fy="2026-27", is_company=True)["statement"]["accountant"] is True
    # Rs 1,00,000 of foreign tax is enough, one paisa less is not (rule 76(16)(b)).
    big = interest(foreign_tax="1000", rate="100", income_paise=10_00_000_00)
    assert worked(big, fy="2026-27")["statement"]["accountant"] is True
    assert worked(replace(big, rate="99.99"), fy="2026-27")["statement"]["accountant"] is False


def test_a_later_year_is_said_in_the_later_acts_numbers():
    out = worked(interest(), interest(key="b", country="852"), fy="2026-27")
    assert [r["relief_under"] for r in out["schedule_tr"]] == ["section 159 of the Income-tax Act 2025", "section 160 of the Income-tax Act 2025"]
    said = " ".join([*out["gaps"], *out["caveats"], *out["statement"]["says"], *(w for i in out["incomes"] for w in i["workings"])])
    assert "section 91" not in said and "Form 67" not in said and "160(3)(c)" in said


def test_foreign_tax_returned_after_a_credit_was_given_asks_for_the_statement_again():
    out = worked(interest(), refund=ftc.Refund(5_000_00, "2025-26"))
    assert any("foreign tax that was returned" in s and "AY 2025-26" in s for s in out["statement"]["says"])


def test_minimum_tax_is_named_and_not_divided():
    assert any("Minimum tax is payable" in c and "does not add to the minimum-tax credit" in c for c in worked(interest(), year=replace(YEAR, minimum_tax_payable=True))["caveats"])


# ── In the computation ───────────────────────────────────────────

def computed(**over):
    return ITREngine().compute(ITRComputeRequest(**{"gross_salary_paise": 30_00_000_00, "fy": "2025-26", "use_new_regime": True, **over}))


def test_the_computation_takes_the_credit_off_the_tax_before_what_was_paid():
    plain, with_it = computed(), computed(relief_90_90a_paise=40_000_00, relief_91_paise=10_000_00)
    assert with_it.total_tax_paise == plain.total_tax_paise  # the charge itself does not move
    assert plain.net_payable_paise - with_it.net_payable_paise == 50_000_00
    assert (with_it.relief_90_90a_paise, with_it.relief_91_paise) == (40_000_00, 10_000_00)


def test_the_credit_never_makes_a_refund_and_a_non_resident_has_none():
    much = computed(relief_90_90a_paise=90_00_000_00, relief_91_paise=5)
    assert much.net_payable_paise == 0 and much.relief_91_paise == 0 and any("limited to that tax" in w for w in much.warnings)
    away = computed(relief_91_paise=40_000_00, is_resident=False)
    assert away.relief_91_paise == 0 and any("not resident in India" in w for w in away.warnings)


def test_a_company_has_it_too():
    base = {"gross_salary_paise": 0, "business_income_paise": 50_00_000_00, "assessee_kind": "domestic_company", "company_regime": "115BAA"}
    assert computed(**base).net_payable_paise - computed(**base, relief_90_90a_paise=1_00_000_00).net_payable_paise == 1_00_000_00


def test_the_return_has_a_box_for_each_and_its_net_tax_is_after_them():
    from domain.income_tax.itr_json import build_itr_payload, itr_field_placements
    for form in ("ITR-2", "ITR-3", "ITR-5", "ITR-6", "ITR-7"):
        for year in ("2024-25", "2025-26", "2026-27"):
            rows = {r["key"]: r for r in itr_field_placements(build_itr_payload(form=form, assessment_year=year, total_tax_paise=3_00_000_00, relief_90_90a_paise=40_000_00, relief_91_paise=10_000_00))}
            assert rows["relief_90_90a"]["json_path"].endswith("TaxRelief.Section90") and rows["relief_91"]["json_path"].endswith("TaxRelief.Section91")
            assert rows["total_tax"]["amount_rupees"] == 2_50_000
    none = {r["key"] for r in itr_field_placements(build_itr_payload(form="ITR-2", total_tax_paise=3_00_000_00))}
    assert not {"relief_90_90a", "relief_91"} & none


def test_the_printed_sheet_adds_up_with_the_credit_on_it():
    from fastapi.testclient import TestClient

    import main
    from domain.reporting import computation_sheet
    from core.auth import get_current_user
    main.app.dependency_overrides[get_current_user] = lambda: {"id": "u", "firm_id": "f", "role": "Partner", "auth_user_id": "a", "email": "x@y.in"}
    try:
        got = TestClient(main.app).post("/api/income-tax/compute", json={"gross_salary_paise": 30_00_000_00, "fy": "2025-26", "use_new_regime": True, "relief_90_90a_paise": 40_000_00}).json()
    finally:
        main.app.dependency_overrides.pop(get_current_user, None)
    assert got["data"]["payable"]["relief_90_90a_paise"] == 40_000_00
    table = computation_sheet._tax(got["data"], "2025-26")
    assert any(r.cells[0] == "Less: credit for tax paid abroad" and r.cells[1] == -40_000_00 for r in table.rows)
