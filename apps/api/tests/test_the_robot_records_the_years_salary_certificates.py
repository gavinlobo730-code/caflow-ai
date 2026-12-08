"""The robot CA records each employee's salary certificate for the year once the year's last salary statement is filed (POST-A-696).

WHAT WAS MISSING
    The robot recorded each filed quarter's non-salary certificate (POST-A-691) and nothing recorded the annual salary one, Form
    130 (Form 16 before FY 2026-27), which is furnished by 15 June after the year (Rule 215(1) of the Income-tax Rules 2026, Sl. 1,
    read from docs/compliance/sources/income-tax).

WHAT THIS HOLDS
    * a filed fourth-quarter 24Q records one register row per employee whose year's payslips carry tax, the year's tax summed from
      the payslips, under the key "16", and the body is one the route's own model accepts;
    * an employee whose salary carried no tax, a run that is not released and a month outside the year are not counted;
    * nothing is recorded for a year whose 24Q Q4 is not filed, or a year the register already holds a salary certificate for, and
      a second pass records nothing more.
"""
from __future__ import annotations

from routers import tds_workspace as tw
from scripts.robot_ca import company as co
from scripts.robot_ca.payroll import Payroll

MANAGER, WELDER = co.EMPLOYEES[5], co.EMPLOYEES[0]
SLIPS = {
    "run-apr": [{"employee_id": "id-mgr", "tds_paise": 40_000}, {"employee_id": "id-wel", "tds_paise": 0}],
    "run-mar": [{"employee_id": "id-mgr", "tds_paise": 45_000}, {"employee_id": "id-wel", "tds_paise": 0}],
    "run-draft": [{"employee_id": "id-mgr", "tds_paise": 99_999}],
    "run-next-year": [{"employee_id": "id-mgr", "tds_paise": 77_777}],
}


class _Api:
    def __init__(self):
        self.sent, self.doing = [], ""

    def get(self, path, params=None):
        run = path.split("/runs/")[1].split("/")[0] if "/runs/" in path else None
        return SLIPS.get(run, [])

    def post(self, path, body=None, **_):
        self.sent.append((path, body))
        return {"id": "made"}


def _robot(statement_status="filed"):
    p = Payroll(_Api(), say=lambda *_: None)
    p.client = "c-1"
    p.employees = {MANAGER.code: "id-mgr", WELDER.code: "id-wel"}
    p.statements = {("24Q", "2026-27", "Q4"): {"status": statement_status}, ("24Q", "2026-27", "Q3"): {"status": "filed"}}
    p.runs = {"2026-04": {"id": "run-apr", "status": "paid"}, "2027-03": {"id": "run-mar", "status": "finalized"},
              "2026-05": {"id": "run-draft", "status": "draft"}, "2027-04": {"id": "run-next-year", "status": "paid"}}
    return p


def _bodies(p):
    return [b for path, b in p.api.sent if path == "/api/tds-workspace/certificates"]


def test_a_filed_fourth_quarter_records_one_certificate_per_employee_who_had_tax():
    p = _robot()
    p.salary_certificates_due()
    bodies = _bodies(p)
    assert [(b["deductee_pan"], b["certificate_type"], b["section"], b["financial_year"], b["tds_amount_paise"]) for b in bodies] == [
        (MANAGER.pan, "16", "192", "2026-27", 85_000)]
    for b in bodies:
        tw.CreateCertificateRequest.model_validate(b)
    p.salary_certificates_due()
    assert len(_bodies(p)) == 1, "a year is recorded once"


def test_nothing_is_recorded_before_the_statement_is_filed_or_when_the_register_holds_the_year():
    p = _robot(statement_status="ca_approved")
    p.salary_certificates_due()
    assert _bodies(p) == []
    p = _robot()
    p.salary_certified = {"2026-27"}
    p.salary_certificates_due()
    assert _bodies(p) == []
