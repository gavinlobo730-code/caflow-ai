"""The tax a client collects from its buyers is held to the texts it was read from (POST-A-590).

WHAT WAS MISSING
    A seller of scrap, timber, liquor, coal, a car above ₹10 lakh or an overseas tour collects income tax from the buyer on top of the price. The product refused the
    section everywhere and worked none of it out.

WHAT THESE TESTS HOLD
    The rates to section 394(1) of the Income-tax Act, 2025 as section 85 of the Finance Act, 2026 changed it, and the codes to the Department's own format of Form 143,
    all three stored in `docs/compliance/sources/`; the base, the three things that lower the rate, the one that raises it, and what is refused in words.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from domain.money_text import percent_text
from domain.tcs import challans, heads
from domain.tcs.collection import CannotCollect, pan_of, reasons_for, who_is_left_out, work_out

_AT = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
ACT = (_AT / "income-tax" / "income-tax-act-2025.txt").read_text(encoding="utf-8")
FINANCE_ACT = (_AT / "income-tax" / "finance-act-2026-part-1.txt").read_text(encoding="utf-8")
FORM_143 = (_AT / "protean" / "form-number-143-27eq---q1-to-q4_22072026.xlsx.txt").read_text(encoding="utf-8")
WITH_PAN, WITHOUT = {"pan": "AAPFU0939F"}, {"pan": None, "gstin": None}


def _collect(kind="scrap", **over):
    given = {"on": date(2026, 9, 3), "taxable_paise": 1_00_000_00, "payable_paise": 1_18_000_00, "customer": WITH_PAN, "outside_india": False, **over}
    return work_out(kind=kind, **given)


def _table() -> dict[int, int]:
    """Column D by serial number, in basis points, with the Finance Act's substitutions made: read from the two texts, not written here."""
    table = ACT[ACT.index("394. (1) Every person, as specified in column C"):]
    table = table[:table.index("(2) Irrespective of anything contained")]
    found: dict[int, int] = {}
    for n in range(1, 10):
        row = table[re.search(rf"^ +{n}\. ", table, re.M).start():]
        row = row[:(re.search(rf"^ +{n + 1}\. ", row, re.M).start() if n < 9 else None)]
        found[n] = int(re.search(r"(\d+)%", row)[1]) * 100
    changed = FINANCE_ACT[FINANCE_ACT.index("In section 394 of the Income-tax Act, in sub-section (1), in the Table"):]
    changed = re.sub(r"\s+", " ", changed[:changed.index("86. In section 395")])
    for clause in re.split(r"\(\w\) against ", changed)[1:]:
        found[int(re.search(r"Sl\. No\. (\d)", clause)[1])] = int(re.findall(r"“(\d+)%”", clause)[-1]) * 100
    return found


def test_every_rate_is_the_tables_as_the_finance_act_changed_it():
    table = _table()
    assert set(table) == set(range(1, 10)) and table[1] == 200 and table[8] == 200, table
    assert heads.RATES_BY_FY["2026-27"] == {n: r for n, r in table.items() if n != 7}, "Sl. No. 7 is an authorised dealer's, and is left out by name"
    assert {h.row for h in heads.HEADS} == set(range(1, 10)) - {7}


def test_every_code_and_the_row_of_the_table_it_belongs_to_is_the_formats_own():
    codes = {m[2]: (int(m[1]), line) for line in FORM_143.splitlines() if (m := re.search(r"394\(1\) \[Table: Sl\. No\. (\d)[^\]]*\] \| (\d{4})\s*$", line))}
    ours = {h.code: h for h in heads.HEADS}
    assert set(codes) - set(ours) == {"1086", "1087", heads.TOUR_CODE_ABOVE}, "the remittances, and the second code of a tour package"
    for code, head in ours.items():
        assert codes[code][0] == head.row, head.key
        first = re.split(r"[ ,]", head.label.replace("Overseas", "overseas"))[0].lower()
        assert first in codes[code][1].lower() or head.key == "forest_produce", (head.key, codes[code][1])
    assert "up to threshold limit" in codes[heads.OVERSEAS_TOUR.code][1] and "above threshold limit" in codes[heads.TOUR_CODE_ABOVE][1]


def test_the_tax_is_on_what_the_buyer_owes_gst_and_all_to_the_paisa_rounded_down():
    """Section 394(1)(c): "debiting of the amount payable by the buyer"."""
    assert (_collect().base_paise, _collect().rate_bps, _collect().tax_paise) == (1_18_000_00, 200, 2_360_00)
    assert _collect(payable_paise=1_18_000_49).tax_paise == 2_360_00
    half = _collect(part_paise=59_000_00)
    assert (half.base_paise, half.tax_paise, half.part_paise) == (59_000_00, 1_180_00, 59_000_00)
    assert _collect("motor_vehicle", taxable_paise=11_00_000_00, payable_paise=12_98_000_00).tax_paise == 12_980_00


def test_a_buyer_with_no_pan_bears_the_higher_of_twice_the_rate_and_five_per_cent():
    found = _collect(customer=WITHOUT)
    assert (found.rate_bps, found.reason, found.tax_paise) == (500, "C", 5_900_00) and "no PAN" not in " ".join(found.notes)
    assert "the rate is 5%" in found.notes[0]
    inside = {"pan": "", "gstin": "27AAPFU0939F1ZV"}
    assert pan_of(inside) == "AAPFU0939F" and _collect(customer=inside).rate_bps == 200, "a GSTIN holds the PAN"


def test_a_declaration_takes_the_tax_off_the_goods_it_reaches_and_no_others():
    found = _collect(reason="B")
    assert (found.tax_paise, found.rate_bps, found.reason) == (0, 0, "B") and "by the 7th of the next month" in " ".join(found.notes)
    with pytest.raises(CannotCollect, match="It does not reach this one"):
        _collect("toll_plaza", reason="B")
    with pytest.raises(CannotCollect, match="PAN is not recorded"):
        _collect(reason="B", customer=WITHOUT)


def test_a_certificate_lowers_the_rate_and_has_a_number_the_statement_takes():
    found = _collect(reason="A", given_rate_bps=50, certificate_no="ab12 cd34ef")
    assert (found.rate_bps, found.tax_paise, found.certificate_no) == (50, 590_00, "AB12CD34EF")
    for over, words in (({"given_rate_bps": 50, "certificate_no": "123"}, "10 or 15 letters and digits"), ({"given_rate_bps": 0, "certificate_no": "AB12CD34EF"}, "does not take it away"),
                        ({"certificate_no": "AB12CD34EF"}, "Enter the rate the certificate gives"), ({"given_rate_bps": 200, "certificate_no": "AB12CD34EF"}, "not lower than the rate")):
        with pytest.raises(CannotCollect, match=words):
            _collect(reason="A", **over)


def test_a_notification_takes_the_tax_off_or_lowers_it_only_where_the_statement_has_its_letter():
    car = {"kind": "motor_vehicle", "taxable_paise": 11_00_000_00, "payable_paise": 12_98_000_00, "reason": "Z"}
    assert _collect(**car, given_rate_bps=0).tax_paise == 0 and _collect(**car, given_rate_bps=50).reason == "Z"
    with pytest.raises(CannotCollect, match="only on a sale above ₹10 lakh"):
        _collect(reason="Z", given_rate_bps=0)


def test_each_reason_reaches_the_codes_the_format_gives_its_letter():
    """Annexure 6 lists the codes each letter may stand beside."""
    allowed = {m[1]: set(m[2].split()) for line in FORM_143.splitlines()
               if "394(1)" in line and (m := re.match(r" \| ([ABCZ]) \| .* \| ((?:\d{4} ?)+)$", line))}
    assert set(allowed) == {"A", "B", "C", "Z"}
    for head in heads.HEADS:
        assert set(reasons_for(head)) == {letter for letter in "ABZ" if head.code in allowed[letter]}, head.key
        assert head.code in allowed["C"]


def test_a_sale_the_act_reaches_only_above_ten_lakh_is_refused_at_ten_lakh_and_asked_about_where_only_gst_takes_it_over():
    with pytest.raises(CannotCollect, match="only above ₹10 lakh"):
        _collect("motor_vehicle", taxable_paise=8_47_457_62, payable_paise=10_00_000_00)
    over_with_gst = _collect("motor_vehicle", taxable_paise=9_00_000_00, payable_paise=10_62_000_00)
    assert "only with the GST is it" in over_with_gst.notes[0]
    assert not any("only with the GST" in n for n in _collect("motor_vehicle", taxable_paise=11_00_000_00, payable_paise=12_98_000_00).notes)


@pytest.mark.parametrize("over,words", [
    ({"on": date(2026, 3, 31)}, "before 1 April 2026"), ({"currency": "USD"}, "in rupees only"), ({"outside_india": True}, "outside India"),
    ({"part_paise": 0}, "more than zero"), ({"part_paise": 1_18_000_01}, "not more than what the buyer owes"), ({"kind": "gold"}, "from the list"),
])
def test_what_is_not_worked_out_is_refused_in_words(over, words):
    with pytest.raises(CannotCollect, match=words):
        _collect(**over)


def test_a_later_year_says_its_finance_act_was_not_read():
    assert heads.rate_gap("2026-27") is None and "FY 2027-28 has not been read" in _collect(on=date(2027, 4, 2)).notes[-1]


def test_who_is_left_out_is_said_for_every_kind_in_the_acts_words():
    for head in heads.HEADS:
        said = who_is_left_out(head)
        assert said.startswith("No tax is collected from a ") and said.endswith(".")
    assert "turnover last year was above ₹1 crore" in who_is_left_out(heads.BY_KEY["scrap"]) and "₹1 crore" not in who_is_left_out(heads.BY_KEY["parking_lot"])
    assert percent_text(200) == "2%" and percent_text(50) == "0.5%" and percent_text(125) == "1.25%"


def test_a_challan_of_tax_collected_is_told_apart_whichever_number_it_was_typed_under():
    rows = [{"id": n, "section": s} for n, s in enumerate(("194C", "206C", " 206c (1h)", "394", "394(1)", "393(1)", "192", None))]
    assert [c["id"] for c in challans.of_collections(rows)] == [1, 2, 3, 4] and {c["section"] for c in challans.of_collections(rows)} == {"206C"}
    assert [c["id"] for c in challans.of_deductions(rows)] == [0, 5, 6, 7]
