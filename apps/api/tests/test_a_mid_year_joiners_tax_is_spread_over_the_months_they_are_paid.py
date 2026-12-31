"""A mid-year joiner's year's tax is deducted across the months this employer pays them (POST-A-876, found 25-12-2026).

WHAT WAS WRONG
    `_months_remaining_for_spread` divided the year's outstanding tax by twelve less the months this employer had paid, whatever
    the joining date. For an employee who JOINED in October the estimate was right (six months of salary) and the divisor was
    not: Rs 3,00,000 a month from October is Rs 18,00,000 in the year, the year's tax is Rs 1,50,800, and each of the six months
    was withheld one twelfth of it, Rs 12,566.66. By the March salary Rs 75,400 had been deducted and the other half never was.
    The projection screen had the same employee down for twelve months of pay, April to September included.

WHICH TEXT SETTLES IT (read 25-12-2026, docs/compliance/sources/income-tax/)
    s.192(1) of the Income-tax Act 1961: tax is deducted "on the amount payable at the average rate of income-tax ... on the
    estimated income of the assessee under this head for that financial year", and s.2(10) makes the average rate the tax on the
    income divided by the income. So the whole of the year's tax is deducted across the payments made in the year, and a joiner is
    paid for the months from joining to March. s.392(1) and s.2(16) of the Income-tax Act 2025 say the same for a tax year.

WHAT DID NOT CHANGE
    An employee employed all year, or whose joining date is not known, is spread over twelve less the months paid, as before: a
    client that came over part-way through a year records what was paid earlier as an opening position.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from routers import payroll as P
from services.payroll import slip_engine, slip_inputs
from tests import seams

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
FIRM, CLIENT, EMP = "F1", "C1", "e1"
ITS_CLIENTS = {FIRM: [CLIENT]}


def _flat(name: str) -> str:
    text = (SOURCES / name).read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", text.replace("“", '"').replace("”", '"'))


# ── the texts ───────────────────────────────────────────────────────────────

def test_section_192_1_deducts_at_the_average_rate_on_the_years_estimated_income():
    act = _flat("ita-1961-pages-0701-0800.txt")
    assert ('shall, at the time of payment, deduct income-tax on the amount payable at the average rate of income-tax computed on '
            'the basis of the rates in force for the financial year in which the payment is made, on the estimated income of the '
            'assessee under this head for that financial year.') in act
    assert ('(10) "average rate of income-tax" means the rate arrived at by dividing the amount of income-tax calculated on the '
            'total income, by such total income') in _flat("ita-1961-pages-0001-0100.txt")


def test_the_2025_act_says_the_same_for_a_tax_year():
    act = _flat("income-tax-act-2025.txt")
    assert re.search(r'shall deduct income-tax on the amount payable and this deduction .{0,60}shall be made at the time of such '
                     r'payment at the average rate of income-tax computed on the basis of the rates in force for the tax year in '
                     r'which the payment is made, on the estimated income of the assessee under this head for such year\.', act)
    assert ('(16) "average rate of income-tax" means the rate arrived at by dividing the amount of income-tax calculated on the '
            'total income, by such total income') in act


# ── the divisor ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("paid,employed,months", [
    (0, 6, 6),      # an October joiner's first month: six payments to come
    (2, 6, 4),      # two months paid, four to come
    (5, 6, 1),      # March
    (7, 6, 1),      # more paid than the joining date allows is a data fault, never a divisor of nil
    (0, 12, 12),    # employed all year, nothing on file here: twelve, as before
    (8, 12, 4),
    (0, 0, 1),
])
def test_the_spread_is_the_months_this_employer_pays_less_the_months_paid(paid, employed, months):
    assert slip_engine._months_remaining_for_spread(paid, employed) == months


def test_an_employee_employed_all_year_or_of_unknown_joining_date_is_spread_over_twelve_as_before():
    assert slip_engine._months_remaining_for_spread(0) == 12 and slip_engine._months_remaining_for_spread(8) == 4
    assert slip_inputs._months_employed_in_fy(None, "2026-27") == 12 and slip_inputs._months_employed_in_fy("2019-06-01", "2026-27") == 12


# ── the engine ─────────────────────────────────────────────────────────────

def _emp(**over):
    base = {"id": EMP, "name": "Asha", "basic_paise": 300_000_00, "hra_percent": 0, "da_percent": 0, "lta_paise": 0,
            "medical_paise": 0, "special_allowance_paise": 0, "other_allowances_paise": 0, "pf_applicable": False,
            "esi_applicable": False, "pt_applicable": False, "joining_date": "2026-10-01"}
    base.update(over)
    return base


# Rs 3,00,000 a month from October: Rs 18,00,000 less the Rs 75,000 standard deduction is Rs 17,25,000. New regime, FY 2026-27:
# 4-8 lakh at 5% is 20,000, 8-12 at 10% is 40,000, 12-16 at 15% is 60,000, and 1,25,000 at 20% is 25,000: Rs 1,45,000, and the 4%
# cess makes Rs 1,50,800.
YEARS_TAX = 150_800_00


def test_an_october_joiner_is_withheld_a_sixth_of_the_years_tax_each_month_and_all_of_it_by_march():
    deducted, gross, months = 0, 0, 0
    for month in (10, 11, 12, 1, 2, 3):
        slip = slip_engine._compute_slip(_emp(), None, fy="2026-27", pt_month=month, tds_already_deducted_paise=deducted,
                               months_already_paid=months, gross_already_paid_paise=gross, months_employed_in_fy=6)
        if month == 10:
            assert slip["tds_paise"] == YEARS_TAX // 6 == 25_133_33, "it was 12,566.66, a twelfth, until 25-12-2026"
        deducted, gross, months = deducted + slip["tds_paise"], gross + slip["gross_paise"], months + 1
    assert gross == 1_800_000_00
    assert YEARS_TAX - 6 < deducted <= YEARS_TAX, "the whole of the year's tax, to within the paise lost in six divisions"


def test_an_employee_employed_all_year_is_withheld_exactly_as_before():
    # Rs 36,00,000 less 75,000 is 35,25,000: 20,000 + 40,000 + 60,000 + 80,000 + 1,00,000 + 30% of 11,25,000 (3,37,500)
    # is 6,37,500, and the cess makes Rs 6,63,000: Rs 55,250 a month.
    slip = slip_engine._compute_slip(_emp(joining_date="2020-04-01"), None, fy="2026-27", pt_month=4, months_employed_in_fy=12)
    assert slip["tds_paise"] == 55_250_00


def test_a_joiner_with_an_opening_position_is_spread_over_what_is_left_of_their_own_months():
    """Joined in June (ten months), the client came over in October with four months paid elsewhere: six payments are left."""
    slip = slip_engine._compute_slip(_emp(joining_date="2026-06-01"), None, fy="2026-27", pt_month=10, tds_already_deducted_paise=0,
                           months_already_paid=4, gross_already_paid_paise=1_200_000_00, months_employed_in_fy=10)
    # Rs 30,00,000 less 75,000 is 29,25,000: 3,00,000 on the first 24 lakh and 30% of 5,25,000 (1,57,500) is 4,57,500; with
    # cess Rs 4,75,800, none of it yet deducted, over the six months left.
    assert slip["tds_paise"] == 475_800_00 // 6


# ── the run and the projection ──────────────────────────────────────────────────

@pytest.fixture()
def world(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core.auth import get_current_user
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    seams.put(monkeypatch, "payroll", "_db", lambda: db)
    app = FastAPI()
    app.include_router(P.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": FIRM, "role": "Partner", "email": "p@f1.test"}
    db.seed("payroll_employees", {**_emp(), "firm_id": FIRM, "client_id": CLIENT, "status": "active", "is_active": True})
    return TestClient(app), db


def _projection(client):
    got = client.get("/api/payroll/tds-projection", params={"client_id": CLIENT, "employee_id": EMP, "financial_year": "2026-27"})
    assert got.status_code == 200, got.text
    return got.json()["data"]


def test_the_projection_shows_no_pay_before_the_joining_month_and_the_years_own_totals(world):
    client, _db = world
    d = _projection(client)
    before = [m for m in d["months"] if m["month"] < "2026-10"]
    after = [m for m in d["months"] if m["month"] >= "2026-10"]
    assert len(before) == 6 and all(m["before_joining"] and not m["actual"] and not m["opening"] for m in before)
    assert all(m["gross_paise"] is None and m["tds_paise"] is None for m in before), "nothing is paid, and nothing is projected"
    assert len(after) == 6 and all(not m["before_joining"] and m["gross_paise"] == 300_000_00 for m in after)
    assert d["projected_monthly_paise"] == 25_133_33
    assert d["estimated_annual_gross_paise"] == 1_800_000_00, "six months of pay: it was twelve"
    assert d["estimated_annual_tds_paise"] == 25_133_33 * 6


def test_an_employee_employed_all_year_has_no_month_before_joining(world):
    client, db = world
    db.rows("payroll_employees")[0]["joining_date"] = "2020-04-01"
    d = _projection(client)
    assert not any(m["before_joining"] for m in d["months"]) and len(d["months"]) == 12
    assert d["projected_monthly_paise"] == 55_250_00 and d["estimated_annual_gross_paise"] == 3_600_000_00


def test_the_projection_and_the_engine_give_one_figure_for_the_joiners_first_month(world):
    client, _db = world
    slip = slip_engine._compute_slip(_emp(), None, fy="2026-27", pt_month=10, months_employed_in_fy=6)
    assert _projection(client)["projected_monthly_paise"] == slip["tds_paise"]
