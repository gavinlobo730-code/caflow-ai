"""POST-A-732, the GST sentences the server says outside its GST modules: each one corrected on 24-12-2026 is held to the stored
words it rests on.

What was wrong, sentence by sentence:

  * the invoice PDF's list of particulars it does not hold cited the supplier's GSTIN and address to "Rule 46(b)". Clause (b) is
    the consecutive serial number; the supplier's name, address and GSTIN are clause (a). It also said an unregistered supplier
    issues a bill of supply under "CGST §31(3)(c) read with Rule 49". Section 31(3)(c) is the bill of supply of a REGISTERED
    person who supplies exempt goods or services or pays under section 10; what keeps a person without a registration from a tax
    invoice is section 31(1) and (2), which give one to "a registered person";
  * the three-way match put "bill to ship to" on "the first proviso to CGST s.16(2)". The first proviso is goods received in
    lots; the deeming is the Explanation to clause (b);
  * the note on an invoice template with no signature block called the dispensation "the FIRST PROVISO to Rule 46" and said it
    applies to an invoice "with a digital signature". The first proviso is the HSN digits. The one meant says the signature or
    digital signature "shall not be required in the case of issuance of an electronic invoice in accordance with the provisions
    of the Information Technology Act, 2000";
  * the meaning served for the "GST notified" exchange rate said rule 34 fixes "the rate of exchange for GST" at the one
    notified under the Customs Act. That is sub-rule (1), for goods. Sub-rule (2) gives services the rate "determined as per the
    generally accepted accounting principles";
  * the assistant's brief gave the 22nd and 24th to "small taxpayers". They are the dates of a QUARTERLY filer, of the month
    after the quarter, by State (the Table to rule 61(1)(ii)); a small taxpayer who files monthly owes GSTR-3B on the 20th. The
    words came from the old rule 61(6), which gave those dates to taxpayers up to Rs 5 crore for October 2020 to March 2021 only;
  * the two assistants' briefs, the canned answer given when no model is configured and the GST engagement letter the product
    seeds put the 11th on "Section 37", the 20th on "Section 39" and 31 December on "Section 44". Section 37(1) says the tenth
    day and the 11th is Notification 83/2020-Central Tax; sections 39(1) and 44 leave the time to be prescribed, and it is
    rule 61(1)(i) and rule 80(1) that prescribe the twentieth and the thirty-first of December;
  * the refusal to issue an invoice with no place of supply said "CGST Rule 46(n) requires it on a tax invoice, and GSTR-1 is
    rejected without a valid 2-digit state code". Clause (n) asks for it "in the case of a supply in the course of inter-State
    trade or commerce", and what GSTN's manual says of GSTR-1 is that each invoice is entered with a POS, a State code;
  * two ledger narrations cited the CGST Act for integrated tax: "IGST payable under reverse charge — CGST Act §9(3)/(4)" and
    "Output IGST on asset disposal (CGST Act s.9)". Integrated tax is levied by section 5 of the IGST Act, and its reverse
    charge is section 5(3) and (4). The central tax line is unchanged, and so is the State tax line, whose own Act is not stored;
  * the refusal of a place of supply that is not a State code, on an order, a quotation, a challan and a goods receipt, cited
    "CGST s.25 and the IGST Act's own list". Section 25 is the procedure for registration and the IGST Act lists no codes. The
    State code is the two characters rule 10(1) puts first in a GSTIN, and the IRP's validations give 96 to a direct export.
"""
import re
from pathlib import Path

import pytest

from domain import ai_copilot_service
from domain.branding import invoice_layout
from domain.purchases import three_way_match
from domain.sales import issue_readiness
from routers import assistant, currencies, engagement_letters
from models import purchase_cycle, sales_cycle
from services import invoice_pdf_service

_SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"


def _text(*parts: str) -> str:
    return " ".join((_SOURCES.joinpath(*parts)).read_text(encoding="utf-8").split())


ACT = _text("gst-acts", "cgst-act-2017-consolidated-to-2022-09-28.txt")
IGST = _text("gst-acts", "igst-act-2017-as-on-2026-09-01.txt")
ACT_25_31 = _text("gst-acts", "cgst-act-2017-sections-25-31.txt")
RULES_1 = _text("gst-notifications", "cgst-rules-consolidated-to-2022-12-26-part-1.txt")
IRP = _text("e-invoice", "generate-irn-api-and-validations.txt")
GSTR1_MANUAL = _text("gstn-faqs", "gstr-1-manual.txt")
N83 = _text("gst-notifications", "83-2020-central-tax-as-amended-to-2022-12-13-cbic-reference-text.txt")


def test_the_suppliers_name_address_and_gstin_are_rule_46_a():
    assert ("(a) name, address and Goods and Services Tax Identification Number of the supplier; (b) a consecutive serial "
            "number not exceeding sixteen characters") in RULES_1
    gaps = invoice_pdf_service._particulars_not_held(
        {"lines": [{"description": "Consulting"}]}, {}, [], False, place_of_supply="27", igst_paise=0)
    assert "Supplier GSTIN — Rule 46(a). A tax invoice is issued by a registered person (CGST §31(1) and (2))." in gaps
    assert "Supplier address — Rule 46(a)." in gaps
    assert not any("46(b)" in g or "31(3)(c)" in g for g in gaps)


def test_a_tax_invoice_is_a_registered_persons_and_so_is_a_bill_of_supply():
    both = ACT + " " + ACT_25_31
    assert "(1) A registered person supplying taxable goods shall, before or at the time of" in both
    assert "(2) A registered person supplying taxable services shall, before or after the provision of service" in both
    assert ("(c) a registered person supplying exempted goods or services or both or paying tax under the provisions of "
            "section 10 shall issue, instead of a tax invoice, a bill of supply") in both


def test_bill_to_ship_to_is_the_explanation_to_section_16_2_b():
    assert re.search(r"\(b\) he has received the goods or services or both\. .{0,8}Explanation ?\.- For the purposes of this "
                     r"clause, it shall be deemed that the registered person has received the goods or, as the case may be, "
                     r"services- \(i\) where the goods are delivered by the supplier to a recipient or any other person on the "
                     r"direction of such registered person", ACT)
    # The first proviso to the sub-section is another matter.
    assert ("Provided that where the goods against an invoice are received in lots or instalments, the registered person shall "
            "be entitled to take credit upon receipt of the last lot or instalment") in ACT
    said = three_way_match.BILL_TO_SHIP_TO_NOT_MODELLED
    assert said.startswith("The Explanation to CGST s.16(2)(b) deems the recipient to have received goods delivered to a third "
                           "party on their direction ('bill to ship to').")
    assert "first proviso" not in said


def test_the_signature_is_dispensed_with_for_an_electronic_invoice_and_not_by_the_first_proviso():
    start = RULES_1.index("(q) signature or digital signature of the supplier or his authorised representative")
    provisos = RULES_1[start:start + 4000]
    first = provisos.index("Provided that the Board may, on the recommendations of the Council, by notification, specify")
    meant = provisos.index("Provided also that the signature or digital signature of the supplier or his authorised "
                           "representative shall not be required in the case of issuance of an electronic invoice in "
                           "accordance with the provisions of the Information Technology Act")
    assert first < meant
    assert provisos.count("Provided", first, meant) >= 3, "there are provisos between the first and the one meant"
    note = invoice_layout.RULE_46_Q_NOTE
    assert ("a proviso to Rule 46 dispenses with it only in the case of an electronic invoice issued in accordance with the "
            "Information Technology Act 2000. Choose this only if your invoices are issued that way.") in note
    assert "FIRST PROVISO" not in note and "digitally signed" not in note


def test_rule_34_takes_the_customs_rate_for_goods_and_the_accounting_rate_for_services():
    assert ("(1) The rate of exchange for determination of value of taxable goods shall be the applicable rate of exchange as "
            "notified by the Board under section 14 of the Customs Act, 1962 for the date of time of supply of such goods") in RULES_1
    assert ("(2) The rate of exchange for determination of value of taxable services shall be the applicable rate of exchange "
            "determined as per the generally accepted accounting principles for the date of time of supply of such services"
            ) in RULES_1
    said = currencies._RATE_TYPE_MEANINGS["gst_notified"]
    assert said.startswith("CGST Rule 34(1): the rate of exchange for the value of goods is the one notified under s.14 of the "
                           "Customs Act for the date of the time of supply, not the day's market rate.")
    assert "For services, Rule 34(2) takes the rate under generally accepted accounting principles for that date." in said
    assert "the rate of exchange for GST is" not in said


def test_the_22nd_and_24th_are_a_quarterly_filers_dates():
    clause = RULES_1[RULES_1.index("( i ) sub-section (1) of section 39 , for each month, or part thereof, on or before the "
                                   "twentieth day of the month succeeding such month"):]
    clause = clause[:clause.index("(2) Every registered person required to furnish return, under sub-rule (1)")]
    assert "(ii) proviso to sub-section (1) of section 39 ,for each quarter, or part thereof" in clause
    assert "twenty-second" in clause and "twenty-fourth" in clause and "such quarter" in clause
    line = next(ln for ln in assistant._PROMPT_GST_DATES.splitlines() if ln.startswith("- GSTR-3B:"))
    assert line == ("- GSTR-3B: 20th of the following month (Section 39 with Rule 61); QRMP filers 22nd/24th of the month "
                    "after the quarter, by State")


def test_the_11th_the_20th_and_31_december_are_cited_to_what_fixes_them():
    # Section 37(1) says the tenth day, and the notification extends it to the eleventh.
    assert "effected during a tax period on or before the tenth day of the month succeeding the said tax period" in ACT
    assert ("hereby extends the time limit for furnishing the details of outward supplies in FORM GSTR1 of the Central Goods "
            "and Services Tax Rules, 2017") in N83
    assert "for each of the tax periods, till the eleventh day of the month succeeding such tax period" in N83
    # Sections 39(1) and 44 leave the time to the rules.
    assert re.search(r"39\. Furnishing of returns\.- .{0,8}\(1\) Every registered person.{0,400}in such form and manner, and "
                     r"within such time, as may be prescribed", ACT)
    assert re.search(r"44\. Annual return\. - Every registered person.{0,600}within such time and in such form and in such "
                     r"manner as may be prescribed", ACT)
    assert re.search(r"sub-section \(1\) of section 39 ?, for each month, or part thereof, on or before the twentieth day of "
                     r"the month succeeding such month", RULES_1)
    assert re.search(r"shall furnish an annual return for every financial year as specified under section 44 ?electronically "
                     r"in FORM GSTR-9 ?on or before the thirty-first day of December following the end of such financial year",
                     RULES_1)

    brief = assistant._PROMPT_GST_DATES
    assert "- GSTR-1: 11th of the following month (Section 37 with Notification 83/2020-Central Tax); QRMP filers 13th" in brief
    assert "- GSTR-9 annual return: 31st December (Section 44 with Rule 80)" in brief

    import inspect
    copilot = inspect.getsource(ai_copilot_service)
    assert "- GSTR-1: 11th of following month (Section 37 CGST Act with Notification 83/2020-Central Tax)" in copilot
    assert "- GSTR-3B: 20th of following month (Rule 61 CGST Rules)" in copilot
    assert "- GSTR-9: 31st December (Section 44 CGST Act with Rule 80)" in copilot
    assert "GSTR-1 is due on the 11th (Section 37 CGST Act with Notification 83/2020-Central Tax). " in copilot
    assert "GSTR-9 is due December 31st (Section 44 CGST Act with Rule 80)." in copilot
    assert "(Section 37 CGST Act)" not in copilot and "(Section 44 CGST Act)" not in copilot

    letter = " ".join(next(t["content"] for t in engagement_letters._DEFAULT_TEMPLATES
                           if t["service_type"] == "GST Compliance").split())
    assert "by the 11th of each month — CGST Act Section 37 with Notification 83/2020-Central Tax</li>" in letter
    assert "by the 20th of each month — CGST Act Section 39 with Rule 61</li>" in letter
    assert "Annual GSTR-9 filing by 31st December — CGST Act Section 44 with Rule 80</li>" in letter


@pytest.mark.parametrize("state", [sales_cycle._state, purchase_cycle._state])
def test_a_state_code_is_rule_10s_and_96_is_outside_india(state):
    assert ("a Goods and Services Tax Identification Number shall be assigned subject to the following characters, namely: - "
            "(a) two characters for the State code") in RULES_1
    assert ("In case of transaction of direct export, recipient GSTIN has to be URP and state code has to be 96, PIN code "
            "should be 999999, POS should be 96.") in IRP
    assert state("96") == "96" and state("27") == "27"
    with pytest.raises(ValueError) as refused:
        state("99")
    assert str(refused.value) == ("'99' is not a state code. The place of supply is a two-digit state code (the State's code "
                                  "that begins a GSTIN, CGST Rule 10(1); 96 is a place outside India).")


def test_rule_46_n_is_the_inter_state_invoice_and_gstr1_enters_an_invoice_under_a_place_of_supply():
    assert ("(n) place of supply along with the name of the State, in the case of a supply in the course of inter-State trade "
            "or commerce") in RULES_1
    assert "In the POS field, select the place of supply (state code) where the supplies were delivered." in GSTR1_MANUAL
    assert "In the POS field, select the Place of Supply (State Code) where the supplies were delivered." in GSTR1_MANUAL
    code, said = issue_readiness.place_of_supply_problem("")
    assert said == ("Cannot issue — place of supply is missing. CGST Rule 46(n) requires it on an inter-State tax invoice, and "
                    "GSTR-1 enters each invoice under a place of supply, a 2-digit state code. Set the Supply State on the "
                    "invoice, or record the customer's state or GSTIN and re-open the draft.")
    assert "is rejected" not in issue_readiness.place_of_supply_problem("ZZ")[1]


@pytest.fixture()
def narrations(monkeypatch):
    """The line narrations of whatever the posting kernel is asked to post, on the standard chart."""
    import services.phase2_journal_service as mod
    from services.coa_seed_service import STANDARD_COA, standard_key
    from tests.e2e_harness import FakeDB

    K = mod.phase2_journal_service

    def run(post) -> list[str]:
        db, lines = FakeDB(), []
        for code, name, atype, subtype in STANDARD_COA:
            db.seed("chart_of_accounts", {"id": name, "firm_id": "f1", "client_id": None, "account_code": code, "account_name": name,
                                          "account_type": atype, "account_subtype": subtype,
                                          "system_account_key": standard_key(code, name), "is_active": True})
        monkeypatch.setattr(mod, "_USE_MOCK", False)
        monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
        monkeypatch.setattr(K, "_create_journal", lambda *a, **kw: lines.extend(kw["lines"]) or "J1")
        monkeypatch.setattr(K, "_currency_kwargs", lambda *a, **kw: {})
        monkeypatch.setattr("domain.accounting.payment_account.resolve_payment_account",
                            lambda *a, **kw: type("P", (), {"account_id": "Bank Account", "source": "x", "is_fallback": False,
                                                            "reason": ""})())
        post(K)
        return [ln.get("narration") or "" for ln in lines]
    return run


def test_integrated_tax_is_the_igst_acts_in_a_ledger_narration(narrations):
    assert re.search(r"5\. Levy and collection\.––\(1\) Subject to the provisions of sub-section \(2\), there shall be levied a tax "
                     r"called the integrated goods and services tax on all inter-State supplies", IGST)
    assert re.search(r"\(3\) The Government may, on the recommendations of the Council, by notification, specify categories of "
                     r"supply of goods or services or both, the tax on which shall be paid on reverse charge basis by the .{0,6}"
                     r"recipient", IGST)
    assert re.search(r"\(4\) The Government may, on the recommendations of the Council, by notification, specify a class of "
                     r".{0,6}registered persons who shall, in respect of supply of specified categories of goods or services or "
                     r"both received from an unregistered supplier, pay the tax on reverse charge basis", IGST)

    def bill(**tax):
        return {"id": "b1", "bill_no": "B-1", "bill_date": "2026-05-10", "taxable_amount_paise": 10_000, "total_paise": 10_000,
                "net_payable_paise": 10_000, "is_reverse_charge": True, "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, **tax}

    inter = narrations(lambda K: K.journal_for_purchase_bill(bill(igst_paise=1_800), "f1", "c1"))
    assert "IGST payable under reverse charge — IGST Act §5(3)/(4)" in inter
    assert not any("IGST payable" in n and "CGST Act" in n for n in inter)
    intra = narrations(lambda K: K.journal_for_purchase_bill(bill(cgst_paise=900, sgst_paise=900), "f1", "c1"))
    assert "CGST payable under reverse charge — CGST Act §9(3)/(4)" in intra

    asset = {"id": "asset-0001-xxxxxxxx", "asset_name": "Lathe", "asset_code": "FA-0001", "asset_category": "Plant & Machinery",
             "depreciation_method": "SL", "purchase_cost_paise": 1_00_000_00, "purchase_date": "2025-04-05",
             "accumulated_depreciation_paise": 20_000_00, "disposal_date": "2025-09-30"}
    sold = narrations(lambda K: K.journal_for_asset_disposal(
        asset, 94_400_00, "f1", "c1", output_tax={"cgst_paise": 0, "sgst_paise": 0, "igst_paise": 14_400_00}))
    assert "Output IGST on asset disposal (IGST Act s.5)" in sold
    sold = narrations(lambda K: K.journal_for_asset_disposal(
        asset, 94_400_00, "f1", "c1", output_tax={"cgst_paise": 7_200_00, "sgst_paise": 7_200_00, "igst_paise": 0}))
    assert "Output CGST on asset disposal (CGST Act s.9)" in sold and not any("IGST" in n for n in sold)
