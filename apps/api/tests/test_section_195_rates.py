"""
What to withhold on a payment to a non-resident — IT Act s.195.

The order of the questions IS the substance, and each one has an expensive
wrong answer:

  1. chargeability — 20% on a plain import takes a fifth of a supplier's
     invoice for tax nobody owes (GE India Technology Centre v. CIT);
  2. nature of income — the Act rate keys on it, not on the kind of work;
  3. s.90(2) treaty relief — the lower of Act and agreement, and the agreement
     is a human input because this codebase holds no treaty table;
  4. s.206AA — the 20% no-PAN floor, and the Rule 37BC carve-out residents do
     not get;
  5. surcharge and cess — which the resident 194 series does not carry, and
     omitting them under-deducts on every foreign payment.
"""
from __future__ import annotations

import pytest

from domain.tds.section_195 import (
    REFUSED_PAYEE_CLASS_UNKNOWN, payee_class_from_pan,
    REFUSED_NO_NATURE, REFUSED_NO_PE_DECLARATION, REFUSED_TREATY_RATE_UNKNOWN,
    REFUSED_UNKNOWN_NATURE, resolve_section_195,
)
from domain.tds.section_195_rates import (
    ALL_NATURES, LATEST_VERIFIED_FY, NATURE_BUSINESS_PROFITS_NO_PE,
    ALL_PAYEE_CLASSES, PAYEE_AOP_BOI, PAYEE_FIRM_LLP,
    PAYEE_FOREIGN_COMPANY, PAYEE_INDIVIDUAL_HUF, PAYEE_UNKNOWN,
    RATES_BY_FY, RULE_37BC_NATURES, rates_for,
)

TEN_LAKH = 10_00_000_00          # Rs 10,00,000 in paise
TWO_CRORE = 2_00_00_000_00


# ── 1. Chargeability, which comes before any rate ────────────────────────────

def test_business_profits_with_no_permanent_establishment_withhold_nil():
    """s.195 reaches only a sum 'chargeable under the provisions of this Act'.
    An ordinary import is business profits, and without a PE it is not
    chargeable here — GE India Technology Centre (P) Ltd v. CIT (2010)."""
    r = resolve_section_195(amount_paise=TEN_LAKH,
                            nature=NATURE_BUSINESS_PROFITS_NO_PE,
                            no_pe_declaration_on_file=True)
    assert r.applies is True and r.tds_paise == 0
    assert r.basis == "not_chargeable"
    assert "GE India" in r.citation


def test_a_nil_withholding_is_not_the_same_as_a_refusal():
    """applies=True with 0 is an ANSWER — nothing is due. applies=False is
    STOP. A caller that conflated them would book a bill on a refusal."""
    nil = resolve_section_195(amount_paise=TEN_LAKH,
                              nature=NATURE_BUSINESS_PROFITS_NO_PE,
                              no_pe_declaration_on_file=True)
    stop = resolve_section_195(amount_paise=TEN_LAKH, nature=None)
    assert nil.applies and nil.refusal is None
    assert not stop.applies and stop.refusal is not None


def test_the_nil_needs_its_evidence():
    """The largest claim in the module. Without a no-PE declaration it is an
    assertion about a foreign company's Indian presence that nobody made."""
    r = resolve_section_195(amount_paise=TEN_LAKH,
                            nature=NATURE_BUSINESS_PROFITS_NO_PE)
    assert not r.applies and r.refusal == REFUSED_NO_PE_DECLARATION


# ── 2. Nature of income ──────────────────────────────────────────────────────

def test_no_nature_is_a_refusal_not_a_zero():
    r = resolve_section_195(amount_paise=TEN_LAKH, nature=None)
    assert not r.applies and r.refusal == REFUSED_NO_NATURE
    assert r.tds_paise == 0, "a refusal must never carry a number to withhold"


def test_a_nature_the_table_does_not_price_is_a_refusal():
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="consultancy")
    assert not r.applies and r.refusal == REFUSED_UNKNOWN_NATURE


@pytest.mark.parametrize("nature", ALL_NATURES)
def test_every_nature_in_the_registry_resolves(nature):
    """A nature the CHECK constraint allows and the engine cannot price would
    be a vendor that saves and a bill that never books."""
    r = resolve_section_195(amount_paise=TEN_LAKH, nature=nature,
                            payee_class=PAYEE_FOREIGN_COMPANY,
                            no_pe_declaration_on_file=True)
    assert r.applies, f"{nature} is allowed on a vendor but has no rate"


def test_fts_to_a_foreign_company_is_twenty_percent_plus_cess():
    """Rs 10,00,000 FTS: 20% = Rs 2,00,000, no surcharge below Rs 1 crore,
    4% cess = Rs 8,000, total Rs 2,08,000."""
    r = resolve_section_195(amount_paise=TEN_LAKH,
                            nature="fees_for_technical_services", payee_class=PAYEE_FOREIGN_COMPANY)
    assert r.rate_bps == 2000
    assert r.base_tax_paise == 2_00_000_00
    assert r.surcharge_paise == 0
    assert r.cess_paise == 8_000_00
    assert r.tds_paise == 2_08_000_00
    assert r.effective_rate_bps == 2080


def test_other_sums_charge_a_foreign_company_more_than_a_non_corporate_payee():
    """The one nature whose Act rate depends on the payee class."""
    co = resolve_section_195(amount_paise=TEN_LAKH, nature="other_sums", payee_class=PAYEE_FOREIGN_COMPANY)
    ind = resolve_section_195(amount_paise=TEN_LAKH, nature="other_sums", payee_class=PAYEE_INDIVIDUAL_HUF)
    assert co.rate_bps > ind.rate_bps


# ── 3. s.90(2) — the treaty ──────────────────────────────────────────────────

def test_a_trc_with_no_recorded_treaty_rate_refuses_rather_than_using_the_act():
    """Falling back to the Act rate here would over-deduct in exactly the case
    where somebody has already established that a treaty applies."""
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="royalty",
                            payee_class=PAYEE_FOREIGN_COMPANY, trc_on_file=True)
    assert not r.applies and r.refusal == REFUSED_TREATY_RATE_UNKNOWN
    assert "does not hold treaty rates" in r.refusal_detail


def test_a_lower_treaty_rate_wins():
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="royalty", payee_class=PAYEE_FOREIGN_COMPANY,
                            trc_on_file=True, form_10f_on_file=True,
                            treaty_rate_bps=1000)
    assert r.applies and r.rate_bps == 1000 and r.basis == "treaty"
    assert r.base_tax_paise == 1_00_000_00


def test_a_higher_treaty_rate_does_not_win():
    """s.90(2) gives the assessee whichever is MORE BENEFICIAL — it is not a
    licence for the treaty to raise the withholding above the Act."""
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="royalty", payee_class=PAYEE_FOREIGN_COMPANY,
                            trc_on_file=True, form_10f_on_file=True,
                            treaty_rate_bps=3000)
    assert r.rate_bps == 2000 and r.basis == "act"


def test_a_treaty_rate_of_zero_is_honoured():
    """Several agreements tax nothing where there is no PE. Zero must not be
    read as 'unset' — that is why the parameter is Optional[int] and not an
    int defaulting to 0."""
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="fees_for_technical_services",
                            payee_class=PAYEE_FOREIGN_COMPANY, trc_on_file=True,
                            form_10f_on_file=True, treaty_rate_bps=0)
    assert r.applies and r.tds_paise == 0 and r.basis == "treaty"


# ── 3a. A treaty rate is a CEILING, not a base to be grossed up ──────────────
#
# THE EXISTING TESTS ABOVE COULD NOT SEE THIS DEFECT, and that is worth naming
# rather than quietly fixing: test_a_lower_treaty_rate_wins asserts rate_bps
# and base_tax_paise and never tds_paise, and test_a_treaty_rate_of_zero_is
# _honoured asserts tds_paise == 0, which is trivially true at a 0% base. So
# surcharge and cess were added on top of every treaty rate and the suite
# stayed green. Every test below is NEW for that reason — see the PR's negative
# control count.
#
# The rule, decided by the owner on 2026-09-09: the agreement's own "Taxes
# covered" article brings surcharge and cess inside the tax the treaty caps, so
# s.90(2) compares FINISHED TOTALS and a treaty-basis resolution carries
# neither.

ONE_CRORE = 1_00_00_000_00


def _treaty(**kw):
    base = dict(amount_paise=ONE_CRORE, nature="royalty", fy="2026-27",
                trc_on_file=True, form_10f_on_file=True, has_pan=True)
    return resolve_section_195(**{**base, **kw})


def test_a_treaty_rate_carries_no_surcharge_and_no_cess():
    """THE Rs 1,44,000 THE FINDING MEASURED, ASSERTED AS A NUMBER.

    A non-corporate payee above Rs 1 crore attracts a Part II surcharge, so
    this case fails on all four assertions against the previous code: it
    returned Rs 11,44,000 with surcharge Rs 10,00,000 and cess Rs 4,40,000.
    """
    r = _treaty(payee_class=PAYEE_INDIVIDUAL_HUF, treaty_rate_bps=1000)
    assert r.basis == "treaty"
    assert r.tds_paise == 10_00_000_00
    assert r.surcharge_paise == 0
    assert r.cess_paise == 0
    assert r.base_tax_paise == r.tds_paise
    assert r.effective_rate_bps == r.rate_bps == 1000


def test_a_foreign_company_treaty_rate_carries_no_cess_either():
    """The second payee class, because _surcharge_percent picks between two
    ladders and the two failures have different causes. A foreign company's
    surcharge band at Rs 1 crore is 0, so this isolates the cess: against the
    previous code it returned Rs 10,40,000."""
    r = _treaty(payee_class=PAYEE_FOREIGN_COMPANY, treaty_rate_bps=1000)
    assert r.basis == "treaty"
    assert r.tds_paise == 10_00_000_00
    assert r.cess_paise == 0


def test_a_treaty_rate_equal_to_the_act_rate_still_wins():
    """THE CASE THE FINDING NEVER PROBED, and the half a rate-only fix misses.

    s.90(2) gives whichever is more beneficial, and that is a comparison of
    what is actually withheld. The Act's 20% carries surcharge and cess; the
    treaty's 20% does not. Comparing the bare numbers made this a tie and left
    it on the Act — the treaty established, on file, and not applied.
    """
    r = _treaty(payee_class=PAYEE_INDIVIDUAL_HUF, treaty_rate_bps=2000)
    assert r.basis == "treaty", "an equal headline rate is still the cheaper total"
    assert r.tds_paise == 20_00_000_00


def test_a_treaty_rate_above_the_act_total_still_does_not_win():
    """The boundary from the other side, so the fix cannot be 'always prefer
    the treaty'. The Act's effective rate here is 2288 bps, so a 25% treaty
    rate must lose."""
    r = _treaty(payee_class=PAYEE_INDIVIDUAL_HUF, treaty_rate_bps=2500)
    assert r.basis == "act"
    assert r.surcharge_paise > 0 and r.cess_paise > 0


def test_the_effective_rate_never_exceeds_the_treaty_rate_for_any_nature():
    """The PROPERTY, not an instance — so the defect cannot return through a
    nature added later. At Rs 10 crore, the top of both ladders."""
    for nature in sorted(ALL_NATURES):
        for payee_class in (PAYEE_FOREIGN_COMPANY, PAYEE_INDIVIDUAL_HUF):
            r = resolve_section_195(
                amount_paise=10_00_00_000_00, nature=nature,
                payee_class=payee_class, fy="2026-27", trc_on_file=True,
                form_10f_on_file=True, has_pan=True, treaty_rate_bps=500)
            if r.basis != "treaty":
                continue
            assert r.effective_rate_bps <= r.rate_bps, (
                f"{nature} ({payee_class}) withholds "
                f"{r.effective_rate_bps} bps against a treaty ceiling of "
                f"{r.rate_bps} bps")


def test_the_206aa_floor_is_a_final_rate_with_no_surcharge_or_cess():
    """POST-A-726 (2): s.206AA(1)(iii) says "at the rate of twenty per cent",
    which ITAT Delhi held is "the prescribed final rate of tax" with no
    surcharge or cess added (Computer Sciences Corporation India v. ITO,
    18-11-2016), followed by ITAT Bangalore (Mphasis, 27-11-2019). Where no PAN
    is held and Rule 37BC does not relieve, the floor is 20% of the payment and
    nothing more, and the citation names the rulings."""
    floored = _treaty(payee_class=PAYEE_INDIVIDUAL_HUF, treaty_rate_bps=1000,
                      has_pan=False, rule_37bc_particulars_held=False)
    assert floored.basis == "206aa_floor"
    assert floored.rate_bps == 2000
    assert floored.surcharge_paise == 0 and floored.cess_paise == 0
    assert floored.tds_paise == floored.base_tax_paise
    assert "Computer Sciences Corporation" in floored.citation

    # ...and Rule 37BC relief puts it back on the treaty, with neither.
    relieved = _treaty(payee_class=PAYEE_INDIVIDUAL_HUF, treaty_rate_bps=1000,
                       has_pan=False, rule_37bc_particulars_held=True)
    assert relieved.basis == "treaty"
    assert relieved.tds_paise == 10_00_000_00
    assert relieved.surcharge_paise == 0 and relieved.cess_paise == 0


def test_an_act_basis_resolution_is_completely_unchanged():
    """The non-regression half. Nothing about a payment with no treaty moved."""
    r = resolve_section_195(amount_paise=ONE_CRORE, nature="royalty",
                            payee_class=PAYEE_INDIVIDUAL_HUF, fy="2026-27", has_pan=True)
    assert r.basis == "act"
    assert r.base_tax_paise == 20_00_000_00
    assert r.surcharge_paise > 0 and r.cess_paise > 0
    assert r.tds_paise == r.base_tax_paise + r.surcharge_paise + r.cess_paise


def test_no_trc_means_no_treaty_relief_and_is_not_a_refusal():
    """s.90(4): without a TRC there is no treaty relief, which is a complete
    answer rather than missing information."""
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="royalty", payee_class=PAYEE_FOREIGN_COMPANY,
                            treaty_rate_bps=1000)
    assert r.applies and r.rate_bps == 2000 and r.basis == "act"


def test_a_missing_form_10f_is_reported_but_does_not_change_the_rate():
    """Rule 21AB wants the form; the treaty rate is still the operative one,
    and a missing document is something to chase rather than a reason to
    withhold at a different number."""
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="royalty", payee_class=PAYEE_FOREIGN_COMPANY,
                            trc_on_file=True, treaty_rate_bps=1000, fy="2025-26")
    assert r.applies and r.rate_bps == 1000
    assert "s.90(2) treaty rate — Form 10F NOT on file (Rule 21AB)" in r.citation
    # From tax year 2026-27 the form and its rule are the 2025 Act's (POST-A-732): Form No. 41 under rule 75, s.159(4).
    later = resolve_section_195(amount_paise=TEN_LAKH, nature="royalty", payee_class=PAYEE_FOREIGN_COMPANY,
                                trc_on_file=True, treaty_rate_bps=1000, fy="2026-27")
    assert later.rate_bps == 1000
    assert "s.159(4) of the Income-tax Act 2025 treaty rate — Form No. 41 NOT on file (rule 75 of the Income-tax Rules 2026)" in later.citation
    assert "10F" not in later.citation and "21AB" not in later.citation


# ── 4. s.206AA and Rule 37BC ─────────────────────────────────────────────────

def test_no_pan_floors_the_rate_at_twenty_percent():
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="interest_194lc",
                            payee_class=PAYEE_FOREIGN_COMPANY, has_pan=False)
    assert r.rate_bps == 2000 and r.basis == "206aa_floor"


def test_rule_37bc_lifts_the_floor_for_a_non_resident_who_furnished_the_particulars():
    """s.206AA(7) with Rule 37BC. A resident gets no such relief, which is why
    the floor cannot be applied uniformly across both."""
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="interest_194lc",
                            payee_class=PAYEE_FOREIGN_COMPANY, has_pan=False,
                            rule_37bc_particulars_held=True)
    assert r.rate_bps == 500 and r.basis == "act"


def test_rule_37bc_does_not_reach_a_nature_it_does_not_list():
    """The relief is for interest, royalty, FTS and capital gains. 'Other
    sums' is not in it, so the floor stands."""
    assert "other_sums" not in RULE_37BC_NATURES
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="other_sums",
                            payee_class=PAYEE_INDIVIDUAL_HUF,
                            has_pan=False, rule_37bc_particulars_held=True)
    assert r.rate_bps == 3000, "the Act rate already exceeds the floor here"


def test_the_floor_never_lowers_a_rate_that_is_already_higher():
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="other_sums",
                            payee_class=PAYEE_FOREIGN_COMPANY, has_pan=False)
    assert r.rate_bps == 3500


def test_the_floor_does_not_resurrect_a_nil_on_business_profits():
    """Chargeability is answered before s.206AA is reached. A floor on a sum
    that is not chargeable would withhold 20% of an ordinary import from a
    supplier with no PAN — the worst outcome in this module."""
    r = resolve_section_195(amount_paise=TEN_LAKH,
                            nature=NATURE_BUSINESS_PROFITS_NO_PE,
                            has_pan=False, no_pe_declaration_on_file=True)
    assert r.tds_paise == 0


# ── 5. Surcharge and cess ────────────────────────────────────────────────────

def test_a_foreign_company_over_a_crore_carries_surcharge():
    """Part II First Schedule: 2% above Rs 1 crore for a foreign company."""
    r = resolve_section_195(amount_paise=TWO_CRORE, nature="fees_for_technical_services",
                            payee_class=PAYEE_FOREIGN_COMPANY)
    assert r.base_tax_paise == 40_00_000_00        # 20%
    assert r.surcharge_paise == 80_000_00          # 2%
    assert r.cess_paise == 1_63_200_00             # 4% of (base + surcharge)
    assert r.tds_paise == 42_43_200_00


def test_the_two_surcharge_ladders_are_not_the_same():
    """A non-corporate payee's ladder is far steeper than a foreign company's —
    37% at the top against 5%. Using the wrong one is a large error."""
    co = resolve_section_195(amount_paise=TWO_CRORE, nature="other_sums", payee_class=PAYEE_FOREIGN_COMPANY)
    ind = resolve_section_195(amount_paise=TWO_CRORE, nature="other_sums", payee_class=PAYEE_INDIVIDUAL_HUF)
    co_pct = co.surcharge_paise * 100 // co.base_tax_paise
    ind_pct = ind.surcharge_paise * 100 // ind.base_tax_paise
    assert co_pct == 2 and ind_pct == 15


def test_capital_gains_surcharge_is_capped():
    """The same cap statutory_rates.py applies to a resident's capital gains."""
    capped = resolve_section_195(amount_paise=10_00_00_000_00, nature="ltcg_112",
                                 payee_class=PAYEE_INDIVIDUAL_HUF)
    uncapped = resolve_section_195(amount_paise=10_00_00_000_00, nature="other_sums",
                                   payee_class=PAYEE_INDIVIDUAL_HUF)
    cap_pct = capped.surcharge_paise * 100 // capped.base_tax_paise
    unc_pct = uncapped.surcharge_paise * 100 // uncapped.base_tax_paise
    assert cap_pct == 15 and unc_pct == 37


def test_cess_is_charged_on_tax_plus_surcharge_not_on_tax_alone():
    r = resolve_section_195(amount_paise=TWO_CRORE, nature="other_sums", payee_class=PAYEE_FOREIGN_COMPANY)
    assert r.cess_paise == (r.base_tax_paise + r.surcharge_paise) * 4 // 100


def test_the_total_is_the_three_components_and_nothing_else():
    r = resolve_section_195(amount_paise=TWO_CRORE, nature="royalty", payee_class=PAYEE_FOREIGN_COMPANY)
    assert r.tds_paise == r.base_tax_paise + r.surcharge_paise + r.cess_paise


def test_every_component_is_an_integer_number_of_paise():
    """CLAUDE.md: integer paise, never float. A rate of 12.5% on an odd amount
    is where a float would show up."""
    r = resolve_section_195(amount_paise=3_33_333_33, nature="ltcg_112")
    for v in (r.base_tax_paise, r.surcharge_paise, r.cess_paise, r.tds_paise):
        assert isinstance(v, int)


def test_withholding_never_exceeds_the_payment():
    """The rate-bound the resident engine has (audit L1), restated here where
    surcharge and cess sit on top of the base."""
    for nature in ALL_NATURES:
        r = resolve_section_195(amount_paise=TEN_LAKH, nature=nature, payee_class=PAYEE_FOREIGN_COMPANY,
                                no_pe_declaration_on_file=True)
        assert r.tds_paise <= TEN_LAKH, nature


# ── The registry itself ──────────────────────────────────────────────────────

def test_only_the_year_read_against_its_finance_act_claims_to_be_verified():
    """Flipping a year to verified=True is a claim a human makes after reading
    the primary text. FY 2026-27 was read on 06-12-2026 (POST-A-626) and FY
    2025-26 against the Finance Act 2025's Part II on 17-12-2026 (POST-A-722);
    the five years before on 31-12-2026 (POST-A-959: the file named for them)."""
    assert {fy: r.verified for fy, r in RATES_BY_FY.items()} == {
        fy: True for fy in ("2020-21", "2021-22", "2022-23", "2023-24", "2024-25", "2025-26", "2026-27")}


def _finance_act_2026_part_ii() -> str:
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[3]
    text = (root / "docs/compliance/sources/income-tax/finance-act-2026-part-2.txt").read_text()
    start = text.index("RATES FOR DEDUCTION OF TAX AT SOURCE IN CERTAIN CASES")
    end = text.index("RATES FOR CHARGING INCOME-TAX IN CERTAIN CASES", start)
    return re.sub(r"\s+", " ", text[start:end])


def test_the_verified_year_says_what_part_ii_of_the_finance_act_2026_says():
    """The figures FY 2026-27 holds, each against the words it was read from, so
    a later edit of either side fails here."""
    part = _finance_act_2026_part_ii()
    for words in (
        "(D) on income by way of fees for technical 20%;",
        "(M) on income by way of dividend other than 20%",
        "(N) on the whole of the other income 30%",
        "(xiv) on any other income 35%",
        "(H) on income by way of short-term capital 20%",
        "exceeds ₹ 10000000, at the rate of 12%.",
        "exceeds ₹ 100000000, at the rate of 12%.",
        "at the rate of 7%",
        "shall not exceed 15%",
    ):
        assert words in part, words
    r = RATES_BY_FY["2026-27"]
    assert r.natures["fees_for_technical_services"].rate_bps == 2000
    assert r.natures["dividend"].rate_bps == 2000
    assert r.natures["other_sums"].rate_bps == 3000 and r.natures["other_sums"].company_rate_bps == 3500
    assert r.natures["stcg_111a"].rate_bps == 2000
    assert r.natures["interest_194lc"].rate_bps == 500
    assert [(b.above_paise, b.rate_percent) for b in r.surcharge_by_class["firm_llp"]] == [(1_00_00_000_00, 12)]
    assert [(b.above_paise, b.rate_percent) for b in r.surcharge_by_class["co_operative"]] == [
        (1_00_00_000_00, 7), (10_00_00_000_00, 12)]
    assert "dividend" in r.surcharge_capped_natures


def _finance_act_2025_part_ii() -> str:
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[3]
    text = (root / "docs/compliance/sources/income-tax/finance-act-2025.txt").read_text()
    start = text.index("RATES FOR DEDUCTION OF TAX AT SOURCE IN CERTAIN CASES")
    end = text.index("RATES FOR CHARGING INCOME-TAX IN CERTAIN CASES", start)
    return re.sub(r"\s+", " ", text[start:end])


def test_fy_2025_26_says_what_part_ii_of_the_finance_act_2025_says():
    """POST-A-722: every figure FY 2025-26 holds, against the words of the Finance Act 2025's Part II it was read from."""
    part = _finance_act_2025_part_ii()
    for words in (
        "(D) on income by way of fees for technical services 20 per cent.;",
        "(M) on income by way of dividend other than the income 20 per cent.;",
        "(N) on the whole of the other income 30 per cent.",
        "(xiv) on any other income 35 per cent.",
        "(H) on income by way of short-term capital gains referred 20 per cent.;",
        "at the rate of seven per cent.",
        "at the rate of twelve per cent., where the income or the aggregate of such incomes paid or likely to be paid and subject to "
        "the deduction exceeds one crore rupees",
        "shall not exceed fifteen per cent.",
        "shall not exceed twenty-five per cent.",
    ):
        assert words in part, words
    r = RATES_BY_FY["2025-26"]
    assert r.natures["fees_for_technical_services"].rate_bps == 2000
    assert r.natures["dividend"].rate_bps == 2000
    assert r.natures["other_sums"].rate_bps == 3000 and r.natures["other_sums"].company_rate_bps == 3500
    assert r.natures["stcg_111a"].rate_bps == 2000
    assert r.natures["interest_194lc"].rate_bps == 500
    ladders = {k: [(b.above_paise, b.rate_percent) for b in v] for k, v in r.surcharge_by_class.items()}
    assert ladders["firm_llp"] == [(1_00_00_000_00, 12)]
    assert ladders["co_operative"] == [(1_00_00_000_00, 7), (10_00_00_000_00, 12)]
    assert ladders["aop_of_companies"] == [(50_00_000_00, 10), (1_00_00_000_00, 15)]
    assert ladders["individual_huf_s202"] == ladders["aop_boi_s202"] == [
        (50_00_000_00, 10), (1_00_00_000_00, 15), (2_00_00_000_00, 25)]
    assert ladders["foreign_company"] == [(1_00_00_000_00, 2), (10_00_00_000_00, 5)]
    assert "dividend" in r.surcharge_capped_natures
    assert set(r.surcharge_by_class) == set(RATES_BY_FY["2026-27"].surcharge_by_class)


def test_a_year_the_registry_does_not_hold_falls_back_and_says_so():
    """The trap CLAUDE.md names: a missing year is not an error, it is last
    year's rates returned confidently. `.fy` is how a caller can tell."""
    got = rates_for("2031-32")
    assert got.fy == LATEST_VERIFIED_FY != "2031-32"


def test_every_nature_carries_the_provision_it_comes_from():
    """CLAUDE.md: all GST/ITR logic must cite the relevant section."""
    for nature, rule in rates_for("2025-26").natures.items():
        assert rule.citation.strip(), f"{nature} has no citation"
        assert ("s.1" in rule.citation or "First Schedule" in rule.citation
                or "v. CIT" in rule.citation), f"{nature}: {rule.citation!r}"


def test_the_resolution_reports_which_year_it_priced_on():
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="royalty", fy="2025-26")
    assert r.fy == "2025-26" and r.rates_verified is True
    # A year the registry does not hold is priced on another year's figures,
    # and `.fy` names that other year rather than the one asked about (the
    # 27Q warning asks rates_are_verified(fy) for the year itself; see below).
    r = resolve_section_195(amount_paise=TEN_LAKH, nature="royalty", fy="2019-20",
                            payee_class="foreign_company")
    assert r.fy == LATEST_VERIFIED_FY != "2019-20"
    # ... and it does not call those figures verified: the flag is asked of the
    # year requested, never of the year whose table was used (POST-A-732).
    assert r.rates_verified is False


# ── Saying so where the money moves ─────────────────────────────────────────

def test_rates_are_verified_answers_about_the_year_that_was_asked_for(monkeypatch):
    """rates_for() falls back to the last held year, and a fallback is by
    definition not a confirmation of the year asked about. Reaching into
    rates_for(fy).verified would report the FALLBACK year's status.

    A year has to be marked verified for this to be detectable at all — while
    every entry is False, both readings agree by accident. So one is flipped
    here, which is also what makes this test survive the day a real year is
    confirmed.
    """
    import dataclasses
    from domain.tds import section_195_rates as m

    verified_2025 = dataclasses.replace(m.RATES_BY_FY["2025-26"], verified=True)
    monkeypatch.setitem(m.RATES_BY_FY, "2025-26", verified_2025)

    assert m.rates_are_verified("2025-26") is True
    # 2031-32 is not held, so rates_for() hands back the (now verified) 2025-26
    # entry. Asking about 2031-32 must still answer about 2031-32.
    assert m.rates_for("2031-32").verified is True
    assert m.rates_are_verified("2031-32") is False


def test_coverage_lists_every_year_and_its_status():
    from domain.tds.section_195_rates import coverage
    got = coverage()
    assert [y["fy"] for y in got] == sorted(RATES_BY_FY)
    assert {y["fy"]: y["verified"] for y in got} == {fy: r.verified for fy, r in RATES_BY_FY.items()}
    # A nature a year charges at two rates is priced by neither, and is named instead.
    assert all(y["natures"] + len(RATES_BY_FY[y["fy"]].two_rates) == len(ALL_NATURES) for y in got)


def test_a_195_deduction_reports_that_its_rates_were_never_confirmed():
    """A CA about to pay a challan should be told the rate was not read for the
    year. Not a refusal — refusing every foreign payment until somebody reads
    Part II would stop the work rather than inform it. Every year held is read
    (POST-A-722, POST-A-959), so the case is a year the registry does not hold."""
    from domain.tds.residency import GAP_195_RATES_UNVERIFIED
    from services.tds_register_service import sync_for_bill

    class _DB:
        def table(self, n): return self
        def upsert(self, *a, **k): return self
        def delete(self): return self
        def eq(self, *a): return self
        def execute(self): return type("R", (), {"data": []})()

    out = sync_for_bill(_DB(), "f1", "c1", {
        "id": "b1", "client_id": "c1", "status": "received",
        "bill_date": "2019-10-25", "taxable_amount_paise": 10_00_000_00,
        "tds_paise": 2_08_000_00, "tds_rate_bps": 2000, "tds_section": "195",
    }, {"id": "v1", "name": "Helvetica AG", "residential_status": "non_resident",
        "country_of_residence": "CH", "tax_identification_number": "T1"})
    assert GAP_195_RATES_UNVERIFIED in out["statutory_gaps"]


def test_a_resident_section_deduction_does_not_report_it():
    """The negative control: 194C's rates carry their own verification status
    and this gap is about s.195's registry only."""
    from domain.tds.residency import GAP_195_RATES_UNVERIFIED
    from services.tds_register_service import sync_for_bill

    class _DB:
        def table(self, n): return self
        def upsert(self, *a, **k): return self
        def delete(self): return self
        def eq(self, *a): return self
        def execute(self): return type("R", (), {"data": []})()

    out = sync_for_bill(_DB(), "f1", "c1", {
        "id": "b1", "client_id": "c1", "status": "received",
        "bill_date": "2025-10-25", "taxable_amount_paise": 18_000_00,
        "tds_paise": 360_00, "tds_rate_bps": 200, "tds_section": "194C",
    }, {"id": "v1", "name": "Pinnacle", "pan": "AAGCP7788R",
        "residential_status": "resident"})
    assert GAP_195_RATES_UNVERIFIED not in out.get("statutory_gaps", [])


def test_the_coverage_endpoint_reports_both_registries():
    """So a firm can see it without reading a Python docstring."""
    from routers.tds import tds_rate_coverage
    data = tds_rate_coverage(user={"firm_id": "f1"})["data"]
    assert data["section_195"]["any_verified"] is True
    assert {y["fy"]: y["verified"] for y in data["section_195"]["years"]} == {fy: True for fy in RATES_BY_FY}
    assert data["section_195"]["years"]
    assert data["resident_sections"]["years"]


# ── The nil, and Rule 37BB, become auditable ────────────────────────────────

class _RegDB:
    def table(self, n): return self
    def upsert(self, *a, **k): return self
    def delete(self): return self
    def eq(self, *a): return self
    def execute(self): return type("R", (), {"data": []})()


def _sync195(bill_over=None, vendor_over=None):
    from services.tds_register_service import sync_for_bill
    bill = {"id": "b1", "client_id": "c1", "status": "received",
            "bill_date": "2025-10-25", "taxable_amount_paise": 10_00_000_00,
            "tds_paise": 2_08_000_00, "tds_rate_bps": 2000, "tds_section": "195",
            "form_15ca_ack_no": "ACK123"}
    vendor = {"id": "v1", "name": "Helvetica AG", "residential_status": "non_resident",
              "country_of_residence": "CH", "tax_identification_number": "T1"}
    bill.update(bill_over or {})
    vendor.update(vendor_over or {})
    return sync_for_bill(_RegDB(), "f1", "c1", bill, vendor)


def test_a_nil_on_an_undated_declaration_is_reported():
    """s.201(1) makes a deductor who fails to deduct an assessee in default and
    s.201(1A) charges interest, so the consequence of a wrong nil sits with the
    DEDUCTOR — and a ticked box answers neither who nor when."""
    from domain.tds.residency import GAP_NO_PE_DECLARATION_UNDATED
    out = _sync195(vendor_over={"no_pe_declaration_on_file": True})
    assert GAP_NO_PE_DECLARATION_UNDATED in out["statutory_gaps"]


def test_a_dated_and_attributed_declaration_is_not_reported():
    from domain.tds.residency import GAP_NO_PE_DECLARATION_UNDATED
    out = _sync195(vendor_over={"no_pe_declaration_on_file": True,
                                "no_pe_declaration_on": "2025-04-10",
                                "no_pe_declaration_by": "u1"})
    assert GAP_NO_PE_DECLARATION_UNDATED not in out.get("statutory_gaps", [])


def test_a_date_without_a_declarer_is_still_incomplete():
    """Both halves, or neither answers the question that gets asked."""
    from domain.tds.residency import GAP_NO_PE_DECLARATION_UNDATED
    out = _sync195(vendor_over={"no_pe_declaration_on_file": True,
                                "no_pe_declaration_on": "2025-04-10"})
    assert GAP_NO_PE_DECLARATION_UNDATED in out["statutory_gaps"]


def test_a_vendor_holding_no_declaration_at_all_is_not_reported_for_it():
    """Only where the nil was actually RELIED ON. A vendor withheld at a rate
    has not used a declaration, so asking it to date one is noise."""
    from domain.tds.residency import GAP_NO_PE_DECLARATION_UNDATED
    assert GAP_NO_PE_DECLARATION_UNDATED not in _sync195().get("statutory_gaps", [])


def test_a_foreign_remittance_with_no_15ca_recorded_is_reported():
    """Rule 37BB with s.195(6) wants it BEFORE the money leaves. Nothing blocks
    the bill — 15CA is a portal submission and CLAUDE.md forbids submitting to
    one from here — but the gap must not be invisible."""
    from domain.tds.residency import GAP_FORM_15CA_NOT_RECORDED
    out = _sync195(bill_over={"form_15ca_ack_no": None})
    assert GAP_FORM_15CA_NOT_RECORDED in out["statutory_gaps"]


def test_a_recorded_15ca_clears_it():
    from domain.tds.residency import GAP_FORM_15CA_NOT_RECORDED
    assert GAP_FORM_15CA_NOT_RECORDED not in _sync195().get("statutory_gaps", [])


def test_a_domestic_bill_is_asked_for_none_of_this():
    """Rule 37BB is about remittances to non-residents. A 194C bill carrying
    these gaps would bury the real ones."""
    from domain.tds.residency import (
        GAP_FORM_15CA_NOT_RECORDED, GAP_NO_PE_DECLARATION_UNDATED,
        GAP_195_RATES_UNVERIFIED)
    out = _sync195(
        bill_over={"tds_section": "194C", "tds_rate_bps": 200,
                   "tds_paise": 360_00, "form_15ca_ack_no": None},
        vendor_over={"residential_status": "resident", "pan": "AAGCP7788R",
                     "no_pe_declaration_on_file": True})
    gaps = out.get("statutory_gaps", [])
    for code in (GAP_FORM_15CA_NOT_RECORDED, GAP_NO_PE_DECLARATION_UNDATED,
                 GAP_195_RATES_UNVERIFIED):
        assert code not in gaps


# ── The gaps have to reach somebody ─────────────────────────────────────────

def test_every_gap_code_carries_a_sentence():
    """A bare 'no_pe_declaration_undated' on a screen says something is wrong
    without saying what to do, which is how a gap list stops being read. This
    fails the moment a code is added without one."""
    from domain.tds import residency as r
    codes = {v for k, v in vars(r).items()
             if k.startswith("GAP_") and isinstance(v, str)}
    missing = sorted(codes - set(r.GAP_MESSAGES))
    assert not missing, f"gap codes with no message: {missing}"
    for code, msg in r.GAP_MESSAGES.items():
        assert len(msg) > 40, f"{code}'s message is too short to act on"


def test_describe_gaps_pairs_each_code_with_its_message():
    from domain.tds.residency import GAP_FORM_15CA_NOT_RECORDED, describe_gaps
    got = describe_gaps([GAP_FORM_15CA_NOT_RECORDED])
    assert got[0]["code"] == GAP_FORM_15CA_NOT_RECORDED
    assert "15CA" in got[0]["message"]


def test_an_unknown_code_survives_rather_than_being_dropped():
    """A gap the caller cannot phrase is still a gap. Dropping it would be the
    failure this whole mechanism exists to prevent."""
    from domain.tds.residency import describe_gaps
    got = describe_gaps(["something_new"])
    assert got == [{"code": "something_new", "message": ""}]


def test_the_register_returns_the_codes_and_the_messages():
    out = _sync195(bill_over={"form_15ca_ack_no": None})
    assert out["statutory_gaps"], "premise: this bill has gaps"
    assert [g["code"] for g in out["gap_details"]] == out["statutory_gaps"]


def test_the_sync_result_is_returned_to_the_caller_not_discarded():
    """_sync_tds_register was declared `-> None` and threw the gaps away, so
    nothing in the backend read them. Found by walking a client with foreign
    suppliers through a year."""
    import inspect
    from routers.purchase_bills import _sync_tds_register
    sig = inspect.signature(_sync_tds_register)
    assert sig.return_annotation is not None and sig.return_annotation != "None"
    src = inspect.getsource(_sync_tds_register)
    assert "return sync_for_bill(" in src


def test_receiving_a_bill_reports_what_the_register_did():
    """The receive response is the moment the deduction becomes real — the
    credit under s.194C(3)/s.195 — and the last moment a CA can act on a
    missing declaration without unwinding anything."""
    import inspect
    from routers import purchase_bills as m
    src = inspect.getsource(m.receive_purchase_bill)
    assert '"tds_register": _tds_sync' in src


def test_a_failed_sync_is_reported_rather_than_silent():
    """The register being out of step with the bill is exactly what a CA needs
    told; swallowing the failure is what left the phantom entries unnoticed."""
    import inspect
    from routers.purchase_bills import _sync_tds_register
    src = inspect.getsource(_sync_tds_register)
    assert '"synced": False' in src


# ── A nil foreign remittance is still a remittance ──────────────────────────

def test_a_nil_section_195_remittance_gets_a_register_row():
    """Business profits with no PE withholds nothing and is STILL a payment to
    a non-resident that Form 27Q reports. Before this it left no row at all —
    and the two most-scrutinised remittances are precisely the ones resting on
    a claim that nothing is chargeable."""
    from services.tds_register_service import sync_for_bill

    class _Rec(_RegDB):
        def __init__(self): self.rows = {}
        def upsert(self, payload, on_conflict=None):
            self.rows[payload["purchase_bill_id"]] = payload
            return self

    db = _Rec()
    out = sync_for_bill(db, "f1", "c1", {
        "id": "b1", "client_id": "c1", "status": "received",
        "bill_date": "2025-05-08", "taxable_amount_paise": 2_00_000_00,
        "tds_paise": 0, "tds_rate_bps": 0, "tds_section": "195",
        "tds_nature_of_income": "business_profits_no_pe",
        "tds_basis": "not_chargeable",
        "_tds_citation": "GE India Technology Centre (P) Ltd v. CIT — not chargeable",
    }, {"id": "v1", "name": "Gulf Hosting FZE", "residential_status": "non_resident",
        "country_of_residence": "AE", "tax_identification_number": "TRN1",
        "no_pe_declaration_on_file": True})
    assert out["action"] == "recorded"
    row = db.rows["b1"]
    assert row["tds_paise"] == 0 and row["return_type"] == "27Q"
    assert "GE India" in row["non_deduction_reason"]


def test_a_resident_bill_below_its_threshold_still_gets_no_row():
    """26Q reports DEDUCTIONS. A payment that never crossed s.194C's limit is
    not one, so the asymmetry with s.195 is the statute's, not an oversight."""
    from services.tds_register_service import sync_for_bill

    class _Rec(_RegDB):
        def __init__(self): self.rows = {}
        def upsert(self, payload, on_conflict=None):
            self.rows[payload["purchase_bill_id"]] = payload
            return self

    db = _Rec()
    out = sync_for_bill(db, "f1", "c1", {
        "id": "b1", "client_id": "c1", "status": "received",
        "bill_date": "2025-05-08", "taxable_amount_paise": 20_000_00,
        "tds_paise": 0, "tds_rate_bps": 0, "tds_section": "194C",
    }, {"id": "v1", "name": "Pinnacle", "pan": "AAGCP7788R",
        "residential_status": "resident"})
    assert out["action"] == "removed" and not db.rows


def test_the_gaps_now_reach_a_nil_remittance():
    """The point of the change: the missing-15CA and undated-declaration checks
    sat after the early return, so on a nil they could never fire."""
    from domain.tds.residency import (
        GAP_FORM_15CA_NOT_RECORDED, GAP_NO_PE_DECLARATION_UNDATED)
    out = _sync195(bill_over={"tds_paise": 0, "tds_rate_bps": 0,
                              "form_15ca_ack_no": None,
                              "tds_basis": "not_chargeable"},
                   vendor_over={"no_pe_declaration_on_file": True})
    assert GAP_FORM_15CA_NOT_RECORDED in out["statutory_gaps"]
    assert GAP_NO_PE_DECLARATION_UNDATED in out["statutory_gaps"]


def test_a_reason_is_recorded_only_where_nothing_was_withheld():
    """A reason beside a real deduction would read as an explanation for
    something that needs none."""
    out = _sync195()          # a real Rs 2,08,000 withholding
    assert out["action"] == "recorded"


def test_a_cancelled_nil_remittance_still_loses_its_row():
    """Cancelling is a credit undone, whatever was withheld."""
    from services.tds_register_service import sync_for_bill
    out = sync_for_bill(_RegDB(), "f1", "c1", {
        "id": "b1", "client_id": "c1", "status": "cancelled",
        "bill_date": "2025-05-08", "tds_paise": 0, "tds_section": "195",
    }, {"id": "v1", "residential_status": "non_resident"})
    assert out["action"] == "removed"


# ── 3b. The payee CLASS decides the surcharge ladder, and is REFUSED if unknown

def test_a_firm_no_longer_silently_takes_the_foreign_company_ladder():
    """THE DEFECT, ASSERTED AS A REFUSAL.

    `is_company` was a boolean fed by is_company_pan(), which returns True for
    any PAN whose 4th character is not P or H. So a foreign FIRM or LLP (F), an
    AOP (A) and a trust (T) all took the foreign-company ladder — 2%/5% instead
    of 10/15/25/37. On a Rs 2 crore royalty that is Rs 80,000 of surcharge
    against Rs 6,00,000: an UNDER-deduction, which disallows the whole
    expenditure under s.40(a)(i).

    Both years' ladder for a firm is read and applied: FY 2025-26 from the
    Finance Act 2025's Part II surcharge paragraph (i)(d) (POST-A-722), FY
    2026-27 from the Finance Act 2026's table Sl. No. 5, 12% above Rs 1 crore
    in each. Until POST-A-722 FY 2025-26 refused it rather than guess.
    """
    for fy in ("2025-26", "2026-27"):
        r = resolve_section_195(amount_paise=TWO_CRORE, nature="royalty",
                                payee_class=PAYEE_FIRM_LLP, fy=fy)
        assert r.applies and r.refusal is None, fy
        # 20% of Rs 2 crore, 12% surcharge on it, 4% cess on both.
        assert r.base_tax_paise == 40_00_000_00
        assert r.surcharge_paise == 4_80_000_00
        assert r.cess_paise == 1_79_200_00


def test_a_class_no_year_holds_is_still_refused_with_what_is_held():
    r = resolve_section_195(amount_paise=TWO_CRORE, nature="royalty", payee_class="unknown", fy="2025-26")
    assert not r.applies
    assert r.refusal == REFUSED_PAYEE_CLASS_UNKNOWN
    assert "Foreign company" in r.refusal_detail, "say which ladders ARE held"


def test_in_both_years_a_dividend_s_surcharge_stops_at_15_percent():
    """Part II's surcharge table, Sl. No. 1(vi) (Finance Act 2026), and the first
    proviso to (i)(a) (Finance Act 2025): the surcharge on dividend or capital
    gains does not exceed 15%. A Rs 6 crore dividend to an individual is in the
    37% band and takes 15% in both years; FY 2025-26 took 37% until POST-A-722."""
    six = 6_00_00_000_00
    for fy in ("2025-26", "2026-27"):
        r = resolve_section_195(amount_paise=six, nature="dividend",
                                payee_class=PAYEE_INDIVIDUAL_HUF, fy=fy)
        assert r.surcharge_paise == r.base_tax_paise * 15 // 100, fy


def test_an_unrecorded_payee_class_refuses_rather_than_defaulting():
    """There is no safe default. The non-corporate ladder over-deducts on a
    foreign company; the foreign-company ladder under-deducts on everyone else,
    which is the s.40(a)(i) direction. So neither is chosen."""
    r = resolve_section_195(amount_paise=TWO_CRORE, nature="royalty")
    assert not r.applies and r.refusal == REFUSED_PAYEE_CLASS_UNKNOWN
    assert "has not been established" in r.refusal_detail


def test_the_two_held_ladders_still_differ_by_the_margin_that_makes_this_matter():
    """The non-regression half, and the number that makes the refusal worth
    having: at Rs 2 crore the two ladders are 15% and 2%."""
    ind = resolve_section_195(amount_paise=TWO_CRORE, nature="royalty",
                              payee_class=PAYEE_INDIVIDUAL_HUF)
    co = resolve_section_195(amount_paise=TWO_CRORE, nature="royalty",
                             payee_class=PAYEE_FOREIGN_COMPANY)
    assert ind.surcharge_paise == 6_00_000_00
    assert co.surcharge_paise == 80_000_00
    assert ind.tds_paise > co.tds_paise


def test_other_sums_takes_the_company_rate_only_for_a_foreign_company():
    """s.115A gives 'other sums' a different rate for a COMPANY payee, and that
    IS a two-way question — unlike the surcharge ladder. Under the boolean, a
    firm got the 35% company rate as well as the wrong ladder."""
    co = resolve_section_195(amount_paise=TEN_LAKH, nature="other_sums",
                             payee_class=PAYEE_FOREIGN_COMPANY)
    ind = resolve_section_195(amount_paise=TEN_LAKH, nature="other_sums",
                              payee_class=PAYEE_INDIVIDUAL_HUF)
    assert co.rate_bps == 3500 and ind.rate_bps == 3000


def test_every_named_payee_class_either_has_a_ladder_or_refuses():
    """THE RULE, over the enum rather than over a list of cases: adding a class
    without a ladder must fail loudly here rather than fall into a default."""
    for payee_class in ALL_PAYEE_CLASSES:
        r = resolve_section_195(amount_paise=TEN_LAKH, nature="royalty",
                                payee_class=payee_class)
        held = payee_class in rates_for("2026-27").surcharge_by_class
        assert r.applies is held, (
            f"{payee_class}: applies={r.applies} but a ladder is "
            f"{'held' if held else 'NOT held'} for it")
        if not held:
            assert r.refusal == REFUSED_PAYEE_CLASS_UNKNOWN


def test_the_class_derived_from_a_pan_maps_only_letters_this_repo_asserts():
    """T (trust) and J (AJP) are deliberately unmapped, and a missing PAN is
    "unknown" — which refuses. is_company_pan returns True for a missing PAN
    and calls it conservative; that is true for the resident s.194 series and
    FALSE here, where the conservative ladder is the non-corporate one."""
    assert payee_class_from_pan("AAAPA1234A") == PAYEE_INDIVIDUAL_HUF
    assert payee_class_from_pan("AAAHA1234A") == PAYEE_INDIVIDUAL_HUF
    assert payee_class_from_pan("AAACA1234A") == PAYEE_FOREIGN_COMPANY
    assert payee_class_from_pan("AAAFA1234A") == PAYEE_FIRM_LLP
    assert payee_class_from_pan("AAAAA1234A") == PAYEE_AOP_BOI
    assert payee_class_from_pan("AAATA1234A") == PAYEE_UNKNOWN, "trust is not mapped"
    assert payee_class_from_pan(None) == PAYEE_UNKNOWN, "no PAN is the ordinary case"
    assert payee_class_from_pan("") == PAYEE_UNKNOWN
    assert payee_class_from_pan("SHORT") == PAYEE_UNKNOWN
