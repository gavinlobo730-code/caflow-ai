"""POST-A-934: the Labour Welfare Fund of Maharashtra and Karnataka, taken from pay, owed by the employer, posted, paid and dated.

WHAT WAS WRONG
    Both States' Acts take a contribution from every employee's June or December wages and three or two times as much from the employer. Payroll took none in
    any month and said so once an employee, every month, though the fund is owed in two months of the year at most.

WHAT IS HELD
    * the amounts, the days and who is left out are the two stored Acts' own words;
    * nothing is taken until somebody has said the client is an establishment the Act reaches, and the run asks it in a month it matters and in no other;
    * the employee's share is taken before a loan's recovery and never below nil: with no pay left, the employer owes both and the run says so;
    * the payroll entry foots with the fund in it, and the hand-off, the payment's record and the calendar speak of one State's period.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

import routers.payroll as payroll
from services.payroll import attendance_sheet, run_builder, run_release
from domain import compliance_engine as ce
from domain.payroll import handoff, lwf
from domain.payroll.lwf import Registration
from repositories.compliance_records_repository import compliance_records_repo
from services import compliance_obligation_service as ob
from services import lwf_payment_closes_obligation as closes
from services import lwf_service
from services import statutory_remittance_service as remittances
from services.phase2_journal_service import Phase2JournalService
from tests.e2e_harness import FakeDB, wire_e2e
from tests import stores

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "state-labour-welfare-fund"
FIRM, CLIENT = "firm-1", "client-1"
YES = {"MH": Registration(True), "KA": Registration(True)}
DEC, JUN = date(2026, 12, 31), date(2026, 6, 30)


def _text(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def _emp(**kw):
    return {**dict(id="E1", name="Asha", firm_id=FIRM, client_id=CLIENT, status="active", is_active=True, basic_paise=20_000_00, da_percent=0, hra_percent=0,
                   pf_applicable=False, esi_applicable=False, pt_applicable=False, pt_state="MH", joining_date="2024-06-01"), **kw}


def _due(emp=None, year=2026, month=12, registrations=YES, left=20_000_00):
    return lwf.of_employee(emp or _emp(), year=year, month=month, registrations=registrations, wages_left_paise=left)


# ── the texts ─────────────────────────────────────────────────

def test_maharashtras_amounts_and_days_are_the_acts_own():
    act = _text("maharashtra-lwf-act-1953.txt")
    assert "whose name appears in the register of an establishment on the 30th June and 31st December, respectively, shall be at the rate of twenty-five rupees" in act
    assert "thrice the amount of contribution payable by an employee" in act
    assert "before the 15th day of July and 15th day of January" in act
    assert "nor shall it be made from any wages other than the wages for the months of June and December" in act
    assert (_due(month=6), _due()) == (lwf.Due(25_00, 75_00, True), lwf.Due(25_00, 75_00, True))
    assert (ce.lwf_due_date("MH", JUN), ce.lwf_due_date("MH", DEC)) == (date(2026, 7, 14), date(2027, 1, 14))


def test_karnatakas_amounts_and_day_are_the_acts_own():
    act = _text("karnataka-lwf-act-1965.txt")
    assert "whose name stands in the register of an establishment on 31st December of a year" in act
    assert "fifty rupees, one hundred rupees and fifty rupees" in act and "by the concerned employee, the employer and the State Government" in act
    assert "on or before 15 th January of the following year" in act and "Substituted by Act 05 of 2025 w.e.f. 10.01.2025" in act
    assert "employed 2[ten or more persons]2" in act and "Substituted by Act 05 of 2026 w.e.f. 07.01.2026" in act
    ka = _emp(pt_state="KA")
    assert _due(ka) == lwf.Due(50_00, 100_00, True) and _due(ka, month=6) is lwf.NOTHING
    assert _due(ka, year=2024) == lwf.Due(20_00, 40_00, True), "the amounts of 2017 to 9 January 2025"
    assert ce.lwf_due_date("KA", DEC) == date(2027, 1, 15)


@pytest.mark.parametrize("state, month", [("MH", 5), ("MH", 7), ("KA", 6), ("KA", 11), ("GJ", 12), ("", 12)])
def test_no_other_month_and_no_other_state_takes_one(state, month):
    assert _due(_emp(pt_state=state), month=month) is lwf.NOTHING


def test_a_half_year_whose_amounts_are_not_held_is_a_gap_and_not_a_nil():
    assert _due(year=2023) is lwf.NOTHING
    [said] = lwf.gaps([_emp()], year=2023, month=12, registrations=YES)
    assert "31 Dec 2023" in said and "not held here" in said
    assert lwf.deposits_of_the_year("MH", 2024) == []


# ── who ───────────────────────────────────────────────────────

@pytest.mark.parametrize("over, counted", [
    ({}, True), ({"lwf_left_out_as": "manager"}, False), ({"lwf_left_out_as": "supervisor"}, False), ({"lwf_left_out_as": "apprentice"}, False),
    ({"lwf_left_out_as": "other_work"}, True),                      # Karnataka's words, not Maharashtra's
    ({"pt_state": "KA", "lwf_left_out_as": "manager"}, True), ({"pt_state": "KA", "lwf_left_out_as": "other_work"}, False),
    ({"joining_date": "2026-12-31"}, True), ({"joining_date": "2027-01-01"}, False), ({"joining_date": None}, True)])
def test_who_is_on_the_count(over, counted):
    assert _due(_emp(**over)).counted is counted


def test_nothing_is_taken_until_it_is_said_that_the_act_reaches_the_client_and_the_month_asks():
    for held in ({}, {"MH": Registration(False)}, {"MH": Registration(True, date(2027, 1, 1))}):
        assert _due(registrations=held) is lwf.NOTHING
    [said] = lwf.gaps([_emp(), _emp(id="E2")], year=2026, month=12, registrations={})
    assert "Rs 25 from the employee and Rs 75 from the employer" in said and "five or more people" in said and "Payroll, Setup" in said
    assert lwf.gaps([_emp()], year=2026, month=11, registrations={}) == [], "asked only in a month it matters"
    assert lwf.gaps([_emp()], year=2026, month=12, registrations=YES) == []


def test_a_recorded_no_is_questioned_once_the_staff_reach_the_acts_number():
    no = {"MH": Registration(False), "KA": Registration(False)}
    assert lwf.gaps([_emp()] * 4, year=2026, month=12, registrations=no) == []
    [said] = lwf.gaps([_emp()] * 5, year=2026, month=12, registrations=no)
    assert "recorded as outside Maharashtra's" in said and "5 people" in said
    ka = [_emp(pt_state="KA")]
    assert lwf.gaps(ka * 9, year=2026, month=12, registrations=no) == [] and lwf.gaps(ka * 10, year=2026, month=12, registrations=no)
    assert lwf.gaps(ka * 50, year=2025, month=12, registrations=no) == [], "more than fifty before 7 January 2026"


# ── the slip ──────────────────────────────────────────────────

def test_it_comes_off_the_pay_before_a_loan_does():
    slip = {"net_paise": 100_00, "loan_recovery_paise": 50_00}
    assert {k: v for k, v in lwf.on_the_slip(slip, _due()).items() if k in slip} == {"net_paise": 75_00, "loan_recovery_paise": 50_00}
    assert {k: v for k, v in lwf.on_the_slip({"net_paise": 10_00, "loan_recovery_paise": 50_00}, _due(left=60_00)).items() if k in slip} == {
        "net_paise": 0, "loan_recovery_paise": 35_00}


def test_with_no_pay_to_take_it_from_the_employer_owes_both_and_the_run_says_so():
    due = _due(left=24_99)
    assert (due.employee_paise, due.employer_paise) == (0, 100_00) and "Asha has no pay left" in due.note and "Inspector's written permission" in due.note
    assert lwf.on_the_slip({"net_paise": 0}, due) == {"net_paise": 0, "lwf_employee_paise": 0, "lwf_employer_paise": 100_00}


# ── the run ────────────────────────────────────────────────────

def _db(*emps, reached=("MH", "KA"), month="2026-12", status="draft"):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Acme"})
    for e in emps or (_emp(),):
        db.seed("payroll_employees", e)
    for state in reached:
        db.seed("client_lwf_registrations", {"firm_id": FIRM, "client_id": CLIENT, "state": state, "is_reached": True, "reached_since": None, "board_number": "B-7"})
    db.seed("payroll_runs", {"id": "RUN", "firm_id": FIRM, "client_id": CLIENT, "month": month, "status": status})
    return db


def _run(monkeypatch, db, month="2026-12"):
    wire_e2e(monkeypatch, db, [payroll])
    done = run_builder._compute_and_store_slips(db, FIRM, CLIENT, month, "RUN")
    return {s["employee_id"]: s for s in db.rows("payroll_slips")}, done


def test_the_run_takes_it_and_every_figure_adds_up(monkeypatch):
    db = _db(_emp(), _emp(id="E2", name="Ravi", pt_state="KA"), _emp(id="E3", name="Meena", lwf_left_out_as="manager"))
    slips, done = _run(monkeypatch, db)
    assert {i: (s["lwf_employee_paise"], s["lwf_employer_paise"], s["net_paise"]) for i, s in slips.items()} == {
        "E1": (25_00, 75_00, 19_975_00), "E2": (50_00, 100_00, 19_950_00), "E3": (0, 0, 20_000_00)}
    [run] = db.rows("payroll_runs")
    assert run["total_lwf_paise"] == 250_00 and run["total_net_paise"] == 59_925_00
    assert not [g for g in done["statutory_gaps"] if "Welfare" in g]
    lines = Phase2JournalService._build_payroll_lines(
        {k: k for k in ("salary_exp", "net", "pf", "esi", "pt", "tds", "loans", "employer_contribution", "lwf")}, run,
        Phase2JournalService._payroll_employer_contribution(db, run))
    by = {ln["account_id"]: ln["debit_paise"] - ln["credit_paise"] for ln in lines}
    assert by == {"salary_exp": 60_000_00, "employer_contribution": 175_00, "net": -59_925_00, "lwf": -250_00} and sum(by.values()) == 0


def test_an_ordinary_month_has_none_and_no_line_for_it(monkeypatch):
    slips, _done = _run(monkeypatch, _db(month="2026-11"), "2026-11")
    assert (slips["E1"]["lwf_employee_paise"], slips["E1"]["net_paise"]) == (0, 20_000_00)


def test_the_run_asks_once_a_state_and_an_unmodelled_state_is_still_named_every_month(monkeypatch):
    _slips, done = _run(monkeypatch, _db(_emp(), _emp(id="E2"), reached=()))
    assert len([g for g in done["statutory_gaps"] if "Maharashtra's Labour Welfare Fund" in g]) == 1
    _slips, done = _run(monkeypatch, _db(_emp(pt_state="GJ"), month="2026-11"), "2026-11")
    assert len([g for g in done["statutory_gaps"] if "Gujarat levies a Labour Welfare Fund" in g]) == 1


def test_the_release_names_a_payslip_the_record_no_longer_agrees_with(monkeypatch):
    db = _db()
    _run(monkeypatch, db)
    run = {"id": "RUN", "client_id": CLIENT, "month": "2026-12"}
    assert not [g for g in run_release._release_gaps(db, FIRM, run) if "Welfare" in g]
    db.rows("payroll_employees")[0]["lwf_left_out_as"] = "manager"
    [said] = [g for g in run_release._release_gaps(db, FIRM, run) if "Welfare" in g]
    assert "has changed since this month was computed, for Asha. Rebuild" in said


def test_a_leaver_whose_last_day_is_the_count_day_is_named_on_the_settlement():
    said = lwf.of_a_leaver(_emp(), leaving=DEC, registrations=YES)
    assert len(said) == 1 and "Rs 25 from them and Rs 75 from the employer" in said[0]
    for leaving, held in ((date(2026, 12, 30), YES), (DEC, {}), (date(2026, 11, 30), YES)):
        assert lwf.of_a_leaver(_emp(), leaving=leaving, registrations=held) == []


# ── the record ──────────────────────────────────────────────────

def test_the_answer_is_kept_and_a_released_month_is_not_contradicted(monkeypatch):
    db = _db(reached=(), status="finalized")
    monkeypatch.setattr(lwf_service, "service_db_or_503", lambda what: db)
    def say(**kw):
        lwf_service.record(db, firm_id=FIRM, client_id=CLIENT, user_id="u", **{**dict(state="mh", reached=True, since=None, number=" B-9 "), **kw})
        return lwf_service.registrations(db, FIRM, CLIENT)["MH"]
    assert say() == Registration(True, None, "B-9"), "a month released before anybody answered does not stop the first answer"
    for change in (dict(reached=False), dict(since=date(2027, 1, 1))):
        with pytest.raises(attendance_sheet.HTTPException) as refused:
            say(**change)
        assert refused.value.status_code == 409 and "December 2026 is released" in refused.value.detail
    assert say(since=date(2026, 7, 1)).since == date(2026, 7, 1)
    with pytest.raises(attendance_sheet.HTTPException) as refused:
        say(state="GJ")
    assert refused.value.status_code == 422


def test_the_day_the_act_began_to_reach_the_client_is_kept_as_the_screen_sends_it(monkeypatch):
    """Through the route: a request carries the day as text, and the tests above hand the service a date (31-12-2026). Every save that named a day was a 500."""
    import routers.payroll_lwf as route
    db = _db(reached=())
    monkeypatch.setattr(lwf_service, "service_db_or_503", lambda what: db)
    monkeypatch.setattr(route, "_db", lambda: db)
    monkeypatch.setattr(route, "assert_client_access", lambda *a, **k: None)
    monkeypatch.setattr(route, "assert_payroll_enabled", lambda *a, **k: None)
    monkeypatch.setattr(route, "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    who = {"id": "u", "firm_id": FIRM, "role": "Partner"}
    for typed, kept in (("2026-07-01", "2026-07-01"), (None, None)):
        body = route.LwfRegistrationIn(client_id=CLIENT, state="MH", reached=True, since=typed, number="B-9")
        states = route.record_lwf.__wrapped__(body, who)["data"]["states"]
        assert next(s for s in states if s["state"] == "MH")["recorded"] == {"reached": True, "since": kept, "number": "B-9"}


# ── paying it ──────────────────────────────────────────────────

def test_the_hand_off_pays_both_shares_to_the_board_on_the_acts_day():
    [ka, mh] = handoff.labour_welfare_fund_obligations(wage_month="2026-12", shares={"MH": (2, 50_00, 150_00), "KA": (1, 50_00, 100_00), "": (1, 1, 1)},
                                                       numbers={"MH": "B-7"}, recorded_by_state={})
    assert (mh.title, mh.due_date, mh.period_label) == ("Labour Welfare Fund — Maharashtra", "2027-01-14", "July to December 2026")
    assert [f.amount_paise for f in mh.confirm if f.amount_paise] == [50_00, 150_00] and mh.identity[0].value == "B-7"
    assert (ka.due_date, ka.period_label) == ("2027-01-15", "January to December 2026") and "UPI or demand draft" in ka.due_note and "B-7" not in str(ka.identity)
    assert handoff.labour_welfare_fund_obligations(wage_month="2026-11", shares={"MH": (1, 1, 1)}, numbers={}, recorded_by_state={}) == []


@pytest.mark.parametrize("over, says", [
    ({"state": None}, "has to say which"), ({"state": "GJ"}, "has to say which"), ({"status": "submitted"}, "the money has gone"),
    ({"wage_month": "2027-01"}, "staff of June or December"), ({"state": "KA", "wage_month": "2026-06"}, "staff of December")])
def test_an_entry_names_the_state_and_the_month_of_the_count(over, says):
    with pytest.raises(remittances.RemittanceError) as refused:
        remittances._validate_the_fund(**{**dict(wage_month="2026-12", state="MH", status="paid", held=lwf.ACTS), **over})
    assert says in str(refused.value)


def test_the_calendar_carries_it_for_a_client_the_act_reaches_and_asks_where_nobody_said():
    specs, gaps = ob._lwf_obligations("2026-27", (YES, {"MH", "KA"}))
    assert [(s["obligation_type"], s["period_start"], s["due_date"]) for s in specs] == [
        ("LWF_KA_DEPOSIT", "2026-01-01", "2027-01-15"), ("LWF_MH_DEPOSIT", "2026-01-01", "2026-07-14"), ("LWF_MH_DEPOSIT", "2026-07-01", "2027-01-14")] and gaps == []
    specs, gaps = ob._lwf_obligations("2026-27", ({"MH": Registration(True, date(2026, 8, 1))}, {"MH", "KA", "GJ"}))
    assert [s["period_start"] for s in specs] == ["2026-07-01"] and len(gaps) == 1 and "Karnataka's Labour Welfare Fund" in gaps[0]
    assert ob._lwf_obligations("2026-27", ({"MH": Registration(False)}, {"MH"})) == ([], [])
    assert ob._lwf_obligations("2026-27", None) == ([], [ob.LWF_NOT_READ])


@pytest.fixture
def calendar(monkeypatch):
    import services.audit_service as au
    import services.timeline_service as ts
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(closes, "ist_today", lambda: date(2026, 7, 20))
    yield compliance_records_repo.create({
        "firm_id": FIRM, "client_id": CLIENT, "compliance_type": "Payroll", "obligation_type": "LWF_MH_DEPOSIT", "period_start": "2026-01-01",
        "period_end": "2026-06-30", "period_label": "x", "due_date": "2026-07-14", "status": "Not Started"})
    stores.COMPLIANCE_RECORDS_ROWS.clear()


@pytest.mark.parametrize("over, closed, says", [
    ({}, True, "Maharashtra Labour Welfare Fund obligation for January to June 2026"),
    ({"paid_on": "2026-07-15"}, False, "after the due date 14 Jul 2026"),
    ({"amount_paise": 99_99}, False, "is less than the ₹100.00 payroll computed"),
])
def test_the_entry_that_pays_it_closes_the_period(calendar, over, closed, says):
    db = _db(_emp(), _emp(id="E2", pt_state="GJ"), month="2026-06", status="finalized")
    db.seed("payroll_slips", {"id": "S1", "run_id": "RUN", "employee_id": "E1", "lwf_employee_paise": 25_00, "lwf_employer_paise": 75_00})
    db.seed("payroll_slips", {"id": "S2", "run_id": "RUN", "employee_id": "E2", "lwf_employee_paise": 50_00, "lwf_employer_paise": 100_00})
    entry = {"scheme": "lwf", "state": "MH", "wage_month": "2026-06", "status": "paid", "amount_paise": 100_00, "paid_on": "2026-07-10", **over}
    [said] = closes.close_for_recorded_remittance(db=db, firm_id=FIRM, client_id=CLIENT, remittance=entry,
                                                  actor={"id": "u", "firm_id": FIRM, "role": "Partner"}, may_write_compliance=True)
    assert said["closed"] is closed and says in said["message"], said["message"]
    assert (compliance_records_repo.find_by_id(calendar["id"])["status"] == "Filed") is closed
    note = closes.note_after_retraction(db=db, firm_id=FIRM, client_id=CLIENT, remittance=entry)
    assert ("still shows the Maharashtra Labour Welfare Fund obligation" in (note or "")) is closed


# ── the employee form ────────────────────────────────────────────────────────

def test_the_employee_form_offers_the_reasons_each_act_gives_in_the_servers_words():
    source = (Path(__file__).resolve().parents[2] / "web/lib/payroll/welfareFund.ts").read_text(encoding="utf-8")
    offered = {}
    for state, block in re.findall(r"^  ([A-Z]{2}): \[(.*?)\],$", source, re.M | re.S):
        offered[state] = re.findall(r'value: "([a-z_]+)", label: "([^"]+)"', block)
    served = {s["state"]: [(r["value"], r["label"]) for r in s["leaves_out"]] for s in lwf.for_the_screen(date(2026, 12, 31))}
    assert offered == served
