"""POST-A-885: Greater Chennai's half-yearly professional tax, for an employee recorded as working inside the Corporation's limits.

WHAT WAS WRONG
    Nothing was ever deducted in Tamil Nadu, because each city or town there sets its own tax and no text was held. The Corporation's rates (its notice of
    4 August 2026) and the Tamil Nadu Urban Local Bodies Rules, 2023 are stored now.

WHAT IS HELD
    * the rates and the dates are the stored texts' own words;
    * the tax is taken once a half-year, from the pay of August and of January, against LAST year's average half-yearly income, and never against the
      month being paid;
    * that income is the CA's figure for that year or twelve released payslips here; anything less is asked for and never guessed, and one-time pay that
      could move the band is asked about;
    * an employee whose record does not say Greater Chennai has nothing deducted and is named;
    * the hand-off pays the Corporation and not the State, the calendar carries its two dates, and the entry that pays it closes the half-year.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

import routers.payroll as payroll
from services.payroll import run_builder, run_release, slip_engine
from domain import compliance_engine as ce
from domain.payroll import employee_import as imp
from domain.payroll import greater_chennai as gc
from domain.payroll import handoff
from domain.payroll.professional_tax import classify_for_employee
from models.payroll import EmployeeIn, EmployeeUpdateIn
from repositories.compliance_records_repository import compliance_records_repo
from services import compliance_obligation_service as ob
from services import greater_chennai_tax_service as svc
from services import pt_payment_closes_obligation as closes
from tests.e2e_harness import FakeDB, wire_e2e
from tests import stores
from tests.staff_file import SAID_OF_SOMEBODY_NEW

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "state-professional-tax"
FIRM, CLIENT = "firm-1", "client-1"
AUG, JAN, SEP = date(2026, 8, 31), date(2027, 1, 31), date(2026, 9, 30)
H1, H2 = date(2026, 4, 1), date(2026, 10, 1)


def _text(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def _emp(**kw):
    return {**dict(id="E1", name="Kavitha", firm_id=FIRM, client_id=CLIENT, status="active", is_active=True, basic_paise=20_000_00, da_percent=0, hra_percent=0,
                   pf_applicable=False, esi_applicable=False, pt_applicable=True, pt_state="TN", pt_local_body="greater_chennai", joining_date="2024-06-01"), **kw}


def _position(**kw):
    return gc.Position(income_year="2025-26", **kw)


def _year(gross_rs, one_time_rs=0, perquisites_rs=0, months=12, all_year=True):
    return gc.YearPaidHere(months=months, gross_paise=gross_rs * 100, one_time_paise=one_time_rs * 100, perquisites_paise=perquisites_rs * 100,
                           employed_all_year=all_year)


# ── the texts ──────────────────────────────────────────────────

def test_the_two_tables_are_the_corporations_own():
    notice = _text("chennai-corporation-press-release-2026-08-04.txt")
    assert "Half yearly Profession Tax w.e.f. Half yearly Profession Tax w.e.f." in notice and "01.04.2018 II/2024-2025" in notice
    for low, high, before, now in (("21,001", 30_000, 135, 180), ("30,001", 45_000, 315, 425), ("45,001", 60_000, 690, 930), ("60,001", 75_000, 1025, 1025)):
        assert f"{low} {high:,} {before}/- {now}/-" in notice
        assert (gc.tax_for(high * 100, date(2024, 4, 1)), gc.tax_for(high * 100, date(2024, 10, 1))) == (before * 100, now * 100)
        assert gc.tax_for(int(low.replace(",", "")) * 100, date(2024, 10, 1)) == now * 100
    assert "75,001 Above 1250/- 1250/-" in notice and gc.tax_for(75_000_01, H1) == 1250_00
    assert gc.tax_for(21_000_00, H1) == 0 and gc.tax_for(10**12, date(2022, 10, 1)) is None


def test_the_rules_say_when_it_is_taken_what_it_is_read_against_and_when_it_is_paid():
    rules = _text("tamil-nadu-urban-local-bodies-rules-2023-profession-tax.txt")
    assert "the average of the gross income derived by a person during the two half-years of the previous financial year" in rules
    assert "from the respective pay bill for the month of August and January every year" in rules
    assert "does not include any form of bonus or gratuity" in rules
    assert "by 30 September and 31 March every year along with the details in Form 14" in rules
    assert "within fifteen days of the recovery of such tax" in rules
    assert [(d["period_start"], d["due_date"]) for d in ce.greater_chennai_pt_dates(2027)] == [(H1, date(2026, 9, 30)), (H2, date(2027, 3, 31))]
    assert ce.greater_chennai_pt_dates(2023) == [], "the Rules came into force on 13 April 2023"


# ── one employee ────────────────────────────────────────────────

def test_it_is_taken_in_august_and_january_and_in_no_other_month():
    p = _position(stated_paise=50_000_00)
    taken = {m: p.deducted_in(date(2026 if m >= 4 else 2027, m, 28), 1) for m in range(1, 13)}
    assert {m: t for m, t in taken.items() if t} == {8: 930_00, 1: 930_00}
    assert p.deducted_in(AUG, 0) == 0, "nothing is taken where no pay is drawn"
    assert [p.of_the_year(AUG, months) for months in (12, 8, 7, 3, 2)] == [1860_00, 1860_00, 930_00, 930_00, 0]


def test_the_year_the_rates_moved_takes_each_half_at_its_own():
    p = gc.Position(income_year="2023-24", stated_paise=50_000_00)
    assert (p.deducted_in(date(2024, 8, 31), 1), p.deducted_in(date(2025, 1, 31), 1)) == (690_00, 930_00)
    assert p.of_the_year(date(2024, 8, 31), 12) == 1620_00


def test_last_years_payslips_give_the_income_and_half_the_year_is_what_is_read():
    # Rs 1,00,000 of pay in the year is Rs 50,000 a half-year; Rs 20,000 of perquisites more is Rs 60,000, still the same band; Rs 21,000 is the next.
    assert _position(paid_here=_year(100_000)).tax(H1) == 930_00
    assert _position(paid_here=_year(100_000, perquisites_rs=20_000)).tax(H1) == 930_00
    assert _position(paid_here=_year(100_000, perquisites_rs=20_002)).tax(H1) == 1025_00


@pytest.mark.parametrize("held, says", [
    (_year(100_000, months=11), "do not cover the whole of that year"),
    (_year(100_000, all_year=False), "do not cover the whole of that year"),
    (None, "ask the Corporation"),
    (_year(130_000, one_time_rs=20_000), "₹55,000.00 without the year's one-time pay and ₹65,000.00 with it"),
])
def test_an_income_that_is_not_known_is_asked_for_and_nothing_is_taken(held, says):
    p = _position(paid_here=held)
    assert p.deducted_in(AUG, 1) == 0 and says in p.gap(AUG) and "NOTHING has been deducted" in p.gap(AUG) and "FY 2025-26" in p.gap(AUG)
    assert p.gap(SEP) == "", "asked in the month it matters and not every month"


def test_a_bonus_that_does_not_move_the_band_is_not_asked_about():
    p = _position(paid_here=_year(118_000, one_time_rs=18_000))
    assert p.tax(H1) == 930_00 and p.gap(AUG) == ""


def test_somebody_who_joins_after_august_is_named_once():
    assert "joined after August" in gc.joined_after_the_deduction(date(2026, 9, 7), SEP) and "April to September 2026" in gc.joined_after_the_deduction(
        date(2026, 9, 7), SEP)
    assert gc.joined_after_the_deduction(date(2026, 9, 7), date(2026, 10, 31)) == "" and gc.joined_after_the_deduction(date(2026, 8, 7), AUG) == ""
    assert "joined after January" in gc.joined_after_the_deduction(date(2027, 2, 1), date(2027, 2, 28))
    assert gc.joined_after_the_deduction(date(2026, 12, 1), date(2026, 12, 31)) == "", "January is still to come"


# ── what the record says ───────────────────────────────────────────

def test_tamil_nadu_alone_does_not_say_whose_tax_it_is():
    unsaid, elsewhere, inside = (classify_for_employee(True, "TN", None, b) for b in (None, "elsewhere", "greater_chennai"))
    assert unsaid.is_gap and "Say on the employee" in unsaid.note and elsewhere.is_gap and "that council's notice" in elsewhere.note
    assert not inside.is_gap
    for body in (None, "elsewhere"):
        assert slip_engine._compute_slip(_emp(pt_local_body=body), fy="2026-27", pt_month=8, pt_on=AUG)["pt_paise"] == 0
    assert slip_engine._compute_slip(_emp(), fy="2026-27", pt_month=8, pt_on=AUG, chennai=_position(stated_paise=80_000_00))["pt_paise"] == 1250_00


def test_the_form_and_the_file_record_the_place_and_an_income_with_its_year():
    ok = EmployeeIn(client_id="C", name="K", basic_paise=1, pt_state="TN", pt_local_body="greater_chennai", pt_half_yearly_income_paise=0,
                    pt_half_yearly_income_fy="2025-26")
    assert (ok.pt_local_body, ok.pt_half_yearly_income_paise) == ("greater_chennai", 0)
    for model, base in ((EmployeeIn, {"client_id": "C", "name": "K", "basic_paise": 1}), (EmployeeUpdateIn, {})):
        for bad in ({"pt_half_yearly_income_paise": 1}, {"pt_half_yearly_income_fy": "2025-26"}, {"pt_local_body": "madurai"},
                    {"pt_half_yearly_income_paise": -1, "pt_half_yearly_income_fy": "2025-26"}):
            with pytest.raises(ValueError):
                model(**base, **bad)
    assert {"pt_local_body", "pt_half_yearly_income_paise", "pt_half_yearly_income_fy"} <= EmployeeUpdateIn.CLEARABLE == imp.CLEARED_WHEN_BLANK


@pytest.mark.parametrize("cells, want", [
    ({"works_in_greater_chennai": "yes"}, ("greater_chennai", None, None)),
    ({"works_in_greater_chennai": "no"}, ("elsewhere", None, None)),
    ({"works_in_greater_chennai": "yes", "pt_half_yearly_income": "1,25,000", "pt_half_yearly_income_year": "2025-2026"},
     ("greater_chennai", 125_000_00, "2025-26")),
    ({}, (None, None, None)),
])
def test_the_staff_file_reads_them(cells, want):
    made = imp.validate([{**SAID_OF_SOMEBODY_NEW, "name": "Kavitha", "basic": "20000", "pt_state": "TN", **cells}], existing_by_code={})
    assert made.problems == []
    row = made.to_create[0]
    assert tuple(row.get(k) for k in gc.EMPLOYEE_FIELDS) == want


@pytest.mark.parametrize("cells, says", [
    ({"pt_half_yearly_income": "50000"}, "together"), ({"pt_half_yearly_income_year": "2025-26"}, "together"),
    ({"works_in_greater_chennai": "maybe"}, "works_in_greater_chennai"),
    ({"pt_half_yearly_income": "x", "pt_half_yearly_income_year": "2025-26"}, "pt_half_yearly_income must be an amount"),
    ({"pt_half_yearly_income": "1", "pt_half_yearly_income_year": "2025-27"}, "pt_half_yearly_income_year"),
])
def test_the_staff_file_says_what_is_wrong(cells, says):
    made = imp.validate([{**SAID_OF_SOMEBODY_NEW, "name": "Kavitha", "basic": "20000", "pt_state": "TN", **cells}], existing_by_code={})
    assert len(made.problems) == 1 and says in made.problems[0] and made.to_create == []


# ── one client's month ────────────────────────────────────────────

def _db(*emps, year=12, monthly_rs=9_000, status="paid"):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Acme"})
    for e in emps or (_emp(),):
        db.seed("payroll_employees", e)
        for i in range(year):
            month = f"{2025 if i < 9 else 2026}-{(i + 3) % 12 + 1:02d}"
            if not any(r["id"] == f"r-{month}" for r in db.rows("payroll_runs")):
                db.seed("payroll_runs", {"id": f"r-{month}", "firm_id": FIRM, "client_id": CLIENT, "month": month, "status": status})
            db.seed("payroll_slips", {"id": f"s-{e['id']}-{month}", "run_id": f"r-{month}", "employee_id": e["id"], "gross_paise": monthly_rs * 100,
                                      "one_time_earnings_paise": 0, "pt_paise": 0})
    return db


def _month(db, month, gross_rs, pt=0, status="paid"):
    db.seed("payroll_runs", {"id": f"r-{month}", "firm_id": FIRM, "client_id": CLIENT, "month": month, "status": status})
    db.seed("payroll_slips", {"id": f"s-E1-{month}", "run_id": f"r-{month}", "employee_id": "E1", "gross_paise": gross_rs * 100, "pt_paise": pt})


def _held(db, month="2026-08", emps=None):
    return svc.positions(db, firm_id=FIRM, client_id=CLIENT, month=month, employees=emps or db.rows("payroll_employees"))


def test_the_year_read_is_the_previous_one_and_only_released_payslips_count():
    held = _held(_db())["E1"]
    assert held.income_year == "2025-26" and held.paid_here.months == 12 and held.tax(H1) == 930_00     # 1,08,000 / 2 = 54,000
    assert _held(_db(status="draft"))["E1"].paid_here.months == 0
    assert _held(_db(), "2027-01")["E1"].income_year == "2025-26" and _held(_db(), "2027-08")["E1"].paid_here.months == 0


def test_a_year_begun_late_does_not_count_and_a_figure_stated_for_another_year_is_not_used():
    assert _held(_db(_emp(joining_date="2025-04-02")))["E1"].tax(H1) is None
    stated = dict(pt_half_yearly_income_paise=20_000_00, pt_half_yearly_income_fy="2024-25")
    assert _held(_db(_emp(**stated)))["E1"].stated_paise is None
    assert _held(_db(_emp(**{**stated, "pt_half_yearly_income_fy": "2025-26"})))["E1"].tax(H1) == 0


def test_a_client_with_nobody_inside_the_limits_reads_nothing():
    class Refuses:
        def table(self, name):
            raise AssertionError(name)
    assert svc.positions(Refuses(), firm_id=FIRM, client_id=CLIENT, month="2026-08", employees=[_emp(pt_local_body="elsewhere"), _emp(pt_state="KA")]) == {}


def test_a_year_that_cannot_be_read_is_said_and_never_a_nil(monkeypatch):
    seen = []
    monkeypatch.setattr(svc, "capture_soft_failure", lambda exc, **k: seen.append(k["operation"]))

    class Down:
        def table(self, name):
            raise RuntimeError("down")
    held = svc.positions(Down(), firm_id=FIRM, client_id=CLIENT, month="2026-08", employees=[_emp()])["E1"]
    assert seen == ["greater_chennai.positions"] and held.tax(H1) is None and "could not be read" in held.gap(AUG)


def test_no_pay_in_august_moves_the_tax_to_the_next_pay_drawn_and_it_is_taken_once():
    db = _db()
    _month(db, "2026-08", 0)
    assert _held(db, "2026-09")["E1"].deducted_in(SEP, 20_000_00) == 930_00
    _month(db, "2026-09", 9_000, pt=930_00)
    assert _held(db, "2026-10")["E1"].deducted_in(date(2026, 10, 31), 1) == 0, "October is the next half-year, taken in January"
    db2 = _db()
    _month(db2, "2027-01", 0)
    _month(db2, "2027-02", 9_000, pt=930_00)
    assert _held(db2, "2027-03")["E1"].deducted_in(date(2027, 3, 31), 1) == 0, "taken in February already"
    db3 = _db()
    _month(db3, "2026-08", 9_000)
    assert _held(db3, "2026-09")["E1"].deducted_in(SEP, 1) == 0, "pay was drawn in August, so nothing moves"


def _run(monkeypatch, db, month):
    wire_e2e(monkeypatch, db, [payroll])
    db.seed("payroll_runs", {"id": "RUN", "firm_id": FIRM, "client_id": CLIENT, "month": month, "status": "draft"})
    done = run_builder._compute_and_store_slips(db, FIRM, CLIENT, month, "RUN")
    return {s["employee_id"]: s["pt_paise"] for s in db.rows("payroll_slips") if s["run_id"] == "RUN"}, done


def test_the_run_takes_it_from_the_payslip_and_names_whoever_it_could_not_place(monkeypatch):
    db = _db(_emp(), _emp(id="E2", name="Murugan", pt_local_body=None), _emp(id="E3", name="Devi", joining_date="2026-05-01"))
    taken, done = _run(monkeypatch, db, "2026-08")
    assert taken == {"E1": 930_00, "E2": 0, "E3": 0} and done["totals"]["pt"] == 930_00
    said = [g for g in done["statutory_gaps"] if "Chennai" in g]
    assert [g.split(":")[0] for g in said] == ["Murugan", "Devi"], said
    assert not any("PTRC" in g for g in done["statutory_gaps"]), "the Corporation's number is not a State's certificate"


def test_the_release_asks_again_and_names_a_payslip_that_no_longer_agrees(monkeypatch):
    db = _db()
    _run(monkeypatch, db, "2026-08")
    run = {"id": "RUN", "client_id": CLIENT, "month": "2026-08"}
    assert not [g for g in run_release._release_gaps(db, FIRM, run) if "Chennai" in g]
    db.rows("payroll_employees")[0].update(pt_half_yearly_income_paise=80_000_00, pt_half_yearly_income_fy="2025-26")
    [said] = [g for g in run_release._release_gaps(db, FIRM, run) if "Chennai" in g]
    assert "takes ₹930.00" in said and "works out to ₹1,250.00" in said and "Recompute" in said


# ── paying it ─────────────────────────────────────────────────

def _panel(month="2026-08", inside=(2, 1860_00), everyone=(2, 1860_00), number="PT-1"):
    [panel] = handoff.professional_tax_obligations(
        wage_month=month, by_state={"TN": everyone[1]}, headcount_by_state={"TN": everyone[0]},
        registrations=[{"state": "TN", "ptrc_number": number}], greater_chennai=inside)
    return panel


def test_the_hand_off_pays_the_corporation_on_its_own_dates():
    panel = _panel()
    assert panel.title == "Professional tax — Greater Chennai Corporation" and panel.due_date == "2026-09-30" and not panel.blocking
    assert "rule 284" in panel.due_note.lower() and "1% a month" in panel.due_note
    assert panel.identity[0].label == "PTNAN" and panel.identity[0].value == "PT-1"
    assert _panel("2027-01").due_date == "2027-03-31" and "PTNAN" in _panel(number=None).blocking[0]
    late = _panel("2026-09")
    assert late.due_date is None and "fifteen days" in late.due_note


def test_what_was_taken_elsewhere_in_tamil_nadu_is_not_the_corporations():
    panel = _panel(everyone=(3, 2000_00))
    figures = {f.label: f for f in panel.confirm}
    assert figures["Professional tax deducted"].amount_paise == 1860_00 and figures["Elsewhere in Tamil Nadu"].amount_paise == 140_00
    assert "1 employee outside" in figures["Elsewhere in Tamil Nadu"].note
    [plain] = handoff.professional_tax_obligations(wage_month="2026-08", by_state={"TN": 100}, headcount_by_state={"TN": 1}, registrations=[])
    assert plain.title == "Professional tax — Tamil Nadu" and plain.due_date is None


def test_the_calendar_carries_the_two_dates_only_where_somebody_works_there():
    everybody, some = ob.PtState("TN", in_chennai=True, all_in_chennai=True), ob.PtState("TN", in_chennai=True)
    specs, gaps = ob._professional_tax_obligations("2026-27", [everybody])
    assert [(s["obligation_type"], s["period_start"], s["due_date"]) for s in specs] == [
        ("PT_TN_CHENNAI_DEPOSIT", "2026-04-01", "2026-09-30"), ("PT_TN_CHENNAI_DEPOSIT", "2026-10-01", "2027-03-31")] and gaps == []
    specs, gaps = ob._professional_tax_obligations("2026-27", [some])
    assert len(specs) == 2 and "Professional tax for Tamil Nadu has no date here" in gaps[0]
    assert ob._professional_tax_obligations("2026-27", [ob.PtState("TN")])[0] == []


def test_the_staff_say_whether_everybody_is_inside(monkeypatch):
    from core import db_provider
    for bodies, want in ((("greater_chennai",), (True, True)), (("greater_chennai", None), (True, False)), ((None, "greater_chennai"), (True, False)),
                         (("elsewhere",), (False, False))):
        db = FakeDB()
        for i, body in enumerate(bodies):
            db.seed("payroll_employees", _emp(id=f"e{i}", pt_local_body=body))
        db.seed("client_pt_registrations", {"firm_id": FIRM, "client_id": CLIENT, "state": "TN", "ptrc_number": "PT-1"})
        monkeypatch.setattr(db_provider, "service_db", lambda db=db: db)
        [state] = ob.professional_tax_states_for("Payroll", CLIENT, FIRM)
        assert (state.in_chennai, state.all_in_chennai) == want, bodies


@pytest.fixture
def calendar(monkeypatch):
    import services.audit_service as au
    import services.timeline_service as ts
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(closes, "ist_today", lambda: date(2026, 10, 5))
    yield compliance_records_repo.create({
        "firm_id": FIRM, "client_id": CLIENT, "compliance_type": "Payroll", "obligation_type": "PT_TN_CHENNAI_DEPOSIT", "period_start": "2026-04-01",
        "period_end": "2026-09-30", "period_label": "x", "due_date": "2026-09-30", "status": "Not Started"})
    stores.COMPLIANCE_RECORDS_ROWS.clear()


@pytest.mark.parametrize("over, closed, says", [
    ({}, True, "Greater Chennai professional tax obligation for April to September 2026"),
    ({"paid_on": "2026-10-01"}, False, "after the due date 30 Sep 2026"),
    ({"amount_paise": 929_00}, False, "is less than the ₹930.00 payroll computed"),
])
def test_the_entry_that_pays_it_closes_the_half_year(calendar, over, closed, says):
    db = _db()
    _month(db, "2026-08", 9_000, pt=930_00)
    entry = {"scheme": "professional_tax", "state": "TN", "wage_month": "2026-08", "status": "paid", "amount_paise": 930_00, "paid_on": "2026-09-28", **over}
    [said] = closes.close_for_recorded_remittance(db=db, firm_id=FIRM, client_id=CLIENT, remittance=entry,
                                                  actor={"id": "u", "firm_id": FIRM, "role": "Partner"}, may_write_compliance=True)
    assert said["closed"] is closed and says in said["message"], said["message"]
    assert (compliance_records_repo.find_by_id(calendar["id"])["status"] == "Filed") is closed
    note = closes.note_after_retraction(db=db, firm_id=FIRM, client_id=CLIENT, remittance=entry)
    assert ("still shows the Greater Chennai professional tax obligation" in (note or "")) is closed
    assert closes.close_for_recorded_remittance(db=db, firm_id=FIRM, client_id=CLIENT, remittance={**entry, "wage_month": "2026-09"}, actor=None,
                                                may_write_compliance=True) == []
