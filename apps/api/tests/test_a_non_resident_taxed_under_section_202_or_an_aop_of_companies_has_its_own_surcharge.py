"""A non-resident taxed under s. 202, and an AOP of companies alone, take their own Part II surcharge rows (POST-A-639).

WHAT WAS WRONG
    The s. 195 registry gave every non-resident individual, HUF, AOP and BOI the ladder of Part II's surcharge table Sl. No. 1, which
    climbs to 37% above Rs 5 crore. The Finance Act 2026 (First Schedule Part II, "Surcharge on income-tax", read from
    docs/compliance/sources/income-tax/finance-act-2026-part-2.txt on 8-12-2026) gives a payee taxed under s. 202 of the 2025 Act
    (its "New tax regime for individuals, Hindu undivided family and others", read in the stored Act) a ladder that stops at 25%
    (Sl. No. 2), and an AOP of companies alone one that stops at 15% (Sl. No. 3), so the one ladder over-deducted above Rs 2 crore
    and Rs 1 crore respectively.

WHAT THIS HOLDS
    * Sl. No. 2: 10% above Rs 50 lakh, 15% above Rs 1 crore, 25% above Rs 2 crore, and 25%, not 37%, above Rs 5 crore; dividend and
      capital gains keep the 15% cap;
    * Sl. No. 3: 10% above Rs 50 lakh and 15% above Rs 1 crore, at any size;
    * the classes are recordable on a supplier, and for FY 2025-26, whose Part II is not held, they are refused in words, not given
      a ladder.
"""
from __future__ import annotations

import pytest

from domain.tds.section_195 import resolve_section_195
from domain.tds.section_195_rates import (
    ALL_PAYEE_CLASSES, PAYEE_AOP_BOI_S202, PAYEE_AOP_OF_COMPANIES, PAYEE_CLASS_LABELS, PAYEE_INDIVIDUAL_HUF,
    PAYEE_INDIVIDUAL_HUF_S202,
)

CRORE = 1_00_00_000_00


def _pct(payee_class, amount, nature="other_sums", fy="2026-27"):
    r = resolve_section_195(amount_paise=amount, nature=nature, payee_class=payee_class, fy=fy)
    assert r.refusal is None, r.refusal
    return r.surcharge_paise * 100 // r.base_tax_paise if r.base_tax_paise else 0


@pytest.mark.parametrize("payee", [PAYEE_INDIVIDUAL_HUF_S202, PAYEE_AOP_BOI_S202])
@pytest.mark.parametrize("amount,percent", [(40_00_000_00, 0), (60_00_000_00, 10), (3 * CRORE // 2, 15), (3 * CRORE, 25),
                                           (6 * CRORE, 25)])
def test_a_payee_taxed_under_section_202_stops_at_25_percent(payee, amount, percent):
    assert _pct(payee, amount) == percent


def test_the_ordinary_ladder_still_reaches_37_percent_and_capital_gains_stay_capped():
    assert _pct(PAYEE_INDIVIDUAL_HUF, 6 * CRORE) == 37
    assert _pct(PAYEE_INDIVIDUAL_HUF_S202, 6 * CRORE, nature="ltcg_112") == 15


@pytest.mark.parametrize("amount,percent", [(40_00_000_00, 0), (60_00_000_00, 10), (3 * CRORE, 15), (20 * CRORE, 15)])
def test_an_aop_of_companies_stops_at_15_percent(amount, percent):
    assert _pct(PAYEE_AOP_OF_COMPANIES, amount) == percent


def test_the_classes_are_recordable_and_named():
    for c in (PAYEE_INDIVIDUAL_HUF_S202, PAYEE_AOP_BOI_S202, PAYEE_AOP_OF_COMPANIES):
        assert c in ALL_PAYEE_CLASSES and PAYEE_CLASS_LABELS[c]
    from models.parties import VendorIn
    assert VendorIn(client_id="c", name="Overseas LLC", non_resident_payee_class="aop_of_companies").non_resident_payee_class == \
        "aop_of_companies"


@pytest.mark.parametrize("payee,top", [(PAYEE_INDIVIDUAL_HUF_S202, 25), (PAYEE_AOP_BOI_S202, 25), (PAYEE_AOP_OF_COMPANIES, 15)])
def test_fy_2025_26_gives_the_finer_classes_the_finance_act_2025_ladders(payee, top):
    """POST-A-722: the Finance Act 2025's Part II surcharge paragraph, (i)(a) second proviso (a person taxed under s.115BAC(1A),
    the 2025 Act's s.202, stops at 25%) and (i)(c) (an AOP of companies alone, 15% above Rs 1 crore). Refused until it was read."""
    r = resolve_section_195(amount_paise=6 * CRORE, nature="other_sums", payee_class=payee, fy="2025-26")
    assert r.applies is True and r.refusal is None
    assert r.surcharge_paise == r.base_tax_paise * top // 100
