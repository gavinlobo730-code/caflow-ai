"""The Overview's two first figures say what they count (POST-A-684, POST-A-685).

WHAT WAS WRONG
    On the demo company on 7-12-2026 (IST) the client Overview said "Obligations due and not yet filed: 49" where 11 were overdue
    and 38 not yet due (the same page showed "Overdue filings 11"), and "Overdue from customers: ₹19,97,740" for everything the
    customers owed, most of it due from December to February (the Sales page called the same figure Outstanding).

WHAT THIS HOLDS
    * the compliance tile counts the obligations `domain/practice/compliance_overdue` calls overdue: not settled, and due strictly
      before today or moved to Overdue by hand; not one due today or later, not one with no due date, not a settled or a deleted
      one; and its question says "overdue";
    * the sales tile's question calls its figure outstanding, as the purchases tile already did, and neither says "Overdue".
"""
from __future__ import annotations

from datetime import timedelta

import pytest

import services.hub_service as hub_service
from core.ist_clock import ist_today
from domain.hub.tiles import TILES
from domain.practice.compliance_overdue import is_overdue
from tests.e2e_harness import FakeDB

FIRM, CLIENT = "FIRM-H", "CLI-H"


def _tile(tile_id: str):
    return next(t for t in TILES if t.id == tile_id)


def _obligation(db, n: int, due, status: str = "Not Started", deleted: bool = False) -> dict:
    row = {"id": f"ob-{n}", "firm_id": FIRM, "client_id": CLIENT, "obligation_type": "GSTR3B", "status": status,
           "due_date": due.isoformat() if due else None, "deleted_at": "2026-12-01T00:00:00+00:00" if deleted else None}
    db.seed("compliance_records", row)
    return row


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    monkeypatch.setattr(hub_service, "_db", lambda: d)
    return d


def test_the_compliance_tile_counts_the_overdue_obligations_only(db):
    today = ist_today()
    rows = [
        _obligation(db, 1, today - timedelta(days=20)),                       # overdue
        _obligation(db, 2, today - timedelta(days=1), "In Progress"),         # overdue
        _obligation(db, 3, today + timedelta(days=30), "Overdue"),            # moved to Overdue by hand: overdue
        _obligation(db, 4, today),                                            # due today: not late until the day is out
        _obligation(db, 5, today + timedelta(days=40)),                       # not yet due
        _obligation(db, 6, None),                                             # no due date: cannot be late
        _obligation(db, 7, today - timedelta(days=50), "Filed"),              # settled
        _obligation(db, 8, today - timedelta(days=50), "Not Required"),       # settled
        _obligation(db, 9, today - timedelta(days=50), deleted=True),         # deleted: owed by nobody
    ]
    signals = hub_service._signals(FIRM, [CLIENT], CLIENT)
    assert signals["compliance"] == 3, "the tile counts obligations that are not overdue (the demo's 49 where 11 were)"
    # the tile and the one overdue rule agree on every row that is not deleted
    assert signals["compliance"] == sum(1 for r in rows if not r["deleted_at"] and is_overdue(r, today))


def test_the_two_tiles_say_what_their_figures_are():
    assert _tile("compliance").question == "Obligations overdue"
    assert _tile("sales").question == "Outstanding from customers"
    assert _tile("purchases").question == "Outstanding to suppliers"
    for t in TILES:
        assert "Overdue from" not in t.question and "due and not yet filed" not in t.question, t.id
