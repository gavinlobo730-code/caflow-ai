"""A payee engaged only in operating a call centre, and a film royalty, are recorded under 194J(a) and deducted at 2% (POST-A-613 for
FY 2026-27; POST-A-732, 24-12-2026, for FY 2025-26, once the 1961 Act's own s. 194J and Protean's file format were stored and read).

WHAT WAS WRONG
    Section 194J charges a payee whose business is only operating a call centre at 2%, not 10%, and the product said it did not model
    that: a CA recording such a supplier under 194J or 194J(b) withheld 10%, and the assistant was told the lower rate was not held.

WHAT IS HELD
    * the Income-tax Act 2025's s. 393(1) Table, Sl. No. 6(iii), puts the call-centre payee in column D's limb (a), beside technical
      services and film royalty, at 2%; so from FY 2026-27 the supplier is recorded under 194J(a), which takes 2% and payment code 1026,
      and needs no field of its own;
    * the 1961 Act's s. 194J(1) charges 2% on fees for technical services and on a film royalty, and its last proviso reads 2% for 10%
      for a payee engaged only in operating a call centre; Protean's 26Q file format reports the three under the one 2% code, 4JA,
      "from FY 2020-21 onwards". FY 2025-26's sentence said until 24-12-2026 that 194J(a) was technical services alone, put every
      royalty in 194J(b) at 10% and called the proviso "not modelled", so a CA who followed it withheld 10% where the Act says 2%;
    * the bare section's sentence names the three cases in both years, each citing its own Act;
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

_SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs/compliance/sources"
_ACT = _SOURCES / "income-tax/income-tax-act-2025.txt"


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


def test_the_1961_act_and_the_statement_format_put_the_three_cases_at_2_percent():
    act = " ".join(" ".join(p.read_text(encoding="utf-8", errors="ignore").split())
                   for p in sorted((_SOURCES / "income-tax").glob("ita-1961-pages-*.txt")))
    assert ("deduct an amount equal to two per cent of such sum in case of fees for technical services (not being a professional "
            "services), or royalty where such royalty is in the nature of consideration for sale, distribution or exhibition of "
            "cinematographic films and ten per cent of such sum in other cases") in act
    assert ('Provided also that the provisions of this section shall have effect, as if for the words "ten per cent", the words '
            '"two per cent" had been substituted in the case of a payee, engaged only in the business of operation of call '
            'centre.') in act
    fmt = re.sub(r"\s+", " ", (_SOURCES / "protean/file_format_26q_regular_q1_to_q4_version_7.8_27052025_201011.xls.txt").read_text(
        encoding="utf-8", errors="ignore"))
    assert ("194J(a) - Fees for Technical Services(not being professional services), royalty for sale, distribution or exhibition of "
            "cinematographic films and call centre (@2%) - Applicable from FY 2020-21 onwards | 4JA") in fmt
    assert "194J(b) - Fee for professional service or royalty etc. (@10%) - Applicable from FY 2020-21 onwards | 4JB" in fmt


def test_the_supplier_is_recorded_under_194j_a_at_2_percent_in_both_years():
    assert CALL_CENTRE_IN_194J_A_FROM_FY == "2020-21"
    assert call_centre_is_in_the_2_percent_limb("2026-27") and call_centre_is_in_the_2_percent_limb("2025-26")
    assert not call_centre_is_in_the_2_percent_limb("2019-20")
    for fy in ("2025-26", "2026-27"):
        r = TDSComputer().resolve_tds("194J(A)", 1_00_000_00, fy=fy)
        assert r.applies and r.rate_bps == 200 and r.tds_paise == 2_000_00, fy
    assert vocabulary.payment_code_for("194J(A)")[0] == "1026"


def test_the_bare_section_names_the_three_cases_in_both_years_each_under_its_own_act():
    new, old = rate_gap_for("194J", "2026-27"), rate_gap_for("194J", "2025-26")
    assert "a call-centre operator, 2%" in new and "Sl. No. 6(iii)" in new and "not modelled" not in new
    assert "technical services, film royalty or a call-centre operator, 2%" in old
    assert "professional fees, other royalty or a s.28(va) sum, 10%" in old
    assert "(its sub-section (1) and last proviso)" in old and "Sl. No. 6(iii)" not in old and "not modelled" not in old
    # the figures did not move
    a, b = tds_rates_for("2026-27").sections["194J"], tds_rates_for("2025-26").sections["194J"]
    assert (a.individual_rate_bps, a.company_rate_bps, a.single_threshold_paise) == (
        b.individual_rate_bps, b.company_rate_bps, b.single_threshold_paise)


def test_the_assistant_is_told_the_same_by_year():
    new, old = sb.two_limb_block("2026-27"), sb.two_limb_block("2025-26")
    for block in (new, old):
        assert "record such a supplier under 194J(a)" in block and "does not model" not in block
        assert "A royalty for the sale, distribution or exhibition of cinematographic films and a payee engaged only in" in block
        assert "194J(b) professional fees, a royalty other than a film's or a s.28(va) sum: 10%" in block
    assert "(Income-tax Act 2025 s. 393(1) Table Sl. No. 6(iii))" in new
    assert "(Income-tax Act 1961 s. 194J(1) and its last proviso)" in old
