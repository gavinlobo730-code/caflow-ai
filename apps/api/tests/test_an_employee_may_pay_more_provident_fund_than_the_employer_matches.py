"""An employee's voluntary provident fund contribution is deducted, filed and shown as theirs alone (POST-A-806, migration 912).

WHAT WAS MISSING
    Paragraph 19 of the Employees' Provident Funds Scheme, 2026 lets an employee contribute more on the wages above the ceiling while the employer matches
    none of it. Payroll could not hold it: the only record above the ceiling was the JOINT option of paragraph 9(4), under which the employer pays 12% on the
    whole wage, so a CA had to leave the extra out or charge the employer a contribution it does not owe.

Every figure below is worked by hand from a wage of Rs 40,000 and the Rs 25,000 ceiling, so Rs 15,000 is above it: 12% is Rs 1,800, 20% is Rs 3,000.
"""
from __future__ import annotations

import pathlib
import re

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from domain.payroll import handoff, voluntary_pf as V
from domain.payroll.ecr import build_ecr
from domain.payroll.statutory import pf_rates_for_month
from routers import payroll as P
from services.payroll import run_builder, run_release
from tests import seams
from routers import payroll_voluntary_pf as doors
from services import payslip_pdf_service, voluntary_pf_service as service

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
FIRM, CLIENT, EMP = "F1", "C1", "e1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}
CEILING = 25_000_00


def test_the_scheme_says_what_the_module_says_it_says():
    scheme = re.sub(r"\s+", " ", (SOURCES / "labour-codes/epf-scheme-2026-gazette-473-2026-06-29.txt").read_text())
    for words in ("contribute on a voluntary basis, an additional contribution on wages exceeding the statutory wage ceiling at statutory rate or at any rate "
                  "in excess of statutory rate",
                  "the employer shall be under no obligation to match the additional voluntary contributions",
                  "opt to reduce or stop making such additional voluntary contributions"):
        assert words in scheme, words
    assert re.search(r"liable to pay additional administrative charges on such wages, on which .{0,40}voluntary contributions are paid", scheme)
    code = re.sub(r"\s+", " ", (SOURCES / "labour-codes/code-on-wages-2019.txt").read_text())
    assert "fifty per cent" in code


# ── the working ──────────────────────────────────────────────────────────────

def _work(choice, *, wages=40_000_00, left=30_000_00, joint=False, applicable=True):
    return V.work(choice, who="Asha", month="2026-10", pf_applicable=applicable, pf_wages_paise=wages, ceiling_paise=CEILING, statutory_rate_bps=1200,
                  on_actual_wages=joint, wages_left_paise=left, all_wages_paise=wages, other_deductions_paise=wages - left)


def _rate(bps, first="2026-10", last=None):
    return V.Choice(first, last, bps, None)


def _amount(paise, first="2026-10", last=None):
    return V.Choice(first, last, None, paise)


def test_a_rate_is_on_the_wages_above_the_ceiling_only():
    assert _work(_rate(2000)) == V.Worked(3_000_00, 15_000_00, ())
    assert _work(_rate(1200)).contribution_paise == 1_800_00
    # Rs 40,004 less Rs 25,000 at 12% is Rs 1,800.48, and Rs 40,005 is Rs 1,800.60: the scheme's own rounding, fifty paise upwards.
    assert _work(_rate(1200), wages=40_004_00).contribution_paise == 1_800_00
    assert _work(_rate(1200), wages=40_005_00).contribution_paise == 1_801_00


def test_a_wage_that_does_not_pass_the_ceiling_bears_none_and_says_so():
    for wages in (24_000_00, CEILING):
        got = _work(_amount(2_000_00), wages=wages)
        assert got.contribution_paise == 0 and "do not pass it" in got.said[0] and "₹25,000" in got.said[0]


def test_a_rate_beside_the_joint_option_is_left_out_and_a_fixed_amount_is_taken():
    refused = _work(_rate(2000), joint=True)
    assert refused.contribution_paise == 0 and "Record the extra as a fixed amount" in refused.said[0]
    assert _work(_amount(2_000_00), joint=True) == V.Worked(2_000_00, 15_000_00, ())


def test_it_never_takes_more_than_what_is_left_of_the_wages_and_names_a_month_past_the_half():
    got = _work(_amount(9_000_00), left=2_500_50)
    assert got.contribution_paise == 2_500_00, "a whole rupee, and no more than what is left"
    assert "cannot be more than what is left" in got.said[0] and any("Section 18(3)" in s for s in got.said)
    assert not _work(_amount(9_000_00), left=30_000_00).said, "Rs 10,000 of other deductions and Rs 9,000 is under half of Rs 40,000"
    past = _work(_amount(11_000_00), left=30_000_00)
    assert past.contribution_paise == 11_000_00 and len(past.said) == 1 and "₹21,000" in past.said[0]


def test_a_fixed_amount_under_the_ordinary_rate_is_deducted_and_named():
    got = _work(_amount(500_00))
    assert got.contribution_paise == 500_00 and "less than 12%" in got.said[0] and "₹1,800" in got.said[0]


def test_the_choice_that_began_last_decides_and_an_older_one_does_not_come_back():
    rows = [{"first_month": "2026-07-01", "last_month": None, "rate_bps": 1200, "amount_paise": None},
            {"first_month": "2026-09-01", "last_month": "2026-10-01", "rate_bps": None, "amount_paise": 2_000_00}]
    assert V.in_force(rows, "2026-06") is None
    assert V.in_force(rows, "2026-08").rate_bps == 1200
    assert V.in_force(rows, "2026-10").amount_paise == 2_000_00
    assert V.in_force(rows, "2026-11") is None


# ── the run, the release and the return ──────────────────────────────────────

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
    monkeypatch.setattr(service.db_provider, "privileged_for", lambda _db: db)
    monkeypatch.setattr(service.db_provider, "service_db_or_503", lambda _what: db)
    db.logged, db.read = [], []
    monkeypatch.setattr(service, "log_event", lambda *a, **k: db.logged.append((a, k)))
    monkeypatch.setattr(doors.personal_data_access, "record", lambda *a, **k: db.read.append(k))
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2026-04-01"})
    db.seed("client_payroll_settings", {"id": "cps", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True})
    for name in ("Salaries Expense", "Net Salary Payable", "PF Payable", "ESI Payable", "PT Payable", "TDS Payable - Salary"):
        db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_name": name, "is_active": True})
    for i, name, basic in ((EMP, "Asha", 40_000_00), ("e2", "Bala", 40_000_00)):
        db.seed("payroll_employees", {"id": i, "name": name, "basic_paise": basic, "da_paise": 0, "hra_paise": 0, "other_allowances_paise": 0,
                                      "pf_applicable": True, "eps_eligible": True, "esi_applicable": False, "pt_applicable": False, "uan": f"10020030040{i[1]}",
                                      "firm_id": FIRM, "client_id": CLIENT, "status": "active", "is_active": True, "joining_date": "2024-04-01"})
        db.seed("attendance", {"firm_id": FIRM, "employee_id": i, "month": 10, "year": 2026, "working_days": 26, "days_present": 26,
                               "casual_leaves": 0, "sick_leaves": 0, "earned_leaves": 0, "lop_days": 0})
    return db


def _seed(db, **over):
    row = {"id": "v1", "firm_id": FIRM, "client_id": CLIENT, "employee_id": EMP, "first_month": "2026-10-01", "last_month": None, "rate_bps": 2000,
           "amount_paise": None, "note": None, **over}
    db.seed("payroll_voluntary_pf", row)
    return row


def _run(month="2026-10"):
    out = P.create_run(run_builder.PayrollRunIn(client_id=CLIENT, month=month), USER)
    assert out["success"] is True
    return out["data"]


def _slips(db, run_id):
    return {s["employee_id"]: s for s in db.rows("payroll_slips") if s["run_id"] == run_id}


def test_the_run_deducts_it_from_the_employee_and_moves_nothing_of_the_employers_but_the_charge(world):
    _seed(world)
    run = _run()
    slips = _slips(world, run["id"])
    asha, bala = slips[EMP], slips["e2"]
    r = pf_rates_for_month("2026-27", 10)
    assert (r.wage_ceiling_paise, r.employee_rate_bps) == (CEILING, 1200), "the worked figures above rest on the ceiling of the month"
    assert asha["pf_voluntary_paise"] == 3_000_00 and asha["pf_voluntary_wages_paise"] == 15_000_00
    assert asha["pf_employee_paise"] == bala["pf_employee_paise"] + 3_000_00
    assert asha["net_paise"] == bala["net_paise"] - 3_000_00
    for same in ("pf_employer_paise", "pf_employer_eps_paise", "pf_employer_epf_paise", "edli_paise", "tds_paise", "gross_paise"):
        assert asha[same] == bala[same], same
    assert asha["pf_admin_paise"] == V._nearest_rupee(40_000_00 * r.admin_rate_bps // 10000)
    assert bala["pf_admin_paise"] == V._nearest_rupee(CEILING * r.admin_rate_bps // 10000)
    assert bala["pf_voluntary_paise"] == bala["pf_voluntary_wages_paise"] == 0, "both columns on every slip: rows are inserted together"
    assert not any("voluntary" in g for g in run["statutory_gaps"])


def test_what_the_run_took_from_the_employees_is_what_it_owes_the_fund(world):
    """Double entry: the extra leaves the net pay and joins the provident fund owed, so the run's two totals still add up to the gross."""
    _seed(world)
    run = _run()
    slips = _slips(world, run["id"]).values()
    row = next(r for r in world.rows("payroll_runs") if r["id"] == run["id"])
    assert row["total_net_paise"] == sum(s["net_paise"] for s in slips)
    assert row["total_pf_paise"] == sum(s["pf_employee_paise"] + s["pf_employer_paise"] for s in slips)
    assert row["total_gross_paise"] == sum(s["net_paise"] + s["pf_employee_paise"] + s["tds_paise"] for s in slips), "nothing else is deducted here"
    assert row["total_pf_admin_paise"] == max(500_00, sum(s["pf_admin_paise"] for s in slips)), "with the charge's own monthly minimum"


def test_another_clients_another_firms_and_an_ended_record_are_not_read(world):
    _seed(world, id="x1", client_id="C2")
    _seed(world, id="x2", firm_id="F2")
    _seed(world, id="x3", first_month="2026-07-01", last_month="2026-09-01")
    assert _slips(world, _run()["id"])[EMP]["pf_voluntary_paise"] == 0


def test_a_record_made_after_the_draft_is_said_at_the_release_until_the_run_is_recomputed(world):
    run = _run()
    row = next(r for r in world.rows("payroll_runs") if r["id"] == run["id"])
    assert not any("voluntary" in g for g in run_release._release_gaps(world, FIRM, row))
    _seed(world)
    stale = [g for g in run_release._release_gaps(world, FIRM, row) if "voluntary" in g]
    assert len(stale) == 1 and stale[0].startswith("Asha, October 2026:") and "the record now gives ₹3,000" in stale[0]
    P.recompute_run(run["id"], USER)
    assert _slips(world, run["id"])[EMP]["pf_voluntary_paise"] == 3_000_00
    assert not any("voluntary" in g for g in run_release._release_gaps(world, FIRM, row))


def test_a_record_removed_after_the_draft_is_said_too(world):
    _seed(world)
    run = _run()
    row = next(r for r in world.rows("payroll_runs") if r["id"] == run["id"])
    world.rows("payroll_voluntary_pf").clear()
    assert any("deducts a voluntary provident fund contribution of ₹3,000" in g for g in run_release._release_gaps(world, FIRM, row))


def test_a_read_that_fails_is_said_on_the_draft_and_refused_at_the_release(world, monkeypatch):
    run = _run()
    row = dict(next(r for r in world.rows("payroll_runs") if r["id"] == run["id"]))

    def broken(*a, **k):
        raise RuntimeError("no route to the database")
    monkeypatch.setattr(service, "rows", broken)
    world.rows("payroll_runs").clear()
    world.rows("payroll_slips").clear()
    again = _run()
    assert any("could not be read" in g and "voluntary provident fund" in g for g in again["statutory_gaps"])
    with pytest.raises(RuntimeError):
        run_release._release_gaps(world, FIRM, {**row, "id": again["id"]})


def test_the_statutory_position_reads_it_off_the_slip_and_projects_it_where_no_run_exists(world):
    _seed(world)
    before = {r["employee_id"]: r for r in P.statutory_position(CLIENT, "2026-10", USER)["data"]["rows"]}
    run = _run()
    after = {r["employee_id"]: r for r in P.statutory_position(CLIENT, "2026-10", USER)["data"]["rows"]}
    slip = _slips(world, run["id"])[EMP]
    for row in (before[EMP], after[EMP]):
        assert row["pf_voluntary_paise"] == 3_000_00 and row["pf_employee_paise"] == slip["pf_employee_paise"]
        assert row["pf_admin_paise"] == slip["pf_admin_paise"]
    assert before["e2"]["pf_voluntary_paise"] == after["e2"]["pf_voluntary_paise"] == 0


def test_the_return_keeps_the_employers_share_the_employers_and_says_what_it_does_not_know(world):
    _seed(world)
    slips = list(_slips(world, _run()["id"]).values())
    file = build_ecr(slips=slips, employees_by_id={e["id"]: e for e in world.rows("payroll_employees")}, days_in_month=31, wage_ceiling_for=lambda _wages: CEILING)
    assert file.problems == []
    lines = {p.split("#~#")[1]: p.split("#~#") for p in file.to_text().splitlines()}
    asha, bala = lines["ASHA"], lines["BALA"]
    assert int(asha[6]) == int(bala[6]) + 3_000, "column 7 holds the whole of what was deducted from the employee"
    assert asha[7:9] == bala[7:9], "columns 8 and 9 are the employer's, and it matches none of it"
    totals = file.totals()
    assert (totals["members_with_a_voluntary_contribution"], totals["voluntary_contribution"], totals["voluntary_wages"]) == (1, 3_000, 15_000)
    panel = handoff.epf_obligation(
        wage_month="2026-10", due_date="2026-11-15", establishment_code="X", identity_gaps=[], file_totals=totals, edli_paise=0, admin_paise=0, problems=[],
        filable=True, filename="x.txt", blocking_months=[], sequence_note=None, required_returns=["regular"], return_type_reason=None, interest_note=None)
    boxes = {f.label: f for f in panel.confirm}
    column7, column9 = (next(f for name, f in boxes.items() if f"column {n})" in name) for n in (7, 9))
    assert "₹3,000 of voluntary contribution" in column7.note and "less the voluntary contribution" in column9.note
    assert column9.rupees == 2 * int(asha[8]), "the two members' employer shares, and not the employee's extra"
    assert any("para 19(3)" in w and "₹3,000" in w and "₹15,000" in w for w in panel.warnings)


def test_the_payslip_says_how_much_of_the_deduction_is_the_employees_own_extra():
    rows, total = payslip_pdf_service.deduction_lines({"pf_employee_paise": 6_000_00, "pf_voluntary_paise": 3_000_00})
    assert total == 6_000_00 and rows[1][0].startswith("Provident Fund (Employee) - includes ") and "3,000.00 voluntary" in rows[1][0]
    plain, _ = payslip_pdf_service.deduction_lines({"pf_employee_paise": 3_000_00})
    assert plain[1][0] == "Provident Fund (Employee)"


# ── the doors ────────────────────────────────────────────────────────────────

def _record(**over):
    body = {"client_id": CLIENT, "employee_id": EMP, "first_month": "2026-11", "rate_bps": 2000, **over}
    return doors.record_voluntary_pf(doors.VoluntaryPfIn(**body), USER)["data"]


def test_a_choice_is_recorded_read_stopped_and_removed_and_each_is_logged(world):
    saved = _record(note="her letter of 20 October")
    assert saved["first_month"] == "2026-11-01" and saved["recorded_by"] == "u1"
    got = doors.list_voluntary_pf(CLIENT, EMP, USER)["data"]
    assert [r["id"] for r in got["rows"]] == [saved["id"]] and set(got["notes"]) == {"what", "admin", "file", "tax", "stop"}
    assert world.read and world.read[0]["client_id"] == CLIENT, "a read of one person's payroll details is kept"
    stopped = doors.stop_voluntary_pf(saved["id"], doors.StopVoluntaryPfIn(client_id=CLIENT, last_month="2026-12"), USER)["data"]
    assert stopped["last_month"] == "2026-12-01"
    assert doors.remove_voluntary_pf(saved["id"], CLIENT, USER)["data"] == {"removed": 1}
    assert [a[3] for a, _ in world.logged] == ["create", "update", "delete"]
    assert all(k["actor_id"] == "au1" for _, k in world.logged)


@pytest.mark.parametrize("over,words", [
    ({"rate_bps": 1000}, "12% or more"), ({"rate_bps": None}, "Give either"), ({"amount_paise": 100_00}, "Give either"),
    ({"rate_bps": None, "amount_paise": 100_50}, "whole rupees"), ({"first_month": "2026-06"}, "from July 2026"),
    ({"last_month": "2026-10"}, "cannot be before"),
])
def test_what_the_scheme_does_not_allow_is_refused_in_words(world, over, words):
    with pytest.raises(HTTPException) as refused:
        _record(**over)
    assert refused.value.status_code == 422 and words in refused.value.detail
    assert world.rows("payroll_voluntary_pf") == []


def test_a_month_that_is_not_one_is_refused_by_the_request_itself(world):
    """The month is a type since POST-A-958, so the door is never reached with one."""
    with pytest.raises(ValidationError, match="written YYYY-MM"):
        _record(first_month="26-11")
    assert world.rows("payroll_voluntary_pf") == []


def test_provident_fund_must_apply_and_a_rate_is_refused_beside_the_joint_option(world):
    world.rows("payroll_employees")[0]["pf_on_actual_wages"] = True
    with pytest.raises(HTTPException) as refused:
        _record()
    assert "fixed amount a month" in refused.value.detail
    assert _record(rate_bps=None, amount_paise=2_000_00)["amount_paise"] == 2_000_00
    world.rows("payroll_employees")[1]["pf_applicable"] = False
    with pytest.raises(HTTPException) as refused:
        _record(employee_id="e2")
    assert "does not apply to this employee" in refused.value.detail


def test_a_released_month_keeps_what_was_deducted_in_it(world):
    run = _run()
    next(r for r in world.rows("payroll_runs") if r["id"] == run["id"])["status"] = "finalized"
    with pytest.raises(HTTPException) as refused:
        _record(first_month="2026-10")
    assert refused.value.status_code == 409 and "October 2026 is released" in refused.value.detail
    _seed(world, first_month="2026-09-01")
    with pytest.raises(HTTPException) as refused:
        doors.stop_voluntary_pf("v1", doors.StopVoluntaryPfIn(client_id=CLIENT, last_month="2026-09"), USER)
    assert refused.value.status_code == 409
    with pytest.raises(HTTPException) as refused:
        doors.remove_voluntary_pf("v1", CLIENT, USER)
    assert refused.value.status_code == 409
    assert doors.stop_voluntary_pf("v1", doors.StopVoluntaryPfIn(client_id=CLIENT, last_month="2026-10"), USER)["data"]["last_month"] == "2026-10-01"


def test_one_starting_month_is_recorded_once_and_another_clients_row_is_not_found(world):
    _record()
    with pytest.raises(HTTPException) as refused:
        _record(rate_bps=2500)
    assert refused.value.status_code == 409 and "already recorded" in refused.value.detail
    _seed(world, id="other", client_id="C2")
    for act in (lambda: doors.stop_voluntary_pf("other", doors.StopVoluntaryPfIn(client_id=CLIENT, last_month="2026-12"), USER),
                lambda: doors.remove_voluntary_pf("other", CLIENT, USER)):
        with pytest.raises(HTTPException) as refused:
            act()
        assert refused.value.status_code == 404
