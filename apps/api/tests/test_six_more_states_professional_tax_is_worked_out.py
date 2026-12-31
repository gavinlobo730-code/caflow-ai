"""Andhra Pradesh, Telangana, Tripura, Jharkhand, Madhya Pradesh and Punjab: professional tax is worked out from each State's own text (POST-A-935).

WHAT WAS WRONG
    A payroll with staff in any of the six deducted nothing and named the gap on every run, although the six texts had been stored since 27-12-2026.

WHAT IS HELD
    * each amount is the text's own (`_text` reads the stored file), and Andhra Pradesh's and Telangana's leave bonus out of the salary the table is read on;
    * Jharkhand and Madhya Pradesh go by the YEAR's salary and Punjab by the year's taxable income: twelve months add up to the State's own yearly figure, a
      raise is put right in March and never before, a month up to Rs 15,000 is nil in Jharkhand, and a person who joins part-way pays for the months worked;
    * the run reads this year's released payslips and nobody else's, says when it could not, and names a Punjab employee whose age is not known;
    * the calendar carries the dates a text gives, and says the two it does not; one month's payment does not close a quarter or a year.
"""
from __future__ import annotations

import calendar
from datetime import date
from pathlib import Path

import pytest

import routers.payroll as payroll
from services.payroll import run_builder, slip_engine
from domain import compliance_engine as ce
from domain.payroll import handoff
from domain.payroll import professional_tax as pt
from domain.payroll import yearly_professional_tax as yearly
from services import compliance_obligation_service as ob
from services import pt_payment_closes_obligation as closes
from services import yearly_professional_tax_service as svc
from tests.e2e_harness import FakeDB, wire_e2e

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "state-professional-tax"
FIRM, CLIENT, FY = "firm-1", "client-1", "2026-27"
MONTHS = [f"{2026 if m >= 4 else 2027}-{m:02d}" for m in (4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3)]


def _text(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def _last(month: str) -> date:
    year, mon = int(month[:4]), int(month[5:7])
    return date(year, mon, calendar.monthrange(year, mon)[1])


# ── the texts ────────────────────────────────────────────────────────────────

def test_each_figure_is_the_texts_own():
    for name in ("andhra-pradesh-pt-act-1987.txt", "telangana-pt-act-1987.txt"):
        act = _text(name)
        assert "Up to 15,000" in act and "From 15,001 to 20,000" in act and "Above 20,000" in act and "not include bonus in any form and on any account" in act
    tripura = _text("tripura-pt-rates-2018-07-25.txt")
    assert "monthly gross income" in tripura and "Up to Rs. 7,500/-" in tripura and "Rs. 150/- per" in tripura and "Rs. 208/- per" in tripura
    assert "7,501" in _text("tripura-pt-rates-corrigendum-2018-10-30.txt")
    mp = _text("madhya-pradesh-pt-amendment-act-20-of-2018-schedule.txt")
    assert "Rupees 166 per month for eleven months and rupees 174 for twelfth month" in mp and "Rupees 208 per month for eleven months and rupees 212 for twelfth month" in mp
    assert "exceed rupees 2,25,000 but does not exceed rupees 3,00,000 Rupees 1500 (Rupees 125 per month)" in mp and "1st April, 2018" in mp
    jharkhand = _text("jharkhand-pt-act-2011-gazette.txt")
    assert "up to Rs 3,00,000 nil; to 5,00,000 Rs 1,200; to 8,00,000 Rs 1,800; to 10,00,000 Rs 2,100" in jharkhand
    assert "exceeds fifteen thousand a month" in jharkhand and "does not include bonus in any form" in jharkhand
    punjab = _text("punjab-state-development-tax-act-2018.txt")
    assert "Rs. 200/- per month" in punjab and "Senior citizens shall, however, be exempted" in punjab and "does not include any form of bonus or gratuity" in punjab
    assert "exceeds the maximum amount which is not chargeable to Income Tax by the amount of tax payable by him under this Act" in punjab


@pytest.mark.parametrize("state, rupees, tax", [
    ("AP", 15_000, 0), ("AP", 15_001, 150), ("AP", 20_000, 150), ("AP", 20_001, 200), ("TG", 15_000, 0), ("TG", 20_000, 150), ("TG", 90_000, 200),
    ("TR", 7_500, 0), ("TR", 7_501, 150), ("TR", 15_000, 150), ("TR", 15_001, 208)])
def test_the_three_that_go_by_the_month(state, rupees, tax):
    assert pt.monthly_tax(state, rupees * 100, month=8, on=date(2026, 8, 31)) == tax * 100
    assert not pt.classify_state(state).is_gap


def test_a_year_is_the_months_the_state_prints():
    for state, held in yearly.YEAR_SCHEDULES.items():
        for schedule in held:
            limits = [b.up_to_paise for b in schedule.bands]
            assert limits[-1] is None and limits[:-1] == sorted(set(limits[:-1])) and (SOURCES / schedule.text).is_file(), state
            assert all(b.each_month_paise * 11 + b.twelfth_month_paise == b.year_paise and b.twelfth_month_paise >= b.each_month_paise for b in schedule.bands), state
            assert all(b.year_paise <= 2_500_00 for b in schedule.bands), "Article 276(2)"
    assert not set(yearly.YEAR_SCHEDULES) & set(pt.BUILT_IN_SCHEDULES), "a State is worked out one way"


# ── a year of payslips ───────────────────────────────────────────────────────

def _year(state, *monthly_rs, start=0, bonus=None, **emp):
    """What twelve payslips take, each reading what the ones before it took; `bonus` is {month number: rupees}."""
    from domain.payroll.one_time_earnings import Bundle
    paid, gross, out = yearly.PaidSoFar(), 0, []
    pay = list(monthly_rs) if len(monthly_rs) > 1 else list(monthly_rs) * 12
    months = MONTHS[start:]
    for n, month in enumerate(months):
        on, extra = _last(month), (bonus or {}).get(int(month[5:7]), 0) * 100
        slip = slip_engine._compute_slip(
            {"id": "E1", "basic_paise": pay[start + n] * 100, "pt_applicable": True, "pt_state": state, **emp}, fy=FY, pt_month=on.month, pt_on=on,
            months_already_paid=n, gross_already_paid_paise=gross, months_employed_in_fy=len(months), pt_so_far=paid,
            one_time=Bundle(total_paise=extra, taxable_paise=extra, lines=({"kind": "bonus", "amount_paise": extra},)) if extra else None)
        out.append(slip["pt_paise"] // 100)
        gross += slip["gross_paise"]
        schedule = yearly.schedule_on(state, on)
        if schedule:
            paid = yearly.PaidSoFar(paid.months + int(yearly.month_is_charged(schedule, slip["gross_paise"] - extra)), paid.paid_paise + slip["pt_paise"],
                                    paid.not_salary_paise + extra)
    return out


@pytest.mark.parametrize("state, monthly, months, year", [
    ("MP", 18_750, [0] * 12, 0), ("MP", 18_751, [125] * 12, 1_500), ("MP", 25_000, [125] * 12, 1_500), ("MP", 25_001, [166] * 11 + [174], 2_000),
    ("MP", 33_334, [208] * 11 + [212], 2_500), ("JH", 25_000, [0] * 12, 0), ("JH", 25_001, [100] * 12, 1_200), ("JH", 41_667, [150] * 12, 1_800),
    ("JH", 66_667, [175] * 12, 2_100), ("JH", 83_334, [208] * 11 + [212], 2_500)])
def test_the_years_salary_decides_and_the_months_add_up_to_it(state, monthly, months, year):
    taken = _year(state, monthly)
    assert taken == months and sum(taken) == year


def test_a_raise_is_put_right_in_march_and_never_given_back():
    raised = _year("MP", *[22_000] * 6, *[40_000] * 6)
    assert raised[:6] == [125] * 6 and raised[6:11] == [166] * 5 and sum(raised) == 2_000
    cut = _year("MP", *[60_000] * 6, *[5_000] * 6)
    assert min(cut) >= 0 and cut[:3] == [208] * 3, "the band of the day"
    assert cut[-1] == 0 and sum(cut) <= 2_500


def test_a_month_up_to_fifteen_thousand_is_nil_in_jharkhand_whatever_the_year():
    taken = _year("JH", *[60_000] * 6, *[15_000] * 6)
    assert taken[6:11] == [0] * 5 and taken[0] == 150, "Rs 7,20,000 is estimated in April and nothing is due for a month of Rs 15,000"


def test_somebody_who_joins_part_way_pays_for_the_months_worked():
    assert _year("MP", 60_000, start=6) == [166] * 5 + [174], "six months of Rs 60,000 is a year's salary of Rs 3,60,000"


def test_a_bonus_moves_no_band_where_the_act_leaves_it_out():
    assert _year("MP", 18_000, bonus={10: 50_000}) == [0] * 12
    assert _year("AP", 15_000, bonus={10: 50_000}) == [0] * 12 and _year("TG", 15_000, bonus={10: 50_000}) == [0] * 12
    assert _year("TR", 7_000, bonus={10: 50_000})[6] == 208, "Tripura's table is read on gross income"


def test_punjab_asks_the_income_tax_and_the_age():
    # FY 2026-27, the new regime: Rs 4,00,000 is free and Rs 75,000 is the standard deduction, so the Rs 2,400 is owed once the
    # taxable income, rounded to ten rupees as the Income-tax Act has it, is Rs 4,02,400: 39,783 x 12 less 75,000 is Rs 4,02,396.
    assert sum(_year("PB", 39_782)) == 0 and _year("PB", 39_783) == [200] * 12
    assert _year("PB", 90_000, date_of_birth="1960-01-01") == [0] * 12
    assert sum(_year("PB", 90_000, date_of_birth="1990-01-01")) == 2_400


# ── what the run reads ───────────────────────────────────────────────────────

def _emp(**kw):
    return {**dict(id="E1", name="Asha", firm_id=FIRM, client_id=CLIENT, status="active", is_active=True, basic_paise=30_000_00, da_percent=0, hra_percent=0,
                   pf_applicable=False, esi_applicable=False, pt_applicable=True, pt_state="MP", joining_date="2024-06-01"), **kw}


def _db(*emps, months=("2026-04", "2026-05"), pt_rs=125, status="paid"):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Acme"})
    for e in emps or (_emp(),):
        db.seed("payroll_employees", e)
    for month in months:
        db.seed("payroll_runs", {"id": f"r-{month}", "firm_id": FIRM, "client_id": CLIENT, "month": month, "status": status})
        for e in db.rows("payroll_employees"):
            db.seed("payroll_slips", {"id": f"s-{e['id']}-{month}", "run_id": f"r-{month}", "employee_id": e["id"], "gross_paise": 30_000_00,
                                      "pt_paise": pt_rs * 100, "one_time_lines": [{"kind": "bonus", "amount_paise": 1_000_00}, {"kind": "arrears", "amount_paise": 5_00}]})
    return db


def _so_far(db, month="2026-06"):
    return svc.so_far(db, firm_id=FIRM, client_id=CLIENT, month=month, employees=db.rows("payroll_employees"))


def test_only_this_years_released_payslips_before_the_month_count():
    held = _so_far(_db(months=("2026-03", "2026-04", "2026-05", "2026-06")))["E1"]
    assert held == yearly.PaidSoFar(months=2, paid_paise=250_00, not_salary_paise=2_000_00)
    assert _so_far(_db(status="draft"))["E1"] == yearly.PaidSoFar()


def test_a_client_with_nobody_in_the_three_states_reads_nothing():
    class Never:
        def table(self, name):
            raise AssertionError(f"{name} was read")
    assert svc.so_far(Never(), firm_id=FIRM, client_id=CLIENT, month="2026-06", employees=[_emp(pt_state="MH"), _emp(pt_applicable=False)]) == {}


def test_a_year_that_cannot_be_read_is_said_and_the_month_is_still_taken(monkeypatch):
    seen = []
    monkeypatch.setattr(svc, "capture_soft_failure", lambda exc, **k: seen.append(k["operation"]))

    class Down:
        def table(self, name):
            raise RuntimeError("down")
    held = svc.so_far(Down(), firm_id=FIRM, client_id=CLIENT, month="2027-03", employees=[_emp()])
    assert seen == ["yearly_professional_tax.so_far"] and held["E1"].unread
    facts = yearly.YearFacts(salary_paise=3_60_000_00)
    assert yearly.deducted_in("MP", on=date(2027, 3, 31), month_salary_paise=30_000_00, facts=facts, before=held["E1"]) == 174_00
    [said] = svc.gaps(held, [_emp()], [{"employee_id": "E1", "gross_paise": 30_000_00, "pt_paise": 174_00}], FY)
    assert said.startswith("Asha: Madhya Pradesh") and "could not be read" in said


def _run(monkeypatch, db, month):
    wire_e2e(monkeypatch, db, [payroll])
    db.seed("payroll_runs", {"id": "RUN", "firm_id": FIRM, "client_id": CLIENT, "month": month, "status": "draft"})
    done = run_builder._compute_and_store_slips(db, FIRM, CLIENT, month, "RUN")
    return {s["employee_id"]: s["pt_paise"] // 100 for s in db.rows("payroll_slips") if s["run_id"] == "RUN"}, done


def test_the_run_takes_each_states_own_and_names_whoever_it_must(monkeypatch):
    staff = [_emp(), _emp(id="E2", name="Birsa", pt_state="JH"), _emp(id="E3", name="Harjit", pt_state="PB", basic_paise=60_000_00),
             _emp(id="E4", name="Rao", pt_state="AP"), _emp(id="E5", name="Devi", pt_state="TR"), _emp(id="E6", name="Reddy", pt_state="TG", basic_paise=16_000_00)]
    taken, done = _run(monkeypatch, _db(*staff), "2026-06")
    assert taken == {"E1": 166, "E2": 100, "E3": 200, "E4": 200, "E5": 208, "E6": 150}
    said = [g for g in done["statutory_gaps"] if "senior citizens" in g]
    assert len(said) == 1 and said[0].startswith("Harjit: Punjab"), done["statutory_gaps"]
    assert not [g for g in done["statutory_gaps"] if "NOTHING has been deducted" in g and "rofessional tax" in g]


# ── the dates ────────────────────────────────────────────────────────────────

def _dates(state, kind):
    return [r["due_date"] for r in ce.professional_tax_dates(state, 2027) if r["kind"] == kind]


def test_the_dates_are_the_texts_own():
    assert "on or before the last day of every month" in _text("tripura-pt-rules-1998.txt")
    assert _dates("TR", ce.PT_MONTHLY)[:2] == [date(2026, 5, 31), date(2026, 6, 30)] and _dates("TR", ce.PT_MONTHLY)[-1] == date(2027, 4, 30)
    mp = _text("madhya-pradesh-pt-act-and-rules-1995.txt")
    assert "within ten days of the end of the month for which the deduction has been made" in mp and "quarter on or before the fifteenth day of the month following the quarter" in mp
    assert _dates("MP", ce.PT_MONTHLY)[0] == date(2026, 5, 10) and _dates("MP", ce.PT_MONTHLY)[-1] == date(2027, 4, 10)
    quarters = [date(2026, 7, 15), date(2026, 10, 15), date(2027, 1, 15), date(2027, 4, 15)]
    assert _dates("MP", ce.PT_QUARTERLY) == quarters == _dates("JH", ce.PT_QUARTERLY) and _dates("JH", ce.PT_MONTHLY) == []
    assert "shall be paid by the fifteenth day of the month after the expiry of a quarter" in _text("jharkhand-pt-act-2011-gazette.txt")
    rules = _text("punjab-state-development-tax-rules-2018.txt")
    assert "shall furnish annual return in Form PSDT-6 for the financial year on or before the thirtieth day of April" in rules
    assert ce.professional_tax_dates("PB", 2027)[0]["due_date"] == date(2027, 4, 30) and len(ce.professional_tax_dates("PB", 2027)) == 1
    assert ce.professional_tax_dates("AP", 2027) == [] and ce.professional_tax_dates("TG", 2027) == [], "their dates are in Rules that are not held"


def test_the_calendar_says_the_dates_it_does_not_have():
    specs, gaps = ob._professional_tax_obligations(FY, [ob.PtState(s) for s in ("JH", "PB", "AP")])
    assert [s["period_label"] for s in specs if s["obligation_type"] == "PT_JH_DEPOSIT"][0] == "Professional tax Jharkhand, tax April to June 2026"
    assert len([s for s in specs if s["obligation_type"] == "PT_JH_DEPOSIT"]) == 4 and len([s for s in specs if s["obligation_type"] == "PT_PB_RETURN"]) == 1
    assert ce.PT_NOTES["JH"] in gaps and ce.PT_NOTES["PB"] in gaps and any(g.startswith("Professional tax for Andhra Pradesh has no date here") for g in gaps)


def _panel(state, month="2026-08"):
    return handoff.professional_tax_obligations(wage_month=month, by_state={state: 200_00}, headcount_by_state={state: 1},
                                                registrations=[{"state": state, "ptrc_number": "1"}])[0]


def test_the_hand_off_gives_each_states_own_day_or_says_why_not():
    assert _panel("TR").due_date == "2026-09-30" and _panel("MP").due_date == "2026-09-10"
    assert _panel("JH").due_date == "2026-10-15" and "paid for the quarter" in _panel("JH").due_note
    assert _panel("PB").due_date is None and "prescribe no day" in _panel("PB").due_note
    assert _panel("AP").due_date is None and "dates have not been read" in _panel("AP").due_note


@pytest.mark.parametrize("state, says", [("JH", "paid for the quarter"), ("PB", "no monthly date in its Rules")])
def test_one_months_payment_closes_neither_a_quarter_nor_a_year(state, says):
    entry = {"scheme": "professional_tax", "state": state, "wage_month": "2026-06", "status": "paid", "amount_paise": 200_00, "paid_on": "2026-07-01"}
    [said] = closes.close_for_recorded_remittance(db=None, firm_id=FIRM, client_id=CLIENT, remittance=entry, actor=None, may_write_compliance=True)
    assert not said["closed"] and not said["needs_action"] and says in said["message"]
    assert closes.note_after_retraction(db=None, firm_id=FIRM, client_id=CLIENT, remittance=entry) is None


def test_the_employee_form_offers_every_state_that_is_worked_out_and_no_other():
    import re
    source = (Path(__file__).resolve().parents[2] / "web" / "components" / "payroll" / "shared.ts").read_text(encoding="utf-8")
    offered = set(re.findall(r'\{ code: "([A-Z]{2})"', source[source.index("export const PT_STATES"):]))
    assert offered == set(pt.MODELLED_STATES) | {"TN"}
