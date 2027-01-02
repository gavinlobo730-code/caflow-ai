"""
Every payroll endpoint added in this batch is actually CALLED at least once.

WHY THIS FILE EXISTS

Four of these endpoints shipped with `assert_not_internal_for_payroll(client_id)`
(the door check of the time, since replaced by `assert_practice_payroll_is_the_partners`)
— one argument, where the function requires two. Every one of them would have
raised TypeError on its first real request. Nothing caught it, because the work
was tested at the domain level (the statutory arithmetic, which is where the
interesting mistakes are) and no test ever went through the router.

Domain tests cannot see a wiring mistake. These are deliberately shallow — they
assert almost nothing about the answer — because their whole job is to execute
the handler end to end and let a TypeError, a NameError or a missing column
surface. The arithmetic is tested properly elsewhere.
"""

import pytest

import routers.payroll as pr
from models import payroll_requests
from services.payroll import client_payroll, perquisite_desk
from tests import seams
from models.payroll import DeclarationIn, DeclarationVerifyIn
from tests import stores

CLIENT = "11111111-1111-1111-1111-111111111111"
EMPLOYEE = "22222222-2222-2222-2222-222222222222"
ITS_CLIENTS = {"f1": [CLIENT]}
USER = {"id": "u1", "firm_id": "f1", "auth_user_id": "a1", "role": "Partner"}


@pytest.fixture(autouse=True)
def _no_db(monkeypatch):
    """One client on payroll and one employee of theirs. That is enough — the bug this file exists for happens BEFORE any query, in the guards and the
    argument wiring."""
    stores.CURRENT.seed("payroll_employees", {"id": EMPLOYEE, "firm_id": "f1", "client_id": CLIENT, "name": "Asha", "date_of_joining": "2020-04-01",
                                              "basic_paise": 50_000_00, "status": "active", "is_active": True})
    stores.CURRENT.seed("payroll_it_declarations", {"id": "d1", "firm_id": "f1", "client_id": CLIENT, "employee_id": EMPLOYEE, "fy": "2026-27", "status": "submitted"})
    seams.put(monkeypatch, "payroll", "assert_client_access", lambda *a, **k: None)


def test_upsert_declaration_is_callable():
    body = DeclarationIn(client_id=CLIENT, employee_id=EMPLOYEE, fy="2026-27",
                         regime="old")
    assert pr.upsert_declaration(body, USER)["success"]


def test_list_declarations_is_callable():
    assert pr.list_declarations(client_id=CLIENT, fy="2026-27",
                                current_user=USER)["success"]


def test_verify_declaration_is_callable():
    body = DeclarationVerifyIn(client_id=CLIENT)
    assert pr.verify_declaration("d1", body, USER)["success"]


def test_statutory_position_is_callable():
    assert pr.statutory_position(client_id=CLIENT, month="2026-07",
                                 current_user=USER)["success"]


def test_statutory_position_refuses_a_malformed_month():
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        pr.statutory_position(client_id=CLIENT, month="July", current_user=USER)
    assert e.value.status_code == 422


def test_preview_settlement_is_callable():
    body = payroll_requests.SettlementIn(client_id=CLIENT, leaving_date="2026-09-30")
    assert pr.preview_settlement(EMPLOYEE, body, USER)["success"]


def test_arrears_relief_is_callable():
    body = payroll_requests.ArrearsReliefIn(client_id=CLIENT, receipt_fy="2026-27",
                              total_income_receipt_year_paise=20_00_000 * 100)
    assert pr.arrears_relief(EMPLOYEE, body, USER)["success"]


def test_value_perquisites_is_callable():
    body = payroll_requests.PerquisiteValuationIn(client_id=CLIENT, fy="2026-27",
                                    salary_for_rule_3_paise=10_00_000 * 100,
                                    accommodation=True, population_lakh=50, accommodation_months=12, employer_owns_accommodation=True)
    out = pr.value_perquisites(EMPLOYEE, body, USER)
    assert out["success"]
    assert out["data"]["total_paise"] > 0


@pytest.mark.parametrize("given,asked", [
    ({"accommodation": True}, ["the salary for valuing benefits", "the months the accommodation was provided", "whether the employer owns the house or has it on lease"]),
    ({"accommodation": True, "salary_for_rule_3_paise": 1, "accommodation_months": 12, "employer_owns_accommodation": True}, ["the city's population"]),
    ({"accommodation": True, "salary_for_rule_3_paise": 1, "accommodation_months": 12, "employer_owns_accommodation": False}, ["the lease rent the employer pays"]),
    ({"motor_car": True}, ["how the car is used"]),
    ({"motor_car": True, "car_wholly_official": False, "car_wholly_personal": False, "car_months": 12},
     ["who bears the car's running costs", "the engine's capacity", "whether a driver is provided", "whether the car is electric"]),
    ({"motor_car": True, "car_wholly_official": False, "car_wholly_personal": True}, ["the months the car was provided", "who bears the car's running costs"]),
    ({"loan": True}, ["whether the loan is for the treatment of a disease the rule names"]),
    ({"loan": True, "loan_for_specified_disease": False}, ["the most owed on the loan in the year", "the months the loan was owed"]),
])
def test_a_benefit_is_not_valued_on_what_nobody_said(given, asked):
    """Twelve months, a house the employer owns in a city of forty lakh, a car of 1.4 litres: each stood in for an answer, and the value went into the
    employee's taxable salary (POST-A-998)."""
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as refused:
        pr.value_perquisites(EMPLOYEE, payroll_requests.PerquisiteValuationIn(client_id=CLIENT, fy="2026-27", **given), USER)
    words = " and ".join([", ".join(asked[:-1]), asked[-1]] if len(asked) > 1 else asked)
    assert refused.value.status_code == 422 and refused.value.detail == f"Nothing is valued yet. Enter {words}."


@pytest.mark.parametrize("given,value", [
    ({"motor_car": True, "car_wholly_official": True, "car_wholly_personal": False}, 0),
    ({"loan": True, "loan_for_specified_disease": True}, 0),
])
def test_what_an_answer_makes_beside_the_point_is_not_asked(given, value):
    out = pr.value_perquisites(EMPLOYEE, payroll_requests.PerquisiteValuationIn(client_id=CLIENT, fy="2026-27", **given), USER)
    assert out["data"]["total_paise"] == value


def test_record_perquisites_is_callable():
    body = payroll_requests.PerquisiteRecordIn(client_id=CLIENT, fy="2026-27", items=[])
    assert pr.record_perquisites(EMPLOYEE, body, USER)["success"]


def test_add_salary_revision_is_callable():
    body = payroll_requests.SalaryRevisionIn(client_id=CLIENT, effective_from="2026-10-01",
                            basic_paise=60_000 * 100)
    assert pr.add_salary_revision(EMPLOYEE, body, USER)["success"]


def test_add_salary_revision_refuses_a_malformed_date():
    # The request model refuses it now (POST-A-380): over HTTP the same 422, naming the field, and the route is never reached.
    from pydantic import ValidationError
    with pytest.raises(ValidationError) as e:
        payroll_requests.SalaryRevisionIn(client_id=CLIENT, effective_from="next October", basic_paise=60_000 * 100)
    assert "effective_from must be a date written YYYY-MM-DD" in str(e.value)


def test_list_salary_revisions_is_callable():
    assert pr.list_salary_revisions(EMPLOYEE, client_id=CLIENT,
                                    current_user=USER)["success"]


def test_add_employee_loan_is_callable_and_flags_an_interest_free_one():
    """An interest-free loan is a perquisite. An employer who records only the recovery has an unvalued perquisite in the
    employee's salary certificate. The notice names the Rules of the year (rule 3(7)(i), or rule 15(5) from FY 2026-27)."""
    body = payroll_requests.EmployeeLoanIn(client_id=CLIENT, principal_paise=1_00_000 * 100,
                          monthly_instalment_paise=10_000 * 100,
                          interest_rate_bps=0)
    out = pr.add_employee_loan(EMPLOYEE, body, USER)
    assert out["success"]
    assert out["data"]["notices"] == [perquisite_desk.perq_domain.loan_notice(client_payroll.ist_fy_label())]


def test_list_employee_loans_is_callable():
    assert pr.list_employee_loans(EMPLOYEE, client_id=CLIENT,
                                  current_user=USER)["success"]
