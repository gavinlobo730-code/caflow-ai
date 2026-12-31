"""Overtime and shifts recorded as so many at a rate, and each payment by name on the payslip (POST-B-148, migration 980)."""
from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.payroll import one_time_earnings as earnings
from domain.payroll import overtime
from domain.payroll.wage_base import WAGE_RULE_EFFECTIVE_FROM
from models.payroll import OneTimeEarningsIn
from routers import payroll as P
from services.payroll import attendance_sheet
from tests import seams
from services import payslip_pdf_service as pdf
from tests.e2e_harness import FakeDB

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"
FIRM, CLIENT, MONTH = "F1", "C1", "2026-11"
ITS_CLIENTS = {FIRM: [CLIENT]}
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}


def _squeezed(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8")).replace("ﬁ", "fi")


def test_the_texts_say_what_the_module_says_they_say():
    code, rules = _squeezed("code-on-wages-2019.txt"), _squeezed("code-on-wages-central-rules-2026-gsr-343e-2026-05-08.txt")
    assert "at the overtime rate which shall not be less than twice the normal rate of wages" in code
    assert "“normal rate of wage” means wage as defined under clause (y) of section 2" in rules
    assert "such amount shall be divided by eight for fixing the rate of wages for an hour and multiplied by twenty six for fixing the rate of wages for a month" in rules
    assert "normal working day for an employee whose wage period is on a daily basis shall be eight hours" in rules
    assert "9. Overtime wages" in rules and WAGE_RULE_EFFECTIVE_FROM.isoformat() == "2025-11-21"


@pytest.mark.parametrize("wages, least", [(20_800_00, 200_00), (15_000_00, 144_24), (1, 1), (0, 0)])
def test_the_least_rate_is_twice_a_twenty_sixth_of_an_eighth_and_never_below_it(wages, least):
    assert overtime.least_rate_paise(wages) == least
    assert least * 208 >= 2 * wages and (least - 1) * 208 < 2 * wages or not wages


@pytest.mark.parametrize("quantity, rate, amount", [("12.5", 250_00, 3_125_00), ("0.25", 101, 25), ("0.5", 101, 51), ("7.75", 144_24, 1_117_86)])
def test_the_amount_is_the_number_at_the_rate_to_the_nearest_paisa(quantity, rate, amount):
    assert overtime.amount_paise(quantity, rate) == amount
    assert earnings.worked({"kind": "overtime", "quantity": Decimal(quantity), "rate_paise": rate, "amount_paise": None})["amount_paise"] == amount


@pytest.mark.parametrize("row, words", [
    (dict(kind="bonus", quantity="2", rate_paise=1), "Only overtime and a shift allowance"), (dict(kind="overtime", quantity="1.234", rate_paise=1), "at most two decimals"),
    (dict(kind="overtime", quantity="745", rate_paise=1), "at most 744"), (dict(kind="shift", quantity="63", rate_paise=1), "at most 62"),
    (dict(kind="overtime", quantity="0", rate_paise=1), "more than nil"), (dict(kind="overtime", quantity="2"), "Type the rate"), (dict(kind="shift", rate_paise=5), "number of shifts"),
    (dict(kind="overtime", quantity="2", rate_paise=100_00, amount_paise=150_00), "2 hours at ₹100.00 an hour is ₹200.00, not ₹150.00.")])
def test_a_number_that_is_not_one_is_said_in_words(row, words):
    said = earnings.validate({"pf_wages": False, "esi_wages": False, "taxable": True, **row})
    assert any(words in s for s in said) and not any("An amount is required" in s for s in said), said


def test_an_amount_alone_is_still_an_answer_and_nothing_at_all_is_not():
    answered = {"kind": "overtime", "pf_wages": False, "esi_wages": False, "taxable": True}
    assert earnings.validate({**answered, "amount_paise": 500_00}) == []
    assert earnings.validate(answered) == ["An amount is required."]


@pytest.mark.parametrize("kind, wages", [("overtime", False), ("shift", True)])
def test_overtime_is_left_out_of_wages_and_a_shift_allowance_is_not(kind, wages):
    said = earnings.statutory_defaults(kind, code_governs=True, month=MONTH)
    assert (said.pf_wages, said.esi_wages, said.taxable) == (wages, wages, True)
    got = earnings.bundle([{"kind": kind, "amount_paise": 1_000_00, "quantity": "4", "rate_paise": 250_00, "pf_wages": wages, "esi_wages": wages, "taxable": True}])
    assert (got.pf_wages_paise, got.pf_excluded_paise, got.taxable_paise) == ((1_000_00, 0, 1_000_00) if wages else (0, 1_000_00, 1_000_00))
    assert got.lines == ({"kind": kind, "label": None, "amount_paise": 1_000_00, "quantity": "4", "rate_paise": 250_00},)


# ── the payslip ─────────────────────────────────────────────────

def _slip(**over):
    return {"basic_paise": 20_000_00, "one_time_earnings_paise": 8_125_00, "gross_paise": 28_125_00, "one_time_lines": [
        {"kind": "overtime", "label": None, "amount_paise": 3_125_00, "quantity": "12.50", "rate_paise": 250_00}, {"kind": "bonus", "label": "Diwali", "amount_paise": 5_000_00}], **over}


def test_the_payslip_prints_each_payment_by_name_with_its_hours():
    rows = pdf.earning_lines(_slip())
    assert ["Overtime wages (12.5 hours at Rs. 250.00 an hour)", pdf._paise_to_rupee_str(3_125_00)] in rows and ["Diwali", pdf._paise_to_rupee_str(5_000_00)] in rows
    assert not any("Bonus / Incentive" in r[0] for r in rows)


@pytest.mark.parametrize("lines", [[], [{"kind": "bonus", "label": None, "amount_paise": 1}]])
def test_a_slip_with_no_lines_or_lines_that_do_not_come_to_its_figure_prints_the_one_figure(lines):
    assert ["Bonus / Incentive / Arrears", pdf._paise_to_rupee_str(8_125_00)] in pdf.earning_lines(_slip(one_time_lines=lines))


def test_a_shift_is_said_in_shifts():
    assert overtime.in_words("shift", "1", 300_00) == "1 shift at ₹300.00 a shift" and overtime.in_words("shift", "10.00", 300_00) == "10 shifts at ₹300.00 a shift"


# ── the doors ───────────────────────────────────────────────────

@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    seams.put(monkeypatch, "payroll", "_db", lambda: db)
    monkeypatch.setattr(attendance_sheet.personal_data_access, "record", lambda *a, **k: None)
    seams.put(monkeypatch, "payroll", "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    monkeypatch.setattr(attendance_sheet.timeline_service, "log", lambda *a, **k: None)
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Kaveri Pumps"})
    db.seed("client_payroll_settings", {"id": "s", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True, "employer_pf_in_half_test": False})
    for i, name, basic in (("e1", "Asha", 20_800_00), ("e2", "Ravi", 15_000_00)):
        db.seed("payroll_employees", {"id": i, "firm_id": FIRM, "client_id": CLIENT, "name": name, "status": "active", "basic_paise": basic, "hra_percent": 0, "da_percent": 0})
    return db


def _put(rows=(), cleared=()):
    said = {"pf_wages": False, "esi_wages": False, "taxable": True}
    return P.put_one_time_earnings(OneTimeEarningsIn(client_id=CLIENT, month=MONTH, rows=[{**said, **r} for r in rows], cleared_employee_ids=list(cleared)), current_user=USER)["data"]


def _read():
    return P.get_one_time_earnings(CLIENT, MONTH, current_user=USER)["data"]["rows"]


def test_the_server_works_the_amount_and_says_when_the_rate_is_below_twice(world):
    _put([{"employee_id": "e1", "kind": "overtime", "quantity": "10", "rate_paise": 150_00}, {"employee_id": "e2", "kind": "overtime", "quantity": "4", "rate_paise": 144_24}])
    by = {r["employee_id"]: r for r in _read()}
    assert by["e1"]["amount_paise"] == 1_500_00 and by["e2"]["amount_paise"] == 576_96
    assert "Asha: overtime at ₹150.00 an hour is below ₹200.00" in by["e1"]["divergence"] and by["e2"]["divergence"] is None
    rates = P.overtime_rates(CLIENT, MONTH, current_user=USER)["data"]
    assert {r["employee_id"]: r["least_rate_paise"] for r in rates["rates"]} == {"e1": 200_00, "e2": 144_24} and "section 14" in rates["how"].lower()


def test_a_month_before_the_code_has_no_least_rate(world):
    said = P.overtime_rates(CLIENT, "2025-10", current_user=USER)["data"]
    assert said["rates"] == [] and "before 21-11-2025" in said["how"]


def test_taking_an_employees_last_payment_away_clears_it_and_touches_nobody_else(world):
    _put([{"employee_id": "e1", "kind": "bonus", "amount_paise": 5_000_00}, {"employee_id": "e2", "kind": "bonus", "amount_paise": 2_000_00}])
    assert _put(cleared=["e1"])["employees_touched"] == 1
    assert [(r["employee_id"], r["amount_paise"]) for r in _read()] == [("e2", 2_000_00)]
    with pytest.raises(HTTPException) as refused:
        _put(cleared=["stranger"])
    assert refused.value.status_code == 422 and "not on this client's roster" in refused.value.detail


def test_a_row_that_cannot_be_worked_refuses_the_whole_request_by_its_number(world):
    with pytest.raises(HTTPException) as refused:
        _put([{"employee_id": "e1", "kind": "bonus", "amount_paise": 1}, {"employee_id": "e1", "kind": "overtime", "quantity": "900", "rate_paise": 1}])
    assert refused.value.status_code == 422 and "Row 2: The number of hours" in refused.value.detail and world.rows("payroll_one_time_earnings") == []
