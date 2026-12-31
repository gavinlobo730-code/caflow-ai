"""Gratuity the staff earned is in the year's accounts, or the year says why not, before it can be finalised (POST-B-163, migration 979).

WHAT WAS MISSING. Payroll could work each person's gratuity and no year end carried any of it: no ledger, no entry, nothing on the checklist.

Figures by hand, on 31-03-2026, basic pay only so the Code's wage is the basic pay:
    Asha joined 01-04-2016 at Rs 26,000 a month: Rs 1,000 a day, 15 days, 9 years and 364 days counted as 10 = Rs 1,50,000, payable if she left that day.
    Bala joined 01-10-2024 at Rs 52,000: Rs 2,000 a day, 15 days, 1 year and a half counted as 1 = Rs 30,000, earned and not yet payable.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.payroll import gratuity_provision as G
from routers import payroll as P
from routers import year_end as ye
from routers import year_end_reviews as reviews
from routers import year_end_gratuity as doors
from services import book_to_tax_service as b2t
from services import gratuity_provision_service as service

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
FIRM, CLIENT, ENG, FY = "F1", "C1", "E1", "2025-26"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}
YEAR_END = date(2026, 3, 31)
OWED = 1_80_000_00


def _squeezed(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_texts_say_what_the_module_says_they_say():
    standard = _squeezed("accounting-standards/as-3-15-18-23-from-the-2021-rules.txt")
    for words in ("Employee service gives rise to an obligation under a defined benefit plan even if the benefits are conditional on future employment (in other words they are not vested)",
                  "such company should actuarially determine and provide for the accrued liability in respect of defined benefit plans",
                  "The detailed actuarial valuation of the present value of defined benefit obligations may be made at intervals not exceeding three years"):
        assert words in standard, words
    assert "no deduction shall be allowed in respect of any provision (whether called as such or by any other name) made by the assessee for the payment of gratuity" in _squeezed(
        "income-tax/ita-1961-pages-0101-0200.txt")
    assert "no deduction shall be allowed for any provision made for the payment of gratuity to the employees" in _squeezed("income-tax/income-tax-act-2025.txt")
    assert "should actuarially determine and provide for the accrued liability in respect of defined benefit plans" in G.COMPANY_RULE


# ── the rule ─────────────────────────────────────────────────────

def _p(i, joined="2020-04-01", status="active"):
    return {"id": i, "name": i.upper(), "joining_date": joined, "status": status}


def test_the_roll_is_the_last_days():
    there, unsure = G.on_the_roll([_p("a"), _p("b", joined="2026-04-01"), _p("c", status="left"), _p("d", status="left"), _p("e", status="left"), _p("f", joined=None)],
                                  {"c": "2026-03-31", "d": "2026-04-05"}, YEAR_END)
    assert [e["id"] for e in there] == ["a", "d", "f"], "gone by the last day, joined after it, or left a day later"
    assert unsure == ["E"] and "not known" in G.unplaced_sentence(unsure, YEAR_END)
    assert G.unplaced_sentence([], YEAR_END) is None


@pytest.mark.parametrize("obligation, fund, ledger, entry", [(100, 0, 0, 100), (100, 30, 20, 50), (100, 130, 0, 0), (100, 0, 100, 0), (60, 0, 100, -40)])
def test_the_entry_is_the_difference_and_a_fund_that_holds_more_is_no_negative_liability(obligation, fund, ledger, entry):
    assert G.entry_paise(obligation, fund, ledger) == entry


@pytest.mark.parametrize("values, words", [
    (dict(basis="actuary"), "Type the actuary's figure"), (dict(basis="actuary", obligation_paise=1, valued_on=date(2026, 3, 1)), "Name the actuary"),
    (dict(basis="actuary", obligation_paise=1, valued_by="X"), "date of the valuation"),
    (dict(basis="actuary", obligation_paise=1, valued_by="X", valued_on=date(2023, 3, 30)), "more than three years older"),
    (dict(basis="not_provided", reason="  "), "Say why"), (dict(basis="formula", fund_paise=-1), "below nil")])
def test_what_cannot_be_kept_is_said(values, words):
    assert any(words in said for said in G.problems(values, YEAR_END))


@pytest.mark.parametrize("values", [dict(basis="actuary", obligation_paise=0, valued_by="X", valued_on=date(2023, 3, 31)), dict(basis="formula"),
                                    dict(basis="not_provided", reason="Paid by the insurer"), dict(basis="actuary", obligation_paise=1, valued_by="X", valued_on=date(2024, 2, 29))])
def test_and_what_can_is_not_questioned(values):
    assert G.problems(values, YEAR_END) == []


@pytest.mark.parametrize("row, adjustment, stands, state", [
    (None, None, False, G.OPEN), (dict(basis="not_provided", reason="none due"), None, False, G.SETTLED), (dict(basis="formula", obligation_paise=5, entry_paise=0), None, False, G.SETTLED),
    (dict(basis="formula", obligation_paise=5, entry_paise=5), {"status": "draft"}, False, G.PREPARED), (dict(basis="formula", obligation_paise=5, entry_paise=5), {"status": "approved"}, False, G.PREPARED),
    (dict(basis="formula", obligation_paise=5, entry_paise=5), {"status": "posted"}, True, G.SETTLED), (dict(basis="formula", obligation_paise=5, entry_paise=5), {"status": "posted"}, False, G.OPEN),
    (dict(basis="formula", obligation_paise=5, entry_paise=5), {"status": "rejected"}, False, G.OPEN), (dict(basis="formula", obligation_paise=5, entry_paise=5), None, False, G.OPEN)])
def test_where_a_year_stands(row, adjustment, stands, state):
    assert G.position(FY, YEAR_END, people=2, row=row, adjustment=adjustment, entry_stands=stands).state == state


def test_a_client_with_nobody_is_asked_nothing():
    assert G.position(FY, YEAR_END, people=0, row=None, adjustment=None, entry_stands=False) == G.Position(G.NOBODY, "", 0)


# ── the year end ───────────────────────────────────────────────────

@pytest.fixture()
def world(monkeypatch):
    from tests.e2e_harness import FakeDB, wire_e2e
    db = FakeDB()
    wire_e2e(monkeypatch, db, [P, doors, ye, reviews])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    monkeypatch.setattr(ye, "_USE_MOCK", False)
    monkeypatch.setattr(reviews, "_USE_MOCK", False)
    for module in (P, doors):
        monkeypatch.setattr(module, "_db", lambda: db)
        monkeypatch.setattr(module, "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    monkeypatch.setattr(service, "privileged_for", lambda _db: db)
    monkeypatch.setattr("core.db_provider.privileged_for", lambda _db: db)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
    monkeypatch.setattr(doors.personal_data_access, "record", lambda *a, **k: None)
    db.logged = []
    monkeypatch.setattr(service, "log_event", lambda *a, **k: db.logged.append(a[:4]))
    db.seed("firms", {"id": FIRM, "locked_financial_years": []})
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Kaveri Pumps", "entity_type": "Private Limited", "financial_year_start": "2025-04-01"})
    db.seed("year_end_engagements", {"id": ENG, "firm_id": FIRM, "client_id": CLIENT, "financial_year": FY, "status": "approved"})
    for i, name, joined, basic in (("e1", "Asha", "2016-04-01", 26_000_00), ("e2", "Bala", "2024-10-01", 52_000_00)):
        db.seed("payroll_employees", {"id": i, "name": name, "basic_paise": basic, "joining_date": joined, "status": "active", "firm_id": FIRM, "client_id": CLIENT,
                                      "gratuity_act_covered": True, "pf_applicable": False})
    for i, key, kind in (("A-PROV", "payroll_gratuity_provision", "Liability"), ("A-EXP", "payroll_gratuity_expense", "Expense")):
        db.seed("chart_of_accounts", {"id": i, "firm_id": FIRM, "client_id": None, "account_name": i, "account_type": kind, "system_account_key": key, "is_active": True})
    return db


def _in_the_ledger(db, paise, month="2025-04-01"):
    db.seed("account_period_balances", {"id": f"b{month}", "firm_id": FIRM, "client_id": CLIENT, "account_id": "A-PROV", "period_month": month, "debit_paise": 0, "credit_paise": paise})


def _record(**over):
    return doors.record_gratuity(ENG, doors.ProvisionIn(**{"basis": "formula", **over}), current_user=USER)["data"]


def _state():
    return doors.gratuity_of_the_year(ENG, current_user=USER)["data"]


def test_payrolls_figure_counts_service_short_of_five_years_and_says_what_would_be_payable(world):
    worked = doors.gratuity_working(ENG, current_user=USER)["data"]
    assert [(r["name"], r["years"], r["earned_paise"], r["payable_now_paise"]) for r in worked["rows"]] == [("Asha", 9, 1_50_000_00, 1_50_000_00), ("Bala", 1, 30_000_00, 0)]
    assert (worked["earned_paise"], worked["payable_now_paise"], worked["changed"]) == (OWED, 1_50_000_00, None)


def test_the_figure_is_prepared_as_an_entry_and_posts_nothing(world):
    assert _state()["state"] == G.OPEN
    kept = _record()
    (entry,) = world.rows("year_end_adjustments")
    assert (entry["debit_account_id"], entry["credit_account_id"], entry["amount_paise"], entry["adjustment_date"], entry["status"], entry["adjustment_type"]) == (
        "A-EXP", "A-PROV", OWED, "2026-03-31", "draft", "provision")
    assert (kept["entry_paise"], kept["people"], kept["adjustment_id"]) == (OWED, 2, entry["id"]) and world.rows("journal_entries") == []
    assert _state()["state"] == G.PREPARED and "not posted" in _state()["said"] and "company" in _state()["notes"]


def test_what_the_books_already_carry_and_what_a_fund_holds_come_off_the_entry(world):
    _in_the_ledger(world, 1_00_000_00)
    assert _record(fund_paise=50_000_00)["entry_paise"] == 30_000_00
    _record(fund_paise=1_20_000_00)
    (entry,) = world.rows("year_end_adjustments")
    assert (entry["debit_account_id"], entry["credit_account_id"], entry["amount_paise"]) == ("A-PROV", "A-EXP", 40_000_00), "the draft is corrected, not joined by a second one"
    assert "no longer owed" in entry["description"]


def test_books_already_right_need_no_entry(world):
    _in_the_ledger(world, OWED)
    assert _record()["adjustment_id"] is None and world.rows("year_end_adjustments") == []
    assert _state()["state"] == G.SETTLED and "nothing to post" in _state()["said"]


def test_an_actuarys_figure_names_the_actuary_and_none_provided_says_why(world):
    with pytest.raises(HTTPException) as refused:
        _record(basis="actuary", obligation_paise=2_00_000_00)
    assert refused.value.status_code == 422 and "Name the actuary" in refused.value.detail and world.rows("gratuity_provisions") == []
    kept = _record(basis="actuary", obligation_paise=2_00_000_00, valued_by="R. Iyer", valued_on="2026-03-31")
    assert (kept["entry_paise"], kept["valued_by"], kept["people"]) == (2_00_000_00, "R. Iyer", None)
    kept = _record(basis="not_provided", reason="The insurer bears it")
    assert kept["obligation_paise"] is None and world.rows("year_end_adjustments") == [], "the draft it had prepared goes with it"
    assert _state()["state"] == G.SETTLED and "The insurer bears it" in _state()["said"]


@pytest.mark.parametrize("status, wins", [("pending_review", False), ("approved", False), ("rejected", True), ("posted", True)])
def test_an_entry_a_reviewer_has_is_theirs_and_one_that_ended_is_followed_by_another(world, status, wins):
    _record()
    world.rows("year_end_adjustments")[0]["status"] = status
    if wins:
        _record()
        assert [r["status"] for r in world.rows("year_end_adjustments")] == [status, "draft"]
        return
    with pytest.raises(HTTPException) as refused:
        _record()
    assert refused.value.status_code == 409 and "with a reviewer" in refused.value.detail


def _finalise():
    return reviews.final_approve(ENG, current_user=USER)


def test_a_year_that_is_silent_is_not_finalised_and_one_that_has_answered_is(world, monkeypatch):
    locked = []
    monkeypatch.setattr("services.year_lock_service.set_client_lock", lambda *a, **k: locked.append(a[1:4]))
    for act in (lambda: None, _record):
        act()
        with pytest.raises(HTTPException) as refused:
            _finalise()
        assert refused.value.status_code == 409 and "cannot be finalised yet" in refused.value.detail
    assert not locked and world.rows("year_end_engagements")[0]["status"] == "approved"
    world.rows("year_end_adjustments")[0].update(status="posted", journal_entry_id="J1")
    world.seed("journal_entries", {"id": "J1", "firm_id": FIRM, "is_reversed": True, "deleted_at": None})
    with pytest.raises(HTTPException):
        _finalise()
    world.rows("journal_entries")[0]["is_reversed"] = False
    _finalise()
    assert locked == [(FIRM, CLIENT, FY)] and world.rows("year_end_engagements")[0]["status"] == "locked"
    with pytest.raises(HTTPException) as refused:
        _record()
    assert refused.value.status_code == 403


def test_payrolls_figure_needs_payroll_and_an_actuarys_does_not(world):
    executive = {**USER, "role": "Executive"}
    with pytest.raises(HTTPException) as refused:
        doors.record_gratuity(ENG, doors.ProvisionIn(basis="formula"), current_user=executive)
    assert refused.value.status_code == 403 and "does not include payroll" in refused.value.detail
    assert doors.record_gratuity(ENG, doors.ProvisionIn(basis="actuary", obligation_paise=1, valued_by="X", valued_on="2026-03-31"), current_user=executive)["data"]["basis"] == "actuary"


def test_an_answer_is_withdrawn_with_its_draft_and_not_once_posted(world):
    _record()
    assert doors.withdraw_gratuity(ENG, current_user=USER)["data"] == {"withdrawn": 1}
    assert world.rows("gratuity_provisions") == [] and world.rows("year_end_adjustments") == []
    _record()
    world.rows("year_end_adjustments")[0]["status"] = "posted"
    with pytest.raises(HTTPException) as refused:
        doors.withdraw_gratuity(ENG, current_user=USER)
    assert refused.value.status_code == 409
    assert [a[3] for a in world.logged] == ["create", "delete", "create"]


def test_the_body_takes_no_fourth_answer():
    with pytest.raises(ValidationError):
        doors.ProvisionIn(basis="later")


# ── where else it is said ─────────────────────────────────────────────

def test_the_firms_register_lists_the_silent_clients_and_leaves_out_a_closed_year_and_the_practice(world):
    for i, name in (("C2", "Closed"), ("C3", "Practice"), ("C4", "Empty")):
        world.seed("clients", {"id": i, "firm_id": FIRM, "client_name": name})
    for i in ("C2", "C3"):
        world.seed("payroll_employees", {"id": f"x{i}", "name": "X", "joining_date": "2020-01-01", "status": "active", "firm_id": FIRM, "client_id": i, "basic_paise": 1})
        world.seed("payroll_runs", {"id": f"r{i}", "firm_id": FIRM, "client_id": i, "month": "2026-03"})
    world.seed("client_year_locks", {"id": "l", "firm_id": FIRM, "client_id": "C2", "financial_year": FY})
    silent = service.clients_that_are_silent(world, FIRM, FY, leave_out={"C3"})
    assert [(c, p.state) for c, p in silent] == [(CLIENT, G.OPEN)]
    from domain.risk.register import build
    row = build(calendar=[], clients=[{"id": CLIENT, "client_name": "Kaveri Pumps", "pan": "ABCPR1234K"}], client_ids_with_recent_entries={CLIENT}, advance_tax_installments=[],
                advance_tax_tracked_client_ids=set(), advance_tax_filed_keys=set(), dsc_rows=[], loans=[], deposits=[],
                silent_on_gratuity=[(c, FY, p.said) for c, p in silent]).rows[0]
    assert (row.risk_type, row.severity, row.client_name) == ("Gratuity Not Provided", "high", "Kaveri Pumps") and "2 people were on the payroll" in row.description
    world.rows("firms")[0]["locked_financial_years"] = [FY]
    assert service.clients_that_are_silent(world, FIRM, FY) == []


def test_a_year_that_was_kept_somewhere_else_is_not_asked_about(world):
    world.seed("clients", {"id": "C5", "firm_id": FIRM, "client_name": "Taken on in June 2026"})
    world.seed("payroll_employees", {"id": "x5", "name": "X", "joining_date": "2020-01-01", "status": "active", "firm_id": FIRM, "client_id": "C5", "basic_paise": 1})
    world.seed("payroll_runs", {"id": "r5", "firm_id": FIRM, "client_id": "C5", "month": "2026-06"})
    assert [c for c, _ in service.clients_that_are_silent(world, FIRM, FY)] == [CLIENT]
    world.rows("payroll_runs")[-1]["month"] = "2026-02"
    assert [c for c, _ in service.clients_that_are_silent(world, FIRM, FY)] == [CLIENT, "C5"]
    assert service.clients_with_staff(world, FIRM, FY, [CLIENT]) == {CLIENT: 2} and service.clients_with_staff(world, FIRM, FY, []) == {}


def test_the_dashboards_year_end_tile_says_how_many_and_nothing_where_they_could_not_be_counted(world, monkeypatch):
    from services import hub_service as hub
    monkeypatch.setattr(service, "last_ended_year", lambda today=None: FY)
    said = hub._caveat_for("year_end", {hub._GRATUITY_SILENT: 3})
    assert "FY 2025-26 for 3 clients" in said and "cannot be finalised" in said and "for 1 client." in hub._caveat_for("year_end", {hub._GRATUITY_SILENT: 1})
    for nothing in ({hub._GRATUITY_SILENT: 0}, {hub._GRATUITY_SILENT: None}, {}):
        assert hub._caveat_for("year_end", nothing) is None
    with pytest.raises(Exception, match="unsupported rpc"):
        service.clients_that_are_silent(world, FIRM, FY, or_count_here=False)


class _Doors:
    """The three doors the robot's step uses, answering the way the product does, and what it was asked."""

    def __init__(self, state, status="draft"):
        self.state, self.adjustment, self.asked, self.doing = state, {"id": "A1", "status": status}, [], ""

    def get(self, path, params=None):
        return {"state": self.state, "answer": {"adjustment_id": "A1"}} if path.endswith("gratuity-provision") else {"adjustments": [dict(self.adjustment)]}

    def put(self, path, body):
        self.asked.append(("put", body))
        return {"adjustment_id": "A1"}

    def post(self, path, body):
        step = path.rsplit("/", 1)[1]
        self.asked.append(step)
        self.adjustment["status"] = {"submit": "pending_review", "approve": "approved", "post": "posted"}[step]
        return dict(self.adjustment)


@pytest.mark.parametrize("state, status, asked", [
    ("open", "draft", [("put", {"basis": "formula"}), "submit", "approve", "post"]), ("prepared", "approved", ["post"]), ("settled", "posted", []), ("nobody", "draft", [])])
def test_the_robot_answers_before_it_finalises_and_goes_on_from_where_a_night_stopped(state, status, asked):
    from scripts.robot_ca.year_end import YearEnd
    robot = YearEnd.__new__(YearEnd)
    robot.api = _Doors(state, status)
    robot.gratuity(FY, ENG)
    assert robot.api.asked == asked


@pytest.mark.parametrize("today, year", [(date(2026, 12, 29), "2025-26"), (date(2026, 4, 1), "2025-26"), (date(2026, 3, 31), "2024-25"), (date(2028, 2, 29), "2026-27")])
def test_the_year_asked_about_is_the_one_that_ended_last(today, year):
    assert service.last_ended_year(today) == year


def test_the_bridge_adds_back_the_years_movement_and_not_a_balance_brought_in(world):
    _in_the_ledger(world, 1_00_000_00, "2025-04-01")
    _in_the_ledger(world, 80_000_00, "2026-03-01")
    _in_the_ledger(world, 9_99_00, "2026-04-01")
    world.seed("journal_entries", {"id": "O", "firm_id": FIRM, "client_id": CLIENT, "source_type": "TrialBalance", "entry_date": "2025-04-01", "deleted_at": None})
    world.seed("journal_lines", {"id": "OL", "journal_entry_id": "O", "account_id": "A-PROV", "debit_paise": 0, "credit_paise": 1_00_000_00})
    assert b2t.gratuity_provided(world, FIRM, CLIENT, "2025-04-01", "2026-03-31").value == 80_000_00


@pytest.mark.parametrize("moved, direction", [(80_000_00, "add"), (-25_000_00, "deduct")])
def test_the_bridges_line_names_the_years_own_act(moved, direction):
    from domain.income_tax import book_to_tax_bridge as bridge
    out = bridge.build_bridge(book_profit_paise=5_00_000_00, gratuity_provided_paise=moved, gratuity_reference=bridge.GRATUITY_2025, depreciation_under_section_32_paise=0)
    (line,) = out.lines
    assert (line.amount_paise, line.direction, line.reference) == (abs(moved), direction, "Income-tax Act 2025, §29(2)(a)")
    assert out.taxable_income_paise == 5_00_000_00 + moved and out.foots() and out.is_complete
