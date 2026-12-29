"""An annual MCA form (AOC-4, MGT-7, MGT-7A) has an upload pack, every sentence from a text read or saying it is not (POST-A-476,
POST-A-734 (3)). The texts are under docs/compliance/sources/companies-act/: ss.92 and 137, rule 11 of the Management and
Administration Rules, rule 12 of the Accounts Rules, rules 8 and 10 and the Table of Fees of the Registration Offices and Fees Rules."""
from __future__ import annotations

import re
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.mca.annual_filing_pack import annual_filing_pack as pack


def test_aoc_4_is_due_thirty_days_after_the_agm_with_the_fee_and_the_penalty_kept_apart():
    p = pack(form="AOC-4", financial_year="2025-26", agm_date=date(2026, 9, 30))
    assert p["due_date"] == "2026-10-30" and "section 137(1)" in p["period"]
    assert "one hundred rupees for every day of delay beyond the period in section 137(1)" in p["late_fee"]
    assert "section 137(3)" in p["penalty"] and "at most two lakh rupees" in p["penalty"] and "fifty thousand" in p["penalty"]
    assert "AOC-4 CFS" in p["what"]


def test_mgt_7_is_due_sixty_days_after_the_agm_and_says_who_signs_and_who_certifies():
    p = pack(form="MGT-7", financial_year="2025-26", agm_date=date(2026, 9, 30))
    assert p["due_date"] == "2026-11-29" and "section 92(4)" in p["period"] and "reasons for not holding" in p["period"]
    assert "section 92(5)" in p["penalty"]
    assert "company secretary in practice" in p["who"] and "Form MGT-8" in p["who"] and "ten crore" in p["who"] and "fifty crore" in p["who"]
    assert "One Person Company or a small company" in p["who"]


def test_mgt_7a_is_for_an_opc_or_a_small_company_and_smallness_is_the_cas_statement():
    p = pack(form="MGT-7A", financial_year="2025-26")
    assert "MGT-7A" in p["what"] and "from FY 2020-21" in p["what"] and "the CA's statement" in p["what"]


def test_without_an_agm_date_no_date_is_invented():
    p = pack(form="AOC-4", financial_year="2025-26")
    assert p["due_date"] is None and p["due_date_basis"] == "no AGM date is recorded on the company, so no date is given"


def test_what_the_texts_held_do_not_settle_is_said():
    p = pack(form="AOC-4", financial_year="2025-26")
    assert "certified by a chartered accountant, a company secretary or a cost accountant in whole-time practice" in p["who"]
    assert "except for a One Person Company or a small company (rule 8(12)(b)(iv))" in p["who"]
    assert "not confirmed by any text read" in p["not_confirmed"] and "kit is not held" not in p["not_confirmed"]
    assert "this form's kit is not held" in pack(form="MGT-7A", financial_year="2025-26")["not_confirmed"]
    assert "credit card, internet banking or at the counter of an authorised bank" in p["payment"] and "rule 13" in p["payment"]
    assert "fifteen days" in p["registrar"] and "thirty days of the notice" in p["registrar"] and "rule 10(6)" in p["registrar"]
    assert p["steps"][-1]["text"].startswith("Record the filing here") and all(s["source"] for s in p["steps"])


@pytest.mark.parametrize("form, kit", [("AOC-4", "aoc-4-kit-2025-08.txt"), ("MGT-7", "mgt-7-kit-2025-08.txt")])
def test_the_windows_for_uploading_and_paying_are_the_forms_own_kits(form, kit):
    """The owner brought both kits on 26-12-2026; the pack had said none was held."""
    from pathlib import Path
    text = " ".join((Path(__file__).resolve().parents[3] / "docs/compliance/sources/mca-instruction-kits" / kit).read_text().split())
    for said in ("does not successfully upload the DSC affixed PDF within 15 days of SRN generation and complete the payment within 7 days of "
                 "successful upload of DSC affixed document or due date of filing of the", "+ 2 days, whichever is earlier, the SRN will be "
                 "cancelled", "There is no provision for resubmission of this webform"):
        assert said in text, said
    note = pack(form=form, financial_year="2025-26")["notes"][0]
    assert "within fifteen days" in note and "within seven days of that upload" in note and "cannot be sent in again" in note
    if form == "MGT-7":
        assert "MGT-8 attachment got removed and required fields got added within the form" in text and "no longer a separate attachment" in note
    else:
        assert "Revised Financial statements u/s 130" in text and "Filing leads to reduction in paid up share capital" in text


def test_who_certifies_aoc_4_is_the_rules_own_words():
    from pathlib import Path
    rule = " ".join((Path(__file__).resolve().parents[3] / "docs/compliance/sources/companies-act"
                     / "registration-offices-and-fees-rules-2014-rules-7-8-8a-10-13.txt").read_text().split())
    assert ("(b) The following e-forms filed by companies, other than one person companies and small companies, under sub-rule (1) of "
            "rule 9, shall be pre-certified in the following manner") in rule
    assert ('"AOC-4 certification by the Chartered Accountant or the Company Secretary or asthe case may be by the Cost Accountant, in '
            'whole-time practise."') in rule


def test_a_form_that_is_not_annual_is_refused():
    with pytest.raises(ValueError):
        pack(form="ADT-1", financial_year="2025-26")


def _client():
    import routers.mca_workspace as mw
    app = FastAPI()
    app.include_router(mw.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "f1", "role": "Partner", "auth_user_id": "a1"}
    return TestClient(app)


def test_the_route_dates_from_an_agm_that_adopts_the_year_and_not_from_one_that_does_not():
    c = _client()
    ok = c.get("/api/mca-workspace/annual-filing-pack", params={"form": "AOC-4", "financial_year": "2025-26", "agm_date": "2026-09-30"})
    assert ok.status_code == 200 and ok.json()["data"]["due_date"] == "2026-10-30"
    other = c.get("/api/mca-workspace/annual-filing-pack", params={"form": "AOC-4", "financial_year": "2025-26", "agm_date": "2025-09-30"})
    d = other.json()["data"]
    assert d["due_date"] is None and "adopts another year's accounts" in d["due_date_basis"]
    assert c.get("/api/mca-workspace/annual-filing-pack", params={"form": "AOC-4"}).status_code == 422   # the year is required


def _stored(name: str) -> str:
    from pathlib import Path
    return " ".join((Path(__file__).resolve().parents[3] / "docs/compliance/sources/companies-act" / name).read_text(encoding="utf-8").split())


def test_the_classes_that_file_in_xbrl_and_the_exempt_ones_are_the_rules_own():
    """Rule 3 of the XBRL Rules 2015 as substituted by G.S.R. 1372(E) of 06-11-2017 (POST-A-732, 25-12-2026). The note said the
    notification of the classes "is not read here"; the Rules were stored on 19-12-2026 and name them. The copy stopped before the two provisos,
    so the note called power companies exempt, by the proviso of 2015; read whole on 29-12-2026, the exemption of the power sector is gone (POST-B-256)."""
    rules = _stored("xbrl-rules-2015-with-2016-and-2017-amendments.txt")
    assert ("(i) companies listed with stock exchanges in India and their Indian subsidiaries; (ii) companies having paid up capital of "
            "five crore rupees or above; (iii) companies having turnover of one hundred crore rupees or above; (iv) all companies which "
            "are required to prepare their financial statements in accordance with Companies (Indian Accounting Standards) Rules, 2015:") in rules
    assert "The class of companies as may be notified by the Central Government from time to time, shall mandatorily file" in _stored(
        "accounts-rules-2014-rule-12.txt")
    note = next(n for n in pack(form="AOC-4", financial_year="2025-26")["notes"] if "XBRL" in n)
    for words in ("listed in India or an Indian subsidiary of one that is", "paid-up capital of five crore rupees or more",
                  "turnover of one hundred crore rupees or more", "required to follow Ind AS", "A company in the power sector was exempt until 7 November 2017"):
        assert words in note, words
    assert "not read here" not in note
    assert ("Provided further that non-banking financial companies, housing finance companies and companies engaged in the business of banking and insurance sector "
            "are exempted from filing of financial statements under these rules.") in rules
    assert "in banking, insurance, power sector, non-banking financial companies and housing finance companies need not file" in rules      # the proviso of 2016


def test_what_a_small_company_is_comes_from_the_section_and_the_rule():
    """Section 2(85) with rule 2(1)(t) of the Companies (Specification of Definitions Details) Rules 2014, as substituted by G.S.R.
    700(E) of 2022: "paid up capital and turnover of the small company shall not exceed rupees four crore and rupees forty crore
    respectively". Two sentences said "the definition's limits are not held here"; the rule was stored on 19-12-2026 and the section
    on 25-12-2026 (POST-A-732)."""
    from services.mca_filing_closes_obligation import MGT7A_IS_THE_CAS_STATEMENT as said_on_recording
    rule = _stored("specification-of-definitions-details-rules-rule-2-1-t.txt")
    assert ("for clause (t), the following clause shall be substituted, namely:- “(t) For the purposes of sub-clause (i) and sub-clause "
            "(ii) of clause (85) of section 2 of the Act, paid up capital and turnover of the small company shall not exceed rupees four "
            "crore and rupees forty crore respectively.”") in rule
    what = pack(form="MGT-7A", financial_year="2025-26")["what"]
    section = _stored("companies-act-2013-s2-definitions-extract.txt")
    assert "(85) “small company” means a company, other than a public company,—" in section
    assert re.search(r"\(ii\) turnover of which .{0,5}as per profit and loss account for the immediately preceding financial year", section)
    assert ("Provided that nothing in this clause shall apply to— (A) a holding company or a subsidiary company; (B) a company "
            "registered under section 8; or (C) a company or body corporate governed by any special Act;") in section
    for said in (what, said_on_recording):
        assert "four crore rupees" in said and "forty crore rupees" in said and "rule 2(1)(t)" in said
        assert "Section 2(85)" in said and "other than a public company" in said and "in the preceding financial year" in said
        assert "a holding or subsidiary company, a section 8 company or one governed by a special Act" in said
        assert "not held" not in said
