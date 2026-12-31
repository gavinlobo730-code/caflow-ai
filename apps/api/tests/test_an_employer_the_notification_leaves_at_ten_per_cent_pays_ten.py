"""An employer S.O. 3582(E) of 1 July 2026 leaves out of twelve per cent. pays provident fund at ten (POST-A-933, migration 940).

WHAT WAS WRONG
    Payroll knew one rate. Section 16(1)(a) of the Code on Social Security, 2020 says ten per cent., its proviso makes it twelve for whoever the Central
    Government notifies, and the notification leaves out the jute, beedi, brick, coir (other than spinning) and guar gum employers and one with an approved
    insolvency plan. Such a client's staff had 2 per cent. of wages too much taken and the client paid as much too much.

Every figure is worked by hand. Rs 40,000 of wages against the Rs 25,000 ceiling: 10% is Rs 2,500 a side, 8.33% is Rs 2,082.50, paid as Rs 2,083, so the
provident fund keeps Rs 417 of the employer's part. At 12% the same are Rs 3,000 and Rs 917.
"""
from __future__ import annotations

import pathlib
import re
from datetime import date

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.payroll import contribution_rate as R
from routers import payroll as P
from services.payroll import contributions, fund_returns, run_builder, run_release
from tests import seams
from routers import payroll_pf_rate as doors
from services import pf_rate_service as service
from services import voluntary_pf_service

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"
FIRM, CLIENT = "F1", "C1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}
JUTE = R.Reduced("jute", "2026-08")


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_texts_say_what_the_module_says_they_say():
    code = _flat("code-on-social-security-2020.txt")
    for words in ("contributions paid by the employer to the fund shall be ten per cent. of the wages",
                  "may, if any employee so desires, be an amount exceeding ten per cent. of the wages",
                  "exceeding eight and one-third per cent. of the wages"):
        assert words in code, words
    notified = _flat("epf-contribution-rate-so-3582e-2026-07-01.txt")
    for words in ("specifies twelve percent as the contribution to be paid by the employer and the employees of every establishment",
                  "resolution plan or repayment plan has been approved", "(a) jute Industry", "(b) beedi Industry", "(c) brick Industry",
                  "(d) coir Industry other than the spinning sector", "(e) guar gum factories", "21 st day of November, 2025"):
        assert words in notified, words
    assert not re.search(r"(?i)less than|fewer than|number of (employees|persons)|employing", notified), "the screen says how many work there is not in it"
    assert len(R.CLASSES) == 6, "one kind for the approved plan and five industries"


# ── the rate ─────────────────────────────────────────────────────────────────

def test_both_contributions_are_ten_and_the_pension_still_comes_out_of_the_employers():
    ten = contributions._compute_pf(40_000_00, "2026-27", month=10, reduced=JUTE)
    twelve = contributions._compute_pf(40_000_00, "2026-27", month=10)
    assert (ten["employee"], ten["employer"], ten["employer_eps"], ten["employer_epf"]) == (2_500_00, 2_500_00, 2_083_00, 417_00)
    assert (twelve["employee"], twelve["employer"], twelve["employer_eps"], twelve["employer_epf"]) == (3_000_00, 3_000_00, 2_083_00, 917_00)
    assert (ten["edli"], ten["admin"]) == (twelve["edli"], twelve["admin"]) == (125_00, 125_00), "neither is part of the contribution"
    assert contributions._compute_pf(40_000_00, "2026-27", month=10, reduced=JUTE, on_actual_wages=True)["employee"] == 4_000_00


@pytest.mark.parametrize("fy, month, bps", [("2026-27", 7, 1200), ("2026-27", 8, 1000), ("2026-27", 11, 1000), ("2026-27", 12, 1200), ("2026-27", None, 1200)])
def test_the_rate_is_ten_only_in_the_months_recorded(fy, month, bps):
    r = R.rates(fy, month, R.Reduced("brick", "2026-08", "2026-11"))
    assert (r.employee_rate_bps, r.employer_rate_bps) == (bps, bps)
    assert R.rates(fy, month, None).employee_rate_bps == 1200


def test_the_month_the_ceiling_changed_in_is_ten_of_the_two_part_wage():
    # EPFO's own working of September 2026: 15,000 x 16/30 + 25,000 x 14/30 = Rs 19,666.67, and ten per cent. of it is Rs 1,967.
    assert contributions._compute_pf(40_000_00, "2026-27", month=9, reduced=JUTE)["employee"] == 1_967_00


def test_an_employee_paid_more_voluntarily_starts_from_ten_there():
    slip = {"gross_paise": 40_000_00, "pf_wages_paise": 40_000_00, "pf_employee_paise": 2_500_00, "net_paise": 37_500_00, "pf_admin_paise": 125_00}
    from domain.payroll.voluntary_pf import Choice
    fixed = Choice("2026-10", None, None, 1_500_00)
    _, said = contributions._with_voluntary_pf(slip, fixed, who="Asha", month="2026-10", fy="2026-27", pf_applicable=True, reduced=JUTE)
    assert not said, "Rs 1,500 is ten per cent. of the Rs 15,000 above the ceiling"
    _, said = contributions._with_voluntary_pf(slip, fixed, who="Asha", month="2026-10", fy="2026-27", pf_applicable=True)
    assert "less than 12%" in said[0]


def test_gratuity_wages_count_the_ten_where_the_employer_counts_its_own_contribution():
    # Basic Rs 20,000 and house rent Rs 24,000: Rs 2,000 is over the half, so the wage is Rs 22,000. The employer's own contribution on that, counted in the
    # test, adds half of itself: Rs 2,200 at ten and Rs 2,640 at twelve.
    emp = {"basic_paise": 20_000_00, "hra_percent": 120, "pf_applicable": True, "eps_eligible": True}
    counted = [contributions._gratuity_wages(emp, date(2026, 12, 31), R.ClientPf(True, reduced))["code_wages_paise"] for reduced in (JUTE, None)]
    assert counted == [23_100_00, 23_320_00]


# ── what a run says ──────────────────────────────────────────────────────────

def _slip(employee_paise, **over):
    return {"pf_employee_paise": employee_paise, "pf_wages_paise": 40_000_00, **over}


def test_a_month_the_older_notification_governed_is_worked_at_twelve_and_named():
    recorded = R.Reduced("jute", "2025-12")
    assert R.rates("2025-26", 11, recorded).employee_rate_bps == 1200
    said = R.gaps([_slip(1_800_00)], "2025-11", "2025-26", recorded)
    assert len(said) == 1 and "November 2025 was worked out at 12%" in said[0] and "is not held here" in said[0]
    assert R.gaps([_slip(1_800_00)], "2025-11", "2025-26", None) == [] and R.gaps([_slip(0)], "2025-11", "2025-26", recorded) == []


def test_slips_worked_at_the_other_rate_ask_for_a_recompute_and_right_ones_say_nothing():
    for reduced, right, wrong, rate in ((JUTE, 2_500_00, 3_000_00, "10%"), (None, 3_000_00, 2_500_00, "12%")):
        assert R.gaps([_slip(right)], "2026-10", "2026-27", reduced) == []
        said = R.gaps([_slip(right), _slip(wrong)], "2026-10", "2026-27", reduced)
        assert len(said) == 1 and f"not worked out at {rate}" in said[0] and "Recompute" in said[0]
    assert R.gaps([_slip(4_000_00, pf_voluntary_paise=1_500_00)], "2026-10", "2026-27", JUTE) == [], "the employee's own extra is not the rate"
    assert R.gaps([_slip(4_000_00, pf_on_actual_wages=True)], "2026-10", "2026-27", JUTE) == []
    assert R.gaps([_slip(2_222_00)], "2026-10", "2026-27", JUTE) == [], "neither rate: another question's to ask"


# ── the run, the return and the hand-off ─────────────────────────────────────

@pytest.fixture()
def world(monkeypatch):
    from tests.e2e_harness import FakeDB, wire_e2e
    db = FakeDB()
    wire_e2e(monkeypatch, db, [P, doors])
    seams.put(monkeypatch, (P, doors), "_db", lambda: db)
    seams.put(monkeypatch, (P, doors), "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    seams.put(monkeypatch, "payroll", "income_tax_rate_gap", lambda fy: None)
    monkeypatch.setattr(service, "privileged_for", lambda _db: db)
    monkeypatch.setattr(service, "service_db_or_503", lambda _what: db)
    monkeypatch.setattr(voluntary_pf_service.db_provider, "privileged_for", lambda _db: db)
    monkeypatch.setattr(voluntary_pf_service.db_provider, "service_db_or_503", lambda _what: db)
    monkeypatch.setattr(voluntary_pf_service, "log_event", lambda *a, **k: None)
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2026-04-01"})
    db.seed("client_payroll_settings", {"id": "cps", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True, "employer_pf_in_half_test": None,
                                        "pf_reduced_class": None, "pf_reduced_from": None, "pf_reduced_to": None})
    for name in ("Salaries Expense", "Net Salary Payable", "PF Payable", "ESI Payable", "PT Payable", "TDS Payable - Salary"):
        db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_name": name, "is_active": True})
    db.seed("payroll_employees", {"id": "e1", "name": "Asha", "basic_paise": 40_000_00, "da_paise": 0, "hra_paise": 0, "other_allowances_paise": 0,
                                  "pf_applicable": True, "eps_eligible": True, "esi_applicable": False, "pt_applicable": False, "uan": "100200300401",
                                  "firm_id": FIRM, "client_id": CLIENT, "status": "active", "is_active": True, "joining_date": "2024-04-01"})
    db.seed("attendance", {"firm_id": FIRM, "employee_id": "e1", "month": 10, "year": 2026, "working_days": 26, "days_present": 26,
                           "casual_leaves": 0, "sick_leaves": 0, "earned_leaves": 0, "lop_days": 0})
    return db


def _settings(db):
    return next(r for r in db.rows("client_payroll_settings") if r["client_id"] == CLIENT)


def _record(kind="jute", first="2026-08", last=None):
    return doors.record_pf_rate(doors.PfRateIn(client_id=CLIENT, kind=kind, first_month=first, last_month=last), USER)["data"]


def _run(month="2026-10"):
    return P.create_run(run_builder.PayrollRunIn(client_id=CLIENT, month=month), USER)["data"]


def test_the_run_deducts_ten_and_the_return_and_the_hand_off_follow_it(world):
    _record()
    run = _run()
    slip = next(s for s in world.rows("payroll_slips") if s["run_id"] == run["id"])
    assert (slip["pf_employee_paise"], slip["pf_employer_paise"], slip["pf_employer_eps_paise"], slip["pf_employer_epf_paise"]) == \
        (2_500_00, 2_500_00, 2_083_00, 417_00)
    row = next(r for r in world.rows("payroll_runs") if r["id"] == run["id"])
    assert not [g for g in run_release._release_gaps(world, FIRM, row) if "rate" in g], "nothing to say of a run that followed the record"
    row["status"] = "finalized"
    _run_row, _month, file = fund_returns._build_run_ecr(world, USER, run["id"])
    assert file.problems == []
    line = file.to_text().splitlines()[0].split("#~#")
    assert (int(line[6]), int(line[7]), int(line[8])) == (2_500, 2_083, 417)
    panels = P.run_handoff(run["id"], USER)["data"]["obligations"]
    pf = next(p for p in panels if any("contribution rate" in w for w in p["warnings"]))
    assert any("This file was built at 10%" in w for w in pf["warnings"])


def test_a_rate_recorded_after_the_draft_is_said_at_the_release_until_it_is_recomputed(world):
    run = _run()
    row = next(r for r in world.rows("payroll_runs") if r["id"] == run["id"])
    _record()
    assert any("not worked out at 10%" in g for g in run_release._release_gaps(world, FIRM, row))
    P.recompute_run(run["id"], USER)
    assert not any("not worked out at" in g for g in run_release._release_gaps(world, FIRM, row))


def test_the_statutory_position_before_a_run_is_the_figure_the_run_will_have(world):
    _record()
    before = P.statutory_position(CLIENT, "2026-10", USER)["data"]["rows"][0]
    assert (before["pf_employee_paise"], before["pf_employer_epf_paise"]) == (2_500_00, 417_00)


def test_a_failed_read_of_the_settings_stops_the_run(world, monkeypatch):
    def away(_db):
        raise RuntimeError("no route to the database")
    monkeypatch.setattr(service, "privileged_for", away)
    with pytest.raises(RuntimeError):
        contributions._client_pf(world, FIRM, CLIENT)


def test_a_voluntary_rate_of_ten_is_taken_there_and_refused_at_a_client_on_twelve(world):
    from routers import payroll_voluntary_pf as vpf
    employee = world.rows("payroll_employees")[0]
    values = {"first_month": "2026-10", "rate_bps": 1000}
    with pytest.raises(HTTPException) as refused:
        voluntary_pf_service.record(world, firm_id=FIRM, client_id=CLIENT, employee=employee, values=values, current_user=USER)
    assert "12% or more" in refused.value.detail
    _record()
    assert voluntary_pf_service.record(world, firm_id=FIRM, client_id=CLIENT, employee=employee, values=values, current_user=USER)["rate_bps"] == 1000
    assert vpf.router.prefix == "/api/payroll/voluntary-pf"


# ── the doors ────────────────────────────────────────────────────────────────

def test_it_is_recorded_read_ended_and_cleared(world):
    nothing = doors.read_pf_rate(CLIENT, USER)["data"]
    assert nothing["recorded"] is None and [k["value"] for k in nothing["kinds"]] == list(R.CLASSES)
    assert "fewer than 20 employees is not one of them" in nothing["note"] and nothing["from_month"] == "2025-12"
    assert _record("coir", "2026-04", "2026-09")["recorded"] == {"kind": "coir", "first_month": "2026-04", "last_month": "2026-09"}
    held = _settings(world)
    assert (held["pf_reduced_from"], held["pf_reduced_to"], held["payroll_enabled"], held["updated_by"]) == ("2026-04-01", "2026-09-01", True, "u1")
    assert doors.read_pf_rate(CLIENT, USER)["data"]["recorded"]["kind"] == "coir"
    assert _record(kind=None, first=None)["recorded"] is None and _settings(world)["pf_reduced_from"] is None


@pytest.mark.parametrize("over, words", [
    ({"kind": "bakery"}, "which kind of employer"), ({"first": None}, "Choose the first salary month"), ({"first": "2025-11"}, "from December 2025"),
    ({"last": "2026-07"}, "cannot be before"),
])
def test_what_does_not_fit_is_refused_in_words(world, over, words):
    with pytest.raises(HTTPException) as refused:
        _record(**over)
    assert refused.value.status_code == 422 and words in refused.value.detail and _settings(world)["pf_reduced_class"] is None


def test_a_month_that_is_not_one_is_refused_by_the_request_itself(world):
    """The month is a type since POST-A-958, so the door is never reached with one."""
    with pytest.raises(ValidationError, match="written YYYY-MM"):
        _record(last="later")
    assert _settings(world)["pf_reduced_class"] is None


def test_a_released_month_keeps_the_rate_it_was_worked_at(world):
    run = _run()
    next(r for r in world.rows("payroll_runs") if r["id"] == run["id"])["status"] = "finalized"
    with pytest.raises(HTTPException) as refused:
        _record(first="2026-08")
    assert refused.value.status_code == 409 and "October 2026 is released" in refused.value.detail
    assert _record(first="2026-11")["recorded"]["first_month"] == "2026-11", "a month after it is free"
    assert _record(first="2026-12")["recorded"]["first_month"] == "2026-12", "and may be moved while nothing of it is released"


def test_another_clients_and_another_firms_settings_are_not_read(world):
    world.seed("client_payroll_settings", {"id": "x", "firm_id": FIRM, "client_id": "C2", "pf_reduced_class": "jute", "pf_reduced_from": "2026-01-01"})
    world.seed("client_payroll_settings", {"id": "y", "firm_id": "F2", "client_id": CLIENT, "pf_reduced_class": "jute", "pf_reduced_from": "2026-01-01"})
    assert service.of_client(world, FIRM, CLIENT) == R.NOTHING_RECORDED
    assert service.of_client(world, FIRM, "C2").reduced == R.Reduced("jute", "2026-01")
