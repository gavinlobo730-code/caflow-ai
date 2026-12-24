"""A payee with no PAN is deducted as the 1961 Act's s. 206AA says, for FY 2025-26 and earlier (POST-A-638).

Read on 7-12-2026 (IST) from the section as amended, stored at docs/compliance/sources/income-tax/ita-1961-s206AA.txt:
  * sub-section (1) deducts at the higher of the section's rate, the rates in force and twenty per cent, and its second
    proviso substitutes five per cent for twenty where tax is deducted under s. 194Q (the first does the same for s. 194-O,
    which the rate registry does not hold). The product deducted 20% on a purchase of goods from a seller with no PAN;
  * sub-section (6) deems a PAN that is invalid not furnished. The product read any non-empty value as a PAN, so a
    malformed one suppressed the floor and under-deducted, which s. 40(a)(ia) answers by disallowing 30% of the expenditure.
These hold both, and that the words they rest on are in the stored text.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from domain.tds.section_rates import no_pan_floor_bps
from domain.tds.tds_computer import has_pan
from domain.tds.tds_validator import TDSValidator

SOURCE = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax" / "ita-1961-s206AA.txt"


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_the_words_the_rule_rests_on_are_in_the_stored_section():
    text = _flat(SOURCE.read_text(encoding="utf-8"))
    assert "(iii) at the rate of twenty per cent" in text
    assert ('where the tax is required to be deducted under section 194Q, the provisions of clause (iii) shall apply as if for '
            'the words "twenty per cent", the words "five per cent" had been substituted') in text
    assert ("Where the Permanent Account Number provided to the deductor is invalid or does not belong to the deductee, it "
            "shall be deemed that the deductee has not furnished his Permanent Account Number") in text


@pytest.mark.parametrize("fy", ["2025-26", "2026-27"])
def test_a_purchase_of_goods_from_a_seller_with_no_pan_is_deducted_at_five_percent(fy):
    assert no_pan_floor_bps("194Q", fy) == 500, "the s.206AA second proviso (and from FY 2026-27 s.397(2)(b)(i)(C)) say five"
    assert TDSValidator.applicable_rate("194Q", has_pan=False, base_rate=0.1, fy=fy) == 5.0


@pytest.mark.parametrize("section", ["194C", "194J", "194H", "194I"])
def test_every_other_section_keeps_the_twenty_percent_floor(section):
    assert no_pan_floor_bps(section, "2025-26") == 2000


@pytest.mark.parametrize("pan, held", [
    ("AAPFU0939F", True),
    (" aapfu0939f ", True),             # typed in lower case or with spaces: the same PAN
    ("AAPFU0939", False),               # one character short
    ("AAPF10939F", False),              # a digit where a letter goes
    ("not on file", False),
    ("PANNOTAVBL", False), ("PANAPPLIED", False),
    ("", False), (None, False),
])
def test_a_value_that_is_not_a_pan_is_no_pan(pan, held):
    assert has_pan(pan) is held
