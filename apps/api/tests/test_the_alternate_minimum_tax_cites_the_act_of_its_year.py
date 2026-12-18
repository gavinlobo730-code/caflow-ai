"""The alternate minimum tax says which Act's clauses it applies, and names the IFSC unit's 9% (POST-A-629).

Read in the stored texts: s.115JC of the 1961 Act (sub-sections (2), (4)(i) and (5)(ii)) and s.206(2) of the 2025 Act
(clauses (b)(i), (b)(ii)(I), (c) and (d)(ii) and (iii)), with the Department's navigator (§80P is s.149, §35AD is s.46, §115BAC
is s.202). The arithmetic is unchanged for both years: 18.5% for a firm or LLP at any income once a triggering deduction is
claimed. What changes is that tax year 2026-27 cites the 2025 Act, and that a firm or LLP is told the 9% for a unit in an
International Financial Services Centre exists and is not recorded here.
"""
from __future__ import annotations

from domain.income_tax.minimum_tax import compute_amt

LAKH = 100_000_00


def _amt(fy, assessee="llp", base=50 * LAKH, claimed=True, regime="old"):
    return compute_amt(adjusted_total_income_paise=base, assessee=assessee, claimed_specified_deduction=claimed, fy=fy,
                       regime=regime)


def test_tax_year_2026_27_cites_section_206_2_and_not_the_1961_act():
    r = _amt("2026-27")
    text = " ".join(r.reasons)
    assert r.applies and r.minimum_tax_before_surcharge_paise == 50 * LAKH * 185 // 1000
    assert "s. 206(2) of the Income-tax Act 2025" in text
    assert "Chapter VIII-C (other than s. 149) and s. 46" in text
    assert "s. 206(2)(d)(iii)" in text
    for old in ("§115JC", "§115JEE", "§10AA", "§35AD"):
        assert old not in text, old


def test_fy_2025_26_cites_the_1961_act():
    text = " ".join(_amt("2025-26").reasons)
    assert "§115JC charges 18.5%" in text and "§115JEE(2)" in text and "§10AA, §35AD" in text


def test_a_firm_or_llp_is_told_the_ifsc_units_nine_per_cent_is_not_recorded():
    for fy, cite in (("2025-26", "§115JC(4)(i)"), ("2026-27", "s. 206(2)(b)(ii)(I) of the Income-tax Act 2025")):
        for kind in ("firm", "llp"):
            text = " ".join(_amt(fy, assessee=kind).reasons)
            assert "International Financial Services Centre" in text and "9%" in text and cite in text, (fy, kind)
            assert "not recorded" in text


def test_an_individual_is_not_given_the_ifsc_sentence():
    text = " ".join(_amt("2026-27", assessee="individual").reasons)
    assert "International Financial Services Centre" not in text


def test_the_refusals_cite_their_years_clauses():
    none_claimed = _amt("2026-27", claimed=False)
    assert not none_claimed.applies and "s. 206(2) of the Income-tax Act 2025" in " ".join(none_claimed.reasons)
    under_limit = _amt("2026-27", assessee="individual", base=10 * LAKH)
    assert not under_limit.applies and "s. 206(2)(d)(iii)" in " ".join(under_limit.reasons)
    new_regime = _amt("2026-27", assessee="individual", regime="new")
    assert not new_regime.applies
    text = " ".join(new_regime.reasons)
    assert "206(2)(d)(ii) of the Income-tax Act 2025" in text and "s. 202(1)" in text and "§115BAC" not in text
    assert "§115JC(5)(ii)" in " ".join(_amt("2025-26", assessee="individual", regime="new").reasons)
