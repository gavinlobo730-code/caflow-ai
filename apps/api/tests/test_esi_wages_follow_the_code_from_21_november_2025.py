"""ESI wages follow s.2(88) of the Code on Social Security from 21-11-2025 (POST-A-751, read 18-12-2026 IST).

Read in the stored texts:
- ESIC circular P-11/12/MinistryMol&E/2024-RevII of 11-12-2025 (labour-codes/esic-wage-definition-s2-88.txt): the
  s.2(88) definition applies "for purpose under the Code including ESIC" from 21-11-2025 and "is different from the
  then wage definition u/s 2(22) of the ESI Act, 1948";
- rule 19(1) of the Social Security (Central) Rules 2026 (labour-codes/social-security-central-rules-gsr-344e-2026-05-08.txt):
  both ESI shares are a per cent "of the wages payable to an employee", "rounded to the next higher rupee";
- s.2(88) (labour-codes/code-on-social-security-2020.txt): its exclusions (a), (e), (i) and (k), which the one-time
  earning proposals quote.

Until 18-12-2026 the payroll run charged ESI on every recurring component (the ESI Act's wage) for every month, and
the one-time earning proposals applied the ESI Act's two-month interval test and the EPF Act's s.2(b) to months the
Code governs.
"""
from __future__ import annotations

import pathlib
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.payroll import one_time_earnings as ote
from domain.payroll.esic import build_esic_return
from routers import payroll as P
from services.payroll.slip_engine import _compute_slip

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_esic_applies_section_2_88_from_21_november_2025():
    text = _flat("esic-wage-definition-s2-88.txt")
    assert "implemented w.e.f. 21.11.2025" in text
    assert "purpose under the Code including ESIC" in text
    assert "u/s 2(22) of the ESI Act, 1948" in text


def test_rule_19_charges_both_shares_on_the_wages_payable():
    text = _flat("social-security-central-rules-gsr-344e-2026-05-08.txt")
    assert "a sum (rounded to the next higher rupee) equal to three and one- fourth per cent. of the wages payable" in text
    assert "a sum (rounded to the next higher rupee) equal to three-fourth per cent. of the wages payable to an employee" in text


def test_the_exclusions_the_proposals_quote_are_in_section_2_88():
    text = _flat("code-on-social-security-2020.txt")
    for words in (
        "(a) any bonus payable under any law for the time being in force, which does not form part of the remuneration "
        "payable under the terms of employment",
        "(e) any sum paid to the employed person to defray special expenses entailed on him by the nature of his employment",
        "(i) any commission payable to the employee",
        "any ex gratia payment made to him on the termination of employment",
    ):
        assert words in text, words
    assert "additional remuneration" not in text[text.index('(88) "wages"'):text.index('(89) "wage ceiling"')]


@pytest.mark.parametrize("month,governed", [
    ("2025-10", False), ("2025-11", True), ("2026-12", True), (None, False), ("2026-13", False), ("junk", False),
])
def test_which_months_the_code_governs(month, governed):
    assert ote.governed_by_code(month) is governed


@pytest.mark.parametrize("kind,pf,esi,taxable", [
    ("incentive", True, True, True), ("bonus", False, False, True), ("ex_gratia", True, True, True),
    ("arrears", True, True, True), ("commission", False, False, True), ("reimbursement", False, False, False),
    ("other", True, True, True),
])
def test_under_the_code_pf_and_esi_give_one_answer_and_the_interval_does_not_decide(kind, pf, esi, taxable):
    for interval in (None, 1, 3, 12):
        d = ote.statutory_defaults(kind, interval, code_governs=True)
        assert (d.pf_wages, d.esi_wages, d.taxable) == (pf, esi, taxable), (kind, interval)
        assert "s.2(88)" in d.reason and "ESI Act s.2(22)" not in d.reason and "EPF Act" not in d.reason


def test_a_bonus_says_the_contract_can_make_it_wages():
    d = ote.statutory_defaults("bonus", None, code_governs=True)
    assert "A bonus the terms of employment promise is wages" in d.reason


def test_an_earlier_month_keeps_the_acts_it_was_paid_under():
    monthly = ote.statutory_defaults("incentive", 1)
    annual = ote.statutory_defaults("incentive", 12)
    assert (monthly.pf_wages, monthly.esi_wages) == (False, True)
    assert (annual.pf_wages, annual.esi_wages) == (False, False)
    assert "ESI Act s.2(22)" in monthly.reason


def _emp(**kw):
    base = dict(basic_paise=10_000_00, hra_percent=0, da_percent=0, pf_applicable=False, esi_applicable=True,
                pt_applicable=False)
    base.update(kw)
    return base


def test_the_run_charges_esi_on_the_codes_wage_with_its_add_back():
    """Basic 10,000 and special allowance 0 with house rent 15,000: exclusions 15,000 of 25,000, the half is 12,500,
    2,500 is added back, the wage is 12,500. December 2025 is governed; October 2025 is not."""
    emp = _emp(hra_percent=150)
    governed = _compute_slip(emp, fy="2025-26", pt_month=12)
    before = _compute_slip(emp, fy="2025-26", pt_month=10)
    assert governed["pf_wages_paise"] == 12_500_00
    assert governed["esi_employee_paise"] == 94_00, "0.75% of 12,500 is 93.75, rounded up"
    assert governed["esi_employer_paise"] == 407_00, "3.25% of 12,500 is 406.25, rounded up"
    assert before["esi_employee_paise"] == 0, "gross 25,000 is over the 21,000 limit under the ESI Act"


def test_an_employee_over_the_limit_on_gross_is_covered_on_the_codes_wage():
    """ESIC's circular expects exactly this: employees exempted on the old wage are brought back."""
    emp = _emp(basic_paise=12_000_00, hra_percent=100)
    slip = _compute_slip(emp, fy="2026-27", pt_month=6)
    assert slip["gross_paise"] == 24_000_00
    assert slip["esi_employee_paise"] == 90_00, "0.75% of the s.2(88) wage of 12,000"


def test_one_time_esi_wages_are_added_to_the_codes_wage():
    from domain.payroll.one_time_earnings import Bundle
    emp = _emp(hra_percent=50)
    slip = _compute_slip(emp, fy="2026-27", pt_month=6,
                         one_time=Bundle(total_paise=2_000_00, esi_wages_paise=2_000_00, pf_wages_paise=2_000_00,
                                         taxable_paise=2_000_00, lines=({"kind": "incentive", "amount_paise": 2_000_00},)))
    assert slip["esi_employee_paise"] == 90_00, "0.75% of 10,000 + 2,000"


def _slip(**kw):
    base = dict(employee_id="E1", lop_days=0, gross_paise=25_000_00, one_time_earnings_paise=0,
                one_time_esi_wages_paise=0, pf_wages_paise=12_500_00, pf_wages_rule_applied=True,
                esi_employee_paise=94_00, esi_employer_paise=407_00)
    base.update(kw)
    return base


EMPS = {"E1": {"id": "E1", "name": "Asha Rao", "esi_applicable": True, "esi_number": "1234567890"}}


def test_the_esic_return_declares_the_codes_wage():
    out = build_esic_return(slips=[_slip()], employees_by_id=EMPS, days_in_month=31, employee_rate_bps=75)
    assert out.members[0].wages_rupees == 12_500
    assert out.problems == []


def test_an_earlier_month_declares_the_esi_acts_wage():
    out = build_esic_return(slips=[_slip(pf_wages_rule_applied=False, pf_wages_paise=10_000_00, gross_paise=18_000_00,
                                         esi_employee_paise=135_00)],
                            employees_by_id=EMPS, days_in_month=31, employee_rate_bps=75)
    assert out.members[0].wages_rupees == 18_000 and out.problems == []


def test_a_slip_that_charged_gross_before_the_correction_is_named():
    out = build_esic_return(slips=[_slip(esi_employee_paise=188_00)], employees_by_id=EMPS, days_in_month=31,
                            employee_rate_bps=75)
    assert out.members[0].wages_rupees == 12_500
    assert len(out.problems) == 1 and "charged ESI on gross pay" in out.problems[0] and "₹188" in out.problems[0]


def _app():
    app = FastAPI()
    app.include_router(P.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "F1", "role": "Partner",
                                                          "email": "p@f1.test"}
    return TestClient(app)


def test_the_proposal_route_answers_for_the_month_it_is_asked_about():
    c = _app()
    now = c.get("/api/payroll/one-time-earnings/defaults", params={"kind": "incentive", "month": "2026-12"}).json()
    old = c.get("/api/payroll/one-time-earnings/defaults",
                params={"kind": "incentive", "month": "2025-10", "payment_interval_months": 1}).json()
    assert (now["data"]["pf_wages"], now["data"]["esi_wages"]) == (True, True)
    assert (old["data"]["pf_wages"], old["data"]["esi_wages"]) == (False, True)
    bad = c.get("/api/payroll/one-time-earnings/defaults", params={"kind": "incentive", "month": "Dec-2026"})
    assert bad.status_code == 422
