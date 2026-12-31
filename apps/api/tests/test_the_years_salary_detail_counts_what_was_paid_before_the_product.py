"""The year's salary detail counts what this employer paid before the product ran its payroll (POST-A-082).

The Q4 format of Form 24Q (stored) asks for "Total Amount of tax deducted at source by the current employer for the whole year", the
aggregate of all four quarters. Annexure II was built from the payslips made here alone, so a client moved in October filed half a year of
salary and tax for every employee, and TRACES would have built a Form 16 of half a year. The opening position holds the rest as one total.
"""
from __future__ import annotations

import pathlib

import pytest

from services.payroll import opening_figures, salary_statement
from tests import seams
from domain.payroll.annexure2 import build_annexure_ii, months_not_run_gaps, to_csv

_FORMAT = (pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "protean"
           / "file_format_24q_regular_q4_version_7.5_27052025_201112.xls.txt")
FIRM, CLIENT, FY = "f1", "c1", "2025-26"
EMPLOYEE = {"id": "e1", "name": "Asha Kumar", "pan": "ABCPK1234F", "joining_date": "2020-04-01"}
POSITION = {"employee_id": "e1", "first_month_here": "2025-10-01", "months_paid": 6, "gross_paise": 4_20_000_00, "tds_paise": 30_000_00,
            "pt_paise": 1_200_00, "financial_year": FY, "firm_id": FIRM, "client_id": CLIENT}


def _slip(**over) -> dict:
    return {"employee_id": "e1", "basic_paise": 50_000_00, "hra_paise": 20_000_00, "pt_paise": 200_00, "tds_paise": 5_000_00, **over}


def _build(slips=6, openings=None, employees=None, expected=6, **over):
    return build_annexure_ii(slips=[_slip()] * slips, employees_by_id={e["id"]: e for e in employees or [EMPLOYEE]}, financial_year=FY,
                             standard_deduction_paise=75_000_00, old_regime_standard_deduction_paise=50_000_00, months_expected=expected,
                             opening_by_employee=openings, **over)


def test_the_format_asks_for_this_employers_whole_year():
    said = " ".join(_FORMAT.read_text(encoding="utf-8").split())
    assert "Total Amount of tax deducted at source by the current employer for the whole year [aggregate of the amount in column 323" in said


def test_the_months_before_the_product_are_in_the_salary_the_tax_and_the_months():
    row = _build(openings={"e1": POSITION}).rows[0]
    assert row.months_paid == 12 and row.salary_17_1_paise == 8_40_000_00 and row.tds_deducted_paise == 60_000_00
    assert row.professional_tax_16_iii_paise == 2_400_00
    assert (row.before_product_months, row.before_product_salary_paise, row.before_product_tds_paise) == (6, 4_20_000_00, 30_000_00)
    assert row.income_under_salaries_paise == 8_40_000_00 - 75_000_00, "the standard deduction is taken once, from the year"


def test_it_says_how_much_came_from_the_position_and_no_longer_that_months_are_missing():
    ann = _build(openings={"e1": POSITION}, expected=12)
    said = " ".join(ann.gaps)
    assert "6 month(s) before 2025-10 are carried from the opening position" in said and "₹4,20,000" in said and "₹30,000" in said
    assert "months of payroll, not" not in said
    assert "are carried from the opening position" in to_csv(ann, financial_year=FY).decode("utf-8-sig"), "and the file says it too"


def test_without_a_position_nothing_changes_and_a_nil_position_is_an_answer():
    assert _build().rows[0].months_paid == 6
    nil = {**POSITION, "months_paid": 0, "gross_paise": 0, "tds_paise": 0, "pt_paise": 0}
    with_nil = _build(openings={"e1": nil})
    assert with_nil.rows[0] == _build().rows[0] and not any("opening position" in g for g in with_nil.gaps)


def test_somebody_who_left_before_the_first_month_here_still_has_a_row():
    gone = {"id": "e2", "name": "Ravi Shah", "pan": "ABCPS1234G", "joining_date": "2021-01-01"}
    ann = _build(openings={"e2": {**POSITION, "employee_id": "e2"}}, employees=[EMPLOYEE, gone])
    ravi = next(r for r in ann.rows if r.employee_id == "e2")
    assert ravi.salary_17_1_paise == 4_20_000_00 and ravi.tds_deducted_paise == 30_000_00 and ravi.months_paid == 6


def test_the_rent_exemption_says_it_reaches_only_the_months_run_here():
    from domain.payroll.declarations import Declaration

    decl = Declaration(employee_id="e1", fy=FY, regime="old", rent_paid_declared_paise=3_00_000_00, rent_paid_verified_paise=3_00_000_00,
                       proofs_verified=True, hra_basic_plus_da_paise=3_00_000_00, hra_received_paise=1_20_000_00)
    said = " ".join(_build(openings={"e1": POSITION}, declarations_by_employee={"e1": decl}).gaps)
    assert "the exemption for rent is worked on the salary and HRA of the months run here" in said
    assert "the exemption for rent is worked" not in " ".join(_build(declarations_by_employee={"e1": decl}).gaps)


def test_a_month_before_the_product_is_not_called_a_month_nobody_ran():
    early = ["2025-04", "2025-05", "2025-06", "2025-07", "2025-08", "2025-09"]
    joiner = {"name": "New Joiner", "joining_date": "2025-11-03"}
    staff = {"e1": EMPLOYEE, "e2": {"name": "No Position", "joining_date": "2019-01-01"}, "e3": joiner}
    before, = months_not_run_gaps(early, {"e1": POSITION}, staff)
    assert "2025-04 to 2025-09 were before this product ran the payroll" in before
    assert "No position is recorded for No Position," in before and "New Joiner" not in before
    both = months_not_run_gaps(early + ["2026-02"], {"e1": POSITION}, {"e1": EMPLOYEE})
    assert "No finalised payroll for 2026-02." in both[0] and "No position is recorded" not in both[1]
    assert months_not_run_gaps(early, {}, staff) == [
        "No finalised payroll for " + ", ".join(early) + ". Annexure II covers the whole year, so any month missing here is salary the "
        "certificate will not show."]
    assert months_not_run_gaps([], {"e1": POSITION}, staff) == []


# ── through the route's own assembly ──────────────────────────────────────────────────────────────

class _Q:
    def __init__(self, rows):
        self.rows, self.one = rows, False

    def select(self, *_a, **_k):
        return self

    def eq(self, column, value):
        self.rows = [r for r in self.rows if r.get(column) in (value, None) or column == "firm_id"]
        return self

    def in_(self, column, values):
        self.rows = [r for r in self.rows if r.get(column) in list(values)]
        return self

    def order(self, *_a, **_k):
        return self

    limit = gt = gte = lte = is_ = range = order

    def maybe_single(self):
        self.one = True
        return self

    def execute(self):
        return type("R", (), {"data": (self.rows[0] if self.rows else None) if self.one else self.rows})()


class _DB:
    def __init__(self, **tables):
        self.tables = tables

    def table(self, name):
        found = self.tables.get(name, [])
        if isinstance(found, Exception):
            raise found
        return _Q(list(found))


def _db(positions):
    months = ["2025-10", "2025-11", "2025-12", "2026-01", "2026-02", "2026-03"]
    return _DB(payroll_runs=[{"id": m, "month": m, "status": "paid", "client_id": CLIENT} for m in months],
               payroll_slips=[{**_slip(), "run_id": m, "gross_paise": 70_000_00} for m in months], payroll_employees=[EMPLOYEE],
               payroll_opening_positions=positions)


@pytest.fixture()
def assembled(monkeypatch):
    seams.put(monkeypatch, "payroll", "assert_client_access", lambda *_a, **_k: None)

    def run(positions):
        seams.put(monkeypatch, "payroll", "_db", lambda: _db(positions))
        return salary_statement._assemble_annexure_ii({"firm_id": FIRM, "id": "u1"}, CLIENT, FY)
    return run


def test_the_route_reads_the_clients_positions(assembled):
    row = assembled([POSITION]).rows[0]
    assert row.months_paid == 12 and row.tds_deducted_paise == 60_000_00
    assert assembled([]).rows[0].months_paid == 6


def test_a_failed_read_of_the_positions_stops_the_annexure_and_is_not_half_a_year(assembled):
    with pytest.raises(RuntimeError):
        assembled(RuntimeError("the table could not be read"))


def test_a_quarters_statement_names_its_months_the_position_covers():
    assert salary_statement._quarter_months_paid_before_the_product([{**POSITION, "first_month_here": "2025-11-01"}], ["2025-10", "2025-11", "2025-12"]) == ["2025-10"]
    assert salary_statement._quarter_months_paid_before_the_product([POSITION], ["2025-10", "2025-11", "2025-12"]) == []
    nil = {**POSITION, "first_month_here": "2025-12-01", "months_paid": 0}
    assert salary_statement._quarter_months_paid_before_the_product([nil], ["2025-10", "2025-11", "2025-12"]) == []


def test_the_opening_tab_no_longer_says_the_annexure_leaves_it_out():
    assert "not yet printed" not in opening_figures._OPENING_DOES_NOT_CARRY and "Annexure II" in opening_figures._OPENING_DOES_NOT_CARRY
