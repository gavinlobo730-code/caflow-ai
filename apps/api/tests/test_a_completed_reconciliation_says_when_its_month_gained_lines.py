"""A completed bank reconciliation says when lines dated in its period arrived or were posted after it was completed (POST-A-692).

WHAT WAS WRONG
    The demo company's December 2025 reconciliation was completed at 11:07 IST on 7-12-2026 and a December salary line was posted
    at 13:54 the same day. The line is in the books and outside the completed reconciliation, so December's reconciled closing
    balance no longer covered every line of the month, and nothing said so: neither the statement import nor the posting refuses or
    warns on a completed month, and the completed report is a frozen snapshot that rightly never changes.

WHAT THIS HOLDS
    * a completed period's report carries `added_after_completion`: how many lines dated in it, and for how much, were imported or
      posted after it was completed and are not in it, with a sentence that says to reopen it; the frozen figures are unchanged;
    * a line that was there before completion, a set-aside line, a line dated outside the period and a line another period's
      reconciliation claimed are not counted; an open period carries nothing.
"""
from __future__ import annotations

from services.bank_reconciliation_service import bank_reconciliation_service as svc
from tests.test_bank_reconciliation import FIRM, _open, _set_aside, _txn, db  # noqa: F401

LATER = "2099-01-01T00:00:00+00:00"


def _completed(db):                                                        # noqa: F811
    rid = _open(db, 100000, 160000)
    svc.reconcile(db, FIRM, rid, ["t1", "t2", "t3"])
    _set_aside(db, "t4")
    assert svc.complete(db, FIRM, rid)["status"] == "completed"
    return rid


def _add(db, tid, **kw):                                                    # noqa: F811
    extra = {k: kw.pop(k) for k in ("created_at", "posted_at", "entry_state", "reconciliation_id") if k in kw}
    db.store["bank_transactions"].append({**_txn(tid, **kw), **extra})


def test_a_completed_period_with_nothing_new_says_nothing(db):              # noqa: F811
    rid = _completed(db)
    rep = svc.report(db, FIRM, rid)
    assert rep["added_after_completion"]["count"] == 0 and "sentence" not in rep["added_after_completion"]


def test_a_line_imported_or_posted_afterwards_is_counted_and_the_frozen_figures_stay(db):  # noqa: F811
    rid = _completed(db)
    before = svc.report(db, FIRM, rid)["summary"]
    _add(db, "late-import", debit=25000, created_at=LATER, entry_state="passed")
    _add(db, "late-post", credit=4000, created_at="2000-01-01T00:00:00+00:00", posted_at=LATER, entry_state="passed")
    rep = svc.report(db, FIRM, rid)
    after = rep["added_after_completion"]
    assert (after["count"], after["withdrawals_paise"], after["deposits_paise"]) == (2, 25000, 4000)
    assert "2 bank lines dated in this period were added or posted after it was completed" in after["sentence"]
    assert "Reopen it" in after["sentence"]
    assert rep["summary"] == before, "the certified figures changed"


def test_what_is_not_counted(db):                                           # noqa: F811
    rid = _completed(db)
    _add(db, "set-aside", debit=100, created_at=LATER, entry_state="set_aside")
    _add(db, "outside", debit=100, created_at=LATER, date="2025-05-03")
    _add(db, "claimed", debit=100, created_at=LATER, reconciliation_id="another-period")
    _add(db, "unreadable", debit=100, created_at="not a time")
    assert svc.report(db, FIRM, rid)["added_after_completion"]["count"] == 0


def test_an_open_period_carries_nothing(db):                                # noqa: F811
    rid = _open(db, 100000, 160000)
    assert "added_after_completion" not in svc.report(db, FIRM, rid)
    assert svc.added_after_completion(db, FIRM, {"status": "open"}) is None
