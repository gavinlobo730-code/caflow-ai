"""POST-A-732, the GST screens: each sentence corrected on 24-12-2026 is held to the words of the stored text it rests on.

What was wrong, sentence by sentence:

  * the GSTR-3B screen put a zero-rated supply made on payment of tax on "CGST s.16(3)(b)". It is the IGST Act's section 16, and
    since 1 October 2023 sub-section (3) is the supply WITHOUT payment under bond or LUT; the supply on payment of tax is
    sub-section (4);
  * Table 3.1 was captioned "Net of credit notes. CGST Act Section 37." Section 37 is GSTR-1's; the netting is the form's own
    first instruction;
  * Table 3.2 was said to be something "the portal checks against 3.1(a) and against GSTR-1". No stored text says that. GSTN's
    advisory of 5 December 2025 says the portal FILLS it from GSTR-1, GSTR-1A and the IFF and, from the November 2025 period, it
    cannot be edited;
  * the GSTR-4 panel cited "CGST Act s.44, Rule 80(3)". Rule 80(3) is the reconciliation statement GSTR-9C, and rule 80(1) gives
    a composition dealer GSTR-9A under section 44; FORM GSTR-4 is the return of section 39(2), by rule 62(1)(ii);
  * the GSTR-8 panel called an unregistered seller's number a "Rule 12(1A) Enrolment ID". Rule 12(1A) is about a deductor's or
    a collector's own registration in a State where it has no place of business; the form's Table 3.1 says "Enrolment no.";
  * the Amendments tab said a filed GSTR-1 is corrected "in a later return's amendment tables" and left out FORM GSTR-1A, which
    the proviso to rule 59(1) opens until the same period's GSTR-3B is filed (the server's two sentences were corrected in
    area 2 of this pass; the screen's own was not).
"""
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
_SOURCES = _ROOT / "docs" / "compliance" / "sources"
WEB = Path(__file__).resolve().parents[3] / "apps" / "web"


def _text(*parts: str) -> str:
    return " ".join((_SOURCES.joinpath(*parts)).read_text(encoding="utf-8").split())


def _screen(*parts: str) -> str:
    return " ".join(WEB.joinpath(*parts).read_text(encoding="utf-8").split())


ACT = _text("gst-acts", "cgst-act-2017-consolidated-to-2022-09-28.txt")
IGST = _text("gst-acts", "igst-act-2017-as-on-2026-09-01.txt")
RULES_1 = _text("gst-notifications", "cgst-rules-consolidated-to-2022-12-26-part-1.txt")
FORM_3B = _text("gst-notifications", "FORM-GSTR-3B-cbic-forms-page-copy.txt")
ADVISORY_640 = _text("gstn-advisories", "advisory-640-gstr-3b-table-3-2-non-editable-2025-12-05.txt")
N38 = _text("gst-notifications", "38-2023-central-tax.txt")
N12 = _text("gst-notifications", "12-2024-central-tax.txt")

GSTR3B_SCREEN = _screen("app", "gst", "gstr3b", "page.tsx")
GSTR4_PANEL = _screen("components", "gst", "Gstr4AnnualPanel.tsx")
GSTR8_PANEL = _screen("components", "gst", "Gstr8Panel.tsx")
AMENDMENTS_TAB = _screen("components", "gst", "AmendmentsTab.tsx")


def test_a_zero_rated_supply_on_payment_of_tax_is_igst_section_16_4():
    section = IGST[IGST.rindex("16. Zero rated supply."):]
    section = section[:section.index("17. Apportionment of tax")]
    assert ("[(3) A registered person making zero rated supply shall be eligible to claim refund of unutilised input tax credit on "
            "supply of goods or services or both, without payment of integrated tax, under bond or Letter of Undertaking") in section
    assert ("(4) The Government may, on the recommendation of the Council, and subject to such conditions, safeguards and "
            "procedures, by notification, specify–– (i) a class of persons who may make zero rated supply on payment of integrated "
            "tax and claim refund of the tax so paid") in section
    assert "in accordance with the provisions of section 54 of the Central Goods and Services Tax Act" in section
    assert "Subs. by s. 123, ibid., for sub-section (3) (w.e.f. 01-10-2023)" in section
    assert "On payment of tax — IGST Act s.16(4). Refundable under CGST s.54." in GSTR3B_SCREEN
    assert "CGST s.16(3)(b)" not in GSTR3B_SCREEN      # the screen's comments still name the old sub-section; no sentence does


def test_table_3_1_is_net_of_credit_notes_by_the_forms_first_instruction():
    assert ("1) Value of Taxable Supplies = Value of invoices + value of Debit Notes – value of credit notes + value of advances "
            "received for which invoices have not been issued in the same month – value of advances adjusted against invoices") in FORM_3B
    assert "Net of credit notes, as the form&apos;s first instruction has it." in GSTR3B_SCREEN
    assert "Net of credit notes. CGST Act Section 37." not in GSTR3B_SCREEN


def test_table_3_2_is_filled_by_the_portal_and_cannot_be_edited_from_november_2025():
    assert "Dated Dec 5th, 2025" in ADVISORY_640
    assert ("is auto-populated from corresponding supplies declared in GSTR-1, GSTR-1A, and IFF in the requisite tables") in ADVISORY_640
    assert ("from November-2025 tax period onwards, value of supplies auto-populated in Table 3.2 of GSTR-3B from the returns/forms "
            "mentioned above, shall be made non-editable") in ADVISORY_640
    assert ("From the November 2025 return the portal fills it from GSTR-1, GSTR-1A and the IFF, and it cannot be typed over there "
            "(GSTN&apos;s advisory of 5 December 2025).") in GSTR3B_SCREEN
    assert "The portal checks it against" not in GSTR3B_SCREEN


def test_gstr4_is_the_return_of_section_39_2_by_rule_62_and_rule_80_3_is_gstr9c():
    assert ("(2) A registered person paying tax under the provisions of section 10 , shall, for each financial year or part thereof, "
            "furnish a return, electronically, of turnover in the State or Union territory, inward supplies of goods or services "
            "or both, tax payable, tax paid") in ACT
    assert "(ii) furnish a return for every financial year or , as the case may be, part thereof in FORM GSTR-4" in RULES_1
    assert "Provided that a person paying tax under section 10 shall furnish the annual return in FORM GSTR-9A" in RULES_1
    assert "CGST Act s.39(2), Rule 62(1)(ii) — the annual return a COMPOSITION registration files" in GSTR4_PANEL
    assert "Rule 80(3)" not in GSTR4_PANEL and "s.44" not in GSTR4_PANEL


def test_an_unregistered_sellers_number_is_the_forms_enrolment_number_and_not_rule_12_1a():
    sub_rule = RULES_1[RULES_1.index("[(1A) A person applying for registration to 2 [deduct or] collect tax"):][:500]
    assert "in a State or Union territory where he does not have a physical presence" in sub_rule
    assert "nrolment" not in sub_rule
    assert "“3.1. Details of supplies made through e-commerce operator by un- registered suppliers Enrolment no. of" in N38
    assert "Unregistered sellers, by Enrolment number (Table 3.1)" in GSTR8_PANEL
    assert "12(1A)" not in GSTR8_PANEL


def test_a_filed_gstr1_may_be_amended_in_gstr1a_before_its_gstr3b_is_filed():
    assert ("Provided that the said person may, after furnishing the details of outward supplies of goods or service or both in "
            "FORM GSTR-1 for a tax period but before filing of return in FORM GSTR-3B for the said tax period, at his own option, "
            "amend or furnish additional details of outward supplies of goods or services or both in FORM GSTR-1A for the said "
            "tax period") in N12
    assert ("Before that period&apos;s GSTR-3B is filed it may be amended in FORM GSTR-1A (the proviso to Rule 59(1)), which is "
            "not prepared here; after that, a correction is declared in a later return&apos;s amendment tables") in AMENDMENTS_TAB

