"""POST-A-666: the statutory bonus follows the law of its accounting year, month by month, and 2025-26 has two.

Code on Wages 2019 s. 26(1): "eight and one-third per cent. of the wages earned by the employee or one hundred rupees, whichever is higher";
s. 26(2) with S.O. 4710(E): a wage above Rs 7,000 (or the minimum wage) is taken as that; s. 27 reduces in proportion; s. 29(d) adds a ground.
The 1965 Act: 8.33 per cent. of basic plus dearness allowance. The Code commenced on 21-11-2025, inside 2025-26.
"""
from __future__ import annotations

import pytest

from domain.payroll import bonus, bonus_register
from services import bonus_register_service as svc

ACT, CODE = bonus.ACT_1965, bonus.CODE_2019


def _month(wage, *, paid=26, working=26, earned=None, name="2026-06"):
    recurring = wage * paid // working
    return bonus.MonthWage(name, recurring if earned is None else earned, recurring, paid, working)


def _year(law, months, year=None, **kw):
    kw.setdefault("working_days_in_year", 250)
    kw.setdefault("minimum_wage_monthly_paise", 7_000_00)
    return bonus.compute_year(accounting_year=year or ("2026-27" if law == CODE else "2024-25"), law=law, months=months, **kw)


def test_each_year_has_its_law_and_the_straddling_year_has_two():
    assert bonus.governing_laws("2024-25") == (ACT,) and bonus.governing_laws("2026-27") == (CODE,)
    assert set(bonus.governing_laws("2025-26")) == {ACT, CODE}


def test_the_codes_rate_is_one_twelfth_and_the_acts_is_8_33_per_cent():
    months = [_month(7_000_00)] * 12
    assert _year(CODE, months).payable_paise == 7_000_00
    assert _year(ACT, months).payable_paise == 6_997_20
    # Never a paisa short: 100.01 / 12 is 8.334...
    assert _year(CODE, [_month(1_999_99)] * 1).minimum_paise == 166_67


def test_the_year_is_added_up_from_its_months_and_not_from_todays_pay():
    months = [_month(5_000_00)] * 11 + [_month(6_500_00)]
    out = _year(CODE, months)
    assert out.wages_counted_paise == 61_500_00 and out.payable_paise == 5_125_00


def test_a_wage_above_the_ceiling_counts_as_the_ceiling_for_the_days_paid():
    out = _year(CODE, [_month(15_000_00), _month(15_000_00, paid=13)])
    assert out.wages_counted_paise == 7_000_00 + 3_500_00


def test_a_month_with_unpaid_leave_counts_what_it_paid():
    out = _year(CODE, [_month(6_500_00, paid=13)])
    assert out.wages_counted_paise == 3_250_00


def test_one_off_pay_that_is_wages_counts_up_to_the_ceiling():
    assert _year(CODE, [_month(6_000_00, earned=6_800_00)]).wages_counted_paise == 6_800_00
    assert _year(CODE, [_month(6_000_00, earned=9_000_00)]).wages_counted_paise == 7_000_00


def test_a_month_above_21000_is_left_out_and_named():
    out = _year(CODE, [_month(20_000_00, name="2026-09"), _month(22_000_00, name="2026-10")])
    assert out.eligible and out.months_counted == 1
    assert any("2026-10" in g and "no text says" in g for g in out.gaps)
    assert _year(CODE, [_month(22_000_00)]).eligible is False


@pytest.mark.parametrize("paid", range(1, 27))
def test_exactly_21000_is_within_the_limit_however_few_days_were_paid(paid):
    # 14,000 basic with half of it as dearness allowance, each rounded on the days paid as the payslip rounds it.
    basic = 14_000_00 * paid // 26
    recurring = basic + (basic + 1) // 2
    assert not bonus.MonthWage("m", recurring, recurring, paid, 26).above(bonus.ELIGIBILITY_CEILING_PAISE)
    assert _month(21_100_00, paid=paid).above(bonus.ELIGIBILITY_CEILING_PAISE)


def test_the_60_rupee_floor_for_under_fifteen_is_the_acts_alone():
    small = [_month(500_00)]
    assert _year(ACT, small, under_fifteen=True).payable_paise == 60_00
    assert _year(CODE, small, under_fifteen=True).payable_paise == 100_00


def test_the_floor_is_paid_even_past_twenty_per_cent_and_its_reduction_is_named():
    out = _year(CODE, [_month(300_00, paid=13)])
    assert out.payable_paise == 100_00 and any("section 27" in g for g in out.gaps)


def test_the_fourth_ground_forfeits_under_the_code_only():
    months = [_month(7_000_00)] * 12
    assert _year(CODE, months, disqualified_ground=bonus.CODE_ONLY_GROUND).eligible is False
    assert _year(ACT, months, disqualified_ground=bonus.CODE_ONLY_GROUND).eligible is True
    assert _year(ACT, months, disqualified_ground="fraud").eligible is False


@pytest.mark.parametrize("year, on, refused", [
    ("2024-25", "2026-01-10", "Act 1965"), ("2025-26", "2025-11-20", "21-11-2025"), ("2025-26", "2025-11-21", None), ("2026-27", "2026-06-01", None)])
def test_when_the_fourth_ground_can_be_recorded(year, on, refused):
    problem = bonus_register.ground_problem(bonus.CODE_ONLY_GROUND, year, on)
    assert (problem is None) if refused is None else (refused in problem)
    assert bonus_register.ground_problem("fraud", "2020-21", "2020-05-01") is None


# ── the year with two laws ───────────────────────────────────────────────────────────────────────────────────────────

def _both(act_wage, code_wage, **kw):
    kw.setdefault("rate_bps", 833)
    return bonus_register.build(accounting_year="2025-26", minimum_wage_monthly_paise=7_000_00, employees=[{
        "employee_id": "e1", "name": "Asha", "working_days": 250,
        "months": {ACT: [_month(act_wage)] * 12, CODE: [_month(code_wage)] * 12}}], **kw)


def test_until_the_law_is_recorded_both_figures_are_said_and_neither_is_the_bonus():
    """POST-A-998: the higher of the two was shown as the bonus until the employer's answer was recorded."""
    reg = _both(5_000_00, 7_000_00)
    line = reg.employees[0]
    assert (line.law, line.payable_paise, line.minimum_paise, line.other_law, line.other_payable_paise) == (None, None, None, None, None)
    assert len(line.questions) == 1 and "4,998" in line.questions[0] and "7,000" in line.questions[0] and "no text says" in line.questions[0]
    assert (reg.waiting_count, reg.eligible_count, reg.total_payable_paise, reg.total_minimum_paise) == (1, 0, None, None)
    assert any("Record which law" in g for g in reg.gaps)
    assert reg.as_dict()["law_question"] and len(reg.as_dict()["laws"]) == 2


def test_an_employee_neither_law_gives_a_bonus_to_waits_for_nothing():
    reg = _both(25_000_00, 25_000_00)
    assert reg.employees[0].questions == [] and (reg.excluded_count, reg.waiting_count, reg.total_payable_paise) == (1, 0, 0)


def test_the_recorded_law_is_followed_even_where_it_is_the_lower():
    reg = _both(5_000_00, 7_000_00, governing_law=ACT)
    line = reg.employees[0]
    assert (line.law, line.payable_paise, line.other_payable_paise) == (ACT, 4_998_00, 7_000_00)
    assert not any("Record which law" in g for g in reg.gaps)


def test_an_employee_one_law_leaves_out_waits_for_the_law_to_be_recorded():
    # Basic of 20,000 with 5,000 of allowances: within the limit under the Act, past it under the Code.
    line = _both(20_000_00, 25_000_00).employees[0]
    assert line.payable_paise is None and "₹0.00 under the Code on Wages" in line.questions[0]
    assert _both(20_000_00, 25_000_00, governing_law=CODE).employees[0].eligible is False


def test_a_year_with_one_law_asks_nothing():
    reg = bonus_register.build(accounting_year="2026-27", employees=[], governing_law=ACT).as_dict()
    assert reg["law_question"] is None and reg["governing_law"] is None and [law["value"] for law in reg["laws"]] == [CODE]


# ── reading a payslip under each law ─────────────────────────────────────────────────────────────────────────────────

SLIP = {"basic_paise": 10_000_00, "da_paise": 0, "hra_paise": 18_000_00, "special_allowance_paise": 0, "working_days": 26, "lop_days": 0}


def test_a_slip_under_the_code_is_read_at_the_wage_it_stored():
    out, problems = svc.month_wages({**SLIP, "pf_wages_paise": 14_000_00, "pf_wages_rule_applied": True}, "2026-06")
    assert out[CODE].earned_paise == 14_000_00 and out[ACT].earned_paise == 10_000_00 and problems == []


def test_a_slip_before_the_code_gets_the_same_arithmetic_on_its_own_components():
    out, _ = svc.month_wages({**SLIP, "pf_wages_paise": 10_000_00, "pf_wages_rule_applied": False}, "2025-06")
    assert out[CODE].earned_paise == 14_000_00, "10,000 of wages and 18,000 of house rent: 4,000 of it is deemed wages"


def test_one_off_pay_the_slip_cannot_place_is_named():
    _, before = svc.month_wages({**SLIP, "one_time_earnings_paise": 5_000_00, "one_time_pf_wages_paise": 0}, "2025-06")
    _, after = svc.month_wages({**SLIP, "pf_wages_paise": 14_000_00, "pf_wages_rule_applied": True, "one_time_pf_wages_paise": 2_000_00,
                                "one_time_earnings_paise": 2_000_00}, "2026-01")
    assert before == [CODE] and after == [ACT]


def test_the_requests_refuse_what_the_year_cannot_have():
    from models.payroll_requests import BonusDeclarationIn, BonusDisqualificationIn
    with pytest.raises(ValueError, match="either law"):
        BonusDeclarationIn(client_id="c", accounting_year="2026-27", rate_bps=833, governing_law=ACT)
    assert BonusDeclarationIn(client_id="c", accounting_year="2025-26", rate_bps=833, governing_law=ACT).governing_law == ACT
    with pytest.raises(ValueError, match="21-11-2025"):
        BonusDisqualificationIn(client_id="c", employee_id="e", accounting_year="2025-26", ground=bonus.CODE_ONLY_GROUND, dismissed_on="2025-10-01")


def test_a_leavers_bonus_follows_the_year_and_asks_which_law_where_it_has_two():
    from types import SimpleNamespace

    from services.payroll import leaver_settlement
    emp = {"basic_paise": 5_000_00, "da_percent": 0, "hra_percent": 0, "special_allowance_paise": 1_500_00}

    def ask(year, **said):
        given = {"bonus_months_worked": 12, "bonus_working_days": 250, "bonus_rate_bps": 833, "minimum_wage_monthly_paise": 7_000_00, **said}
        return leaver_settlement._leavers_bonus(emp, SimpleNamespace(bonus_accounting_year=year, **given))
    for year, paise in (("2024-25", 4_998_00), ("2026-27", 6_500_00)):
        out, waits = ask(year)
        assert (out.payable_paise, waits) == (paise, [])
    _out, waits = ask("2025-26")
    assert len(waits) == 1 and waits[0].startswith("Bonus: ") and "4,998" in waits[0] and "6,500" in waits[0]
    # What the settlement has no record of is asked, each fact once.
    _out, waits = ask("2026-27", bonus_months_worked=None, bonus_rate_bps=None)
    assert len(waits) == 2 and "How many months" in waits[0] and "what rate" in waits[1]
    _out, waits = ask("2026-27", bonus_working_days=None)
    assert len(waits) == 1 and "thirty days" in waits[0]


# ── what nobody has said is asked (POST-A-998) ─────────────────────────────────────────

def test_the_minimum_wage_is_asked_only_where_it_moves_the_bonus():
    """Section 26(2): Rs 7,000 or the minimum wage, whichever is higher. Nobody on Rs 7,000 or less turns on it."""
    low = _year(CODE, [_month(7_000_00)] * 12, minimum_wage_monthly_paise=None)
    assert (low.payable_paise, low.questions) == (7_000_00, [])
    high = _year(CODE, [_month(15_000_00)] * 12, minimum_wage_monthly_paise=None)
    assert (high.payable_paise, high.minimum_paise, high.maximum_paise, high.wages_counted_paise) == (None, None, None, None)
    assert len(high.questions) == 1 and "7,000.00 if the minimum wage" in high.questions[0] and "15,000.00" in high.questions[0]
    # Outside the law whatever the minimum wage is: an answer, and nothing to ask.
    out = _year(CODE, [_month(25_000_00)] * 12, minimum_wage_monthly_paise=None)
    assert (out.eligible, out.payable_paise, out.questions) == (False, 0, [])


def test_days_nobody_recorded_are_asked_and_never_taken_as_thirty():
    waits = _year(CODE, [_month(7_000_00)] * 12, working_days_in_year=None)
    assert waits.payable_paise is None and len(waits.questions) == 1 and "thirty days" in waits.questions[0] and "7,000.00" in waits.questions[0]
    both = _year(CODE, [_month(15_000_00)] * 12, working_days_in_year=None, minimum_wage_monthly_paise=None)
    assert len(both.questions) == 2
    forfeited = _year(CODE, [_month(7_000_00)] * 12, working_days_in_year=None, disqualified_ground="fraud")
    assert (forfeited.eligible, forfeited.questions) == (False, [])


def test_the_rate_is_asked_and_until_then_the_least_and_the_most_are_shown():
    """Section 26(3): more than the minimum is due where the allocable surplus is more, and only the employer knows the surplus."""
    def build(rate):
        return bonus_register.build(accounting_year="2026-27", minimum_wage_monthly_paise=7_000_00, rate_bps=rate, employees=[{
            "employee_id": "e1", "name": "Asha", "working_days": 250, "months": {CODE: [_month(7_000_00)] * 12}}])
    waits = build(None)
    line = waits.employees[0]
    assert (waits.rate_bps, waits.rate_is_the_statutory_minimum, waits.total_payable_paise) == (None, False, None)
    assert "section 26(1) and (3)" in waits.rate_question
    assert (line.payable_paise, line.minimum_paise, line.maximum_paise, line.questions) == (None, 7_000_00, 16_800_00, [])
    assert (waits.total_minimum_paise, waits.total_maximum_paise) == (7_000_00, 16_800_00)
    said = build(833)
    assert (said.rate_question, said.rate_is_the_statutory_minimum, said.total_payable_paise) == (None, True, 7_000_00)
    from models.payroll_requests import BonusDeclarationIn
    with pytest.raises(ValueError, match="Say the rate"):
        BonusDeclarationIn(client_id="c", accounting_year="2026-27", minimum_wage_monthly_paise=1)


@pytest.mark.parametrize("recorded, paid, expected", [
    (None, 3, None),                          # nothing recorded
    ((24, {"2026-04"}), 1, 24),               # every month paid is recorded
    ((24, {"2026-04"}), 3, None),             # two paid months have no attendance: 24 is not the year's count
    ((30, {"2026-04"}), 3, 30)])              # thirty recorded are thirty whatever else is missing
def test_attendance_of_some_months_is_the_years_only_where_it_settles_the_thirty(recorded, paid, expected):
    months = {CODE: [_month(7_000_00, name=f"2026-{4 + i:02d}") for i in range(paid)]}
    assert svc._days_if_known(recorded, months) == expected


def test_the_rules_own_illustration_takes_one_twelfth():
    """The Code on Wages (Central) Rules 2026, Appendix A: a minimum of Rs 1,04,167 beside a maximum of Rs 2,50,000 is one-twelfth of the
    12,50,000 that twenty per cent. is taken of; at 8.33 per cent. it would be Rs 1,04,125."""
    from pathlib import Path
    text = (Path(__file__).resolve().parents[3] / "docs/compliance/sources/labour-codes/code-on-wages-central-rules-2026-gsr-343e-2026-05-08.txt"
            ).read_text(encoding="utf-8")
    assert "assumed to be Rs. 1,04,167" in text
    assert round(12_50_000 / 12) == 1_04_167
