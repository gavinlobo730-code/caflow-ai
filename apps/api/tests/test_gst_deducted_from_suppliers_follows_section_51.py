"""Tax deducted at source under GST (POST-B-102): the rule on its own. `domain/gst/gst_tds.py` cites each text."""
from __future__ import annotations

import csv
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from domain.gst import gst_tds as rule
from domain.gst import registrations as reg
from domain.gst.gst_tds import BillFacts, Deducted

LAKH = 1_00_000_00


def said(id_="D1", on="2026-09-12", *, gstin="27CCCCC2222C1Z8", number="SC/1", dated="2026-09-10", value=4_72_000_00, liable=4 * LAKH, igst=0, half=4_000_00, bill="B1", **more) -> Deducted:
    return Deducted(id=id_, on=on, vendor_id="V-1", gstin=gstin, name="Bharat Scrap", number=number, dated=dated, value_paise=value, liable_paise=liable, igst_paise=igst, cgst_paise=half,
                    sgst_paise=half, bill_id=bill, **more)


# ── How much ─────────────────────────────────────────────────────────────────

def test_one_per_cent_goes_to_each_of_the_two_and_two_per_cent_where_the_supply_bears_integrated_tax():
    assert rule.heads_on(4 * LAKH, inter_state=False) == {"igst_paise": 0, "cgst_paise": 4_000_00, "sgst_paise": 4_000_00}
    assert rule.heads_on(4 * LAKH, inter_state=True) == {"igst_paise": 8_000_00, "cgst_paise": 0, "sgst_paise": 0}


def test_the_two_halves_are_always_equal_even_where_a_paisa_is_split():
    """The portal refuses a row whose central tax is not its State tax, so each is one per cent. of the value and neither is the other's remainder."""
    for paise in (1, 49, 50, 151, 33_333, 1_23_456_78):
        heads = rule.heads_on(paise, inter_state=False)
        assert heads["cgst_paise"] == heads["sgst_paise"] == (paise * 100 + 5_000) // 10_000


def test_the_value_leaves_out_what_bears_no_tax_and_the_tax_itself():
    lines = [{"hsn_sac": "9954", "gst_rate_bps": 1800, "taxable_amount_paise": 3 * LAKH}, {"hsn_sac": "0713", "gst_rate_bps": 0, "taxable_amount_paise": 9 * LAKH}]
    assert rule.liable_value(lines, rule.EVERY_SUPPLY) == (3 * LAKH, False)


def test_a_buyer_of_scrap_deducts_from_the_scrap_alone():
    lines = [{"hsn_sac": "7204 49 00", "gst_rate_bps": 1800, "taxable_amount_paise": 3 * LAKH}, {"hsn_sac": "7208", "gst_rate_bps": 1800, "taxable_amount_paise": 9 * LAKH}]
    assert rule.liable_value(lines, rule.METAL_SCRAP) == (3 * LAKH, False)


# ── What is metal scrap ──────────────────────────────────────────────────────

@pytest.mark.parametrize("code", ["7204", "72044900", "7404", "7503", "7602", "7802", "7902", "8002", "810197", "81069010", "811213"])
def test_the_tariffs_own_headings_for_waste_and_scrap_are_scrap(code):
    assert rule.is_metal_scrap(code) is True


@pytest.mark.parametrize("code", ["7208", "7408", "7604", "7113", "8201", "4707", "3915", "9954", "8105", "81052020"])
def test_metal_that_is_not_scrap_and_scrap_that_is_not_metal_are_outside(code):
    """7113 is jewellery (Chapter 71), 4707 waste paper and 3915 plastic scrap: Notification 25/2024 speaks of metal scrap of Chapters 72 to 81."""
    assert rule.is_metal_scrap(code) in (False, None)
    assert rule.is_metal_scrap(code) is not True


@pytest.mark.parametrize("code", [None, "", "  ", "72", "81", "811292", "810600"])
def test_a_code_that_does_not_say_is_a_question_and_not_an_answer(code):
    assert rule.is_metal_scrap(code) is None


def test_every_scrap_heading_the_list_of_gstn_holds_is_read_as_scrap_or_asked_about():
    """Against the HSN list GSTN publishes. Every heading of Chapter 81 is titled "and articles thereof, including waste and scrap", which says nothing of the code itself."""
    listed = Path(__file__).resolve().parents[3] / "docs/compliance/sources/gst-hsn-sac/hsn-master.csv"
    called_scrap, not_scrap = 0, []
    with listed.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.reader(f):
            code, words = row[0].strip(), " ".join(row[1:]).upper().replace("INCLUDING WASTE AND SCRAP", "")
            if code.isdigit() and len(code) in (6, 8) and "72" <= code[:2] <= "81" and "SCRAP" in words:
                called_scrap += 1
                if rule.is_metal_scrap(code) is False:
                    not_scrap.append(code)
    assert called_scrap > 50, "the list was read"
    assert not not_scrap, not_scrap


# ── What a bill itself answers ───────────────────────────────────────────────

def bill(**more) -> BillFacts:
    return BillFacts(**{"dated": "2026-09-10", "supplier_gstin": "27CCCCC2222C1Z8", "place_of_supply": "27", "liable_paise": 4 * LAKH, **more})


def why(facts: BillFacts, state="27", on=rule.METAL_SCRAP):
    return rule.why_the_bill_is_outside(facts, deductor_state=state, deducts_on=on)


def test_scrap_bought_from_a_registered_dealer_is_within_the_section_from_10_october_2024():
    assert why(bill()) is None and why(bill(dated="2024-10-10")) is None
    assert "10 Oct 2024" in str(why(bill(dated="2024-10-09")))
    assert why(bill(dated="2024-10-09"), on=rule.EVERY_SUPPLY) is None
    assert "01 Oct 2018" in str(why(bill(dated="2018-09-30"), on=rule.EVERY_SUPPLY))


def test_nothing_is_deducted_where_supplier_and_place_of_supply_share_a_state_and_the_deductor_is_in_another():
    """The proviso to section 51(1). Where the supply crosses a State line, or all three are in one State, it does not apply."""
    assert "proviso" in str(why(bill(), state="29"))
    assert why(bill(supplier_gstin="29DDDDD3333D1ZP", place_of_supply="27")) is None
    assert why(bill(supplier_gstin="29DDDDD3333D1ZP", place_of_supply="")) is None


def test_an_unregistered_dealers_scrap_is_outside_and_an_unregistered_contractor_is_a_missing_number():
    """Notification 25/2024 speaks of scrap "from other registered person"; section 51 on every supply does not, and only the form needs the number."""
    assert "not registered" in str(why(bill(supplier_gstin="")))
    assert "Record it" in str(why(bill(supplier_gstin=""), on=rule.EVERY_SUPPLY))


def test_only_a_bill_over_two_and_a_half_lakh_is_within_the_section_by_itself():
    assert not bill(liable_paise=2_50_000_00).over_the_limit_alone, "the section says exceeds"
    assert bill(liable_paise=2_50_000_01).over_the_limit_alone


# ── FORM GSTR-7 ──────────────────────────────────────────────────────────────

def test_two_deductions_on_one_invoice_in_a_month_are_one_row():
    [row] = rule.table_3_rows([said("D1", "2026-09-12", liable=1 * LAKH, half=1_000_00), said("D2", "2026-09-25", liable=3 * LAKH, half=3_000_00)])
    assert (row.liable_paise, row.tax_paise, row.by_invoice) == (4 * LAKH, 8_000_00, True)
    assert row.said()["number"] == "SC/1" and row.said()["ids"] == ["D1", "D2"]


def test_before_september_2025_the_portal_took_one_row_for_a_supplier():
    old = [said("D1", "2025-08-12", dated="2025-08-10"), said("D2", "2025-08-20", dated="2025-08-18", number="SC/2")]
    [row] = rule.table_3_rows(old)
    assert row.tax_paise == 16_000_00 and not row.by_invoice and "number" not in row.said()
    assert len(rule.table_3_rows([said("D3", "2025-09-01"), said("D4", "2025-09-01", number="SC/2")])) == 2


def test_an_amendment_says_the_whole_of_a_row_again_and_a_second_one_replaces_the_first():
    """Table 4 is the row as it should have been, not the difference. What stands today is the last of them, and only that one can be said again."""
    first = said("D1", replaced_by="A1")
    a1 = said("A1", "2026-10-05", liable=3 * LAKH, half=3_000_00, amendment=True, replaced_by="A2")
    a2 = said("A2", "2026-11-05", liable=5 * LAKH, half=5_000_00, amendment=True)
    [one, two] = rule.table_4_rows([first, a1, a2])
    assert (one.tax_paise, one.was.tax_paise) == (6_000_00, 8_000_00)
    assert (two.tax_paise, two.was.tax_paise) == (10_000_00, 6_000_00)
    assert [r.first.id for r in rule.what_stands([first, a1, a2])] == ["A2"]


def test_a_supplier_was_paid_the_tax_on_the_day_it_was_first_deducted():
    """For a rule that asks when a supplier was paid. What a later month adds is paid on that month's day, and what it takes away was never paid."""
    first = said("D1", "2026-09-12", replaced_by="A1")
    assert rule.tax_deducted_from_bills([said("D1", "2026-09-12")]) == [("B1", "2026-09-12", 8_000_00)]
    more = said("A1", "2026-10-05", liable=5 * LAKH, half=5_000_00, amendment=True)
    assert rule.tax_deducted_from_bills([first, more]) == [("B1", "2026-09-12", 8_000_00), ("B1", "2026-10-05", 2_000_00)]
    less = said("A1", "2026-10-05", liable=1 * LAKH, half=1_000_00, amendment=True)
    assert rule.tax_deducted_from_bills([first, less]) == [("B1", "2026-09-12", 2_000_00)]
    assert rule.tax_deducted_from_bills([said("D1", bill=None)]) == []


def test_the_portals_own_rules_for_a_row_are_said_before_the_ca_meets_them():
    end = date(2026, 9, 30)

    def refusals(**more):
        return rule.what_the_portal_would_refuse(rule.table_3_rows([said(**more)])[0], end)
    assert refusals() == []
    assert "letters, digits" in refusals(number="SC 1")[0]
    assert "after the month" in refusals(dated="2026-10-01")[0]
    assert "1 July 2017" in refusals(dated="2017-06-30")[0]
    [unequal] = rule.what_the_portal_would_refuse(rule.ReturnRow((replace(said(), sgst_paise=3_999_00),), True), end)
    assert unequal == "SC/1: central tax and State tax must be equal."
    [too_much] = refusals(liable=7_000_00)
    assert "₹8,000.00) is more than the amount it was deducted from (₹7,000.00)" in too_much


def test_a_return_is_owed_for_a_month_with_nothing_deducted_from_november_2024():
    """The proviso to section 39(3), Finance (No. 2) Act 2024 section 124, in force from 1-11-2024 by Notification 17/2024-Central Tax."""
    assert not rule.is_owed_though_nil(date(2024, 10, 1)) and rule.is_owed_though_nil(date(2024, 11, 1))


def test_being_late_costs_interest_on_the_tax_and_a_fee_only_where_central_tax_was_deducted():
    """Section 50(1) at 18 per cent. on Rs 20,000 for 15 days is Rs 147.95. Section 47's fee is Rs 25 and Rs 25 a day (Notification 22/2021), and nothing for a month that deducted no central
    tax (Notification 23/2024)."""
    due, on = date(2026, 10, 10), date(2026, 10, 25)
    parts = [rule.LatePart(due, 20_000_00)]
    late = rule.what_being_late_costs(due=due, on=on, parts=parts, central_paise=10_000_00, month_start=date(2026, 9, 1), state_code="27")
    assert (late["days"], late["interest_paise"], late["fee_paise"]) == (15, 14795, 750_00)
    integrated = rule.what_being_late_costs(due=due, on=on, parts=parts, central_paise=0, month_start=date(2026, 9, 1), state_code="27")
    assert (integrated["interest_paise"], integrated["fee_paise"]) == (14795, 0)
    in_time = rule.what_being_late_costs(due=due, on=due, parts=parts, central_paise=10_000_00, month_start=date(2026, 9, 1), state_code="27")
    assert (in_time["days"], in_time["interest_paise"], in_time["fee_paise"]) == (0, 0, 0)


def test_what_a_correction_adds_bears_interest_from_the_month_it_was_left_out_of():
    """"if tax liability is increased, then interest will only be levied on the increased tax amount" (GSTN's GSTR-7 manual). The correction's own return may be in time."""
    late = rule.what_being_late_costs(due=date(2026, 11, 10), on=date(2026, 11, 9), parts=[rule.LatePart(date(2026, 10, 10), 2_000_00)], central_paise=0,
                                      month_start=date(2026, 10, 1), state_code="27")
    assert late["days"] == 0 and late["fee_paise"] == 0 and late["interest_paise"] == round(2_000_00 * 0.18 * 30 / 365)


# ── The number of such a registration ────────────────────────────────────────

def test_a_deductor_and_an_operator_hold_numbers_of_another_shape():
    """Rule 10(1): thirteen characters of State code and PAN (or, for a deductor, TAN) with two more and a check character. GSTN's own utility tests a collector's fourteenth character for C."""
    assert reg.number_problem("tds_deductor", "27AAAAA0000A1DB") is None
    assert reg.number_problem("tds_deductor", "27MUMA12345B1D5") is None, "a TAN stands where the PAN does"
    assert reg.number_problem("tcs_collector", "27AAAAA0000A1CD") is None
    assert reg.number_problem("regular", "27AAAAA0000A1Z2") is None
    assert reg.number_problem("regular", "27AAAAA0000A1DB") and reg.number_problem("tcs_collector", "27AAAAA0000A1Z2")


def test_a_wrong_check_character_is_caught_in_each_shape():
    for kind, number in (("tds_deductor", "27AAAAA0000A1DC"), ("tcs_collector", "27AAAAA0000A1CE"), ("regular", "27AAAAA0000A1Z3")):
        assert "check digit" in str(reg.number_problem(kind, number))
