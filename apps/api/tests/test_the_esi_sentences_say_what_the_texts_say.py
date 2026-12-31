"""The ESI rule sentences, their two dates and one old exemption, against the texts held (POST-A-732, the last area: 26-12-2026).

THE TEXTS, in docs/compliance/sources/labour-codes/: the ESI (General) Regulations, 1950 (4, 26, 31), the ESI Act, 1948 (2(9), 2(22), 42)
and the ESI (Central) Rules, 1950 (2(1-B), 50, 52), all three from India Code; the Social Security (Central) Rules, 2026, which superseded
those Rules on 08-05-2026; ESIC's Contribution page; and the Labour Ministry's FAQs of 25-10-2026 (questions 97, 114 and 124).

WHAT WAS WRONG
  * The half-yearly ESI return was dated 11 May by both payroll calendars, built in the browser. Regulation 26(1)(a) gives 42 days from the
    end of the contribution period: 11 November, and 12 MAY. In April and May the calendar showed the November return and not the one due.
  * One screen said no regulation held says the return is owed or on that date. Regulation 26 says both. What no text says is whether ESIC
    still takes it.
  * For a wage month before 08-05-2026 an employee whose full month averages Rs 176 a day or less owed no contribution of their own, and the
    run deducted 0.75%.
  * What ESIC's filing manual says of its portal was stated as fact, and the manual is not held.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from services.payroll import slip_engine
from domain import compliance_engine as ce
from domain.payroll import esic_mapped_ips, handoff, statutory

HERE = Path(__file__).resolve()
TEXTS = HERE.parents[3] / "docs" / "compliance" / "sources" / "labour-codes"
WEB = HERE.parents[2] / "web"


def _flat(name: str) -> str:
    p = TEXTS / name
    if not p.is_file():
        pytest.skip("the documents are not in this checkout")
    return re.sub(r"\s+", " ", p.read_text(encoding="utf-8").replace("‘", "'").replace("’", "'"))


# ── the half-yearly return ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_return_is_due_forty_two_days_after_each_contribution_period_of_the_1950_text():
    """The periods to 30-09-2026. A later one is the 2026 Regulations' (`test_the_esi_dates_are_the_regulations_of_their_own_month`)."""
    rows = ce.esi_returns_of_contributions(2026)
    assert [(r["period_start"], r["period_end"], r["due_date"]) for r in rows] == [
        (date(2024, 10, 1), date(2025, 3, 31), date(2025, 5, 12)),
        (date(2025, 4, 1), date(2025, 9, 30), date(2025, 11, 11)),
        (date(2025, 10, 1), date(2026, 3, 31), date(2026, 5, 12))]


def test_the_regulation_says_so():
    regs = _flat("esi-general-regulations-1950-india-code.txt")
    assert "within 42 days of the termination of contribution period to which it relates" in regs
    assert "1st April to 30th September" in regs and "1st October to 31st March" in regs


def test_both_calendars_are_served_it_with_the_sentence_on_what_is_not_settled():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import routers.compliance as rc
    from core.auth import get_current_user
    app = FastAPI()
    app.include_router(rc.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "f1", "role": "Partner", "auth_user_id": "a1"}
    c = TestClient(app)
    april = c.get("/api/compliance/payroll-deposit-due-dates", params={"year": 2025, "month": 4}).json()["data"]["esi_returns"]
    year = c.get("/api/compliance/payroll-deposit-due-dates/fy", params={"financial_year": "2025-26"}).json()["data"]["esi_returns"]
    assert april == year and [r["due_date"] for r in april] == ["2025-05-12", "2025-11-11", "2026-05-12"]
    assert all(r["note"] == ce.ESI_RETURN_STANDING and "reg. 26" in r["statute"] for r in april)
    assert "within 42 days" in ce.ESI_RETURN_STANDING and "No text held here says whether ESIC still took it" in ce.ESI_RETURN_STANDING


@pytest.mark.parametrize("page", ["app/payroll/page.tsx", "app/payroll/reports/page.tsx"])
def test_no_payroll_screen_works_the_date_out_itself(page):
    src = (WEB / page).read_text(encoding="utf-8")
    assert "esi_returns" in src
    assert not re.search(r"new Date\([^)]*,\s*(10|4),\s*11\)", src), "a hard-coded 11 November or 11 May"
    assert "by May 11" not in src and "no regulation or ESIC notice held here says" not in src


# ── the exemption of a very low wage, until 08-05-2026 and again from 21-11-2026 ───────────────────────────────────────────────────────────────────────────────

def _slip(basic_paise: int, fy: str, month: int, *, days_present: int | None = None, **over):
    emp = {"id": "e1", "name": "Asha", "basic_paise": basic_paise, "hra_percent": 0, "da_percent": 0, "esi_applicable": True, **over}
    att = None if days_present is None else {"working_days": 26, "days_present": days_present, "lop_days": 26 - days_present}
    return slip_engine._compute_slip(emp, att, fy=fy, pt_month=month)


@pytest.mark.parametrize("fy, month", [("2025-26", 6), ("2025-26", 12), ("2026-27", 4)])
def test_before_may_2026_a_wage_averaging_176_a_day_bears_no_share_of_the_employees(fy, month):
    at, above = _slip(4_576_00, fy, month), _slip(4_576_01, fy, month)
    assert at["esi_employee_paise"] == 0 and at["esi_employer_paise"] == 149_00, "the employer's 3.25% is still owed"
    assert above["esi_employee_paise"] == 35_00


@pytest.mark.parametrize("month", [5, 10])
def test_from_may_to_october_2026_the_new_rules_hold_no_exemption_and_the_share_is_charged(month):
    assert _slip(4_576_00, "2026-27", month)["esi_employee_paise"] == 35_00
    rules = _flat("social-security-central-rules-gsr-344e-2026-05-08.txt")
    assert "State Insurance (Central) Rules, 1950" in rules and "in supersession of" in rules
    assert "exemption from payment of employee" not in rules


@pytest.mark.parametrize("fy, month", [("2026-27", 11), ("2026-27", 12), ("2026-27", 3)])
def test_from_november_2026_the_exempted_employee_is_notified_again_and_bears_no_share(fy, month):
    """POST-A-907: S.O. 6338(E), in force 21-11-2026, under s.2(31) of the Code."""
    at, above = _slip(4_576_00, fy, month), _slip(4_576_01, fy, month)
    assert at["esi_employee_paise"] == 0 and at["esi_employer_paise"] == 149_00, "the employer's 3.25% is still owed"
    assert above["esi_employee_paise"] == 35_00
    said = _flat("esi-exempted-employee-so-6338e-2026-11-20.txt")
    assert "S.O. 6338(E)" in said and "whose wages shall be the same as specified in rule 52" in said
    assert "come into force on the 21st day of November, 2026" in said and statutory.ESI_EXEMPTION_RESUMED == date(2026, 11, 21)
    assert "not liable to pay employee's contribution" in _flat("code-on-social-security-2020.txt")


def test_the_two_limits_are_the_ones_notified_under_the_code():
    said, esi = _flat("esi-wage-ceiling-so-6339e-2026-11-20.txt"), statutory.RATES_BY_FY["2026-27"].esi
    assert "specifies Rupees twenty-one thousand per month as the wage ceiling" in said and "shall be twenty-five thousand rupees per month" in said
    assert (esi.wage_ceiling_paise, esi.disability_wage_ceiling_paise) == (21_000_00, 25_000_00)


def test_days_lost_do_not_bring_a_better_paid_employee_under_it():
    """Rule 2(1-B): "the amount of wage which would have been payable to him for the complete wage period had he worked on all the working
    days"."""
    assert _slip(12_000_00, "2026-27", 4, days_present=8)["esi_employee_paise"] > 0
    assert _slip(12_000_00, "2026-27", 12, days_present=8)["esi_employee_paise"] > 0


def test_the_texts_behind_it_say_so():
    assert "No employee's contribution shall be payable by or on behalf of an employee whose average daily wages" in _flat("esi-act-1948-india-code.txt")
    assert "Exemption from payment of employee's contribution" in _flat("esi-central-rules-1950-india-code.txt")
    assert "Rs.176/-" in _flat("esic-contribution-page-reviewed-2025-04-04.txt")
    assert statutory.ESI_EXEMPT_DAILY_WAGE_PAISE == 176_00 and statutory.ESI_EXEMPTION_ENDED == date(2026, 5, 8)


# ── what rests on ESIC's manual says so ──────────────────────────────────────────────────────────────────────────────────────────────

def test_a_statement_of_the_portal_names_the_manual_it_comes_from():
    for sentence in (handoff.ESIC_IRREVERSIBLE, handoff.ESIC_ALL_OR_NOTHING, handoff.ESIC_ZERO_REMOVES, handoff.ESIC_THEIR_TEMPLATE):
        assert re.search(r"ESIC's own (filing )?manual", sentence), sentence
    r = esic_mapped_ips.reconcile(mapped_raw="1234567890\n2234567890", file_ip_numbers=["1234567890"])
    assert "By ESIC's own filing manual" in r.to_dict()["what_it_means"]


def test_the_cover_of_somebody_who_crosses_the_limit_cites_what_says_it_now():
    src = " ".join((WEB / "app/payroll/statutory/page.tsx").read_text(encoding="utf-8").split())
    assert "FAQs of 25 October 2026, question 124" in src and "(Rule 50)" not in src
    faq = _flat("mole-compilation-of-faqs-four-labour-codes-and-central-rules-2026-10-25.txt")
    assert "Whether ESIC coverage continues Contribution is payable till end of" in faq
    assert "shall continue to be an employee until the end of that period" in _flat("esi-central-rules-1950-india-code.txt")
