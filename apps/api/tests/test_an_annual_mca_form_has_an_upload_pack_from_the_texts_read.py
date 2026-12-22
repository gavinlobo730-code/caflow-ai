"""An annual MCA form (AOC-4, MGT-7, MGT-7A) has an upload pack, every sentence from a text read or saying it is not (POST-A-476,
POST-A-734 (3)). The texts are under docs/compliance/sources/companies-act/: ss.92 and 137, rule 11 of the Management and
Administration Rules, rule 12 of the Accounts Rules, rules 8 and 10 and the Table of Fees of the Registration Offices and Fees Rules."""
from __future__ import annotations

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
    assert any("One Person Company" in n and "not given" in n for n in p["notes"])
    assert any("XBRL" in n and "not read here" in n for n in p["notes"])
    assert "certified by a chartered accountant, a company secretary or a cost accountant in whole-time practice" in p["who"]
    assert "except for a One Person Company or a small company (rule 8(12)(b)(iv))" in p["who"]
    assert "not confirmed by any text read" in p["not_confirmed"] and "this form's kit is not held" in p["not_confirmed"]
    assert "credit card, internet banking or at the counter of an authorised bank" in p["payment"] and "rule 13" in p["payment"]
    assert "fifteen days" in p["registrar"] and "thirty days of the notice" in p["registrar"] and "rule 10(6)" in p["registrar"]
    assert p["steps"][-1]["text"].startswith("Record the filing here") and all(s["source"] for s in p["steps"])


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
