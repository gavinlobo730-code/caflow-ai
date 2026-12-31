"""The section 80JJAA working takes its facts from payroll and the CA's answers, and stores nothing (POST-A-610).

Through the HTTP layer with an in-memory database standing in for production: who joined, their days, each month's gross,
the provident fund and the two year-end headcounts come from payroll; the CA's answers come with the request; nothing that
payroll cannot know is assumed.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from services.income_tax import other_deductions
from tests import seams
from main import app
from services import section_80jjaa_service as svc
from tests.test_bank_matching import FakeDB, FIRM, CLIENT

ITS_CLIENTS = {"firm-1": ["client-1"]}

pytestmark = pytest.mark.usefixtures("dev_header_auth")
client = TestClient(app)
MONTH = 20_000_00
URL = "/api/income-tax/section-80jjaa"


def _h(role: str = "partner") -> dict:
    return {"X-User-Role": role, "X-Firm-Id": FIRM, "X-User-Id": f"{role}-1"}


def _employee(db, eid, joined, pf=True, name=None):
    db.store.setdefault("payroll_employees", []).append(dict(
        id=eid, firm_id=FIRM, client_id=CLIENT, name=name or eid.upper(), employee_code=eid, joining_date=joined,
        pf_applicable=pf))


def _months(db, eid, months, gross=MONTH, paid=True):
    for m in months:
        rid = f"run-{m}"
        if not any(r["id"] == rid for r in db.store.get("payroll_runs", [])):
            db.store.setdefault("payroll_runs", []).append(dict(
                id=rid, firm_id=FIRM, client_id=CLIENT, month=m, status="paid" if paid else "finalized",
                paid_at="2025-06-01T10:00:00+00:00" if paid else None, paid_from_account_id="bank-1" if paid else None))
        db.store.setdefault("payroll_slips", []).append(dict(
            id=f"slip-{eid}-{m}", run_id=rid, employee_id=eid, gross_paise=gross))


FY_MONTHS = [f"2025-{m:02d}" for m in range(4, 13)] + [f"2026-{m:02d}" for m in range(1, 4)]


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()
    seams.put(monkeypatch, "income_tax", "_db", lambda: fake)
    # Ten on the rolls before the year, two of them joining well before it.
    for i in range(10):
        _employee(fake, f"old{i}", "2020-01-01")
    _employee(fake, "a", "2025-04-01")              # the whole year
    _employee(fake, "b", "2025-10-01")              # 182 days: fewer than 240
    _employee(fake, "c", "2025-04-01", pf=False)    # not in the provident fund
    _months(fake, "a", FY_MONTHS)
    _months(fake, "b", FY_MONTHS[6:])
    _months(fake, "c", FY_MONTHS)
    return fake


ALL_YES = dict(audit_section_applies="true", gross_total_income_includes_business_profits="true",
               formed_by_splitting_or_reconstruction="false", acquired_by_transfer_or_reorganisation="false",
               report_furnished_by_specified_date="true")
CONFIRMED = dict(headcount_confirmed="true", eps_confirmed="true", payments_confirmed="true")


def _get(params):
    return client.get(URL, headers=_h(), params={"client_id": CLIENT, "financial_year": "2025-26", **params})


def test_the_working_reads_who_joined_their_days_months_and_provident_fund_from_payroll(db):
    r = _get({**ALL_YES, **CONFIRMED, "stated_costs": "2024-25=0,2023-24=0"})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    year = d["year"]
    lines = {ln["key"]: ln for ln in year["lines"]}
    assert set(lines) == {"a", "b", "c"}
    assert lines["a"]["counted"] and lines["a"]["days_employed"] == 365 and lines["a"]["months"] == 12
    assert not lines["b"]["counted"] and "fewer than 240" in lines["b"]["reason"]
    assert not lines["c"]["counted"] and "provident fund" in lines["c"]["reason"]
    assert (year["employees_on_preceding_year_end"], year["employees_on_year_end"]) == (10, 13)
    assert year["cost_paise"] == 12 * MONTH
    assert d["deduction"]["deduction_paise"] == 12 * MONTH * 30 // 100
    assert d["provision"] == "section 80JJAA of the Income-tax Act 1961"


def test_nothing_payroll_cannot_know_is_assumed(db):
    r = _get({**ALL_YES, "stated_costs": "2024-25=0,2023-24=0"}).json()["data"]
    assert r["year"]["cost_paise"] is None
    assert r["deduction"]["deduction_paise"] is None
    text = " ".join(r["year"]["gaps"])
    assert "number of employees" in text
    assert r["source"]["headcount_from"] == {"preceding_year_end": "not confirmed", "year_end": "not confirmed"}


def test_the_eps_and_payment_answers_are_the_cas_and_name_employees(db):
    gaps = _get({**ALL_YES, "headcount_confirmed": "true"}).json()["data"]["year"]["gaps"]
    assert any("EPS" in g for g in gaps)
    r = _get({**ALL_YES, **CONFIRMED, "government_pays_entire_eps": "a", "stated_costs": "2024-25=0,2023-24=0"})
    assert r.json()["data"]["year"]["cost_paise"] == 0
    r = _get({**ALL_YES, **CONFIRMED, "paid_otherwise": "a", "stated_costs": "2024-25=0,2023-24=0"}).json()["data"]
    assert r["year"]["cost_paise"] is None and (r["year"]["low_paise"], r["year"]["high_paise"]) == (0, 0)
    assert any("The CA decides" in x for x in r["year"]["readings"])


def test_a_typed_headcount_outranks_payroll_and_says_so(db):
    r = _get({**ALL_YES, "eps_confirmed": "true", "payments_confirmed": "true", "employees_on_preceding_year_end": 13,
              "employees_on_year_end": 13, "stated_costs": "2024-25=0,2023-24=0"}).json()["data"]
    assert r["year"]["cost_paise"] == 0
    assert r["source"]["headcount_from"] == {"preceding_year_end": "typed", "year_end": "typed"}
    assert r["source"]["payroll_headcount"] == {"preceding_year_end": 10, "year_end": 13}


def test_an_earlier_years_cost_is_the_cas_stated_figure_and_its_absence_is_a_gap(db):
    d = _get({**ALL_YES, **CONFIRMED, "stated_costs": "2024-25=1000000"}).json()["data"]["deduction"]
    assert d["deduction_paise"] is None and any("2023-24" in g for g in d["gaps"])
    d = _get({**ALL_YES, **CONFIRMED, "stated_costs": "2024-25=1000000,2023-24=500000"}).json()["data"]["deduction"]
    assert d["deduction_paise"] == (12 * MONTH + 1000000 + 500000) * 30 // 100


def test_a_malformed_stated_cost_is_a_422_in_words(db):
    r = _get({"stated_costs": "last year=12"})
    assert r.status_code == 422 and "year=paise" in r.text
    assert _get({"stated_costs": "2024-25=-1"}).status_code == 422


def test_a_bar_in_the_section_gives_nil_with_its_words(db):
    d = _get({**ALL_YES, **CONFIRMED, "report_furnished_by_specified_date": "false"}).json()["data"]["deduction"]
    assert d["allowed"] is False and d["deduction_paise"] == 0 and any("Form No. 10DA" in b for b in d["bars"])


def test_a_client_whose_payroll_is_not_here_is_told_to_state_the_cost(monkeypatch):
    seams.put(monkeypatch, "income_tax", "_db", lambda: FakeDB())
    d = _get({**ALL_YES}).json()["data"]
    assert d["payroll_kept_here"] is False and any("not kept here" in g for g in d["year"]["gaps"])
    d = _get({**ALL_YES, "stated_costs": "2025-26=100,2024-25=0,2023-24=0"}).json()["data"]
    assert d["deduction"]["deduction_paise"] == 30


def test_an_employee_who_joined_late_last_year_is_brought_into_this_year_by_the_deeming_proviso():
    fake = FakeDB()
    for i in range(3):
        _employee(fake, f"old{i}", "2020-01-01")
    _employee(fake, "late", "2024-12-01")  # 121 days in 2024-25
    _months(fake, "late", ["2024-12", "2025-01", "2025-02", "2025-03"] + FY_MONTHS)
    payroll = svc.read_payroll(fake, firm_id=FIRM, client_id=CLIENT, financial_years=["2024-25", "2025-26"])
    facts, source = svc.year_facts(payroll, "2025-26", svc.YearAnswers(), apparel_footwear_leather=False)
    assert [c.key for c in facts.candidates] == ["late"] and source["carried"] == ["late"]
    assert facts.candidates[0].days_employed == 365 and len(facts.candidates[0].monthly_emoluments_paise) == 12


def test_a_leaving_date_from_the_settlement_ends_the_days_and_the_headcount():
    fake = FakeDB()
    _employee(fake, "x", "2025-04-01")
    fake.store.setdefault("payroll_settlements", []).append(dict(id="s1", firm_id=FIRM, client_id=CLIENT, employee_id="x",
                                                                   leaving_date="2025-09-30"))
    payroll = svc.read_payroll(fake, firm_id=FIRM, client_id=CLIENT, financial_years=["2024-25", "2025-26"])
    facts, source = svc.year_facts(payroll, "2025-26", svc.YearAnswers(), apparel_footwear_leather=False)
    assert facts.candidates[0].days_employed == 183
    assert source["payroll_headcount"] == {"preceding_year_end": 0, "year_end": 0}


def test_the_read_is_recorded_as_a_read_of_payroll_details(db, monkeypatch):
    seen = []
    monkeypatch.setattr(other_deductions.personal_data_access, "record", lambda *a, **k: seen.append(k))
    _get({**ALL_YES})
    assert seen and seen[0]["kind"] == "payroll" and seen[0]["route"] == URL


def test_an_employee_with_no_joining_date_is_named_and_not_counted_on_a_guess():
    fake = FakeDB()
    _employee(fake, "nodate", None)
    _employee(fake, "bad", "31/03/2025")
    payroll = svc.read_payroll(fake, firm_id=FIRM, client_id=CLIENT, financial_years=["2024-25", "2025-26"])
    facts, source = svc.year_facts(payroll, "2025-26", svc.YearAnswers(), apparel_footwear_leather=False)
    assert facts.candidates == []
    assert source["without_joining_date"] == ["NODATE", "BAD"]
    assert source["payroll_headcount"] == {"preceding_year_end": 0, "year_end": 0}
