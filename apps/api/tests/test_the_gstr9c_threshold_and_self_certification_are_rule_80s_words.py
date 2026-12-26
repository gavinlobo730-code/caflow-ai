"""GSTR-9C's five-crore line and self-certification from FY 2020-21 are held to rule 80(3) and (3A).

Read on 18-12-2026 (IST), POST-A-732 step 4 (code.md Part 4 row 10), in
docs/compliance/sources/gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt and Circular 246/03/2025-GST.
The signs of Table 5's and Table 7's adjustment rows were in no stored text then, so the module stayed VERIFIED = False.
FORM GSTR-9C was stored on 19-12-2026 and prints them, so it is True since 24-12-2026
(tests/test_the_annual_return_and_the_audited_books_are_reconciled.py holds the signs to the form), and 5P and 7E are
worked out by them since 26-12-2026 (POST-A-853).
"""
from __future__ import annotations

import pathlib
import re

from domain.gst import gstr9c

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_rule_80_3_gives_five_crore_and_a_self_certified_statement():
    text = _flat("cgst-rules-consolidated-to-2022-12-26-part-1.txt")
    assert ("whose aggregate turnover during a financial year exceeds five crore rupees, shall also furnish a self-certified "
            "reconciliation statement as specified under section 44 in FORM GSTR-9C") in text
    assert ("(3A) Notwithstanding anything contained in sub-rule (3), for the financial year 2020-2021 the said self-certified "
            "reconciliation statement") in text


def test_the_circular_dates_the_change_to_august_2021():
    text = _flat("circular-246-03-2025-gst.txt")
    assert "From 01.08.2021 onwards, sub-rule (3) of rule 80 of CGST Rules provides that taxpayer with" in text


def test_the_module_states_what_the_rule_says():
    top = gstr9c.THRESHOLD_TABLE[-1]
    assert gstr9c.THRESHOLD_TABLE[1]["up_to_paise"] == 5_00_00_000_00
    assert top["gstr9c_required"] and "self-certified (rule 80(3))" in top["label"]
    assert gstr9c.SELF_CERTIFICATION_FROM_FY == "2020-21"
    assert gstr9c.VERIFIED is True, "the Table 5 and 7 row signs are read in the stored FORM GSTR-9C"
