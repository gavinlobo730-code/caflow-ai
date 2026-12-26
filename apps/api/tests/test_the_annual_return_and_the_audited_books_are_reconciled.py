"""GSTR-9C (GST-25, part 4): the audited-books reconciliation statement.

`domain/gst/gstr9c.py` does not derive Tables 5, 7, 12A-12C, 14 or 16 from
anything — it reads what a CA records and computes only a plain sum or a
plain subtraction of already-known numbers, reading the "declared" side of
every comparison from the already-built GSTR-9.
"""
from __future__ import annotations

from domain.gst import gstr9c as g9c


def _recon(**over) -> g9c.Reconciliation:
    base = dict(
        financial_year="2025-26", act_name="Companies Act, 2013",
        turnover_per_audited_fs_paise=None, unbilled_revenue_begin_paise=None,
        unadjusted_advances_end_paise=None, deemed_supply_paise=None,
        credit_notes_issued_post_fy_paise=None, trade_discount_not_permissible_paise=None,
        unbilled_revenue_end_paise=None, unadjusted_advances_begin_paise=None,
        credit_notes_in_fs_not_permissible_paise=None, sez_dta_adjustment_paise=None,
        composition_period_turnover_paise=None, section_15_adjustment_paise=None,
        forex_adjustment_paise=None, other_turnover_adjustment_paise=None,
        turnover_after_adjustments_paise=None, turnover_reasons=[],
        exempt_nil_nongst_turnover_paise=None, zero_rated_no_tax_turnover_paise=None,
        reverse_charge_turnover_paise=None, ecommerce_9_5_turnover_paise=None,
        taxable_turnover_after_adjustments_paise=None, taxable_turnover_reasons=[],
        itc_per_audited_fs_paise=None, itc_booked_earlier_fy_claimed_this_fy_paise=None,
        itc_booked_this_fy_claimed_later_fy_paise=None, itc_reasons=[],
        unreconciled_itc_tax_igst_paise=None, unreconciled_itc_tax_cgst_paise=None,
        unreconciled_itc_tax_sgst_paise=None, unreconciled_itc_tax_cess_paise=None,
        unreconciled_itc_interest_paise=None, unreconciled_itc_penalty_paise=None,
        itc_reasons_16=[],
    )
    base.update(over)
    return g9c.Reconciliation(**base)


def _line(table_ref: str, **over) -> g9c.RateWiseLine:
    base = dict(table_ref=table_ref, rate_description="5%", taxable_value_paise=0,
               igst_paise=0, cgst_paise=0, sgst_paise=0, cess_paise=0)
    base.update(over)
    return g9c.RateWiseLine(**base)


def _gstr9_row(code: str, txval=0, igst=0, cgst=0, sgst=0, cess=0) -> dict:
    return {"code": code, "txval_paise": txval, "igst_paise": igst,
           "cgst_paise": cgst, "sgst_paise": sgst, "cess_paise": cess}


def _compute(**over):
    kwargs = dict(financial_year="2025-26", gstin="27AAAAA0000A1Z5",
                 reconciliation=_recon(), rate_wise_lines=[], expense_lines=[],
                 gstr9_tables={})
    kwargs.update(over)
    return g9c.compute_gstr9c(**kwargs)


def test_the_module_is_verified_now_that_the_forms_signs_are_read():
    """It stayed False while the signs of Table 5 and 7 were in no stored text. FORM GSTR-9C is stored and prints them
    (POST-A-732, 24-12-2026): test_the_signs_of_table_5_are_the_ones_the_stored_form_prints below."""
    assert g9c.VERIFIED is True


def test_threshold_table_is_reference_only_and_never_decides():
    assert len(g9c.THRESHOLD_TABLE) == 3
    assert g9c.THRESHOLD_TABLE[-1]["gstr9c_required"] is True
    assert g9c.THRESHOLD_TABLE[0]["gstr9c_required"] is False


def test_self_certification_from_fy_is_named_and_flagged_unverified():
    assert g9c.SELF_CERTIFICATION_FROM_FY == "2020-21"


# ── Table 5 ───────────────────────────────────────────────────────────────

def test_table5_declared_turnover_reads_gstr9s_own_5n():
    stmt = _compute(gstr9_tables={"5": [_gstr9_row("5N", txval=50_00_000)]})
    assert stmt.table5.declared_turnover_paise == 50_00_000


def test_table5_unreconciled_is_none_when_5p_is_not_recorded():
    stmt = _compute(reconciliation=_recon(turnover_after_adjustments_paise=None),
                    gstr9_tables={"5": [_gstr9_row("5N", txval=50_00_000)]})
    assert stmt.table5.unreconciled_paise is None
    assert g9c.GAP_5P_NOT_RECORDED in stmt.gaps


def test_table5_unreconciled_is_a_plain_subtraction_once_5p_is_recorded():
    stmt = _compute(reconciliation=_recon(turnover_after_adjustments_paise=55_00_000),
                    gstr9_tables={"5": [_gstr9_row("5N", txval=50_00_000)]})
    # The form prints 5R as "(Q - P)": the return less the books. It was P - Q until 24-12-2026 (POST-A-732).
    assert stmt.table5.unreconciled_paise == 50_00_000 - 55_00_000
    assert g9c.GAP_5P_NOT_RECORDED not in stmt.gaps


def test_table5_adjustments_total_sums_5b_through_5o_when_all_present():
    stmt = _compute(reconciliation=_recon(
        unbilled_revenue_begin_paise=1_000, unadjusted_advances_end_paise=2_000,
        deemed_supply_paise=0, credit_notes_issued_post_fy_paise=0,
        trade_discount_not_permissible_paise=0, unbilled_revenue_end_paise=0,
        unadjusted_advances_begin_paise=0, credit_notes_in_fs_not_permissible_paise=0,
        sez_dta_adjustment_paise=0, composition_period_turnover_paise=0,
        section_15_adjustment_paise=0, forex_adjustment_paise=0,
        other_turnover_adjustment_paise=0,
    ))
    assert stmt.table5.adjustments_total_paise == 3_000


def test_table5_adjustments_total_sums_only_the_lines_recorded_so_far():
    # With no turnover in the audited accounts (5A) there is nothing to add it to, so 5P has no figure whatever this shows.
    stmt = _compute(reconciliation=_recon(unbilled_revenue_begin_paise=1_000))
    assert stmt.table5.adjustments_total_paise == 1_000 and stmt.table5.turnover_after_adjustments_paise is None


def test_table5_adjustments_total_takes_each_line_with_the_sign_the_form_prints():
    stmt = _compute(reconciliation=_recon(unbilled_revenue_begin_paise=1_000, credit_notes_issued_post_fy_paise=300,
                                          unbilled_revenue_end_paise=200, forex_adjustment_paise=-50))
    assert stmt.table5.adjustments_total_paise == 1_000 - 300 - 200 - 50


def test_table5_adjustments_total_is_none_when_nothing_at_all_is_recorded():
    stmt = _compute(reconciliation=_recon())
    assert stmt.table5.adjustments_total_paise is None


def test_5p_is_worked_out_by_the_forms_signs_and_the_blank_rows_are_named():
    """POST-A-853: 5P was typed although the form prints the sign of every row it adds up."""
    stmt = _compute(reconciliation=_recon(turnover_per_audited_fs_paise=1_00_000, unbilled_revenue_begin_paise=1_000, credit_notes_issued_post_fy_paise=300,
                                          unbilled_revenue_end_paise=200, forex_adjustment_paise=-50),
                    gstr9_tables={"5": [_gstr9_row("5N", txval=1_00_000)]})
    assert stmt.table5.turnover_after_adjustments_paise == stmt.table5.worked_paise == 1_00_450
    assert stmt.table5.unreconciled_paise == 1_00_000 - 1_00_450
    said = next(g for g in stmt.gaps if g.startswith("5P is worked out"))
    assert "5C, 5D, 5F, 5I, 5J, 5K, 5L, 5M, 5O are blank" in said and "any adjustment go in 5O" in said
    assert "option to not fill this table" in _stored_form(), "the form lets a row be left out"


def test_a_5p_the_ca_typed_stands_and_a_difference_from_the_working_is_said():
    stmt = _compute(reconciliation=_recon(turnover_per_audited_fs_paise=50_00_000, turnover_after_adjustments_paise=55_00_000))
    assert stmt.table5.turnover_after_adjustments_paise == 55_00_000 and stmt.table5.worked_paise == 50_00_000
    assert any("5P is entered as ₹55,000.00" in g and "₹50,000.00" in g for g in stmt.gaps)
    same = _compute(reconciliation=_recon(turnover_per_audited_fs_paise=50_00_000, turnover_after_adjustments_paise=50_00_000))
    assert not any(g.startswith("5P is") for g in same.gaps)


# ── Table 7 ───────────────────────────────────────────────────────────────

def test_table7_declared_is_gstr9s_own_4n_less_4g():
    """The form's instruction for 7F: "(4N – 4G) + (10-11)". It read 4N alone until 24-12-2026 (POST-A-732)."""
    stmt = _compute(gstr9_tables={"4": [_gstr9_row("4N", txval=40_00_000)]})
    assert stmt.table7.declared_taxable_turnover_paise == 40_00_000
    stmt = _compute(gstr9_tables={"4": [_gstr9_row("4N", txval=40_00_000), _gstr9_row("4G", txval=3_00_000)]})
    assert stmt.table7.declared_taxable_turnover_paise == 37_00_000
    assert g9c.GAP_DECLARED_TURNOVER_BINDING in stmt.gaps and "Table 10 added and Table 11 taken off" in g9c.GAP_DECLARED_TURNOVER_BINDING


def test_table7_unreconciled_is_none_without_7e():
    stmt = _compute()
    assert stmt.table7.unreconciled_paise is None
    assert g9c.GAP_7E_NOT_RECORDED in stmt.gaps


def test_table7_unreconciled_is_a_plain_subtraction_once_7e_is_recorded():
    stmt = _compute(reconciliation=_recon(taxable_turnover_after_adjustments_paise=42_00_000),
                    gstr9_tables={"4": [_gstr9_row("4N", txval=40_00_000)]})
    # The form prints 7G as "(F-E)". It was E - F until 24-12-2026 (POST-A-732).
    assert stmt.table7.unreconciled_paise == 40_00_000 - 42_00_000


# ── Table 9 ───────────────────────────────────────────────────────────────

def test_table9_sums_only_its_own_table_ref():
    lines = [_line("9", taxable_value_paise=10_00_000, cgst_paise=25_000, sgst_paise=25_000),
            _line("11", taxable_value_paise=999)]
    stmt = _compute(rate_wise_lines=lines)
    assert stmt.table9.total_payable_paise["taxable_value_paise"] == 10_00_000
    assert stmt.table9.total_payable_paise["cgst_paise"] == 25_000
    assert len(stmt.table9.lines) == 1


def test_table9q_reads_the_tax_payable_as_the_forms_instruction_says_not_the_cash():
    """GSTR-9C instruction for 9Q: "The amount payable as declared in Table 9
    of the Annual Return (GSTR9) shall be declared here." Reading the cash row
    left out tax paid through credit."""
    stmt = _compute(gstr9_tables={"9": [
        _gstr9_row("9a", txval=1_00_000), _gstr9_row("9b", txval=40_000),
        _gstr9_row("9c", txval=60_000), _gstr9_row("9d", txval=60_000),
    ]})
    assert stmt.table9.declared_tax_paid_paise == 1_00_000
    assert stmt.table9.declared["9a"] == 1_00_000
    assert g9c.GAP_DECLARED_PAID_BINDING in stmt.gaps


# ── Table 11 ──────────────────────────────────────────────────────────────

def test_table11_sums_only_its_own_table_ref():
    lines = [_line("11", igst_paise=5_000), _line("9", igst_paise=999),
            _line("partv", igst_paise=999)]
    stmt = _compute(rate_wise_lines=lines)
    assert stmt.table11.total_paise["igst_paise"] == 5_000
    assert len(stmt.table11.lines) == 1


# ── Part V ────────────────────────────────────────────────────────────────

def test_part_v_sums_only_its_own_table_ref():
    lines = [_line("partv", cess_paise=100), _line("9", cess_paise=999)]
    stmt = _compute(rate_wise_lines=lines)
    assert stmt.part_v.total_paise["cess_paise"] == 100
    assert len(stmt.part_v.lines) == 1


# ── Table 12 ──────────────────────────────────────────────────────────────

def test_table12d_needs_all_three_legs_together():
    stmt = _compute(reconciliation=_recon(itc_per_audited_fs_paise=10_00_000,
                                          itc_booked_earlier_fy_claimed_this_fy_paise=1_00_000))
    assert stmt.table12.audited_adjusted_paise is None


def test_table12d_is_a_plus_b_minus_c_once_all_three_are_recorded():
    stmt = _compute(reconciliation=_recon(
        itc_per_audited_fs_paise=10_00_000,
        itc_booked_earlier_fy_claimed_this_fy_paise=1_00_000,
        itc_booked_this_fy_claimed_later_fy_paise=50_000,
    ))
    assert stmt.table12.audited_adjusted_paise == 10_50_000


def test_table12e_reads_gstr9s_7j_as_the_forms_instruction_says_and_serves_6o_beside_it():
    """GSTR-9C instructions: "Net ITC available for utilization as declared in
    Table 7J of Annual Return (GSTR9) shall be declared here". 7J carries its
    figure in the tax heads (the builder leaves its taxable value at zero), so
    both rows are read by head; the comparison used to read 7J's taxable value
    and was always nil on a real return."""
    stmt = _compute(gstr9_tables={
        "6": [_gstr9_row("6O", igst=1_000, cgst=2_000, sgst=2_000, cess=0)],
        "7": [_gstr9_row("7J", txval=0, igst=900, cgst=1_500, sgst=1_500, cess=99)],
    })
    assert stmt.table12.itc_claim_paise == 3_999
    assert stmt.table12.itc_claim_alternate_paise == 5_000
    assert g9c.GAP_ITC_CLAIM_BINDING in stmt.gaps


def test_table12f_is_none_until_12d_is_known():
    stmt = _compute(reconciliation=_recon(itc_per_audited_fs_paise=10_00_000))
    assert stmt.table12.unreconciled_paise is None


def test_table12f_is_a_plain_subtraction_once_12d_is_known():
    stmt = _compute(
        reconciliation=_recon(itc_per_audited_fs_paise=10_00_000,
                              itc_booked_earlier_fy_claimed_this_fy_paise=0,
                              itc_booked_this_fy_claimed_later_fy_paise=0),
        gstr9_tables={"7": [_gstr9_row("7J", igst=9_00_000)]},
    )
    assert stmt.table12.audited_adjusted_paise == 10_00_000
    assert stmt.table12.unreconciled_paise == 1_00_000


# ── Table 14 ──────────────────────────────────────────────────────────────

def test_table14_sums_only_what_was_typed():
    lines = [g9c.ExpenseLine(expense_head="Purchases", value_paise=1_00_000,
                             total_itc_paise=18_000, eligible_itc_availed_paise=18_000),
            g9c.ExpenseLine(expense_head="Freight", value_paise=10_000,
                            total_itc_paise=1_800, eligible_itc_availed_paise=1_500)]
    stmt = _compute(expense_lines=lines,
                    gstr9_tables={"7": [_gstr9_row("7J", igst=19_500)]})
    assert stmt.table14.total_value_paise == 1_10_000
    assert stmt.table14.total_eligible_itc_availed_paise == 19_500
    assert stmt.table14.unreconciled_paise == 0
    assert g9c.GAP_TABLE_14_NOT_BUILT in stmt.gaps


def test_table14_with_no_lines_answers_zero_rather_than_raising():
    stmt = _compute()
    assert stmt.table14.total_value_paise == 0
    assert stmt.table14.total_eligible_itc_availed_paise == 0


# ── Table 16 ──────────────────────────────────────────────────────────────

def test_table16_is_a_pure_passthrough_no_derivation():
    stmt = _compute(reconciliation=_recon(unreconciled_itc_tax_igst_paise=1_000,
                                          unreconciled_itc_interest_paise=50))
    assert stmt.table16.tax_igst_paise == 1_000
    assert stmt.table16.interest_paise == 50
    assert stmt.table16.tax_cgst_paise is None


# ── gaps ──────────────────────────────────────────────────────────────────

def test_multi_gstin_names_the_apportionment_gap_only_when_asked():
    assert g9c.GAP_MULTI_GSTIN_APPORTIONMENT not in _compute(multi_gstin_client=False).gaps
    assert g9c.GAP_MULTI_GSTIN_APPORTIONMENT in _compute(multi_gstin_client=True).gaps


def test_ecommerce_row_gap_names_itself_only_for_the_later_years():
    assert g9c.GAP_ECOMMERCE_ROW not in _compute(is_ecommerce_year=False).gaps
    assert g9c.GAP_ECOMMERCE_ROW in _compute(is_ecommerce_year=True).gaps


def test_7e_is_7a_less_the_rows_and_7d1_only_from_2024_25():
    recon = _recon(turnover_per_audited_fs_paise=1_00_000, exempt_nil_nongst_turnover_paise=10_000, zero_rated_no_tax_turnover_paise=5_000,
                   reverse_charge_turnover_paise=1_000, ecommerce_9_5_turnover_paise=400)
    assert _compute(reconciliation=recon, is_ecommerce_year=True).table7.taxable_turnover_after_adjustments_paise == 83_600
    before = _compute(financial_year="2023-24", reconciliation=recon)
    assert before.table7.taxable_turnover_after_adjustments_paise == 84_000, "the row is not on that year's form"
    # 7A is 5P, so a 5P the CA typed carries through.
    typed = _compute(reconciliation=_recon(turnover_after_adjustments_paise=70_000, exempt_nil_nongst_turnover_paise=10_000))
    assert typed.table7.taxable_turnover_after_adjustments_paise == 60_000
    assert any(g == "7E is worked out from the rows entered. 7C, 7D are blank and add nothing." for g in typed.gaps)


def test_5q_7f_and_9q_carry_the_next_years_tables():
    """"may be derived from Sr. No. 5N, 10 and 11", "(4N – 4G) + (10-11)", and 9Q's "any differential tax paid on Table 10 or 11"."""
    tables = {"4": [_gstr9_row("4N", txval=900), _gstr9_row("4G", txval=100)], "5": [_gstr9_row("5N", txval=1000)],
              "10": [_gstr9_row("10", txval=70), _gstr9_row("11", txval=20)], "14": [_gstr9_row("14 (paid)", igst=9)],
              "9": [_gstr9_row("9a", txval=500)]}
    stmt = _compute(gstr9_tables=tables)
    assert stmt.table5.declared_turnover_paise == 1050 and stmt.table7.declared_taxable_turnover_paise == 850
    assert stmt.table9.declared_tax_paid_paise == 509
    tables["10"][0]["note"] = "Short by whatever these declare: not filed yet, or not recorded here: 102026."
    assert any(g.startswith(g9c.GAP_NEXT_YEAR_NOT_COMPLETE) and "102026" in g for g in _compute(gstr9_tables=tables).gaps)


def test_the_two_bindings_are_always_named():
    stmt = _compute()
    assert g9c.GAP_ITC_CLAIM_BINDING in stmt.gaps
    assert g9c.GAP_DECLARED_PAID_BINDING in stmt.gaps


def test_an_empty_statement_answers_zero_rather_than_raising():
    stmt = _compute()
    assert stmt.table9.total_payable_paise["taxable_value_paise"] == 0
    assert stmt.table11.total_paise["igst_paise"] == 0
    assert stmt.part_v.total_paise["cess_paise"] == 0
    assert stmt.table5.declared_turnover_paise == 0


# ── POST-A-732 (24-12-2026): the rows held to the stored FORM GSTR-9C ───────────────────────────────────────────────

def _stored_form() -> str:
    import pathlib
    path = (pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"
            / "FORM-GSTR-9C-cbic-forms-page-copy.txt")
    return " ".join(path.read_text(encoding="utf-8").split())


def test_the_signs_of_table_5_are_the_ones_the_stored_form_prints():
    import re
    form = _stored_form()
    table = form[form.index("Turnover (includingexports) as per audited"):form.index("P Annual turnover after adjustments as")]
    printed = re.findall(r"\((\+/-|\+|-)[^()]*\)", table)     # "(+/-" and its ")" sit on two lines of the stored copy
    assert printed == ["+", "+", "+", "-", "+", "-", "-", "-", "+", "-", "-", "+/-", "+/-", "+/-"], "5B to 5O, 5G included"
    by_row = dict(zip(("5" + c for c in "BCDEFGHIJKLMNO"), printed, strict=True))
    for _name, code, sign in g9c.TABLE5_SIGNS:
        assert by_row[code] in (("+", "+/-") if sign > 0 else ("-",)), code
    assert [code for _n, code, _s in g9c.TABLE5_SIGNS] == ["5" + c for c in "BCDEFHIJKLMNO"], "5G is FY 2017-18's alone"
    for said in ("5B, 5C, 5D, 5F and 5J", "less 5E, 5G, 5H, 5I, 5K and 5L", "5M, 5N and 5O taken by the sign entered"):
        assert said in g9c.GAP_5P_NOT_RECORDED
    assert "not confirmed" not in g9c.GAP_5P_NOT_RECORDED and ".py" not in g9c.GAP_5P_NOT_RECORDED


def test_the_directions_and_bindings_are_the_stored_forms():
    form = _stored_form()
    assert "R Un-Reconciled turnover (Q - P)" in form
    assert "G Unreconciled taxable turnover (F-E)" in form
    assert "(A-BC-D)" in form or "(A-B-C-D)" in form
    assert "Taxable turnover as declared in Table (4N – 4G) + (10-11) of the Annual Return (GSTR9)" in form
    assert "may be derived from Sr. No. 5N, 10 and 11 of Annual Return (GSTR 9)" in form
    assert "14R Total ITC declared in Table 14A to 14Q above" in form
    assert "7A less 7B, 7C and 7D" in g9c.GAP_7E_NOT_RECORDED and "26 expense" not in g9c.GAP_TABLE_14_NOT_BUILT


def test_the_12e_instruction_and_the_integrated_tax_fee_are_stored_words():
    import pathlib
    form = _stored_form()
    assert "Net ITC available for utilization as declared in Table 7J of Annual Return (GSTR9) shall be declared here." in form
    assert "Net ITC available for utilization as declared in Table 7J of Annual Return (GSTR9)" in g9c.GAP_ITC_CLAIM_BINDING
    assert "18-05-2021" not in g9c.GAP_ITC_CLAIM_BINDING, "that consolidation is not a stored text"
    igst = " ".join((pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-acts"
                     / "igst-act-2017-as-on-2026-09-01.txt").read_text(encoding="utf-8").split())
    assert "(viii) returns, other than late fee;" in igst
    assert '"other than late fee" (section 20(viii))' in g9c.GAP_TABLE17_IGST_NOT_WORKED_OUT
    assert "does not hold" not in g9c.GAP_TABLE17_IGST_NOT_WORKED_OUT
