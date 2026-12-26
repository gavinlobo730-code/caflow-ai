"""The TDS rules the engine states are the stored texts' own (POST-A-732, the TDS pass, area 1: `domain/tds`, read 24-12-2026).

WHAT WAS WRONG, each against the text that settles it
    * s.194G was listed as charging a RESIDENT only, "read with the resident limitation". Its words are "to any person, who is or
      has been stocking, distributing, purchasing or selling lottery tickets", and the 2025 Act keeps the entry in the table FOR
      PAYMENTS TO ANY PERSON. The refusal against a non-resident stays, for the true reason.
    * Rule 37BC (rule 217 of the 2026 Rules) relieves five natures of income from the no-PAN rate and the engine held four: it left
      out DIVIDEND, so a dividend to a non-resident with no PAN who had furnished every particular was deducted at 20%.
    * Form 27Q asked every payee without a PAN for a tax identification number and refused to approve the statement without one;
      the Department's file format makes it mandatory only where the rate is below 20%, and asks the country of every deductee.
    * The no-PAN rate and its relief were cited as s.206AA and Rule 37BC for a tax year the 2025 Act governs.
    * A deduction never made was said to run "to the date the payee furnished their return" under the first proviso to s.201(1),
      "which Form 26AS does not show". The clock is the proviso to s.201(1A), and the certificate is the accountant's, Form 26A.
    * s.197(1) was held without s.194Q (inserted with effect from 1-10-2024), s.194LBA and s.192 and with s.194DA, which it does not
      name; a certificate recorded against a clause of a section (194J(a)) was refused on the bill, and one recorded against the
      section was not found for a supplier recorded under the clause. From tax year 2026-27 s.395(1) of the 2025 Act names no list.
    * From tax year 2026-27 Form 15CA is Form No. 145 (rule 220), Form 15CB is Form No. 146 and Form 10F is Form No. 41 (rule 75);
      the sentences named only the 1962 Rules' forms. A remittance the rule's own list excuses (a payment for imports) was told to
      file Part D.
    * A credit note recorded against a bill was called "a supplier credit note (CGST Act s.34(3))"; s.34(3) is the supplier's
      DEBIT note.

Every assertion on a stored text reads the file under docs/compliance/sources, so a sentence cannot drift from what was read.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from domain.tds import lower_deduction, residency, section_195, section_195_rates, vocabulary
from domain.tds.interest import interest_on_late_deduction
from domain.tds.tds_computer import (
    TDS26QPayload, TDS27QDeducteeRecord, TDS27QPayload, TDSComputer, TDSDeducteeRecord,
)

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_SOURCES = _ROOT / "docs/compliance/sources"
_WEB = _ROOT / "apps" / "web"


def _flat(folder: str, pattern: str) -> str:
    return " ".join(" ".join(p.read_text(encoding="utf-8", errors="ignore").split())
                    for p in sorted((_SOURCES / folder).glob(pattern)))


@pytest.fixture(scope="module")
def act_1961() -> str:
    return _flat("income-tax", "ita-1961-pages-*.txt")


@pytest.fixture(scope="module")
def act_2025() -> str:
    return _flat("income-tax", "income-tax-act-2025.txt")


@pytest.fixture(scope="module")
def rules_1962() -> str:
    return _flat("income-tax", "income-tax-rules-1962-part-*.txt")


@pytest.fixture(scope="module")
def rules_2026() -> str:
    return _flat("income-tax", "income-tax-rules-2026-pages-*.txt")


# ── s.194G: "to any person" ───────────────────────────────────────────────────

def test_194g_charges_any_person_and_is_refused_against_a_non_resident_for_the_true_reason(act_1961, act_2025):
    section = act_1961[act_1961.index("194G. (1) Any person who is responsible for paying"):]
    section = section[:section.index("194H. Any person")]
    assert "to any person, who is or has been stocking, distributing, purchasing or selling lottery tickets" in section
    assert "resident" not in section.split("(2)")[0], "s.194G(1) carries no resident limitation"
    anyone = act_2025.split("FOR PAYMENTS TO ANY PERSON", 1)[1].split("FOR NO DEDUCTION AT SOURCE", 1)[0]
    residents = act_2025.split("FOR PAYMENTS TO RESIDENT", 1)[1].split("FOR PAYMENTS TO NON-RESIDENT", 1)[0]
    assert "selling lottery tickets" in anyone and "lottery tickets" not in residents

    assert "194G" not in residency.RESIDENT_ONLY_SECTIONS
    assert "194G" in residency.SECTIONS_UNSETTLED_FOR_A_NON_RESIDENT
    said = residency.section_refusal("194G", residency.NON_RESIDENT)
    assert "carries no resident limitation" in said and "393(3), Table Sl. No. 4" in said and "s.195" in said
    assert "applies only to a resident payee" not in said
    assert residency.section_refusal("194G", residency.RESIDENT) is None


def test_form_27q_has_no_code_for_194g_and_form_26q_has():
    q27 = _flat("protean", "file_format_27q_regular_q1_to_q4_version_7.5_27052025_201011.xls.txt")
    q26 = _flat("protean", "file_format_26q_regular_q1_to_q4_version_7.8_27052025_201011.xls.txt")
    assert "| 194G | 94G" in q26
    assert "94G" not in q27
    assert "has no code for s.194G" in residency.SECTIONS_UNSETTLED_FOR_A_NON_RESIDENT["194G"]


def test_every_other_resident_only_section_is_in_the_2025_acts_table_of_payments_to_a_resident(act_2025):
    residents = act_2025.split("FOR PAYMENTS TO RESIDENT", 1)[1].split("FOR PAYMENTS TO NON-RESIDENT", 1)[0]
    for words in ("interest on securities", "dividend", "carrying out any work", "insurance business", "brokerage", "rent",
                  "professional services", "compulsory acquisition", "benefit or perquisite", "e-commerce",
                  "virtual digital asset"):
        assert words in residents, words


def test_the_disallowance_for_a_non_resident_is_named_under_both_acts(act_1961, act_2025):
    assert ("on which tax is deductible at source under Chapter XVII-B and such tax has not been deducted or, after deduction, has "
            "not been paid") in act_1961
    assert re.search(r"\(ii\) any interest, royalty, fees for technical services or other sum chargeable under this Act which is "
                     r"payable.{0,10}\(A\) outside India; or \(B\) in India to a non-resident", act_2025)
    for code in ("194T", "194G"):
        assert "s.40(a)(i) (section 35(b)(ii) of the 2025 Act from FY 2026-27)" in residency.SECTIONS_UNSETTLED_FOR_A_NON_RESIDENT[code]


# ── the no-PAN rate and its relief ────────────────────────────────────────────

def test_dividend_is_among_the_natures_the_relief_names_in_both_sets_of_rules(rules_1962, rules_2026):
    old = rules_1962[rules_1962.index("37BC. (1) In the case of a non-resident"):][:700]
    assert "in the nature of interest, royalty, fees for technical services" in old and "dividend] and payments on transfer of any capital asset" in old
    new = rules_2026[rules_2026.index("217. (1) The provisions of section 397(2)(b)(i) shall not apply"):][:700]
    assert "interest, royalty, fees for technical services, dividend and payments on transfer of any capital asset" in new
    assert section_195_rates.NATURE_DIVIDEND in section_195_rates.RULE_37BC_NATURES


@pytest.mark.parametrize("fy, floor, relief", [
    ("2025-26", "s.206AA — no PAN on file. Rule 37BC relief", "s.206AA"),
    ("2026-27", "s.397(2)(b)(i) of the Income-tax Act 2025 — no PAN on file. Rule 217 (Income-tax Rules 2026) relief", "s.397(2)(b)(i)"),
])
def test_a_dividend_with_no_pan_is_relieved_on_the_particulars_and_floored_without_them(fy, floor, relief):
    ask = dict(amount_paise=10_00_000_00, nature=section_195_rates.NATURE_DIVIDEND,
               payee_class=section_195_rates.PAYEE_FOREIGN_COMPANY, has_pan=False, trc_on_file=True, treaty_rate_bps=1000, fy=fy)
    relieved = section_195.resolve_section_195(rule_37bc_particulars_held=True, **ask)
    assert relieved.rate_bps == 1000 and relieved.basis != "206aa_floor"
    floored = section_195.resolve_section_195(rule_37bc_particulars_held=False, **ask)
    assert floored.rate_bps == 2000 and floored.basis == "206aa_floor"
    assert floor in floored.citation and "dividend or capital gains" in floored.citation
    if fy == "2026-27":
        assert "206AA" not in floored.citation and "37BC" not in floored.citation


def _row(**over) -> TDS27QDeducteeRecord:
    base = dict(deductee_name="Acme GmbH", deductee_pan="PANNOTAVBL", section="195", nature_of_payment="Royalty",
                payment_date="2025-06-10", payment_amount_paise=10_00_000_00, tds_rate_pct=10.0, tds_deducted_paise=1_00_000_00,
                tds_deposited_paise=1_00_000_00, challan_no="00001", bsr_code="0000001", challan_date="2025-07-05",
                country_of_residence="Germany", deductee_tin="DE123")
    base.update(over)
    return TDS27QDeducteeRecord(**base)


def _statement(fy: str, *rows: TDS27QDeducteeRecord) -> list[str]:
    payload = TDS27QPayload(tan="MUMD12345E", deductor_name="Client", deductor_pan="AABCT1332L", deductor_address="Mumbai",
                            financial_year=fy, quarter="Q1", quarter_end_date=f"{fy[:4]}-06-30", deductees=list(rows),
                            total_tds_deducted_paise=sum(r.tds_deducted_paise for r in rows),
                            total_tds_deposited_paise=sum(r.tds_deposited_paise for r in rows))
    return TDSComputer()._validate_27q(payload)


def test_the_file_format_asks_the_country_of_every_deductee_and_the_tin_only_below_the_no_pan_rate():
    fmt = _flat("protean", "file_format_27q_regular_q1_to_q4_version_7.5_27052025_201011.xls.txt")
    assert "Mandatory to mention value for statements pertaining to FY 2013-14 onwards" in fmt
    assert "rate of deduction is less than 20%" in fmt


def test_a_no_pan_row_at_20_percent_needs_no_tin_and_one_below_it_does():
    at_floor = _row(tds_rate_pct=20.0, tds_deducted_paise=2_00_000_00, tds_deposited_paise=2_00_000_00, deductee_tin=None)
    assert not [e for e in _statement("2025-26", at_floor) if "identification number" in e]
    below = _row(deductee_tin=None)
    said = [e for e in _statement("2025-26", below) if "identification number" in e]
    assert said == ["Acme GmbH: no PAN, tax deducted below 20% and no tax identification number — Form 27Q requires it where the "
                    "rate without a PAN is not applied (Rule 37BC)"]
    later = [e for e in _statement("2026-27", _row(deductee_tin=None, payment_date="2026-06-10", challan_date="2026-07-05"))
             if "identification number" in e]
    assert later and "Form 144" in later[0] and "rule 217 of the Income-tax Rules 2026" in later[0]


def test_a_row_with_a_pan_and_no_country_is_refused_because_the_form_takes_it_for_every_deductee():
    with_pan = _row(deductee_pan="AAACG1234A", country_of_residence=None, deductee_tin=None)
    assert "Acme GmbH: no country of residence — Form 27Q takes it for every deductee" in _statement("2025-26", with_pan)
    assert not [e for e in _statement("2025-26", _row(deductee_pan="AAACG1234A", deductee_tin=None)) if "Acme" in e]


@pytest.mark.parametrize("fy, named", [("2025-26", "IT Act Section 206AA"), ("2026-27", "Income-tax Act 2025 s. 397(2)(b)(i)")])
def test_the_26q_no_pan_rate_cites_the_years_own_act(fy, named, act_2025):
    assert "(C) at the rate of 5% where tax is required to be deducted under section 393(1) [Table: Sl. No. 8(ii) or 8(v)]; or 20% in any other case" in act_2025
    row = TDSDeducteeRecord(deductee_name="No Pan & Co", deductee_pan="PANNOTAVBL", section="194C", nature_of_payment="Contract",
                            payment_date=f"{fy[:4]}-06-10", payment_amount_paise=1_00_000_00, tds_rate_pct=2.0,
                            tds_deducted_paise=2_000_00, tds_deposited_paise=2_000_00, challan_no="1", bsr_code="1",
                            challan_date=f"{fy[:4]}-07-05")
    payload = TDS26QPayload(tan="MUMD12345E", deductor_name="Client", deductor_pan="AABCT1332L", deductor_address="Mumbai",
                            financial_year=fy, quarter="Q1", quarter_end_date=f"{fy[:4]}-06-30", deductees=[row],
                            total_tds_deducted_paise=2_000_00, total_tds_deposited_paise=2_000_00)
    said = [e for e in TDSComputer()._validate_26q(payload) if "PAN not available" in e]
    assert said == [f"No Pan & Co: PAN not available — rate must be ≥20% per {named}"]


def test_the_27q_gap_sentence_says_when_the_tin_is_asked():
    said = residency.describe_gaps([residency.GAP_27Q_IDENTIFIERS_MISSING])[0]["message"]
    assert "where there is no PAN and the tax was deducted below 20%" in said


# ── s.201(1A): a deduction never made ─────────────────────────────────────────

def test_a_deduction_never_made_runs_to_the_payees_return_under_the_proviso_to_201_1a(act_1961):
    assert ("but is not deemed to be an assessee in default under the first proviso to sub-section (1), the interest under clause "
            "(i) shall be payable from the date on which such tax was deductible to the date of furnishing of return of income by "
            "such payee") in act_1961
    assert "furnishes a certificate to this effect from an accountant in such form as may be prescribed" in act_1961
    from datetime import date
    answer = interest_on_late_deduction(tax_paise=10_000_00, deductible_on=date(2025, 6, 10), deducted_on=None)
    assert "the proviso to §201(1A) runs the interest to the date the PAYEE furnished that return" in answer.reason
    assert "Form 26A)" in answer.reason and "26AS" not in answer.reason


# ── s.197(1) and s.395(1): which deductions a certificate reaches ─────────────

def test_the_list_held_is_the_one_section_197_1_names(act_1961):
    words = act_1961[act_1961.index("197. (1) Subject to rules made under sub-section (2A)"):][:700]
    named = words[words.index("under the provisions of sections"):words.index("the Assessing Officer is satisfied")]
    found = {re.sub(r"-", "", m) for m in re.findall(r"19[2-5](?:-?[A-Z]{1,3})?", named)}
    assert found == set(lower_deduction.SECTIONS_197), sorted(found ^ set(lower_deduction.SECTIONS_197))
    assert "194DA" not in found and {"192", "194Q", "194LBA"} <= found
    assert "Ins. by Act No. 15 of 2024, w.e.f. 1-10-2024" in act_1961


def test_the_2025_act_names_no_list(act_2025):
    words = act_2025[act_2025.index("395. (1) Where tax is required to be deducted on any income or sum under"):][:420]
    assert "the payee may make an application before the Assessing Officer for deduction of income-tax at a lower rate or no deduction" in words
    assert "(3) Where tax is required to be collected on any amount under this Chapter" in act_2025
    for section in ("194B", "194R", "194S", "194T", "194DA"):
        assert lower_deduction.reaches(section, "2026-27") is True, section
        assert lower_deduction.reaches(section, "2025-26") is False, section


@pytest.mark.parametrize("fy, provision", [("2025-26", "§197(1)"), ("2026-27", "s.395(1) of the Income-tax Act 2025")])
def test_salary_collection_and_194q_are_each_refused_in_their_own_words(fy, provision):
    assert lower_deduction.section_refusal("192", fy) == (
        f"{provision} reaches §192, but salary tax is deducted in payroll, which takes no certificate here, so one cannot be "
        "recorded against it.")
    collection = lower_deduction.section_refusal("206C", fy)
    assert "is a collection of tax, not a deduction" in collection
    assert ("s.395(3) of the Income-tax Act 2025" if fy == "2026-27" else "§206C(9)") in collection
    goods = lower_deduction.section_refusal("194Q", fy)
    assert goods.startswith(f"{provision} reaches §194Q") and "does not apply a certificate to it" in goods
    assert "not confirmed from a text that has been read" in goods
    assert ("since 1 October 2024" in goods) is (fy == "2025-26")
    assert lower_deduction.reaches("194Q", fy) and not lower_deduction.offered("194Q", fy)
    assert not lower_deduction.offered("192", fy) and not lower_deduction.offered("206C", fy)


def test_194q_was_outside_the_list_for_a_year_that_ended_before_october_2024():
    assert lower_deduction.reaches("194Q", "2023-24") is False
    assert lower_deduction.reaches("194Q", "2024-25") is True


@pytest.mark.parametrize("recorded", ["194J(A)", "194J(a)", "194J"])
def test_a_certificate_governs_a_supplier_recorded_under_a_clause_of_its_section(recorded):
    row = {"certificate_no": "C-1", "section": recorded, "rate_bps": 100, "valid_from": "2025-04-01", "valid_to": "2026-03-31",
           "ceiling_paise": 10_00_000_00}
    position = lower_deduction.position_for([row], section="194J(A)", fy_start="2025-04-01", fy_end="2026-03-31", has_pan=True)
    assert position.refusal is None and position.certificate is not None and position.certificate.rate_bps == 100


@pytest.mark.parametrize("start, end, words", [
    ("2025-04-01", "2026-03-31", "§206AA(4) bars a certificate"),
    ("2026-04-01", "2027-03-31", "s.397(2)(f)(ii) bars a certificate"),
])
def test_a_certificate_without_a_pan_is_refused_under_the_years_own_act(start, end, words, act_1961, act_2025):
    assert "(4) No certificate under section 197 shall be granted unless the application made under that section contains the Permanent Account Number of the applicant" in act_1961
    assert ("(ii) any application made under provisions of section 395(1) or (3), then no certificate under such provisions shall "
            "be granted") in act_2025
    row = {"certificate_no": "C-1", "section": "194C", "rate_bps": 50, "valid_from": start, "valid_to": end, "ceiling_paise": 1_00_000_00}
    position = lower_deduction.position_for([row], section="194C", fy_start=start, fy_end=end, has_pan=False)
    assert position.refusal == lower_deduction.REFUSED_NO_PAN and words in position.detail


# ── the remittance and treaty forms, by the year's own Rules ──────────────────

def test_the_2026_rules_rename_the_remittance_and_treaty_forms(rules_1962, rules_2026, act_2025):
    r220 = rules_2026[rules_2026.index("220. (1) The person responsible for paying to a non-resident"):][:1400]
    assert "information in Part A of Form No. 145" in r220 and "a certificate in Form No. 146 from an accountant" in r220
    assert "shall furnish the information in Part D of Form No. 145" in r220
    assert "shall be as per Form No. 41" in rules_2026[rules_2026.index("75. (1) For the purposes of claiming any double taxation relief"):][:500]
    assert "the provisions of this Act shall apply to the extent they are more beneficial to that assessee. (5)" in act_2025
    r37bb = rules_1962[rules_1962.index("37BB. (1) The person responsible for paying to a non-resident"):][:9000]
    assert "the information in Part D of Form No. 15CA" in r37bb and "S0102 Payment towards imports - settlement of invoice" in r37bb
    assert "prior to remitting the payment" in r37bb
    assert section_195.treaty_names("2025-26") == ("s.90(2)", "Form 10F", "Rule 21AB")
    assert section_195.treaty_names("2026-27") == (
        "s.159(4) of the Income-tax Act 2025", "Form No. 41", "rule 75 of the Income-tax Rules 2026")


def test_the_missing_remittance_form_is_named_for_both_years_with_the_rules_own_exception():
    said = residency.describe_gaps([residency.GAP_FORM_15CA_NOT_RECORDED])[0]["message"]
    assert "No Form 15CA acknowledgement is recorded against this remittance (Form No. 145 from tax year 2026-27)." in said
    assert "rule 220 with s.397(3)(d) of the 2025 Act from 2026-27" in said
    assert "unless it is one the rule's own list excuses, such as a payment for imports" in said


def test_the_screens_name_the_2026_forms_beside_the_1962_ones():
    editor = (_WEB / "components/purchases/PurchaseBillEditor.tsx").read_text(encoding="utf-8")
    assert "Form 15CA / 15CB (IT Act §195(6), Rule 37BB; Form No. 145 / 146 under rule 220 from tax year 2026-27)" in editor
    vendors = (_WEB / "components/purchases/PurchaseVendors.tsx").read_text(encoding="utf-8")
    assert "Form 10F on file (Rule 21AB; Form No. 41 under rule 75 from tax year 2026-27, or Form No. 41A for a gain paid from" in vendors
    assert "Form 15CA/15CB under Rule 37BB (Form No. 145/146 under rule 220 from tax year 2026-27)" in vendors
    shared = (_WEB / "components/purchases/purchasesShared.tsx").read_text(encoding="utf-8")
    assert '"194J(A)": "Fees for technical services, film royalty or a call-centre operator"' in shared
    assert '"194J(B)": "Professional fees or other royalty"' in shared


# ── two citations that named the wrong provision ──────────────────────────────

def test_a_credit_note_against_a_bill_is_the_suppliers_debit_note_under_34_3():
    cgst = _flat("gst-acts", "*.txt")
    assert ("is found to be less than the taxable value or tax payable in respect of such supply, the registered person, who has "
            "supplied such goods or services or both, shall issue to the recipient") in cgst
    assert re.search(r"shall issue to the recipient .{0,12}one or more debit notes", cgst)
    from domain.tds import purchase_return
    import inspect
    source = inspect.getsource(purchase_return)
    assert "(the supplier's debit note, CGST Act §34(3))" in source and "supplier credit note" not in source


def test_the_capped_deduction_cites_no_section_for_the_credit():
    from domain.tds import manual_register
    said = manual_register.GAP_MESSAGES[manual_register.GAP_CAPPED_AT_THE_PAYMENT] if hasattr(manual_register, "GAP_MESSAGES") else None
    import inspect
    source = inspect.getsource(manual_register)
    assert "which credits what was withheld.\"" in source and "(s.200)" not in source
    assert said is None or "(s.200)" not in said


def test_the_vocabulary_names_the_three_cases_of_the_2_percent_code():
    assert "1026 (technical services, a film royalty or a call-centre operator)" in vocabulary._PAYMENT_CODE_SPLITS["194J"]
