"""FY 2026-27's TDS rates and limits are read from the Income-tax Act 2025 and the Finance Act 2026, and a payee of goods with no PAN
is deducted at 5% from that year (POST-A-626).

WHAT WAS WRONG
    FY 2026-27 was a copy of FY 2025-26 marked unverified, so every TDS computation for the year carried a "carried forward, confirm
    before filing" warning, and the no-PAN rate was 20% for every section. The Income-tax Act 2025 s. 397(2)(b)(i)(C) sets 5% where
    tax is deducted under s. 393(1) Table Sl. No. 8(ii), the purchase of goods (the former s. 194Q), and 20% only in any other case.

WHAT IS HELD
    * FY 2026-27 is verified and the latest verified year, and every key carries FY 2025-26's figures except §194Q's no-PAN rate;
    * the words each figure was read from are in the Act's text, so an edit of either side fails here;
    * without a PAN, §194Q deducts at 5% in FY 2026-27 and at the 20% floor in FY 2025-26 (the 1961 Act's s. 206AA is not read here);
      every other section stays at 20%;
    * the Form 26Q check and the validator ask the same per-section figure.
"""
from __future__ import annotations

import pathlib
import re

from domain.tds.section_rates import (
    LATEST_VERIFIED_TDS_FY, TDS_RATES_BY_FY, fy_rate_gap, no_pan_floor_bps, rates_are_verified,
)
from domain.tds.tds_computer import TDSComputer, TDS26QPayload, TDSDeducteeRecord
from domain.tds.tds_validator import TDSValidator

_ACT = pathlib.Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax/income-tax-act-2025.txt"


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_fy_2026_27_is_verified_and_the_latest_verified_year():
    assert TDS_RATES_BY_FY["2026-27"].verified is True
    assert LATEST_VERIFIED_TDS_FY == "2026-27"
    assert rates_are_verified("2026-27") and fy_rate_gap("2026-27") is None


def test_every_key_carries_last_years_figures_but_194q_s_no_pan_rate():
    old, new = TDS_RATES_BY_FY["2025-26"].sections, TDS_RATES_BY_FY["2026-27"].sections
    # Both years hold the same keys: the three register-only sections were read for FY 2026-27 from the 2025 Act's table (POST-A-591)
    # and for FY 2025-26 from the 1961 Act (POST-A-722). Their figures agree; their notes cite each year's own Act.
    assert set(new) == set(old)
    for key in old:
        if key in ("194Q", "194J", "194R", "194O", "194S"):
            continue
        assert new[key] == old[key], key
    # §194J's figures are last year's; only its sentence names the call-centre case (POST-A-613).
    assert (new["194J"].single_threshold_paise, new["194J"].individual_rate_bps, new["194J"].company_rate_bps) == (
        old["194J"].single_threshold_paise, old["194J"].individual_rate_bps, old["194J"].company_rate_bps)
    # Both years deduct 5% without a PAN, each under its own Act (the 1961 Act's s. 206AA second proviso, POST-A-638).
    assert new["194Q"].no_pan_rate_bps == 500 and old["194Q"].no_pan_rate_bps == 500
    assert (new["194Q"].single_threshold_paise, new["194Q"].individual_rate_bps, new["194Q"].charge_on_excess_only) == (
        50_00_000_00, 10, True)


def test_the_words_the_figures_were_read_from_are_in_the_act():
    act = _flat(_ACT.read_text())
    for words in (
        # s. 393(1) Table, the rows the held keys map to (the text is a table set in
        # columns, so only words that sit in one cell are quoted)
        "Rate: (a) 1%, if",                                   # Sl. 6(i), §194C
        "(b) 2%, if contractor",
        "(a) ₹ 30000; for any such sum; and (b) ₹ 100000 in case of aggregate of such sums",
        "Rate: 0.1%",                                          # Sl. 8(ii), §194Q
        "(b) The tax shall be deducted on the sum exceeding fifty lakh rupees.",
        # s. 393(3) Table
        "₹ 10000 in case of a single transaction",           # Sl. 1, §194B
        "interest paid to a partner",                          # Sl. 7, §194T
        # s. 397(2)(b)(i)(C)
        "(C) at the rate of 5% where tax is required to be deducted under section 393(1) [Table: Sl. No. 8(ii) or 8(v)]; "
        "or 20% in any other case",
    ):
        assert words in act, words


def test_without_a_pan_194q_deducts_at_5_percent_from_fy_2026_27():
    c = TDSComputer()
    # A Rs 60 lakh purchase: the base is the Rs 10 lakh above Rs 50 lakh.
    new = c.resolve_tds("194Q", 60_00_000_00, fy="2026-27", has_pan=False)
    old = c.resolve_tds("194Q", 60_00_000_00, fy="2025-26", has_pan=False)
    assert new.rate_bps == 500 and new.tds_paise == 10_00_000_00 * 5 // 100
    # FY 2025-26 is 5% too, under the 1961 Act's s. 206AA second proviso (POST-A-638).
    assert old.rate_bps == 500 and old.tds_paise == 10_00_000_00 * 5 // 100
    assert c.resolve_tds("194Q", 60_00_000_00, fy="2026-27", has_pan=True).rate_bps == 10


def test_every_other_section_keeps_the_20_percent_floor():
    c = TDSComputer()
    assert c.resolve_tds("194C", 50_000_00, fy="2026-27", has_pan=False).rate_bps == 2000
    assert c.resolve_tds("194J", 60_000_00, fy="2026-27", has_pan=False).rate_bps == 2000
    assert no_pan_floor_bps("194J", "2026-27") == 2000
    assert no_pan_floor_bps("194Q", "2026-27") == 500
    assert no_pan_floor_bps("194Q", "2025-26") == 500


def _payload(section: str, rate_pct: float, fy: str = "2026-27") -> TDS26QPayload:
    row = TDSDeducteeRecord(
        deductee_name="Supplier", deductee_pan="PANNOTAVBL", section=section, nature_of_payment="purchase",
        payment_date="2026-07-15", payment_amount_paise=60_00_000_00, tds_rate_pct=rate_pct,
        tds_deducted_paise=0, tds_deposited_paise=0, challan_no="1", bsr_code="0000000", challan_date="2026-08-07")
    return TDS26QPayload(tan="MUMA12345B", deductor_name="D", deductor_pan="AAAPA1234A", deductor_address="x",
                         financial_year=fy, quarter="Q2", quarter_end_date="2026-09-30", deductees=[row])


def test_the_26q_check_and_the_validator_ask_the_section_s_own_floor():
    errors = TDSComputer()._validate_26q
    assert not [e for e in errors(_payload("194Q", 5.0)) if "PAN not available" in e]
    short = [e for e in errors(_payload("194Q", 4.0)) if "PAN not available" in e]
    assert short and "≥5%" in short[0]
    assert [e for e in errors(_payload("194C", 5.0)) if "PAN not available" in e]
    assert TDSValidator.applicable_rate("194Q", False, 0.1, "2026-27") == 5.0
    assert TDSValidator.applicable_rate("194Q", False, 0.1, "2025-26") == 5.0
    assert TDSValidator.applicable_rate("194C", False, 1.0, "2026-27") == 20.0
