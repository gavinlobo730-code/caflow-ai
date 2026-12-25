"""CMP-08: a composition dealer's quarterly statement (GST-25, part 1).

domain/gst/composition.py computes the four lines the offline utility's own
VBA names (docs/compliance/sources/gst-offline-utilities/gstr4-annual/
CMP08Mod.bas.txt): outward supplies, inward RCM supplies, tax paid, interest
paid. The central half of each rate is Rule 7's and the State half is not held (VERIFIED is False), and that
is asserted here rather than merely stated — a later, confirmed edit that
forgets to flip it would otherwise ship as "verified" silently.
"""
from __future__ import annotations

from domain.gst import composition as cmp


def test_the_state_half_is_read_for_maharashtra_alone_and_every_other_state_says_it_is_not():
    """POST-A-882. Rule 7 of the Maharashtra GST Rules, as on 31-07-2026: the same four rates as the central rule."""
    from pathlib import Path
    p = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "state-gst" / "maharashtra-gst-rules-2017-as-on-2026-07-31.txt"
    text = " ".join(p.read_text(encoding="utf-8").split())
    rule7 = text[text.index("7. Rate of tax of the composition levy.- The category of registered"):][:6000]
    assert "half per cent. of the" in rule7 and "two and a half per cent" in rule7 and "three per cent" in rule7
    assert cmp.rates_read("27AAPFU0939F1ZV") and "Maharashtra GST Rules 2017" in cmp.rate_note("27AAPFU0939F1ZV")
    for gstin in ("29AAPFU0939F1ZR", "", None):
        assert not cmp.rates_read(gstin) and cmp.rate_note(gstin) == cmp.RATE_NOTE
    assert "Maharashtra's are held and give it" in cmp.RATE_NOTE_ANY_STATE


def _rules_text() -> str:
    from pathlib import Path
    p = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications" / \
        "cgst-rules-consolidated-to-2022-12-26-part-1.txt"
    return " ".join(p.read_text(encoding="utf-8").split())


def test_the_central_half_of_each_rate_is_rule_7s_own_row():
    """Rule 7 as substituted by Notification 50/2020-CT, read 17-12-2026 (POST-A-732). Each combined rate is twice the row's
    central rate; the State half is taken at the same rate and RATE_NOTE says that is not read."""
    text = _rules_text()
    rule7 = text[text.index("Rule 7. Rate of tax of the composition levy. -"):][:1600]
    # The table's columns are interleaved when its text is flattened, so each row is held by its own phrases in order.
    assert "Manufacturers, other than manufacturers of such half per cent. of the turnover in the State" in rule7
    assert "Suppliers making supplies referred to in clause two and a half per cent. of the turnover in" in rule7
    assert "half per cent. of the turnover of taxable Sub-sections (1) and Any other supplier eligible for composition levy" in rule7
    assert "Sub-section (2A) of three per cent. of the" in rule7
    assert cmp.COMPOSITION_RATE_BPS == {cmp.MANUFACTURER: 2 * 50, cmp.OTHER_SUPPLIER: 2 * 50, cmp.MANUFACTURER_TRADER: 2 * 50,
                                        cmp.RESTAURANT: 2 * 250, cmp.OTHER_SERVICES: 2 * 300}
    assert cmp.CENTRAL_HALF_READ is True
    assert "State half" in cmp.RATE_NOTE and "not held" in cmp.RATE_NOTE


def test_a_traders_base_is_named_because_one_category_holds_two_rows():
    """Rule 7 charges a manufacturer on its whole turnover and any other supplier on its taxable supplies only; the one
    category charges both on the whole turnover, so every statement for it says so."""
    st = cmp.compute_cmp08(financial_year="2026-27", quarter="Q1", category=cmp.MANUFACTURER_TRADER,
                           outward_taxable_paise=10_00_000_00)
    assert cmp.TRADER_BASE_GAP in st.gaps
    other = cmp.compute_cmp08(financial_year="2026-27", quarter="Q1", category=cmp.RESTAURANT,
                              outward_taxable_paise=10_00_000_00)
    assert cmp.TRADER_BASE_GAP not in other.gaps


def test_every_category_has_a_rate_and_every_rate_a_category():
    assert set(cmp.COMPOSITION_RATE_BPS) == set(cmp.COMPOSITION_CATEGORIES)


def test_manufacturer_trader_is_one_percent():
    rate, gap = cmp.rate_bps_for(cmp.MANUFACTURER_TRADER)
    assert rate == 100
    assert gap is None


def test_restaurant_is_five_percent():
    rate, gap = cmp.rate_bps_for(cmp.RESTAURANT)
    assert rate == 500


def test_other_services_is_six_percent():
    rate, gap = cmp.rate_bps_for(cmp.OTHER_SERVICES)
    assert rate == 600


def test_an_unrecorded_category_is_refused_not_defaulted():
    rate, gap = cmp.rate_bps_for(None)
    assert rate is None
    assert "no composition category is recorded" in gap.lower()


def test_an_unrecognised_category_is_refused():
    rate, gap = cmp.rate_bps_for("wholesaler")
    assert rate is None
    assert "wholesaler" in gap


# ── compute_cmp08 ────────────────────────────────────────────────────────────

def test_outward_tax_splits_half_cgst_half_sgst_never_igst():
    # A composition dealer's outward supply is intra-State by construction
    # (s.10(2)(c) bars inter-State outward supply outright).
    stmt = cmp.compute_cmp08(
        financial_year="2026-27", quarter="Q2",
        category=cmp.MANUFACTURER_TRADER,
        outward_taxable_paise=10_00_000_00,  # ₹10,00,000 turnover, 1%% = ₹10,000
    )
    assert stmt.outward_supplies.igst_paise == 0
    assert stmt.outward_supplies.cgst_paise == 5_000_00
    assert stmt.outward_supplies.sgst_paise == 5_000_00
    assert stmt.outward_supplies.tax_paise == 10_000_00


def test_the_odd_paisa_lands_on_sgst_not_lost():
    # ₹1,00,001 at 1% is ₹1,000.01 -> 1000 paise*100 + 1 = 100001 paise total
    # tax. compute_line_gst floors the whole tax then gives SGST the remainder.
    stmt = cmp.compute_cmp08(
        financial_year="2026-27", quarter="Q1",
        category=cmp.MANUFACTURER_TRADER,
        outward_taxable_paise=1_00_00_100,  # ₹1,00,001.00 in paise
    )
    total = stmt.outward_supplies.cgst_paise + stmt.outward_supplies.sgst_paise
    assert total == stmt.outward_supplies.tax_paise
    assert stmt.outward_supplies.sgst_paise >= stmt.outward_supplies.cgst_paise


def test_turnover_is_the_whole_figure_including_exempt():
    # Row 1's own label is "Outward supplies (including exempt supplies)" —
    # the caller passes the WHOLE turnover, this module does not net anything
    # out of it.
    stmt = cmp.compute_cmp08(
        financial_year="2026-27", quarter="Q3",
        category=cmp.RESTAURANT,
        outward_taxable_paise=20_00_000_00,
    )
    assert stmt.outward_supplies.taxable_value_paise == 20_00_000_00


def test_row_3_is_rows_1_plus_2_by_construction():
    stmt = cmp.compute_cmp08(
        financial_year="2026-27", quarter="Q4",
        category=cmp.OTHER_SERVICES,
        outward_taxable_paise=5_00_000_00,
        inward_rcm_taxable_paise=1_00_000_00,
        inward_rcm_igst_paise=18_000_00,
    )
    expected_taxable = (stmt.outward_supplies.taxable_value_paise
                        + stmt.inward_rcm_supplies.taxable_value_paise)
    assert stmt.tax_paid.taxable_value_paise == expected_taxable
    assert stmt.tax_paid.tax_paise == (stmt.outward_supplies.tax_paise
                                       + stmt.inward_rcm_supplies.tax_paise)
    assert stmt.tax_paid.igst_paise == stmt.inward_rcm_supplies.igst_paise
    assert stmt.tax_paid.cgst_paise == stmt.outward_supplies.cgst_paise
    assert stmt.tax_paid.sgst_paise == stmt.outward_supplies.sgst_paise


def test_inward_rcm_figures_are_the_callers_own_never_recomputed():
    # The domain module has no database handle to tell an inter-State RCM
    # bill from an intra-State one, so it takes the split as given.
    stmt = cmp.compute_cmp08(
        financial_year="2026-27", quarter="Q1",
        category=cmp.MANUFACTURER_TRADER,
        outward_taxable_paise=0,
        inward_rcm_taxable_paise=50_000_00,
        inward_rcm_igst_paise=9_000_00,
        inward_rcm_cgst_paise=0,
        inward_rcm_sgst_paise=0,
        inward_rcm_cess_paise=0,
    )
    assert stmt.inward_rcm_supplies.igst_paise == 9_000_00
    assert stmt.inward_rcm_supplies.cgst_paise == 0


def test_a_missing_category_still_produces_a_statement_with_a_named_gap():
    # Refusing the whole statement over an unrecorded category would block a
    # CA from seeing anything at all; the module answers what it can (a nil
    # rate applied to the turnover) and names precisely what is missing.
    stmt = cmp.compute_cmp08(
        financial_year="2026-27", quarter="Q2",
        category=None,
        outward_taxable_paise=10_00_000_00,
    )
    assert stmt.rate_bps is None
    assert stmt.outward_supplies.tax_paise == 0
    assert len(stmt.gaps) == 1
    assert "composition category" in stmt.gaps[0].lower()


def test_interest_is_never_guessed_it_is_the_callers_figure():
    stmt = cmp.compute_cmp08(
        financial_year="2026-27", quarter="Q1",
        category=cmp.MANUFACTURER_TRADER,
        outward_taxable_paise=1_00_000_00,
        interest_paise=250_00,
    )
    assert stmt.interest_paise == 250_00
    # and the default is zero, not a computed figure:
    stmt2 = cmp.compute_cmp08(
        financial_year="2026-27", quarter="Q1",
        category=cmp.MANUFACTURER_TRADER,
        outward_taxable_paise=1_00_000_00,
    )
    assert stmt2.interest_paise == 0


def test_the_s10_2a_turnover_limit_is_named_not_enforced():
    # This module computes what the statement SAYS, not whether the dealer is
    # still eligible to file one at all — enforcing it here would silently
    # change a figure rather than raise a separate warning a caller can act on.
    stmt = cmp.compute_cmp08(
        financial_year="2026-27", quarter="Q3",
        category=cmp.OTHER_SERVICES,
        outward_taxable_paise=cmp.S10_2A_TURNOVER_LIMIT_PAISE + 1_00_000_00,
    )
    assert stmt.rate_bps == 600
    assert stmt.outward_supplies.taxable_value_paise > cmp.S10_2A_TURNOVER_LIMIT_PAISE


def test_cmpline_add_sums_every_head():
    a = cmp.CmpLine(100, 1, 2, 3, 4)
    b = cmp.CmpLine(200, 10, 20, 30, 40)
    c = a.add(b)
    assert c.taxable_value_paise == 300
    assert c.igst_paise == 11
    assert c.cgst_paise == 22
    assert c.sgst_paise == 33
    assert c.cess_paise == 44


# ── a manufacturer and any other supplier are two categories (POST-A-742, migration 846) ──

def test_row_1_and_row_3_are_two_categories_and_the_old_single_one_is_read_but_not_offered():
    """Rule 7 row 1 (a manufacturer, "half per cent. of the turnover in the State") and row 3 (any other supplier, "half per
    cent. of the turnover of taxable supplies") are one rate on two bases. The old single value is still read, so a row holding
    it is not refused, and is no longer offered."""
    rule7 = _rules_text()[_rules_text().index("Rule 7. Rate of tax of the composition levy. -"):][:1600]
    assert "half per cent. of the turnover of taxable" in rule7 and "Any other supplier eligible for composition levy" in rule7
    assert cmp.OFFERED_CATEGORIES == (cmp.MANUFACTURER, cmp.OTHER_SUPPLIER, cmp.RESTAURANT, cmp.OTHER_SERVICES)
    assert cmp.MANUFACTURER_TRADER in cmp.COMPOSITION_CATEGORIES and cmp.MANUFACTURER_TRADER not in cmp.OFFERED_CATEGORIES
    assert cmp.TAXABLE_SUPPLIES_ONLY == {cmp.OTHER_SUPPLIER}
    assert set(cmp.CATEGORY_LABELS) == set(cmp.COMPOSITION_CATEGORIES)


def test_any_other_supplier_pays_nothing_on_its_exempt_supplies_and_row_1_still_carries_them():
    st = cmp.compute_cmp08(financial_year="2026-27", quarter="Q1", category=cmp.OTHER_SUPPLIER,
                           outward_taxable_paise=10_00_000_00, outward_exempt_paise=4_00_000_00)
    assert st.outward_supplies.taxable_value_paise == 10_00_000_00     # "including exempt supplies"
    assert st.outward_supplies.cgst_paise == 3_000_00                   # half per cent of the Rs 6,00,000 taxable
    assert st.outward_supplies.sgst_paise == 3_000_00
    said = [g for g in st.gaps if g.startswith("Row 1 carries")]
    assert len(said) == 1 and "₹4,00,000.00" in said[0] and "₹6,00,000.00" in said[0] and "paise" not in said[0]
    assert cmp.TRADER_BASE_GAP not in st.gaps


def test_a_manufacturer_pays_on_the_whole_turnover_exempt_included():
    st = cmp.compute_cmp08(financial_year="2026-27", quarter="Q1", category=cmp.MANUFACTURER,
                           outward_taxable_paise=10_00_000_00, outward_exempt_paise=4_00_000_00)
    assert st.outward_supplies.cgst_paise == 5_000_00
    assert not [g for g in st.gaps if g.startswith("Row 1 carries")] and cmp.TRADER_BASE_GAP not in st.gaps


def test_the_old_single_category_is_still_charged_on_the_whole_turnover_and_asks_to_choose():
    st = cmp.compute_cmp08(financial_year="2026-27", quarter="Q1", category=cmp.MANUFACTURER_TRADER,
                           outward_taxable_paise=10_00_000_00, outward_exempt_paise=4_00_000_00)
    assert st.outward_supplies.cgst_paise == 5_000_00
    assert cmp.TRADER_BASE_GAP in st.gaps and "Choose Manufacturer or Any other supplier" in cmp.TRADER_BASE_GAP


def test_any_other_supplier_with_no_exempt_supplies_says_nothing_more():
    st = cmp.compute_cmp08(financial_year="2026-27", quarter="Q1", category=cmp.OTHER_SUPPLIER,
                           outward_taxable_paise=10_00_000_00)
    assert st.outward_supplies.cgst_paise == 5_000_00 and st.gaps == []


def test_the_registration_screen_is_served_each_category_with_its_label_and_whether_it_is_offered():
    import routers.client_gst_registrations as r
    out = r.list_kinds(current_user={"firm_id": "F", "id": "u", "role": "Partner"})
    cats = {c["value"]: c for c in out["data"]["composition_categories"]}
    assert set(cats) == set(cmp.COMPOSITION_CATEGORIES)
    assert cats["other_supplier"]["taxable_supplies_only"] is True and cats["manufacturer"]["taxable_supplies_only"] is False
    assert cats["manufacturer_trader"]["offered"] is False
    assert all(cats[c]["offered"] for c in cmp.OFFERED_CATEGORIES)
    assert "row 3" in cats["other_supplier"]["label"] and "row 1" in cats["manufacturer"]["label"]
