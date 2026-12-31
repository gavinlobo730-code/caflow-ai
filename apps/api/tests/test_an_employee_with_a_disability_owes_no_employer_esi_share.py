"""POST-A-746: the employer's ESI share is not charged for an employee with a disability, for up to three years.

Rule 19(2) of the Code on Social Security (Central) Rules, 2026 (G.S.R. 344(E), stored): for a person with disability under the
Rights of Persons with Disabilities Act 2016 or the National Trust Act 1999, "the employer shall not be required to pay employer's
share of contribution up to a maximum period of three years or for such period as may be specified by the Central Government, from
the date of commencement of the contribution period". The start is the date the CA records (migration 847).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from domain.payroll import esi_disability as ed

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"


def test_the_rule_says_what_the_module_holds():
    text = " ".join((SOURCES / "social-security-central-rules-gsr-344e-2026-05-08.txt").read_text(encoding="utf-8").split())
    assert ("the employer shall not be required to pay employer‘s share of contribution up to a maximum period of three years or "
            "for such period as may be specified by the Central Government, from the date of commencement of the contribution "
            "period") in text
    assert ed.RELIEF_MONTHS == 36


@pytest.mark.parametrize("ym, expected", [
    ((2026, 9), False), ((2026, 10), True), ((2027, 3), True), ((2029, 9), True), ((2029, 10), False), ((2031, 1), False),
])
def test_three_years_of_wage_months_from_the_recorded_start(ym, expected):
    assert ed.relieved("2026-10-01", *ym) is expected


def test_nothing_recorded_relieves_nothing():
    assert ed.relieved(None, 2026, 10) is False and ed.relieved("", 2026, 10) is False and ed.relieved("not a day", 2026, 10) is False


def test_the_month_after_the_three_years_names_the_longer_period_that_is_not_held():
    said = ed.ended_gap("Meera", "2026-10-01", 2029, 10)
    assert said.startswith("Meera: ") and "ended with September 2029" in said and "specified by the Central Government" in said
    assert ed.ended_gap("Meera", "2026-10-01", 2029, 9) is None and ed.ended_gap("Meera", "2026-10-01", 2029, 11) is None


def _emp(**kw):
    return {**dict(id="E1", name="Meera", basic_paise=18_000_00, da_percent=0, hra_percent=0, pf_applicable=False,
                   esi_applicable=True, pt_applicable=False), **kw}


def test_the_slip_charges_no_employer_share_in_a_relieved_month_and_keeps_the_employees():
    from services.payroll.slip_engine import _compute_slip
    relieved = _compute_slip(_emp(esi_disability_relief_from="2026-10-01"), fy="2026-27", pt_month=11)
    ordinary = _compute_slip(_emp(), fy="2026-27", pt_month=11)
    assert ordinary["esi_employer_paise"] > 0
    assert relieved["esi_employer_paise"] == 0
    assert relieved["esi_employee_paise"] == ordinary["esi_employee_paise"] > 0


def test_a_month_before_the_start_is_charged_as_before():
    from services.payroll.slip_engine import _compute_slip
    before = _compute_slip(_emp(esi_disability_relief_from="2026-10-01"), fy="2026-27", pt_month=9)
    assert before["esi_employer_paise"] == _compute_slip(_emp(), fy="2026-27", pt_month=9)["esi_employer_paise"] > 0


def test_the_run_names_the_end_of_the_three_years_once_for_an_insured_employee():
    from services.payroll import contributions
    emps = [_emp(esi_disability_relief_from="2026-10-01"), _emp(id="E2", name="Not insured", esi_applicable=False,
                                                              esi_disability_relief_from="2026-10-01"), _emp(id="E3", name="Asha")]
    (gap,) = contributions._esi_disability_gaps(emps, "2029-10")
    assert gap.startswith("Meera: ")
    assert contributions._esi_disability_gaps(emps, "2029-09") == []


def test_the_employee_models_take_the_date_and_an_edit_may_clear_it():
    from models.payroll import EmployeeIn, EmployeeUpdateIn
    assert "esi_disability_relief_from" in EmployeeIn.model_fields
    assert EmployeeUpdateIn(esi_disability_relief_from="2026-10-01").esi_disability_relief_from == "2026-10-01"
    assert "esi_disability_relief_from" in EmployeeUpdateIn.CLEARABLE
    with pytest.raises(ValueError):
        EmployeeUpdateIn(esi_disability_relief_from="31-10-2026")
