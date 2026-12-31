"""POST-A-768: whether the employer's own PF contribution counts toward the one-half in the definition of wages.

Code on Social Security s.2(88), first proviso: the test is on "payments made by the employer to the employee". The Ministry of Labour's
Additional FAQs of 16-03-2026, question 1, count the contribution. Both are worked out, the employer records which one is followed, and until
then the Code's own words are used and the run says so. Overtime, sub-clause (h), is a kind of its own.
"""
from __future__ import annotations

import pytest

from domain.payroll import one_time_earnings as ote
from domain.payroll import wage_base
from routers import payroll
from services.payroll import contributions, slip_engine
from tests import seams
from tests import stores

FIRM, CLIENT = "f1", "c1"
#: 10,000 basic and 9,000 house rent: exclusions of 9,000 against a half of 9,500, so nothing is added back until the employer's
#: 1,200 is counted: 10,200 against a half of 10,100, and 100 is deemed wages.
EMP = {"id": "e1", "name": "Asha", "basic_paise": 10_000_00, "hra_percent": 90, "da_percent": 0, "pf_applicable": True, "esi_applicable": True}


def _slip(counted=False, emp=EMP, fy="2026-27", month=6, **kw):
    return slip_engine._compute_slip(emp, None, fy=fy, pt_month=month, client_pf=contributions.ClientPf(counted), **kw)


def test_the_contribution_raises_the_wage_by_half_of_it_past_the_half():
    left = wage_base.compute(wage_components_paise=10_000_00, excluded_components_paise=9_000_00, fy_label="2026-27", month=6)
    with_it = wage_base.compute(wage_components_paise=10_000_00, excluded_components_paise=9_000_00, fy_label="2026-27", month=6,
                                employer_pf_paise=1_200_00)
    assert (left.wages_paise, with_it.wages_paise) == (10_000_00, 10_100_00)
    assert with_it.total_remuneration_paise == 20_200_00 and with_it.excluded_paise == 10_200_00


def test_the_code_alone_is_used_until_the_employer_says_and_both_are_on_the_slip():
    slip = _slip()
    assert slip["pf_wages_paise"] == 10_000_00 and slip["pf_wages_other_reading_paise"] == 10_100_00
    assert slip["pf_wages_employer_pf_counted"] is False
    assert slip["pf_employee_paise"] == 1_200_00


def test_the_ministrys_reading_moves_pf_and_esi_together():
    left, counted = _slip(), _slip(counted=True)
    assert counted["pf_wages_paise"] == 10_100_00 and counted["pf_wages_other_reading_paise"] == 10_000_00
    assert counted["pf_wages_employer_pf_counted"] is True
    assert counted["pf_employee_paise"] == 1_212_00
    assert counted["esi_employee_paise"] >= left["esi_employee_paise"]
    assert counted["esi_employer_paise"] > left["esi_employer_paise"]


@pytest.mark.parametrize("emp", [
    {**EMP, "hra_percent": 40},            # well under the half either way
    {**EMP, "pf_applicable": False},       # no contribution to count
])
def test_nothing_is_said_where_the_two_readings_agree(emp):
    slip = _slip(emp=emp)
    assert slip["pf_wages_other_reading_paise"] is None and slip["pf_wages_employer_pf_counted"] is None
    assert contributions._half_test_gap([{**slip, "employee_id": "e1"}], {"e1": "Asha"}, None) == []


def test_a_month_before_the_code_is_untouched():
    slip = _slip(counted=True, fy="2025-26", month=10)
    assert slip["pf_wages_paise"] == 10_000_00 and slip["pf_wages_other_reading_paise"] is None


def test_a_one_off_commission_and_the_contribution_are_counted_together():
    ot = ote.bundle([{"kind": "commission", "amount_paise": 2_000_00, "pf_wages": False, "esi_wages": False, "taxable": True}])
    slip = _slip(one_time=ot)
    # 11,000 excluded against 10,500: 500 deemed, wage 10,500, employer 1,260. Counted: 12,260 against 11,130, so 1,130.
    assert slip["pf_wages_paise"] == 10_500_00 and slip["pf_wages_other_reading_paise"] == 11_130_00


def test_the_run_names_the_question_once_until_it_is_answered():
    slips = [{**_slip(), "employee_id": "e1"}, {**_slip(), "employee_id": "e2"}]
    gap = contributions._half_test_gap(slips, {"e1": "Asha", "e2": "Ravi"}, None)
    assert len(gap) == 1
    assert "Asha and 1 other" in gap[0] and "10,000" in gap[0] and "10,100" in gap[0] and "16-03-2026" in gap[0]
    assert contributions._half_test_gap(slips, {}, False) == []
    stale = contributions._half_test_gap(slips, {}, True)
    assert len(stale) == 1 and "Recompute" in stale[0]


def test_the_employers_answer_is_recorded_read_back_and_cleared(monkeypatch):
    seams.put(monkeypatch, "payroll", "assert_client_access", lambda *a, **k: None)
    stores.CLIENT_PAYROLL_SETTINGS.hold({})
    user = {"firm_id": FIRM, "id": "u1", "role": "Partner"}
    from models.payroll import PayrollSettingsIn
    assert payroll.payroll_wage_definition(CLIENT, current_user=user)["data"]["employer_pf_in_half_test"] is None
    for value in (True, False, None):
        out = payroll.put_payroll_settings(PayrollSettingsIn(client_id=CLIENT, employer_pf_in_half_test=value), current_user=user)
        assert out["success"] is True
        assert payroll.payroll_wage_definition(CLIENT, current_user=user)["data"]["employer_pf_in_half_test"] is value


def test_each_answer_carries_the_text_it_rests_on():
    assert {r["value"] for r in wage_base.EMPLOYER_PF_READINGS} == {True, False}
    assert all(r["source"] and r["label"] for r in wage_base.EMPLOYER_PF_READINGS)


def test_overtime_is_a_kind_the_code_leaves_out_and_counts_toward_the_half():
    d = ote.statutory_defaults("overtime", 1, code_governs=True)
    assert (d.pf_wages, d.esi_wages, d.taxable) == (False, False, True) and "2(88)(h)" in d.reason
    row = {"kind": "overtime", "amount_paise": 3_000_00, "pf_wages": False, "esi_wages": False, "taxable": True}
    assert ote.bundle([row]).pf_excluded_paise == 3_000_00
    assert ote.validate({**row}) == []


def test_overtime_before_the_code_follows_the_interval_test_for_esi():
    d = ote.statutory_defaults("overtime", 1)
    assert (d.pf_wages, d.esi_wages) == (False, True)
