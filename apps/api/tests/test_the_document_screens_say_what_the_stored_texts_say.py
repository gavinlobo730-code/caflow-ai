"""POST-A-732, the invoice, bill and note screens: each GST sentence corrected on 24-12-2026 is held to the stored words it rests on.

What was wrong, sentence by sentence:

  * the bill editor's hints for blocked credit cited section 17(5)(b) as it stood before 1 February 2019. Life and health insurance
    was put under "(b)(iii)" and travel benefits under "(b)(iv)"; the clause as substituted has them in (b)(i) and (b)(iii). The
    insurance hint also said credit is allowed where the cover is "notified as obligatory"; the proviso's words are "obligatory
    for an employer to provide the same to its employees under any law for the time being in force". The motor-vehicle hint left
    out the limit that makes the clause bite: "approved seating capacity of not more than thirteen persons (including the driver)";
  * five screens captioned the choice between CGST with SGST and IGST "(CGST Act §8)". Section 8 of the CGST Act is the tax on
    composite and mixed supplies. Whether a supply is inter-State or intra-State is sections 7 and 8 of the IGST Act;
  * the bill editor's reverse-charge hint put an import of services under "CGST Act §9(3)/(4)". It is taxed in the recipient's
    hands by section 5(3) of the IGST Act;
  * the invoice editor's notes put the zero-rated routes on "CGST §16". Zero rating is section 16 of the IGST Act: (1) what is
    zero-rated, (3) without payment under bond or LUT, (4) on payment of integrated tax;
  * and its note for a deemed export said "Declared zero-rated". A deemed export is not a zero-rated supply (the figure that
    followed from that is held in `test_the_gstr3b_row_of_a_document_follows_its_gstr1_table.py`).
"""
import re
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
FAQ_3B = _text("gstn-faqs", "gst-portal-faqs-gstr-3b.txt")

BILL_EDITOR_RULES = _screen("lib", "purchases", "billEditor.ts")
BILL_EDITOR = _screen("components", "purchases", "PurchaseBillEditor.tsx")
CLASSIFICATION = _screen("lib", "invoices", "classification.ts")
NOTE_EDITORS = {
    name: _screen(*parts) for name, parts in {
        "sales debit note": ("components", "sales", "SalesDebitNoteEditor.tsx"),
        "sales credit note": ("components", "sales", "SalesCreditNoteEditor.tsx"),
        "purchase debit note": ("components", "purchases", "DebitNoteEditor.tsx"),
        "purchase credit note": ("components", "purchases", "PurchaseCreditNoteEditor.tsx"),
    }.items()
}


def test_blocked_credit_on_a_motor_vehicle_has_the_thirteen_seat_limit():
    assert ("(a) motor vehicles for transportation of persons having approved seating capacity of not more than thirteen "
            "persons (including the driver), except when they are used for making the following taxable supplies") in ACT
    assert ("ITC on motor vehicles for transporting persons, seating not more than thirteen including the driver, is blocked "
            "under §17(5)(a) unless used for further supply, passenger transport, or driving training.") in BILL_EDITOR_RULES


def test_insurance_is_sub_clause_i_and_travel_benefits_sub_clause_iii():
    """Section 17(5)(b) as substituted with effect from 1 February 2019."""
    sub_i = re.search(r"\(i\) food and beverages, outdoor catering, .{0,260}life insurance and health insurance: Provided that "
                      r"the input tax credit in respect of such goods or services or both shall be available where an inward "
                      r"supply of such goods or services or both is used by a registered person for making an outward taxable "
                      r"supply of the same category", ACT)
    assert sub_i
    assert "(ii) membership of a club, health and fitness centre; and (iii) travel benefits extended to employees on vacation " \
           "such as leave or home travel concession: Provided that the input tax credit in respect of such goods or services " \
           "or both shall be available, where it is obligatory for an employer to provide the same to its employees under" in ACT
    assert "under any law for the time being in force" in ACT

    assert ("ITC on life and health insurance is blocked under §17(5)(b)(i) unless it is used to make an outward supply of the "
            "same category. Clause (b) closes with a proviso for what a law obliges an employer to provide to its employees."
            ) in BILL_EDITOR_RULES
    assert ("ITC on travel benefits extended to employees on vacation (LTC) is blocked under §17(5)(b)(iii), unless a law "
            "obliges the employer to provide them.") in BILL_EDITOR_RULES
    # The list a CA picks the clause from says the same two sub-clauses.
    assert '{ code: "17_5_b_insurance", clause: "§17(5)(b)(i)",' in BILL_EDITOR_RULES
    assert '{ code: "17_5_b_travel_benefit", clause: "§17(5)(b)(iii)",' in BILL_EDITOR_RULES
    # The numbering before 1 February 2019, and the word the proviso does not use.
    assert "§17(5)(b)(iv)" not in BILL_EDITOR_RULES
    assert "notified as obligatory" not in BILL_EDITOR_RULES
    # The proviso reaches the whole of clause (b) (Circular 172/04/2022-GST, paragraph 3), so all four hints and all four choices say so.
    circular = " ".join((_SOURCES / "gst-notifications" / "circular-172-04-2022-gst.txt").read_text(encoding="utf-8").split())
    assert "applicable to the whole of clause (b) of sub-section (5) of section 17 of the CGST Act" in circular
    assert "to make the same taxable outward supply, or a law obliges the employer to provide it." in BILL_EDITOR_RULES
    assert "is blocked under §17(5)(b)(ii), unless a law obliges the employer to provide it." in BILL_EDITOR_RULES
    assert BILL_EDITOR_RULES.count("EMPLOYER_PROVISO") == 5                                                 # the constant and the four choices


def test_inter_state_against_intra_state_is_the_igst_acts_sections_7_and_8():
    assert re.search(r"8\. Tax liability on composite and mixed supplies", ACT)
    assert ("7. Inter-State supply.––(1) Subject to the provisions of section 10, supply of goods, where the location of the "
            "supplier and the place of supply are in") in IGST
    assert ("8. Intra-State supply.––(1) Subject to the provisions of section 10, supply of goods where the location of the "
            "supplier and the place of supply of goods are in the same State") in IGST

    # The screens say the server's own sentence since POST-A-998, and it cites the two sections (`domain/gst/inter_state`).
    from domain.gst import inter_state
    for here, there, words in ((None, "27", "IGST Act sections 7 and 8"), ("27", "27", "IGST Act section 8"), ("27", "29", "IGST Act section 7")):
        assert words in inter_state.of_a_purchase({}, vendor_state=there, client_state=here)[1]
        assert words in inter_state.is_inter_state(gst_treatment=None, supplier_state_code=here, place_of_supply=there)[1].replace("IGST §", "IGST Act section ")
    assert "heads.answer?.said" in BILL_EDITOR
    for name, source in NOTE_EDITORS.items():
        assert "<TaxHeadsChoice heads={heads}" in source, name
        assert "(CGST Act §8)" not in source, name


def test_an_import_of_services_is_taxed_on_the_recipient_by_the_igst_act():
    # The stored copy carries stray watermark letters between words, so the last words are matched across them.
    assert re.search(r"\(3\) The Government may, on the recommendations of the Council, by notification, specify categories of "
                     r"supply of goods or services or both, the tax on which shall be paid on reverse charge basis by the "
                     r".{0,6}recipient", IGST)
    assert ("CGST Act §9(3)/(4), and IGST Act §5(3) for an import of services — GTA, import of services, notified supplies, or "
            "purchases from an unregistered person in a specified category.") in BILL_EDITOR


def test_the_zero_rated_routes_are_cited_to_the_igst_acts_section_16():
    assert "(a) export of goods or services or both; or" in IGST
    assert re.search(r"\(3\) A registered person making zero rated supply shall be eligible to claim refund of unutilised input "
                     r"tax credit on supply of goods or services or both, without payment of integrated tax, under bond or "
                     r"Letter of Undertaking", IGST)
    assert re.search(r"\(4\) The Government may, on the recommendation of the Council, .{0,200}on payment of integrated tax and "
                     r"claim refund of the tax so paid", IGST)

    assert 'note: "Export or SEZ supply — IGST §16(1)."' in CLASSIFICATION
    assert 'note: "Supply to an SEZ on payment of IGST — IGST §16(4)."' in CLASSIFICATION
    assert 'note: "Supply to an SEZ without payment of tax — IGST §16(3)."' in CLASSIFICATION
    assert "CGST §16" not in CLASSIFICATION


def test_a_deemed_export_is_not_called_zero_rated():
    assert "notify certain supplies of goods as deemed exports, where goods supplied do not leave India" in ACT
    table = FAQ_3B[FAQ_3B.index("Table 3.1 (a) of GSTR-3B"):FAQ_3B.index("Table 3.1 (b) of GSTR-3B")]
    assert "| 6C | Deemed exports |" in table
    assert ('note: "Notified deemed export (CGST §147). Not zero-rated: GSTR-1 Table 6C, and Table 3.1(a) of GSTR-3B."'
            ) in CLASSIFICATION
    assert "Declared zero-rated" not in CLASSIFICATION
