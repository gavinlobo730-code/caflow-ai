"""Gratuity is worked on the Code's wages for anyone leaving from 21-11-2025, and a leaver is settled on the pay in force
(POST-C-132 and POST-A-805, 25-12-2026).

WHAT WAS WRONG
    1. Every gratuity was on basic pay plus dearness allowance, the repealed Payment of Gratuity Act's wages. The Code on Social Security,
       2020 has governed since 21-11-2025 and defines wages once, in section 2(88): everything paid but house rent allowance and travel
       concession, and the part of those above one-half of all pay too. The Ministry of Labour's answers of 25-10-2026 (questions 106 and
       107) apply it to the whole service of anyone leaving from that day. So a settlement came out LOW for anybody with other allowances.
    2. A salary revision is a row of its own and never touches the employee's row, and the settlement read the employee's row alone: a
       leaver who had been given a raise was settled, gratuity, leave encashment and bonus, on the pay they started with.
    3. The Statutory Deductions position took gratuity from the month's payslip, so a month with loss of pay lowered it. Section 53(2)
       says the RATE of wages last drawn.
    4. A fixed-term employee whose term expired before 21-11-2025 was given the Code's one-year rule, which was not in force yet.
    5. The limit used up on an earlier employer's gratuity was taken off a covered employee's relief in every year. Section 19(2)(a) of the
       Income-tax Act, 2025 aggregates for Table Sl. No. 6 alone, so from FY 2026-27 it overstated the taxable salary.

Every figure below is worked by hand from the section, never read back from the module.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

import routers.payroll as pr
from models import payroll_requests
from services.payroll import contributions, leaver_settlement
from tests import seams
from domain.payroll import gratuity as G
from tests.e2e_harness import FakeDB, wire_e2e

ITS_CLIENTS = {"firm-1": ["client-1"]}

FIRM = "FIRM-132"
CALLER = {"firm_id": FIRM, "id": "u-1", "auth_user_id": "auth-1", "email": "ca@f.test", "role": "Partner"}

#: Basic 10,000; house rent 18,000 (180%). All pay 28,000, its half 14,000, so 4,000 of the house rent is wages: 14,000.
HOUSE_RENT_ABOVE_HALF = {"basic_paise": 10_000_00, "da_percent": 0, "hra_percent": 180}
#: Basic 20,000; a special allowance of 15,000, which no clause excludes: wages 35,000.
SPECIAL_ALLOWANCE = {"basic_paise": 20_000_00, "da_percent": 0, "hra_percent": 0, "special_allowance_paise": 15_000_00}


def _emp(**kw):
    return {"id": "e1", "firm_id": FIRM, "client_id": "CLI", "name": "Asha Kumar", "joining_date": "2016-01-01",
            "gratuity_act_covered": True, "pf_applicable": False, "status": "active", **kw}


def _grat(emp: dict, leaving: str, reading=None, **body):
    body.setdefault("gratuity_exemption_already_used_paise", 0)
    body.setdefault("on_death_or_disablement", False)
    s, grat, _ = leaver_settlement._compose_settlement(emp, payroll_requests.SettlementIn(client_id="CLI", leaving_date=leaving, **body), contributions.ClientPf(reading))
    return s, grat


# ═══ THE WAGE ═══════════════════════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("pay, wage", [(HOUSE_RENT_ABOVE_HALF, 14_000_00), (SPECIAL_ALLOWANCE, 35_000_00)])
def test_the_leaving_date_decides_the_wage(pay, wage):
    """20 November 2025 is the last day of the repealed Act's wages, the 21st the first of the Code's. Ten years either way."""
    _, before = _grat(_emp(**pay, joining_date="2015-11-01"), "2025-11-20")
    _, on_it = _grat(_emp(**pay, joining_date="2015-11-01"), "2025-11-21")
    basic = pay["basic_paise"]
    assert (before.basis, before.wages_paise, before.payable_paise) == (G.BASIS_REPEALED_ACT, basic, basic * 15 * 10 // 26)
    assert (on_it.basis, on_it.wages_paise, on_it.payable_paise) == (G.BASIS_CODE, wage, wage * 15 * 10 // 26)
    assert on_it.payable_on_basic_and_da_paise == before.payable_paise


def test_house_rent_at_or_under_half_changes_nothing():
    """Basic 20,000 and house rent 20,000: exactly half, nothing deemed, so the Code's wage is basic pay."""
    s, r = _grat(_emp(basic_paise=20_000_00, da_percent=0, hra_percent=100), "2026-12-31")
    assert r.wages_paise == 20_000_00 and r.payable_paise == r.payable_on_basic_and_da_paise
    assert not any("dearness allowance alone" in g for g in s.gaps)        # nothing to compare, so nothing is compared


def test_the_settlement_gives_the_figure_on_basic_and_da_beside_it_and_says_whose_reading_it_is():
    s, r = _grat(_emp(**HOUSE_RENT_ABOVE_HALF), "2026-12-31")
    assert r.service_years_counted == 11                                  # 01-01-2016 to 31-12-2026: ten years and 364 days
    note = next(g for g in s.gaps if "the Code's wages" in g)
    for needle in ("₹14,000.00", "₹10,000.00", "₹63,461.53", "questions 106 and 107", "not the law's own words",
                   "section 8(1) of the General Clauses Act, 1897"):
        assert needle in note, needle
    assert 10_000_00 * 15 * 11 // 26 == 63_461_53


def test_a_caller_that_forgets_the_codes_wage_is_refused_and_not_answered_on_basic_pay():
    with pytest.raises(ValueError, match="section 2\\(88\\)"):
        G.compute(basic_plus_da_paise=10_000_00, joining=date(2016, 1, 1), leaving=date(2025, 11, 21))


def test_an_employee_recorded_as_not_covered_stays_on_basic_and_da():
    """No Act fixes a wage for them, and the tax law's own formula is on salary (basic and DA)."""
    _, r = _grat(_emp(**SPECIAL_ALLOWANCE, gratuity_act_covered=False), "2026-12-31", average_last_ten_months_paise=20_000_00)
    assert r.basis == G.BASIS_NOT_COVERED and r.wages_paise == 20_000_00


def test_a_capped_gratuity_says_where_the_ceiling_comes_from():
    s, r = _grat(_emp(basic_paise=5_00_000_00, da_percent=0), "2026-12-31")
    assert r.payable_paise == 20_00_000 * 100 and G.CEILING_SOURCE in s.gaps
    s, r = _grat(_emp(basic_paise=50_000_00, da_percent=0), "2026-12-31")
    assert G.CEILING_SOURCE not in s.gaps


# ═══ THE ONE-HALF TEST'S TWO READINGS (POST-A-768) ══════════════════════════════════════════════════════════════════════════════

#: Basic 20,000 and house rent 20,000: exactly half. The employer's 12% (2,400) counted makes 22,400 of 42,400, half 21,200: 1,200 more.
PF_TURNS_IT = {"basic_paise": 20_000_00, "da_percent": 0, "hra_percent": 100, "pf_applicable": True, "eps_eligible": True}


@pytest.mark.parametrize("reading, wage, named", [(None, 20_000_00, True), (False, 20_000_00, False), (True, 21_200_00, False)])
def test_the_recorded_reading_is_followed_and_an_unrecorded_one_is_named(reading, wage, named):
    s, r = _grat(_emp(**PF_TURNS_IT), "2026-12-31", reading)
    assert r.wages_paise == wage
    assert 21_200_00 * 15 * 11 // 26 == 1_34_538_46
    said = [g for g in s.gaps if "employer's own PF contribution" in g]
    assert bool(said) is named and all("₹1,34,538.46" in g for g in said)


# ═══ THE PAY IN FORCE ═══════════════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.fixture()
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [pr])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": "CLI", "firm_id": FIRM, "financial_year_start": "2026-04-01"})
    d.seed("client_payroll_settings", {"id": "cps-1", "firm_id": FIRM, "client_id": "CLI", "payroll_enabled": True,
                                       "employer_pf_in_half_test": False})
    d.seed("payroll_employees", _emp(basic_paise=30_000_00, hra_percent=0, da_percent=0))
    return d


def _revision(db, effective: str, basic: int):
    db.seed("payroll_salary_revisions", {"id": f"rev-{effective}", "firm_id": FIRM, "client_id": "CLI", "employee_id": "e1",
                                         "effective_from": effective, "basic_paise": basic, "hra_percent": 0, "da_percent": 0,
                                         "lta_paise": 0, "medical_paise": 0, "special_allowance_paise": 0, "other_allowances_paise": 0,
                                         "reason": "increment", "source_structure_id": None})


def _preview(leaving: str) -> dict:
    out = pr.preview_settlement("e1", payroll_requests.SettlementIn(client_id="CLI", leaving_date=leaving, leave_days_encashed=30, on_retirement=False,
                                                      leave_encashment_paise=50_000_00), CALLER)
    assert out["success"] is True
    return out["data"]


def test_a_leaver_given_a_raise_is_settled_on_the_raised_pay(db):
    assert _preview("2026-12-31")["gratuity_detail"]["wages_paise"] == 30_000_00
    _revision(db, "2026-04-01", 45_000_00)
    detail = _preview("2026-12-31")["gratuity_detail"]
    assert detail["wages_paise"] == 45_000_00 and detail["payable_paise"] == 45_000_00 * 15 * 11 // 26


def test_a_raise_that_starts_after_the_employee_left_does_not_reach_them(db):
    _revision(db, "2027-01-01", 45_000_00)
    assert _preview("2026-12-31")["gratuity_detail"]["wages_paise"] == 30_000_00


def test_a_settlement_is_not_worked_on_a_pay_that_was_only_assumed(db, monkeypatch):
    """The monthly run falls back to the employee's row when the revisions cannot be read, so a run is never stopped. A settlement ends the
    employment and pays once, so the failure is raised."""
    class Down(FakeDB):
        def table(self, name):
            if name == "payroll_salary_revisions":
                raise RuntimeError("database away")
            return db.table(name)
    seams.put(monkeypatch, "payroll", "_db", lambda: Down())
    with pytest.raises(RuntimeError):
        _preview("2026-12-31")


def test_loss_of_pay_in_the_month_does_not_lower_the_gratuity(monkeypatch):
    """Section 53(2): the RATE of wages last drawn. The month's payslip is cut to 20,000; the rate is 30,000."""
    from tests.test_payroll_reports_what_it_deducted import _DB, USER, CLIENT, FIRM as POS_FIRM
    emp = _emp(id="e1", client_id=CLIENT, firm_id=POS_FIRM, basic_paise=30_000_00, hra_percent=0, da_percent=0)
    slip = {"employee_id": "e1", "run_id": "r1", "basic_paise": 20_000_00, "da_paise": 0, "gross_paise": 20_000_00}
    db = _DB({"payroll_employees": [emp], "payroll_runs": [{"id": "r1", "firm_id": POS_FIRM, "client_id": CLIENT, "month": "2026-12"}],
              "payroll_slips": [slip]})
    seams.put(monkeypatch, "payroll", "_db", lambda: db)
    row = pr.statutory_position(client_id=CLIENT, month="2026-12", current_user=USER)["data"]["rows"][0]
    assert row["basic_paise"] == 20_000_00                                # the month is still the month's
    assert row["gratuity_wages_paise"] == 30_000_00 and row["gratuity_payable_paise"] == 30_000_00 * 15 * 11 // 26


# ═══ A FIXED TERM: BEFORE THE CODE, AND LEFT EARLY ══════════════════════════════════════════════════════════════════════════════

def test_the_one_year_rule_is_the_codes_and_starts_with_it():
    emp = _emp(basic_paise=52_000_00, da_percent=0, joining_date="2023-11-01", fixed_term_employment=True)
    _, before = _grat(emp, "2025-11-20", fixed_term_contract_expired=True)
    _, after = _grat(emp, "2025-11-21", fixed_term_contract_expired=True)
    assert not before.eligible and "needed five years" in before.reasons[0]
    assert after.eligible and after.payable_paise == 60_000_00             # two years at 30,000


def test_a_fixed_term_employee_who_left_early_is_shown_both_readings_and_paid_on_the_one_the_ca_records():
    emp = _emp(basic_paise=52_000_00, da_percent=0, joining_date="2024-06-01", fixed_term_employment=True)
    s, r = _grat(emp, "2026-06-15")                                        # two years; the term not said to have expired
    assert not r.eligible and r.payable_paise == 0
    assert "₹60,000.00" in r.reasons[0] and "questions 76 and 99" in r.reasons[0] and r.reasons[0] in s.gaps
    s, r = _grat(emp, "2026-06-15", fixed_term_one_year_though_left_early=True)
    assert r.eligible and r.one_year_before_expiry and r.payable_paise == 60_000_00 and G.FIXED_TERM_EARLY_BASIS in s.gaps


def test_the_choice_does_not_reach_anybody_else():
    """Not somebody with no fixed term recorded, not under a year, and not before the Code."""
    base = dict(basic_paise=52_000_00, da_percent=0, joining_date="2024-06-01")
    assert not _grat(_emp(**base), "2026-06-15", fixed_term_one_year_though_left_early=True)[1].eligible
    early = _emp(**{**base, "joining_date": "2025-12-01"}, fixed_term_employment=True)
    _, r = _grat(early, "2026-06-15", fixed_term_one_year_though_left_early=True)
    assert not r.eligible and "at least one year" in r.reasons[0]
    assert not _grat(_emp(**{**base, "joining_date": "2023-06-01"}, fixed_term_employment=True), "2025-11-20",
                     fixed_term_one_year_though_left_early=True)[1].eligible


# ═══ THE TAX RELIEF ═════════════════════════════════════════════════════════════════════════════════════════════════════════════

def test_the_relief_is_on_the_same_wage_so_a_statutory_gratuity_is_fully_relieved():
    _, r = _grat(_emp(**HOUSE_RENT_ABOVE_HALF), "2026-12-31")
    assert r.exempt_paise == r.payable_paise and r.taxable_paise == 0


def test_an_earlier_employers_gratuity_reduces_a_covered_employees_relief_only_under_the_1961_act():
    """52,000 a month for ten years is 3,00,000. 18,00,000 used earlier leaves 2,00,000 of the limit, where the limit is aggregated."""
    emp = _emp(basic_paise=52_000_00, da_percent=0)
    used = dict(gratuity_exemption_already_used_paise=18_00_000 * 100)
    _, old = _grat(emp, "2026-03-31", **used)                              # FY 2025-26: §10(10), second proviso
    assert (old.payable_paise, old.exempt_paise, old.taxable_paise) == (300_000_00, 200_000_00, 100_000_00)
    s, new = _grat({**emp, "joining_date": "2016-06-01"}, "2026-06-30", **used)   # FY 2026-27: section 19(1) Sl. No. 5
    assert (new.payable_paise, new.exempt_paise, new.taxable_paise) == (300_000_00, 300_000_00, 0)
    assert any("not taken off here" in g and "Sl. No. 6" in g for g in s.gaps)


def test_the_lifetime_limit_still_reaches_an_employee_who_is_not_covered():
    emp = _emp(basic_paise=52_000_00, da_percent=0, gratuity_act_covered=False, joining_date="2016-06-01")
    _, r = _grat(emp, "2026-06-30", gratuity_exemption_already_used_paise=19_00_000 * 100, average_last_ten_months_paise=52_000_00)
    assert r.exempt_paise == 100_000_00                                    # what is left of 20,00,000; the formula gives 2,60,000


def test_the_lifetime_question_is_asked_only_where_it_changes_the_answer():
    """And where it does, no settlement is worked out until it is answered (POST-A-998): the full limit was taken until then."""
    emp = _emp(basic_paise=52_000_00, da_percent=0)
    with pytest.raises(HTTPException) as refused:
        _grat(emp, "2026-03-31", gratuity_exemption_already_used_paise=None)
    assert refused.value.status_code == 422 and "How much gratuity was exempted at an earlier employer?" in refused.value.detail
    assert _grat(emp, "2026-12-31", gratuity_exemption_already_used_paise=None)[1].exempt_paise > 0


def test_death_or_disablement_is_asked_only_where_the_years_are_short():
    """Section 53(1) waives the five years for it. A tick nobody made was read as "no", and nothing was shown as payable."""
    short = _emp(basic_paise=52_000_00, da_percent=0, joining_date="2024-06-01")
    with pytest.raises(HTTPException) as refused:
        _grat(short, "2026-06-15", on_death_or_disablement=None)
    assert "Did the employment end by death or disablement? After 2 completed year(s)" in refused.value.detail and "₹60,000.00" in refused.value.detail
    assert _grat(short, "2026-06-15", on_death_or_disablement=True)[1].payable_paise == 60_000_00
    assert _grat(short, "2026-06-15", on_death_or_disablement=False)[1].payable_paise == 0
    assert _grat(_emp(basic_paise=52_000_00, da_percent=0), "2026-06-15", on_death_or_disablement=None)[1].eligible, "ten years: it changes nothing"


def test_a_loan_the_record_shows_is_asked_about_before_the_last_payment_is_worked_out(db):
    loan = {"id": "l1", "firm_id": FIRM, "client_id": "CLI", "employee_id": "e1", "principal_paise": 50_000_00, "outstanding_paise": 20_000_00,
            "monthly_instalment_paise": 5_000_00, "closed_on": None}
    db.seed("payroll_loans", loan)
    db.seed("payroll_loans", {**loan, "id": "l2", "employee_id": "someone-else", "outstanding_paise": 9_00_000_00})
    ask = {"leaving_date": "2026-12-31", "client_id": "CLI", "salary_to_last_day_paise": 30_000_00}
    with pytest.raises(HTTPException) as refused:
        pr.preview_settlement("e1", payroll_requests.SettlementIn(**ask), CALLER)
    assert "How much of the staff loan is being recovered? The record shows ₹20,000.00 still owed." in refused.value.detail
    paid = lambda n: pr.preview_settlement("e1", payroll_requests.SettlementIn(**ask, loans_outstanding_paise=n), CALLER)["data"]["totals"]["net_payable_paise"]  # noqa: E731
    assert paid(0) - paid(20_000_00) == 20_000_00


def test_a_settlement_names_every_fact_its_tax_waits_for_in_one_answer(db):
    """A blank average of the last ten months was sent as nil by the screen, and the leave pay of a person who retired was then taxed in full."""
    ask = {"leaving_date": "2026-12-31", "client_id": "CLI", "leave_days_encashed": 30, "leave_encashment_paise": 50_000_00}
    with pytest.raises(HTTPException) as refused:
        pr.preview_settlement("e1", payroll_requests.SettlementIn(**ask), CALLER)
    assert "Is the leave paid out on retirement" in refused.value.detail
    with pytest.raises(HTTPException) as refused:
        pr.preview_settlement("e1", payroll_requests.SettlementIn(**ask, on_retirement=True), CALLER)
    assert refused.value.detail.count("?") == 2 and "last ten months" in refused.value.detail and "exempted before" in refused.value.detail
    done = pr.preview_settlement("e1", payroll_requests.SettlementIn(**ask, on_retirement=True, average_last_ten_months_paise=30_000_00,
                                                                     leave_exemption_already_used_paise=0), CALLER)["data"]
    (leave,) = [c for c in done["components"] if c["label"] == "Leave encashment"]
    assert leave["exempt_paise"] == 30_000_00 and leave["taxable_paise"] == 20_000_00
