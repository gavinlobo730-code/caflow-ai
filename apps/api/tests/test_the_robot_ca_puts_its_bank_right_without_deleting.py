"""The robot CA puts its company's bank right before a night, and deletes nothing (POST-A-648, 7 December 2026).

That day the robot found its own two errors in the demo company's bank: November's and December's salary transfers were never sent
(its copy of each payroll run had no net pay, so the line was built as nothing and the import dropped it), and the week of 12 January
was sent twice after a night stopped and started again on the same Monday. These hold:
  * a week whose lines are already on the bank is not sent again;
  * before the first day, a line the documents owe and the bank does not hold at all is sent in a supplementary statement and
    matched; a line the bank holds more often than owed is IGNORED (never deleted); a line whose amount differs is only said;
  * a bank line of nothing stops the night instead of being sent;
  * a TDS challan is on the bank's figures whether the robot's copy came from its own request or from the register's list.
"""
from __future__ import annotations

from datetime import date

import pytest

from scripts.robot_ca import books as B
from scripts.robot_ca import company as co
from scripts.robot_ca.api import Refused
from scripts.robot_ca.payroll import Payroll


class _Api:
    def __init__(self, on_bank):
        self.on_bank, self.posts, self.uploads, self.doing = on_bank, [], [], ""

    def get(self, path, params=None):
        assert path == "/api/banking/transactions"
        lo, hi = params["date_from"], params["date_to"]
        return [t for t in self.on_bank if lo <= t["transaction_date"] <= hi]

    def post(self, path, body=None, key=None):
        self.posts.append(path)
        return {}

    def upload(self, path, fields, name, content):
        self.uploads.append((name, content.decode()))


def _books(on_bank, owed, monkeypatch):
    b = B.Books.__new__(B.Books)
    b.api, b.said, b.matched = _Api(on_bank), [], []
    b.say = b.said.append
    b.done = {"statement_lines": 0}
    b.ids = type("Ids", (), {"client": "c", "bank_account": "ba"})()
    monkeypatch.setattr(b, "bank_lines", lambda until: [x for x in owed if x[0] <= until], raising=False)
    monkeypatch.setattr(b, "match", lambda start, end: b.matched.append((start, end)), raising=False)
    return b


def _txn(i, on, what, paise, status="posted"):
    return {"id": f"t{i}", "transaction_date": on, "description": what, "credit_paise": max(paise, 0),
            "debit_paise": max(-paise, 0), "match_status": status}


OWED = [(date(2025, 12, 1), "SALARY TRANSFER 2025-11", -19764200),
        (date(2026, 1, 12), "NEFT CR DEMO WAREHOUSING NASHIK DFW/25-26/0064", 3835000),
        (date(2026, 1, 13), "NEFT DR DEMO PAINTS 7", -500000)]


def test_a_duplicate_is_ignored_a_missing_line_is_sent_and_a_different_amount_is_only_said(monkeypatch):
    on_bank = [_txn(1, "2026-01-12", OWED[1][1], OWED[1][2]),
               _txn(2, "2026-01-12", OWED[1][1], OWED[1][2], status="unmatched"),      # sent twice
               _txn(3, "2026-01-13", OWED[2][1], -499999)]                               # the bank says another amount
    b = _books(on_bank, OWED, monkeypatch)
    b.make_the_bank_agree(date(2026, 1, 19))
    assert b.api.posts == ["/api/banking/transactions/t2/ignore"]
    [(name, csv)] = b.api.uploads
    assert name.startswith("demo-bank-supplementary-20251201") and "SALARY TRANSFER 2025-11" in csv and "DFW/25-26/0064" not in csv
    assert b.matched == [(date(2025, 12, 1), date(2025, 12, 1))]
    assert any("DEMO PAINTS 7 of 2026-01-13" in s and "left for a person" in s for s in b.said)
    assert not any(p.endswith("/delete") or "DELETE" in p for p in b.api.posts)


def test_a_bank_that_agrees_is_left_alone(monkeypatch):
    on_bank = [_txn(i, on.isoformat(), what, paise) for i, (on, what, paise) in enumerate(OWED)]
    b = _books(on_bank, OWED, monkeypatch)
    b.make_the_bank_agree(date(2026, 1, 19))
    assert b.api.posts == [] and b.api.uploads == [] and b.matched == []


def test_a_week_already_on_the_bank_is_not_sent_again(monkeypatch):
    monday = date(2026, 1, 19)
    on_bank = [_txn(1, "2026-01-12", OWED[1][1], OWED[1][2])]
    b = _books(on_bank, OWED, monkeypatch)
    monkeypatch.setattr(B.Books, "reconcile_month", lambda self, *a: None)
    b.statement(monday)
    assert b.api.uploads == [] and b.matched == [(date(2026, 1, 12), date(2026, 1, 18))]


def test_a_line_of_nothing_stops_the_night(monkeypatch):
    b = _books([], [], monkeypatch)
    with pytest.raises(Refused):
        b._upload([(date(2025, 12, 1), "SALARY TRANSFER 2025-11", 0)], 0, "x.csv")
    assert b.api.uploads == []


@pytest.mark.parametrize("challan", [
    {"section": "194A", "challan_no": "C1", "challan_date": "2025-12-07", "amount_paise": 2000},      # the robot's own copy
    {"section": "194A", "challan_no": "C1", "payment_date": "2025-12-07", "total_paise": 2000},       # the register's list
])
def test_a_tds_challan_is_on_the_bank_in_either_form(challan):
    p = Payroll.__new__(Payroll)
    p.runs, p.challans = {}, [challan]
    lines = p.lines(date(2025, 12, 31))
    assert (date(2025, 12, 7), "TDS CHALLAN 194A C1", -2000) in lines
    assert lines[0][1] == f"LOAN FROM {co.DIRECTOR.name.upper()}"
