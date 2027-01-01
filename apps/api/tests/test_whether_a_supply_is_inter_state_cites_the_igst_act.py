"""Whether a supply is inter-State is cited to the IGST Act, not to CGST s.8 (POST-A-732 step 4, 18-12-2026 IST).

The stored CGST Act (docs/compliance/sources/gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt) says in s.2(64) and
(65) that an intra-State supply "shall have the same meaning as assigned to it in section 8 of the Integrated Goods and
Services Tax Act", and its own s.8 is "Tax liability on composite and mixed supplies". The basis sentences cited "CGST
§8(1)" until 18-12-2026. The IGST Act itself is not stored, so its sub-section numbers are not cited on these sentences.
"""
from __future__ import annotations

import pathlib
import re

from domain.gst import inter_state as ins

CGST = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-acts" / "cgst-act-2017-consolidated-to-2022-09-28.txt"


def test_the_cgst_act_points_to_section_8_of_the_igst_act_and_its_own_section_8_is_another_rule():
    text = re.sub(r"\s+", " ", CGST.read_text(encoding="utf-8"))
    assert ('(64) "intra-State supply of goods" shall have the same meaning as assigned to it in section 8 of the Integrated '
            "Goods and Services Tax Act") in text
    assert "Section 8 Tax liability on composite and mixed supplies" in text


def test_every_basis_sentence_names_the_igst_act():
    cases = [
        dict(supplier_state_code="27", place_of_supply="29"),
        dict(supplier_state_code="27", place_of_supply="27"),
        dict(supplier_state_code=None, place_of_supply=None),
        dict(supplier_state_code="27", place_of_supply="27", stated=True),
    ]
    for kw in cases:
        _, why = ins.is_inter_state(gst_treatment=None, **kw)
        assert ("IGST §" in why or "IGST Act section" in why) and "CGST §8" not in why, (kw, why)


def test_the_2b_place_of_supply_reason_names_the_igst_act():
    """CGST ss.12 and 13 are \"Time of Supply\" in the stored Act; the place of supply is the IGST Act's. The 2B reason
    cited a bare \"§16(2) with §12/§13\" until 18-12-2026."""
    from domain.gst.gstr2b import ITC_UNAVAILABLE_REASONS
    text = re.sub(r"\s+", " ", CGST.read_text(encoding="utf-8"))
    assert "Section 12 Time of Supply of Goods" in text and "Section 13 Time of Supply of Services" in text
    assert "IGST §§12 and 13" in ITC_UNAVAILABLE_REASONS["P"]
    assert "§12/§13" not in ITC_UNAVAILABLE_REASONS["P"]
