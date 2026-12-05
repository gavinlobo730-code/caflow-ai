"""From FY 2026-27 a payee engaged only in operating a call centre is recorded under 194J(a) and deducted at 2% (POST-A-613).

WHAT WAS WRONG
    Section 194J charges a payee whose business is only operating a call centre at 2%, not 10%, and the product said it did not model
    that: a CA recording such a supplier under 194J or 194J(b) withheld 10%, and the assistant was told the lower rate was not held.

WHAT IS HELD
    * the Income-tax Act 2025's s. 393(1) Table, Sl. No. 6(iii), puts the call-centre payee in column D's limb (a), beside technical
      services and film royalty, at 2%; so from FY 2026-27 the supplier is recorded under 194J(a), which takes 2% and payment code 1026,
      and needs no field of its own;
    * the bare section's sentence names the case from FY 2026-27 and FY 2025-26 keeps its own (the 1961 proviso is not read here);
    * the assistant's two-limb facts say the same, by year.
"""
from __future__ import annotations

import pathlib
import re

from domain.ai import statutory_brief as sb
from domain.tds import vocabulary
from domain.tds.section_rates import (
    CALL_CENTRE_IN_194J_A_FROM_FY, call_centre_is_in_the_2_percent_limb, rate_gap_for, tds_rates_for,
)
from domain.tds.tds_computer import TDSComputer

_ACT = pathlib.Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax/income-tax-act-2025.txt"


def test_the_act_puts_the_call_centre_payee_in_limb_a_of_194j_s_row():
    act = re.sub(r"\s+", " ", _ACT.read_text())
    row = act[act.index("6. Payments to contractors, fees for professional and technical services"):act.index("7. Dividend")]
    # Column D of Sl. No. 6(iii): "(a) 2% of such sum in case of— ... (iii) payee, engaged only in the business of operation of
    # call centre; (b) 10% of such sum in cases other than (a)". The cells interleave with column B, so the words are checked in order.
    words = ["Rate: (a) 2% of such", "(iii) payee, engaged", "only in the business of", "operation of call centre;",
             "(b) 10% of such sum in cases other than (a)."]
    at = 0
    for w in words:
        at = row.index(w, at) + len(w)


def test_from_fy_2026_27_the_supplier_is_recorded_under_194j_a_at_2_percent():
    assert CALL_CENTRE_IN_194J_A_FROM_FY == "2026-27"
    assert call_centre_is_in_the_2_percent_limb("2026-27") and not call_centre_is_in_the_2_percent_limb("2025-26")
    r = TDSComputer().resolve_tds("194J(A)", 1_00_000_00, fy="2026-27")
    assert r.applies and r.rate_bps == 200 and r.tds_paise == 2_000_00
    assert vocabulary.payment_code_for("194J(A)")[0] == "1026"


def test_the_bare_section_names_the_case_from_fy_2026_27_only():
    new, old = rate_gap_for("194J", "2026-27"), rate_gap_for("194J", "2025-26")
    assert "a call-centre operator, 2%" in new and "Sl. No. 6(iii)" in new and "not modelled" not in new
    assert "not modelled" in old and "a call-centre operator, 2%" not in old
    # the figures did not move
    a, b = tds_rates_for("2026-27").sections["194J"], tds_rates_for("2025-26").sections["194J"]
    assert (a.individual_rate_bps, a.company_rate_bps, a.single_threshold_paise) == (
        b.individual_rate_bps, b.company_rate_bps, b.single_threshold_paise)


def test_the_assistant_is_told_the_same_by_year():
    assert "record such a supplier under 194J(a)" in sb.two_limb_block("2026-27")
    assert "does not model for this year" in sb.two_limb_block("2025-26")
    assert "record such a supplier" not in sb.two_limb_block("2025-26")
