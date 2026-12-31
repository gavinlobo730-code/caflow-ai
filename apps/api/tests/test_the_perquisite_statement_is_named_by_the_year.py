"""Which statement of perquisites an employee is given, and where the year's perquisites reach, named by the year's Act (POST-A-629).

Read in the stored texts: rule 26A(2) of the Income-tax Rules 1962 (the columns of Form No. 16 where the salary, as rule 3 defines
it, is not more than Rs 1,50,000; Form No. 12BA where it is more) and rule 204(2) of the Income-tax Rules 2026 (the same in
Form No. 130 and Form No. 123, salary as rule 15 defines it). The rule's salary is its own defined term, so both forms are named
with the condition and neither is chosen.
"""
from __future__ import annotations

from domain.payroll.perquisites import STATEMENT_SALARY_LIMIT_PAISE, statement_note

ITS_CLIENTS = {"firm-1": ["client-1"]}


def test_a_1961_act_year_names_form_16_and_form_12ba_under_rule_26a():
    note = statement_note("2025-26")
    assert "Form 16 through 24Q Annexure II" in note
    assert "Rule 26A(2)" in note and "Form No. 12BA" in note and "rule 3" in note
    assert "Form No. 123" not in note and "Form 130" not in note


def test_a_2025_act_year_names_form_130_form_138_and_form_123_under_rule_204():
    note = statement_note("2026-27")
    assert "Form 130 through the year's salary statement, Form 138" in note
    assert "Rule 204(2) of the Income-tax Rules 2026" in note and "Form No. 123" in note and "rule 15" in note
    assert "12BA" not in note and "24Q" not in note


def test_the_limit_is_the_rules_one_lakh_fifty_thousand_and_neither_form_is_chosen():
    assert STATEMENT_SALARY_LIMIT_PAISE == 1_50_000_00
    for fy in ("2025-26", "2026-27"):
        note = statement_note(fy)
        assert "₹1,50,000" in note and "not more than" in note and "where it is more" in note


def test_the_valuation_answer_carries_the_years_sentence(dev_header_auth):
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)
    headers = {"X-User-Role": "partner", "X-Firm-Id": "firm-1", "X-User-Id": "partner-1"}
    for fy, words in (("2025-26", "Form No. 12BA"), ("2026-27", "Form No. 123")):
        r = client.post("/api/payroll/employees/e-1/perquisites/value", headers=headers,
                        json={"client_id": "client-1", "fy": fy, "gifts_total_paise": 10_000_00})
        assert r.status_code == 200, r.text
        assert words in r.json()["data"]["statement_note"]


def test_the_salary_detail_is_named_by_the_year_and_claims_no_part_of_form_130():
    from domain.payroll.annexure2 import salary_detail_heading, salary_detail_note
    assert salary_detail_heading("2025-26") == "Form 24Q Annexure II — annual salary detail"
    assert "Form 16 Part B" in salary_detail_note("2025-26")
    assert salary_detail_heading("2026-27") == "Form 138 — annual salary detail"
    note = salary_detail_note("2026-27")
    assert "Form 130" in note and "three parts" in note and "not confirmed" in note
    assert "Part B" not in note and "24Q" not in note and "Q4" not in note
