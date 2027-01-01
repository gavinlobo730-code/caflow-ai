"""A GSTR-3B figure GSTN's own Excel utility would refuse is a warning on the return, with the box and what to do (POST-A-803).

The rules are the utility's, read from the stored macro; each test names the lines. The figures stay as computed: nothing here changes one.
"""
from __future__ import annotations

import pytest

from domain.gst.gstr3b_computer import SalesTransaction
from tests._an_empty_credit_ledger import compute_gstr3b
from domain.gst.gstr3b_utility_rules import findings

GSTIN = "27AAAAA0000A1Z2"


def _sale(taxable, igst=0, half=0, *, note=False, recipient="registered", pos="29"):
    return SalesTransaction(
        transaction_type="credit_note" if note else "invoice", taxable_amount_paise=taxable, cgst_paise=half, sgst_paise=half, igst_paise=igst,
        cess_paise=0, supply_type="taxable", is_reverse_charge=False, is_interstate=bool(igst), place_of_supply=pos, recipient_type=recipient)


def _file(sales, period):
    return compute_gstr3b(sales, [], [], []).as_gstn_payload(GSTIN, period)


def _boxes(payload):
    return [f.box for f in findings(payload)]


MORE_NOTES_THAN_INVOICES = [_sale(1_00_000_00, half=9_000_00), _sale(2_00_000_00, half=18_000_00, note=True)]


@pytest.mark.parametrize("period, refused", [
    ("082024", True),    # `isAfterPartCGoLive` begins with the sixth month of the year 2024-25
    ("092024", False), ("032025", False),
    ("042025", True), ("112026", True),   # and asks for the year 2024 alone, so it ends with it
])
def test_an_outward_figure_below_nil_is_named_for_the_months_the_utility_refuses_it(period, refused):
    payload = _file(MORE_NOTES_THAN_INVOICES, period)
    assert payload["sup_details"]["osup_det"]["txval"] == -1_00_000, "the figure is declared as the books have it"
    assert _boxes(payload) == (["3.1(a)"] if refused else [])


def test_the_sentence_names_the_box_the_columns_and_the_way_round_it():
    (finding,) = findings(_file(MORE_NOTES_THAN_INVOICES, "112026"))
    assert finding.message.startswith("Box 3.1(a) is below nil (taxable value, CGST, SGST).")
    assert "the portal's own form instead" in finding.message and "paise" not in finding.message


def test_credit_available_may_be_below_nil_from_january_2023_and_a_reversal_may_not():
    """Lines 1254 to 1263: C31 to F35 and row 42, from the tenth month of 2022-23."""
    credit = {"itc_avl": [{"ty": "OTH", "iamt": -5, "camt": 0, "samt": 0, "csamt": 0}],
              "itc_rev": [{"ty": "RUL", "iamt": -5, "camt": 0, "samt": 0, "csamt": 0}],
              "itc_inelg": [{"ty": "RUL", "iamt": -5, "camt": 0, "samt": 0, "csamt": 0}, {"ty": "OTH", "iamt": -5, "camt": 0, "samt": 0, "csamt": 0}]}
    assert _boxes({"ret_period": "012023", "itc_elg": credit}) == ["4(B)(1)", "4(D)(1)"]
    assert _boxes({"ret_period": "122022", "itc_elg": credit}) == ["4(A)(5)", "4(B)(1)", "4(D)(1)", "4(D)(2)"]


def test_table_3_2_may_not_carry_more_igst_than_3_1_a_while_it_is_in_the_file():
    """Lines 1043 to 1064. A consumer supply to another State, and a larger inter-State credit note to a registered customer."""
    sales = [_sale(1_00_000_00, igst=18_000_00, recipient="unregistered"), _sale(50_000_00, igst=9_000_00, note=True)]
    assert "3.2" in _boxes(_file(sales, "102025"))
    assert _boxes(_file(sales, "112025")) == [], "the portal fills 3.2 from November 2025, so the file has none"
    assert _boxes(_file(sales[:1], "102025")) == []


def test_an_ordinary_month_says_nothing():
    assert findings(_file([_sale(1_00_000_00, half=9_000_00)], "112026")) == []
    assert findings({}) == [] and findings(None) == []
