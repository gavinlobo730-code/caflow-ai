"""The robot CA does not approve or file a TDS statement with nobody in it (POST-A-648, 7 December 2026).

Its company's salaries are all under the tax, so the 24Q for 2025-26 Q3 built from the books held no deductee, and the product
refused to approve it without a CA's confirmation, which is right. Whether such a quarter is filed as a nil statement, declared on
TRACES or left alone is a reading nobody has done here, so the robot does not confirm it: it says so, saves nothing, and carries on.
A statement with deductees is saved, approved, walked through and recorded as before.
"""
from __future__ import annotations

from datetime import date

from scripts.robot_ca.payroll import Payroll


class _Api:
    def __init__(self, built):
        self.built, self.calls, self.doing = built, [], ""

    def post(self, path, body=None, key=None):
        self.calls.append(("POST", path))
        if path.endswith("/from-books"):
            return self.built
        return {"id": "ret-1"}

    def patch(self, path, body=None):
        self.calls.append(("PATCH", path))
        return {}

    def get(self, path, params=None):
        self.calls.append(("GET", path))
        return {"deductions": [{"deductee_pan": "AAAAA0000A", "deductee_name": "A", "section": "194C", "tds_paise": 100,
                                "return_type": "26Q"}]} if path == "/api/tds-workspace/deductions" else {}


def _payroll(built):
    p = Payroll.__new__(Payroll)
    p.api, p.client, p.statements, p.said, p.certified = _Api(built), "c", {}, [], set()
    p.say = p.said.append
    p.done = {"tds_statements": 0, "certificates": 0}
    return p


def test_a_statement_with_nobody_in_it_is_not_saved_approved_or_filed():
    p = _payroll({"deductees": [], "deductee_count": 0, "validation_errors": []})
    p.statement("24Q", date(2025, 10, 1), date(2026, 1, 31))
    assert p.api.calls == [("POST", "/api/tds/24q/from-books")]
    assert p.done["tds_statements"] == 0 and any("nobody in it" in s for s in p.said)


def test_a_statement_with_deductees_is_saved_approved_and_recorded():
    p = _payroll({"deductees": [{"deductee_pan": "AAAAA0000A"}], "deductee_count": 1, "validation_errors": [],
                  "total_tds_deducted_paise": 100, "total_tds_deposited_paise": 100})
    p.statement("26Q", date(2025, 10, 1), date(2026, 1, 31))
    paths = [c[1] for c in p.api.calls]
    assert "/api/tds-workspace/returns" in paths and any(x.endswith("/status") for x in paths)
    assert p.done["tds_statements"] == 1
    # The statement is recorded as filed through its own status (the TDS walk-through that recorded it was retired on
    # 17-12-2026, POST-A-476), and only then are its quarter's certificates read and recorded (POST-A-691).
    statuses = [i for i, c in enumerate(p.api.calls) if c[0] == "PATCH" and c[1].endswith("/status")]
    recorded = statuses[-1]
    assert len(statuses) == 2, "approved, then recorded as filed"
    assert paths[recorded + 1:] == ["/api/tds-workspace/deductions", "/api/tds-workspace/certificates"]
    assert not any("filing-demo" in x for x in paths)
