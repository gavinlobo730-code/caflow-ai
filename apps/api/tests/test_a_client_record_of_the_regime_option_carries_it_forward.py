"""THE REGIME OPTION, KEPT ONCE AND CARRIED FORWARD (POST-B-130; s.115BAC(6), s.202(4) of the 2025 Act, rule 136).

"such option once exercised shall apply to subsequent assessment years". The rule asked for a fresh Form 10-IEA every year, told a client in the
old regime that the new one needed nothing, and forgot the years it was told about.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

from domain.income_tax.regime_election import PriorElection, evaluate_election, evaluate_recorded, history_problem
from services import regime_election_service as svc

BUSINESS = dict(has_business_income=True)


def ask(rows, fy="2025-26", wants_old=True, **kw):
    return evaluate_recorded(rows, financial_year=fy, wants_old_regime=wants_old, financial_year_end=int(fy[:4]) + 1, **{**BUSINESS, **kw})


def out(fy="2023-24", filed=date(2024, 7, 20)):
    return PriorElection(fy, "opted_out", filed)


def test_an_option_made_in_an_earlier_year_still_applies_with_no_new_form():
    r = ask([out()])
    assert (r.regime, r.form_10iea_required, r.history_unknown) == ("old", False, False)
    assert "115BAC(6)(i)" in r.reasons[0] and "2023-24" in r.reasons[0]


def test_going_to_the_new_regime_from_the_old_needs_the_withdrawal():
    r = ask([out()], wants_old=False)
    assert (r.regime, r.form_10iea_required) == ("old", True), "without the form the return is furnished in the old regime (ITR-3, A19(b))"
    assert r.due_date is None, "the section gives no last date for a withdrawal, so none is shown"
    filed = ask([out()], wants_old=False, form_10iea_filed_on=date(2026, 7, 1))
    assert filed.regime == "new"


def test_a_late_form_does_not_undo_an_option_already_in_force():
    r = evaluate_election(wants_old_regime=True, has_business_income=True, financial_year_end=2026, form_10iea_filed_on=date(2026, 12, 1),
                          prior_elections=[out()])
    assert r.regime == "old"


def test_from_tax_year_2026_27_the_same_two_answers_are_made_in_the_return():
    old, new = ask([out()], fy="2026-27"), ask([out()], fy="2026-27", wants_old=False)
    assert (old.regime, old.form_10iea_required) == ("old", False)
    assert new.regime == "new" and not new.form_10iea_required and "rule 136" in new.reasons[0]


def test_after_a_withdrawal_the_old_regime_is_closed():
    rows = [out(), PriorElection("2024-25", "withdrew", date(2025, 7, 1))]
    assert ask(rows).regime == "new" and not ask(rows).election_is_available
    same_year = ask(rows, fy="2024-25", wants_old=False)
    assert same_year.regime == "new" and "withdrawn for this year" in same_year.reasons[0]
    assert ask(rows, fy="2024-25").regime == "new"


def test_this_years_own_record_supplies_the_forms_date():
    assert ask([out("2025-26", date(2026, 7, 1))]).regime == "old"
    assert ask([out("2025-26", date(2026, 11, 1))]).regime == "new", "filed after the due date: no option at all"
    held = ask([out("2025-26", date(2026, 7, 1))], wants_old=False)
    assert held.regime == "old" and "later year" in held.reasons[1]


def test_nothing_recorded_is_unknown_and_none_before_is_an_answer():
    assert ask([]).history_unknown
    assert not ask([PriorElection("2025-26", "none_before")]).history_unknown
    assert not ask([PriorElection("2026-27", "none_before")]).history_unknown, "none before a later year is none before this one"


def test_without_business_income_the_record_decides_nothing():
    rows = [out(), PriorElection("2024-25", "withdrew")]
    r = ask(rows, has_business_income=False)
    assert (r.regime, r.route) == ("old", "in_the_return")


@pytest.mark.parametrize("rows,said", [
    ([PriorElection("2022-23", "opted_out")], "begins with FY 2023-24"),
    ([PriorElection("2023-24", "withdrew")], "cannot hold a withdrawal"),
    ([out(), PriorElection("2024-25", "withdrew"), PriorElection("2025-26", "withdrew")], "only once"),
    ([PriorElection("2024-25", "withdrew"), PriorElection("2025-26", "opted_out")], "never be made again"),
    ([out(), PriorElection("2025-26", "none_before")], "already recorded"),
])
def test_years_that_cannot_all_be_true_are_refused(rows, said):
    assert said in (history_problem(rows) or "")


def test_ordinary_histories_are_not():
    assert history_problem([out(), PriorElection("2024-25", "opted_out"), PriorElection("2025-26", "withdrew")]) is None
    assert history_problem([PriorElection("2024-25", "none_before"), PriorElection("2025-26", "opted_out")]) is None


# ── the door ─────────────────────────────────────────────────────────────────

class _Table:
    def __init__(self, rows): self.rows, self.f, self.op = rows, {}, ("select", None)
    def select(self, *a, **k): return self
    def eq(self, k, v): self.f[k] = v; return self
    def order(self, *a, **k): return self
    def limit(self, *a): return self
    def gt(self, *a): return self
    def upsert(self, row, on_conflict): self.op = ("upsert", row); return self
    def delete(self): self.op = ("delete", None); return self

    def execute(self):
        kind, row = self.op
        match = [r for r in self.rows if all(r.get(k) == v for k, v in self.f.items())]
        if kind == "upsert":
            self.rows[:] = [r for r in self.rows if (r["client_id"], r["financial_year"]) != (row["client_id"], row["financial_year"])] + [
                {"id": f"r{len(self.rows)}", **row}]
        elif kind == "delete":
            self.rows[:] = [r for r in self.rows if r not in match]
        return type("R", (), {"data": match})()


class _Db:
    def __init__(self): self.rows: list[dict] = []
    def table(self, name): assert name == "regime_elections"; return _Table(self.rows)


@pytest.fixture
def db(monkeypatch):
    one = _Db()
    monkeypatch.setattr(svc, "privileged_for", lambda _db: one)
    monkeypatch.setattr(svc, "ist_today", lambda: date(2026, 12, 23))
    monkeypatch.setattr(svc, "ist_fy_label", lambda d=None, _real=svc.ist_fy_label: _real(d) if d else "2026-27")
    return one


def record(db, fy, action, filed=None, ack=None):
    return svc.record_election(db, firm_id="F", client_id="C", financial_year=fy, action=action, form_10iea_filed_on=filed,
                      form_10iea_acknowledgement=ack, recorded_by="u1")


def test_a_year_is_recorded_replaced_and_taken_off(db):
    assert record(db, "2023-24", "opted_out", date(2024, 7, 1), "123") is None
    was = record(db, "2023-24", "opted_out", date(2024, 7, 2), "124")
    assert was["form_10iea_acknowledgement"] == "123" and len(db.rows) == 1
    screen = svc.on_screen(svc.recorded_elections(db, "F", "C"))
    assert screen["recorded"][0]["words"] == "Opted out of the new regime"
    assert screen["years"][0] == {"financial_year": "2026-27", "form_10iea": False} and screen["years"][-1]["financial_year"] == "2023-24"
    svc.remove_election(db, firm_id="F", client_id="C", financial_year="2023-24")
    assert db.rows == []
    with pytest.raises(HTTPException) as e:
        svc.remove_election(db, firm_id="F", client_id="C", financial_year="2023-24")
    assert e.value.status_code == 404


@pytest.mark.parametrize("fy,action,filed,ack,said", [
    ("2024-25", "opted_out", None, None, "Enter the date Form 10-IEA was filed"),
    ("2024-25", "opted_out", date(2027, 1, 1), None, "has not come yet"),
    ("2025-26", "opted_out", date(2025, 3, 31), None, "before that year began"),
    ("2026-27", "opted_out", date(2026, 12, 1), None, "no Form 10-IEA"),
    ("2024-25", "none_before", None, "99", "No option was made"),
    ("2027-28", "opted_out", None, None, "has not begun"),
])
def test_a_record_that_cannot_be_right_is_refused_in_words(db, fy, action, filed, ack, said):
    with pytest.raises(HTTPException) as e:
        record(db, fy, action, filed, ack)
    assert e.value.status_code == 422 and said in e.value.detail and db.rows == []


def test_payroll_never_writes_the_option():
    """CBDT Circular 04/2023: an employee's intimation "would not amount to exercising option in terms of sub-section (6)"."""
    from pathlib import Path
    api = Path(__file__).resolve().parents[1]
    writers = [p for folder in ("routers", "services", "domain", "jobs") for p in (api / folder).rglob("*.py")
               if "regime_elections" in p.read_text(encoding="utf-8") and '"regime_elections")' in p.read_text(encoding="utf-8")]
    assert {p.name for p in writers} <= {"regime_election_service.py", "client_books_export_service.py"}, writers
