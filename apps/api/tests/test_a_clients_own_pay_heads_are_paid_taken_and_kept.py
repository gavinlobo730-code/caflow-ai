"""A client's own allowances and deductions are paid, taken, counted for each law and kept on the payslip (POST-A-086, migration 967).

WHAT WAS MISSING
    The employee had basic pay, HRA, DA and four fixed amounts. A shift allowance was typed into "other allowances", lost its name, and was wages for provident
    fund and ESI whatever it was; a canteen, a co-operative society or a union had no deduction at all.

Every figure is worked by hand. Asha has basic pay of Rs 15,000, so with a shift allowance of Rs 5,000 that is not a provident fund wage and is an ESI wage: the
provident fund is 12% of Rs 15,000 (Rs 1,800), ESI is 0.75% and 3.25% of Rs 20,000 (Rs 150 and Rs 650), and the gross is Rs 20,000.
"""
from __future__ import annotations

import pathlib
import re

import pytest
from fastapi import HTTPException

from domain.payroll import pay_heads as H
from domain.payroll.annexure2 import _SALARY_COMPONENTS
from domain.payroll.ecr import build_ecr
from domain.payroll.esic import build_esic_return
from routers import payroll as P
from services.payroll import attendance_sheet, run_builder, run_release, slip_engine, slip_inputs
from tests import seams
from routers import payroll_pay_heads as doors
from services import bonus_register_service, pay_head_service as service, payslip_pdf_service
from services.phase2_journal_service import Phase2JournalService

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"
FIRM, CLIENT, ASHA, BALA = "F1", "C1", "e1", "e2"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}


def _text(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


# ── the law ──────────────────────────────────────────────────────────────────

def test_each_kind_of_allowance_is_the_clause_it_says_it_is():
    code = _text("code-on-social-security-2020.txt")
    quoted = {k: re.findall(r'"([^"]+)"', n.rule) for k, n in H.EARNINGS.items()}
    assert quoted["regular"] == ["all remuneration"] and '"wages" means all remuneration' in code
    for key, clause in (("conveyance", "d"), ("special_expenses", "e"), ("house_rent", "f"), ("overtime", "h"), ("commission", "i")):
        words = quoted[key][0]
        assert f"({clause}) {words}" in code and f"2(88)({clause})" in H.EARNINGS[key].rule, key
        assert not H.EARNINGS[key].pf_wages and not H.EARNINGS[key].esi_wages
    assert H.EARNINGS["regular"].pf_wages and H.EARNINGS["regular"].esi_wages


def test_each_kind_of_deduction_is_a_purpose_the_code_on_wages_allows():
    code = _text("code-on-wages-2019.txt")
    section = code[code.index("18. (1) Notwithstanding"):code.index("19. (1) No fine")]
    section = section[section.index("(a) fines"):]
    for key, clause, words in (("house", "d", "house-accommodation"), ("amenity", "e", "amenities and services"), ("approved_loan", "g", "house-building"),
                               ("court_order", "h", "order of a court"), ("insurance", "i", "social security fund"), ("cooperative", "j", "co-operative society"),
                               ("trade_union", "k", "Trade Union"), ("relief_fund", "o", "Relief Fund")):
        at = section.index(f"({clause}) deductions")
        assert words.lower() in section[at:at + 620].lower(), (key, section[at:at + 200])
        assert f"18(2)({clause})" in H.DEDUCTIONS[key].rule
    assert "fifty per cent" in section
    rules = _text("code-on-wages-central-rules-2026-gsr-343e-2026-05-08.txt")
    assert "succeeding wage period" in rules
    assert "for the purpose of payment of wages, the emoluments specified in clauses (d), (f), (g) and (h) shall be taken for computation of wage" in code


@pytest.mark.parametrize("over, words", [
    ({"name": "x"}, "2 to 60 characters"), ({"name": "Basic"}, "already has"), ({"name": "Canteen"}, "already has a pay head"),
    ({"nature": "amenity"}, "Say what this pay head is"), ({"nature": ""}, "Say what this pay head is"),
    ({"side": "deduction", "nature": "amenity", "pf_wages": True}, "not wages"), ({"taxable": False}, "Only a sum for expenses")])
def test_a_head_that_cannot_be_is_refused_in_words(over, words):
    asked = {"name": "Shift allowance", "side": "earning", "nature": "regular", "pf_wages": False, "esi_wages": False, "taxable": True, **over}
    assert any(words in p for p in H.problems(**asked, taken=["canteen"]))


# ── the world ────────────────────────────────────────────────────────────────

@pytest.fixture()
def world(monkeypatch):
    from tests.e2e_harness import FakeDB, wire_e2e
    db = FakeDB()
    wire_e2e(monkeypatch, db, [P, doors])
    seams.put(monkeypatch, "payroll", "_db", lambda: db)
    monkeypatch.setattr(doors, "_db", lambda: db)
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    seams.put(monkeypatch, "payroll", "income_tax_rate_gap", lambda fy: None)
    seams.put(monkeypatch, (P, doors), "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    monkeypatch.setattr(service, "privileged_for", lambda _db: db)
    monkeypatch.setattr(service, "service_db_or_503", lambda _what: db)
    db.read = []
    monkeypatch.setattr(doors.personal_data_access, "record", lambda *a, **k: db.read.append(k))
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2026-04-01"})
    db.seed("client_payroll_settings", {"id": "cps", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True})
    for i, name, basic, esi in ((ASHA, "Asha", 15_000_00, True), (BALA, "Bala", 2_00_000_00, False)):
        db.seed("payroll_employees", {"id": i, "name": name, "basic_paise": basic, "da_percent": 0, "hra_percent": 0, "other_allowances_paise": 0, "pf_applicable": True,
                                      "eps_eligible": True, "esi_applicable": esi, "pt_applicable": False, "uan": f"10020030040{i[1]}", "esi_number": f"310000000{i[1]}",
                                      "firm_id": FIRM, "client_id": CLIENT, "status": "active", "is_active": True, "joining_date": "2024-04-01"})
        for month in (10, 11):
            db.seed("attendance", {"firm_id": FIRM, "employee_id": i, "month": month, "year": 2026, "working_days": 26, "days_present": 26,
                                   "casual_leaves": 0, "sick_leaves": 0, "earned_leaves": 0, "lop_days": 0})
    return db


def _head(name="Shift allowance", *, side="earning", nature="regular", pf=False, esi=True, **over) -> str:
    out = doors.add_pay_head(doors.PayHeadIn(client_id=CLIENT, name=name, side=side, nature=nature, pf_wages=pf, esi_wages=esi, **over), current_user=USER)
    return out["data"]["id"]


def _give(head, amount, *who, month="2026-10"):
    return doors.give_pay_head(head, doors.GivePayHeadIn(client_id=CLIENT, employee_ids=list(who), amount_paise=amount, from_month=month), current_user=USER)


def _society(amount=8_000_00, *who, **over) -> str:
    head = _head("Credit society", side="deduction", nature="cooperative", esi=False, **over)
    _give(head, amount, *(who or (ASHA,)))
    return head


def _run(month="2026-10") -> dict:
    return P.create_run(run_builder.PayrollRunIn(client_id=CLIENT, month=month), USER)["data"]


def _slips(db, run) -> dict:
    return {s["employee_id"]: s for s in db.rows("payroll_slips") if s["run_id"] == run["id"]}


def _row(db, run) -> dict:
    return next(r for r in db.rows("payroll_runs") if r["id"] == run["id"])


def _release(db, run) -> None:
    _row(db, run)["status"] = "finalized"


# ── an allowance ─────────────────────────────────────────────────────────────

def test_an_allowance_reaches_the_payslip_and_each_base_it_counts_for(world):
    _give(_head(), 5_000_00, ASHA)
    slip = _slips(world, _run())[ASHA]
    assert (slip["gross_paise"], slip["own_earnings_paise"], slip["own_taxable_paise"]) == (20_000_00, 5_000_00, 5_000_00)
    assert (slip["pf_wages_paise"], slip["pf_employee_paise"]) == (15_000_00, 1_800_00)
    assert (slip["esi_wages_paise"], slip["esi_employee_paise"], slip["esi_employer_paise"]) == (20_000_00, 150_00, 650_00)
    assert slip["net_paise"] == 20_000_00 - 1_800_00 - 150_00
    assert [(x["name"], x["amount_paise"]) for x in slip["own_heads"]] == [("Shift allowance", 5_000_00)]
    emp = world.rows("payroll_employees")[0]
    esic = build_esic_return(slips=[slip], employees_by_id={ASHA: emp}, days_in_month=31, employee_rate_bps=75)
    assert [m.wages_rupees for m in esic.members] == [20_000] and not esic.problems
    member = build_ecr(slips=[slip], employees_by_id={ASHA: emp}, days_in_month=31, wage_ceiling_for=lambda _wages: 25_000_00, employee_rate_bps=1200).members[0]
    assert (member.gross_wages, member.epf_wages) == (20_000, 15_000)


def test_the_whole_of_a_wage_allowance_is_wages_and_an_excluded_one_counts_toward_the_half(world):
    _give(_head(pf=True), 5_000_00, ASHA)
    assert _slips(world, _run())[ASHA]["pf_wages_paise"] == 20_000_00
    for table in ("payroll_runs", "payroll_slips"):
        world.rows(table).clear()
    _give(_head("Travelling", nature="conveyance", esi=False), 30_000_00, ASHA)
    slip = _slips(world, _run())[ASHA]
    # Rs 20,000 of wages and Rs 30,000 left out: half of Rs 50,000 is Rs 25,000, so Rs 5,000 of what was left out is wages after all.
    assert (slip["pf_wages_paise"], slip["pf_wages_addback_paise"]) == (25_000_00, 5_000_00)


def test_it_is_cut_by_unpaid_days_only_where_the_head_says_so(world):
    _give(_head(), 5_000_00, ASHA)
    _give(_head("Uniform", follows_attendance=False), 1_000_00, ASHA)
    next(a for a in world.rows("attendance") if a["employee_id"] == ASHA and a["month"] == 10)["lop_days"] = 13
    slip = _slips(world, _run())[ASHA]
    assert sorted((x["name"], x["amount_paise"], x["recorded_paise"]) for x in slip["own_heads"]) == [("Shift allowance", 2_500_00, 5_000_00), ("Uniform", 1_000_00, 1_000_00)]
    assert slip["gross_paise"] == 7_500_00 + 3_500_00


def test_the_years_tax_counts_a_taxable_allowance_and_not_what_was_spent_on_the_job(world):
    plain = _slips(world, _run())[BALA]["tds_paise"]
    tax = {}
    for name, taxable in (("Duty allowance", True), ("Tools", False)):
        for table in ("payroll_runs", "payroll_slips", "payroll_pay_heads", "payroll_employee_pay_heads"):
            world.rows(table).clear()
        _give(_head(name, nature="regular" if taxable else "special_expenses", esi=False, taxable=taxable), 20_000_00, BALA)
        slip = _slips(world, _run())[BALA]
        tax[name], kept = slip["tds_paise"], slip["own_taxable_paise"]
        assert slip["gross_paise"] == 2_20_000_00 and kept == (20_000_00 if taxable else 0)
    assert tax["Tools"] == plain < tax["Duty allowance"]
    assert "own_taxable_paise" in _SALARY_COMPONENTS


def test_an_earlier_months_money_for_expenses_is_not_salary_in_the_estimate(world):
    _give(_head("Tools", nature="special_expenses", esi=False, taxable=False), 20_000_00, BALA)
    _release(world, _run())
    paid = slip_inputs._tds_already_deducted_this_fy(world, FIRM, CLIENT, "2026-11", "2026-27")[BALA]
    assert paid[2] == 2_00_000_00, "the gross was 2,20,000 and 20,000 of it is not salary"


def test_the_people_screen_the_projection_and_the_position_show_the_runs_figures(world, monkeypatch):
    monkeypatch.setattr(service, "ist_today", lambda: __import__("datetime").date(2026, 10, 5))
    seams.put(monkeypatch, "payroll", "ist_today", lambda: __import__("datetime").date(2026, 10, 5))
    monkeypatch.setattr(attendance_sheet.personal_data_access, "record_for_clients", lambda *a, **k: None)
    monkeypatch.setattr(attendance_sheet.personal_data_access, "record", lambda *a, **k: None)
    _give(_head(), 5_000_00, ASHA)
    before = {r["employee_id"]: r for r in P.statutory_position(CLIENT, "2026-10", USER)["data"]["rows"]}[ASHA]
    slip = _slips(world, _run())[ASHA]
    for key in ("pf_employee_paise", "esi_employee_paise", "esi_employer_paise"):
        assert before[key] == slip[key], key
    people = {e["id"]: e for e in P.list_employees(client_id=CLIENT, include_inactive=False, current_user=USER)["data"]}
    assert people[ASHA]["full_month_gross_paise"] == slip["gross_paise"] and people[BALA]["full_month_gross_paise"] == 2_00_000_00
    assert H.ON_THE_ROW not in people[ASHA]


# ── a deduction ──────────────────────────────────────────────────────────────

def test_a_deduction_comes_off_the_pay_and_is_owed_to_whoever_it_is_for(world):
    head = _head("Canteen", side="deduction", nature="amenity", esi=False)
    _give(head, 1_200_00, ASHA, BALA)
    run = _run()
    slip, row = _slips(world, run)[ASHA], _row(world, run)
    assert slip["own_deductions_paise"] == 1_200_00 and slip["net_paise"] == 15_000_00 - 1_800_00 - slip["esi_employee_paise"] - 1_200_00
    assert row["total_own_deductions_paise"] == 2_400_00
    employer = sum(s["pf_employer_paise"] + s["esi_employer_paise"] for s in _slips(world, run).values()) + row["total_edli_paise"] + row["total_pf_admin_paise"]
    accounts = {k: k for k in ("salary_exp", "net", "pf", "esi", "pt", "tds", "loans", "lwf", "own", "employer_contribution")}
    lines = Phase2JournalService._build_payroll_lines(accounts, row, employer)
    assert sum(x["debit_paise"] for x in lines) == sum(x["credit_paise"] for x in lines)
    assert [x["credit_paise"] for x in lines if x["account_id"] == "own"] == [2_400_00]


def test_all_deductions_stay_within_half_of_the_wages_and_the_rest_goes_to_the_next_month(world):
    _society()
    first = _run()
    slip = _slips(world, first)[ASHA]
    # Half of Rs 15,000 is Rs 7,500. Provident fund and ESI take Rs 1,800 and Rs 113, so Rs 5,587 of the Rs 8,000 can be taken.
    assert slip["esi_employee_paise"] == 113_00
    assert (slip["own_deductions_paise"], slip["own_heads"][0]["not_taken_paise"]) == (5_587_00, 2_413_00)
    said = [g for g in first["statutory_gaps"] if "Credit society" in g]
    assert len(said) == 1 and "₹5,587" in said[0] and "₹8,000" in said[0] and "half of its wages" in said[0] and "next month" in said[0]
    assert any("Credit society" in g for g in run_release._release_gaps(world, FIRM, _row(world, first)))
    _release(world, first)
    again = _slips(world, _run("2026-11"))[ASHA]
    assert again["own_heads"][0]["asked_paise"] == 10_413_00 and again["own_heads"][0]["not_taken_paise"] == 10_413_00 - again["own_deductions_paise"]


def test_what_is_left_over_is_still_owed_after_the_deduction_ends_and_not_where_the_head_does_not_carry_it(world):
    _society(8_000_00, ASHA)
    amount = world.rows("payroll_employee_pay_heads")[0]
    _release(world, _run())
    doors.end_an_amount(amount["id"], doors.EndPayHeadIn(client_id=CLIENT, last_month="2026-10"), current_user=USER)
    line = _slips(world, _run("2026-11"))[ASHA]["own_heads"][0]
    assert (line["recorded_paise"], line["asked_paise"], line["amount_paise"]) == (0, 2_413_00, 2_413_00)
    slips = [("2026-10", {"employee_id": ASHA, "own_heads": [{"side": "deduction", "head_id": "h", "not_taken_paise": 500, "carries_forward": False}]})]
    assert H.left_over(slips) == {}
    slips.append(("2026-09", {"employee_id": ASHA, "own_heads": [{"side": "deduction", "head_id": "h", "not_taken_paise": 900, "carries_forward": True}]}))
    assert H.left_over(slips) == {}, "the later month decides"


def test_a_draft_leaves_nothing_over(world):
    _society()
    _run()
    assert service.held_for(world, FIRM, CLIENT, "2026-11")[ASHA][0].brought_paise == 0


def test_the_half_is_of_the_wages_for_paying_wages_which_house_rent_is_part_of():
    slip = {"gross_paise": 20_000_00, "net_paise": 20_000_00, "pf_wages_paise": 10_000_00, "own_heads": []}
    assert H.payment_wages_paise(slip) == 20_000_00 and H.room_paise(slip, "2026-10") == 10_000_00
    assert H.room_paise(slip, "2025-10") == 20_000_00, "the Code began on 21-11-2025"
    commission = {**slip, "own_heads": [{"side": "earning", "nature": "commission", "amount_paise": 4_000_00, "pf_wages": False}]}
    assert H.payment_wages_paise(commission) == 16_000_00
    assert H.payment_wages_paise({**slip, "one_time_earnings_paise": 5_000_00, "one_time_pf_wages_paise": 1_000_00}) == 16_000_00
    assert H.room_paise({**slip, "net_paise": 9_000_00}, "2026-10") == 0, "eleven thousand is already more than half"


def test_a_loans_instalment_stays_within_the_half_too(world):
    emp = {"basic_paise": 20_000_00, "pf_applicable": False}
    slip = slip_engine._compute_slip(emp, fy="2026-27", pt_month=10, loan_instalment_paise=15_000_00)
    assert slip["loan_recovery_paise"] == 10_000_00 and slip["net_paise"] == 10_000_00
    assert slip_engine._compute_slip(emp, fy="2025-26", pt_month=10, loan_instalment_paise=15_000_00)["loan_recovery_paise"] == 15_000_00


# ── what is kept ─────────────────────────────────────────────────────────────

def test_a_released_month_is_not_restated_when_the_head_changes_or_goes(world):
    head = _head()
    _give(head, 5_000_00, ASHA)
    run = _run()
    _release(world, run)
    before = dict(_slips(world, run)[ASHA])
    amount = world.rows("payroll_employee_pay_heads")[0]
    doors.end_an_amount(amount["id"], doors.EndPayHeadIn(client_id=CLIENT, last_month="2026-10"), current_user=USER)
    doors.change_pay_head(head, doors.PayHeadIn(client_id=CLIENT, name="Night shift", side="earning", nature="regular", pf_wages=True, esi_wages=True,
                                                is_active=False), current_user=USER)
    assert _slips(world, run)[ASHA] == before and before["own_heads"][0]["name"] == "Shift allowance"
    assert _slips(world, _run("2026-11"))[ASHA]["own_heads"] == []


def test_a_change_after_the_draft_is_said_at_the_release_until_the_run_is_recomputed(world):
    head = _head()
    run = _run()
    assert not any("changed after" in g for g in run_release._release_gaps(world, FIRM, _row(world, run)))
    _give(head, 5_000_00, ASHA)
    said = [g for g in run_release._release_gaps(world, FIRM, _row(world, run)) if "changed after" in g]
    assert len(said) == 1 and said[0].startswith("Asha, October 2026:")
    P.recompute_run(run["id"], USER)
    assert not any("changed after" in g for g in run_release._release_gaps(world, FIRM, _row(world, run)))
    doors.change_pay_head(head, doors.PayHeadIn(client_id=CLIENT, name="Shift allowance", side="earning", nature="regular", pf_wages=True, esi_wages=True),
                          current_user=USER)
    assert any("changed after" in g for g in run_release._release_gaps(world, FIRM, _row(world, run)))


def test_the_payslip_prints_each_by_its_name_and_adds_up(world):
    _give(_head(), 5_000_00, ASHA)
    _society(1_000_00, ASHA)
    slip = _slips(world, _run())[ASHA]
    rows, total = payslip_pdf_service.deduction_lines(slip)
    assert ["Credit society", "Rs.1,000.00"] in rows and total == slip["gross_paise"] - slip["net_paise"]
    assert payslip_pdf_service.earning_lines(slip)[1:] == [["Basic", "Rs.15,000.00"], ["Shift allowance", "Rs.5,000.00"], ["Gross Salary", "Rs.20,000.00"]]
    ytd = payslip_pdf_service.ytd_totals([slip])
    assert ytd["gross_paise"] - ytd["deductions_paise"] == ytd["net_paise"]


def test_the_bonus_register_counts_a_wage_allowance_of_a_month_before_the_code():
    slip = {"basic_paise": 7_000_00, "own_earnings_paise": 3_000_00, "working_days": 26, "lop_days": 0,
            "own_heads": [{"side": "earning", "amount_paise": 2_000_00, "pf_wages": True}, {"side": "earning", "amount_paise": 1_000_00, "pf_wages": False}]}
    wages, _ = bonus_register_service.month_wages(slip, "2025-06")
    assert sorted(w.earned_paise for w in wages.values()) == [7_000_00, 9_000_00]


# ── the doors ────────────────────────────────────────────────────────────────

def test_a_new_amount_takes_over_and_taking_it_away_brings_the_old_one_back(world):
    head = _head()
    _give(head, 5_000_00, ASHA)
    _give(head, 6_000_00, ASHA, month="2026-11")
    assert [service.held_for(world, FIRM, CLIENT, m)[ASHA][0].amount_paise for m in ("2026-10", "2026-11", "2027-01")] == [5_000_00, 6_000_00, 6_000_00]
    later = next(r for r in world.rows("payroll_employee_pay_heads") if r["from_month"] == "2026-11")
    doors.take_an_amount_away(later["id"], client_id=CLIENT, current_user=USER)
    assert service.held_for(world, FIRM, CLIENT, "2026-11")[ASHA][0].amount_paise == 5_000_00
    listed = doors.list_an_employees_pay_heads(ASHA, CLIENT, USER)["data"]
    assert [a["amount_paise"] for a in listed["amounts"]] == [5_000_00] and world.read, "who looked is kept"


@pytest.mark.parametrize("act", ["give", "end", "take"])
def test_a_released_month_cannot_be_reached_into(world, act):
    head = _head()
    _give(head, 5_000_00, ASHA)
    amount = world.rows("payroll_employee_pay_heads")[0]
    _release(world, _run())
    doing = {"give": lambda: _give(_head("Tea"), 100_00, ASHA),
             "end": lambda: doors.end_an_amount(amount["id"], doors.EndPayHeadIn(client_id=CLIENT, last_month="2026-10"), current_user=USER)
             and doors.end_an_amount(amount["id"], doors.EndPayHeadIn(client_id=CLIENT, last_month="2026-09"), current_user=USER),
             "take": lambda: doors.take_an_amount_away(amount["id"], client_id=CLIENT, current_user=USER)}
    with pytest.raises(HTTPException) as refused:
        doing[act]()
    assert refused.value.status_code in (409, 422)
    assert act == "end" or "October 2026 is released" in refused.value.detail


def test_another_clients_head_amount_or_employee_is_not_found(world):
    world.seed("payroll_pay_heads", {"id": "h2", "firm_id": FIRM, "client_id": "C2", "name": "Theirs", "side": "earning", "nature": "regular", "is_active": True})
    world.seed("payroll_employee_pay_heads", {"id": "a2", "firm_id": FIRM, "client_id": "C2", "employee_id": "x", "head_id": "h2", "amount_paise": 1, "from_month": "2026-04"})
    world.seed("payroll_employees", {"id": "e9", "firm_id": FIRM, "client_id": "C2", "name": "Chitra", "status": "active"})
    mine = _head()
    for act in (lambda: _give("h2", 100_00, ASHA), lambda: _give(mine, 100_00, "e9"), lambda: doors.remove_pay_head("h2", client_id=CLIENT, current_user=USER),
                lambda: doors.take_an_amount_away("a2", client_id=CLIENT, current_user=USER)):
        with pytest.raises(HTTPException) as refused:
            act()
        assert refused.value.status_code == 404
    assert [h["name"] for h in doors.list_pay_heads(CLIENT, USER)["data"]["heads"]] == ["Shift allowance"]


def test_a_head_somebody_had_is_switched_off_and_not_removed(world):
    head = _head()
    _give(head, 5_000_00, ASHA)
    with pytest.raises(HTTPException) as refused:
        doors.remove_pay_head(head, client_id=CLIENT, current_user=USER)
    assert refused.value.status_code == 409 and "switched off" in refused.value.detail
    doors.change_pay_head(head, doors.PayHeadIn(client_id=CLIENT, name="Shift allowance", side="earning", nature="regular", esi_wages=True, is_active=False),
                          current_user=USER)
    with pytest.raises(HTTPException) as refused:
        _give(head, 1_00, BALA)
    assert "switched off" in refused.value.detail
    never = _head("Never given")
    assert doors.remove_pay_head(never, client_id=CLIENT, current_user=USER)["data"] == {"removed": 1}


def test_a_failed_read_stops_the_run_and_never_pays_without_the_heads(world, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("no route to the database")
    monkeypatch.setattr(service, "heads", broken)
    with pytest.raises(RuntimeError):
        _run()
    assert world.rows("payroll_slips") == []
