"""A bank line the CA set aside, or one posted inside a month whose reconciliation is completed, does not make a client Critical (POST-A-683).

WHAT WAS WRONG
    The health score's six-month override asked whether any bank line older than 183 days had `reconciled` false, and the
    accounting-quality dimension asked the same at 30 and 90 days. On 7-12-2026 (IST) the demo company had all thirteen monthly
    reconciliations completed, and was shown "34 Critical: Bank reconciliation not done > 6 months" on every page, because 23
    duplicate lines of January 2026 had been set aside (no reconciliation ticks a set-aside line) and one December 2025 line was
    posted after December was reconciled.

WHAT THIS HOLDS
    * a set-aside line is never a gap, at six months, 90 days or 30;
    * a posted line inside a completed reconciliation's period is not a gap, and one outside every completed period of its own
      bank account is, naming its month;
    * a line nobody has dealt with (needs you, proposed, ready, or no state recorded) is a gap, named as not yet entered;
    * the override, the dimension and the dimension's explanation give one answer, and the stored sentence names the month;
    * the coverage arithmetic merges a run of monthly reconciliations into one span and builds the "outside" filter from it.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

import routers.health as health
from core.ist_clock import ist_today
from domain.banking import reconciliation_age as age
from tests.e2e_harness import FakeDB
from tests import seams
from services import client_health_scoring

FIRM, CLIENT, ACCOUNT, OTHER = "FIRM-A", "CLI", "ACC-1", "ACC-2"


def _month_start(months_back: int) -> date:
    today = ist_today()
    y, m = today.year, today.month - months_back
    while m <= 0:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def _month_end(start: date) -> date:
    nxt = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    seams.put(monkeypatch, [health], "_service_db", lambda: d)
    d.seed("bank_statements", {"id": "ST-1", "firm_id": FIRM, "client_id": CLIENT, "bank_account_id": ACCOUNT})
    d.seed("bank_statements", {"id": "ST-2", "firm_id": FIRM, "client_id": CLIENT, "bank_account_id": OTHER})
    return d


def _reconciled(d, months_back_from: int, months_back_to: int, account: str = ACCOUNT) -> None:
    """Completed monthly reconciliations of `account` for each month from `months_back_from` back to `months_back_to`."""
    for k in range(months_back_to, months_back_from - 1, -1):
        start = _month_start(k)
        d.seed("bank_reconciliations", {"firm_id": FIRM, "client_id": CLIENT, "bank_account_id": account, "status": "completed",
                                        "period_start": start.isoformat(), "period_end": _month_end(start).isoformat()})


def _line(d, on: date, state: str | None, *, reconciled: bool = False, statement: str = "ST-1") -> None:
    row = {"firm_id": FIRM, "client_id": CLIENT, "transaction_date": on.isoformat(), "reconciled": reconciled,
           "statement_id": statement, "debit_paise": 100, "credit_paise": 0}
    if state is not None:
        row["entry_state"] = state
    d.seed("bank_transactions", row)


def _verdicts(d):
    key, reason = client_health_scoring._detect_hard_override_with_reason_db(d, CLIENT, FIRM)
    factors = health._dimension_detail_db(d, CLIENT, FIRM, "accounting_quality")
    return key, reason, client_health_scoring._dim_accounting_quality_db(d, CLIENT, FIRM), factors


def test_the_demo_companys_bank_is_not_critical(db):
    """Thirteen months reconciled; set-aside duplicates in month 11 back; a posted line entered later in month 12 back."""
    _reconciled(db, 1, 13)
    for k in range(13, 0, -1):
        _line(db, _month_start(k) + timedelta(days=4), "passed", reconciled=True)
    for _ in range(3):
        _line(db, _month_start(11) + timedelta(days=11), "set_aside")
    _line(db, _month_start(12), "passed")
    key, reason, score, factors = _verdicts(db)
    assert key is None and reason is None, "a set-aside duplicate or a later line in a reconciled month made the client Critical"
    assert score == 100 and factors == []


@pytest.mark.parametrize("state", ["set_aside"])
def test_a_set_aside_line_is_never_a_gap(db, state):
    _line(db, _month_start(8), state)
    assert _verdicts(db)[:3] == (None, None, 100)


def test_a_posted_line_outside_every_completed_period_of_its_own_account_is_a_gap_and_names_its_month(db):
    _reconciled(db, 1, 3)                                   # the last three months only
    _reconciled(db, 7, 9, account=OTHER)                    # another account's reconciliation covers nothing of this one
    on = _month_start(8) + timedelta(days=9)
    _line(db, on, "passed")
    key, reason, score, factors = _verdicts(db)
    gap = age.Gap(on, not_entered=False)
    assert key == "bank_recon_6months"
    assert reason == f"Bank reconciliation not done > 6 months: {gap.month} has bank lines that no completed reconciliation covers"
    assert score == 50
    assert factors and factors[0]["label"].endswith(gap.sentence())


@pytest.mark.parametrize("state", ["needs_you", "proposed", "ready", None])
def test_a_line_nobody_has_dealt_with_is_a_gap_even_inside_a_reconciled_month(db, state):
    _reconciled(db, 1, 13)
    on = _month_start(9) + timedelta(days=2)
    _line(db, on, state)
    key, reason, score, _ = _verdicts(db)
    assert key == "bank_recon_6months" and reason.endswith(f"bank lines from {age.Gap(on, True).month} are not yet entered")
    assert score == 50


def test_the_ninety_and_thirty_day_steps_ask_the_same_question(db):
    _line(db, ist_today() - timedelta(days=45), "proposed")
    assert _verdicts(db)[:3] == (None, None, 70)


def test_a_line_with_no_statement_belongs_to_no_account_and_no_reconciliation_covers_it(db):
    _reconciled(db, 1, 13)
    _line(db, _month_start(8), "passed", statement=None)
    assert _verdicts(db)[0] == "bank_recon_6months"


def test_the_earliest_gap_is_the_one_named(db):
    _reconciled(db, 1, 5)
    _line(db, _month_start(9), "passed")
    _line(db, _month_start(11), "needs_you")
    _, reason, _, _ = _verdicts(db)
    assert reason.endswith(f"bank lines from {age.Gap(_month_start(11), True).month} are not yet entered")


def test_monthly_reconciliations_merge_into_one_span_and_a_gap_month_splits_it():
    recs = [{"bank_account_id": "A", "period_start": f"2026-{m:02d}-01", "period_end": end}
            for m, end in ((1, "2026-01-31"), (2, "2026-02-28"), (3, "2026-03-31"), (5, "2026-05-31"))]
    recs.append({"bank_account_id": "A", "period_start": "bad", "period_end": "2026-06-30"})
    spans = age.covered_spans(recs)
    assert spans == {"A": [(date(2026, 1, 1), date(2026, 3, 31)), (date(2026, 5, 1), date(2026, 5, 31))]}
    assert age.outside_filter(spans["A"]) == (
        "transaction_date.lt.2026-01-01,and(transaction_date.gt.2026-03-31,transaction_date.lt.2026-05-01),"
        "transaction_date.gt.2026-05-31")
    assert age.outside_filter([]) is None
    assert age.is_covered(date(2026, 2, 14), spans["A"]) and not age.is_covered(date(2026, 4, 14), spans["A"])


def test_the_open_states_are_the_bank_queues_own():
    from domain.banking.entry import OPEN_STATES
    assert age.open_state_filter() == "entry_state.is.null," + ",".join(f"entry_state.eq.{s}" for s in OPEN_STATES)
    assert "set_aside" not in age.open_state_filter() and set(age.POSTED_STATES) == {"passed", "covered"}
