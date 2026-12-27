"""Undoing a Tally import keeps, and names, a customer or supplier that something has been recorded against since (POST-A-942; 27-12-2026).

THE DEFECT
    Every key that points at a party is ON DELETE CASCADE. The rollback deleted every party the job had created and asked nothing, so a customer
    invoiced after the import took its invoices, receipts and notes with it, while their journal entries stayed posted. The screen promised
    the opposite: "Anything you have since posted against them is not touched".

WHAT THIS HOLDS
    The lists a permanent delete of ONE party asks are asked for all of them; a party with anything is kept and named; the rest go; the job stays
    rollable until nothing of it is left; and a list that cannot be read stops the whole rollback before anything is deleted.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import domain.tally.migration_service as svc
import routers.tally_migration as tm
from core import db_provider
from tests.e2e_harness import FakeDB, wire_e2e

FIRM = "11111111-1111-1111-1111-111111111111"
CLIENT = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
PARTNER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@example.test"}
JOB = "job-1"


class _RefusesToDelete:
    """The database refusing one party, as a RESTRICT key does, whether it is asked for alone or in a list."""

    def __init__(self, inner, refused):
        self.inner, self.refused = inner, refused

    def table(self, name):
        query, refused = self.inner.table(name), self.refused
        if name not in ("customers", "vendors"):
            return query
        plain_delete = query.delete

        def delete(*a, **k):
            q = plain_delete(*a, **k)
            plain_eq, plain_in = q.eq, q.in_

            def refuse(*_a, **_k):
                raise RuntimeError("violates foreign key constraint")

            def eq(col, val):
                out = plain_eq(col, val)
                if col == "id" and val == refused:
                    out.execute = refuse
                return out

            def in_(col, vals):
                out = plain_in(col, vals)
                if col == "id" and refused in vals:
                    out.execute = refuse
                return out
            q.eq, q.in_ = eq, in_
            return q
        query.delete = delete
        return query

    def __getattr__(self, attr):
        return getattr(self.inner, attr)


class _Unreadable:
    def __init__(self, inner, table):
        self.inner, self.name = inner, table

    def table(self, name):
        if name == self.name:
            raise RuntimeError(f"permission denied for table {name}")
        return self.inner.table(name)

    def __getattr__(self, attr):
        return getattr(self.inner, attr)


def _world(monkeypatch, wrap=lambda db: db):
    db = FakeDB()
    db.seed("tally_migration_jobs", {"id": JOB, "firm_id": FIRM, "client_id": CLIENT, "status": "completed", "imported_items": 4})
    for n, (kind, name) in enumerate([("customers", "Asha Traders"), ("customers", "Bela Mills"), ("vendors", "Chand Steel"), ("vendors", "Deep Oils")], 1):
        db.seed(kind, {"id": f"p{n}", "firm_id": FIRM, "client_id": CLIENT, "name": name, "opening_balance_paise": 0})
        db.seed("tally_migration_items", {"id": f"i{n}", "firm_id": FIRM, "job_id": JOB, "item_type": kind[:-1], "tally_id": name, "status": "imported",
                                          "created_record_id": f"p{n}", "created_record_type": kind})
    seen = wrap(db)
    wire_e2e(monkeypatch, db, [])
    monkeypatch.setattr(svc, "_USE_MOCK", False)
    monkeypatch.setattr(svc, "_supabase", lambda: seen)
    monkeypatch.setattr(db_provider, "privileged_for", lambda _db: seen)
    import services.party_dependencies as pd
    monkeypatch.setattr(pd, "privileged_for", lambda _db: seen)
    monkeypatch.setattr(tm, "_assert_job_scope", lambda *a, **k: None)
    return db


def _undo():
    return tm.rollback_import(JOB, current_user=PARTNER)["data"]


def _ids(db, table):
    return {r["id"] for r in db.rows(table)}


def test_a_customer_invoiced_since_is_kept_and_named_and_the_rest_go(monkeypatch):
    db = _world(monkeypatch)
    db.seed("client_sales_invoices", {"id": "inv1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "p1", "deleted_at": None})
    out = _undo()
    assert _ids(db, "customers") == {"p1"} and _ids(db, "vendors") == set() and _ids(db, "client_sales_invoices") == {"inv1"}
    assert out["rolled_back"] is False and out["records_deleted"] == 3 and out["records_kept"] == 1
    assert "Asha Traders (invoices)" in out["message"] and "Bela Mills" not in out["message"]
    job = db.rows("tally_migration_jobs")[0]
    assert job["status"] == "completed" and job["imported_items"] == 1, "what is left can still be rolled back"


@pytest.mark.parametrize("table,column,party,word", [
    ("receipts", "customer_id", "p1", "receipts"), ("sales_orders", "customer_id", "p1", "sales orders"),
    ("purchase_bills", "vendor_id", "p3", "bills"), ("fixed_assets", "vendor_id", "p3", "fixed assets"),
    ("no_deduction_declarations", "vendor_id", "p3", "no deduction declarations"), ("vendor_tds_carried_in", "vendor_id", "p3", "earlier in the year"),
])
def test_each_kind_of_record_keeps_its_party(monkeypatch, table, column, party, word):
    db = _world(monkeypatch)
    db.seed(table, {"id": "r1", "firm_id": FIRM, "client_id": CLIENT, column: party, "deleted_at": None})
    out = _undo()
    assert party in _ids(db, "customers") | _ids(db, "vendors") and out["records_deleted"] == 3
    assert word in out["message"]


def test_a_party_given_an_opening_balance_since_is_kept(monkeypatch):
    db = _world(monkeypatch)
    next(r for r in db.rows("vendors") if r["id"] == "p4")["opening_balance_paise"] = 5000
    out = _undo()
    assert _ids(db, "vendors") == {"p4"} and "Deep Oils (an opening balance)" in out["message"]


def test_nothing_recorded_since_rolls_the_whole_job_back(monkeypatch):
    db = _world(monkeypatch)
    out = _undo()
    assert out["rolled_back"] is True and out["records_deleted"] == 4 and out["records_kept"] == 0
    assert not db.rows("customers") and not db.rows("vendors") and db.rows("tally_migration_jobs")[0]["status"] == "rolled_back"


def test_a_second_rollback_asks_only_about_what_is_left(monkeypatch):
    db = _world(monkeypatch)
    db.seed("receipts", {"id": "r1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "p2"})
    _undo()
    left = [i for i in db.rows("tally_migration_items") if i["status"] == "imported"]
    assert [i["created_record_id"] for i in left] == ["p2"]
    db._tables["receipts"] = []
    out = _undo()
    assert out["rolled_back"] is True and out["records_deleted"] == 1 and not db.rows("customers")


def test_a_list_that_cannot_be_read_deletes_nothing_of_either_kind(monkeypatch):
    db = _world(monkeypatch, lambda d: _Unreadable(d, "purchase_bills"))
    with pytest.raises(HTTPException) as refused:
        _undo()
    assert refused.value.status_code == 500
    assert _ids(db, "customers") == {"p1", "p2"} and _ids(db, "vendors") == {"p3", "p4"}


def test_a_party_the_database_will_not_delete_does_not_hold_back_the_others(monkeypatch):
    db = _world(monkeypatch, lambda d: _RefusesToDelete(d, "p1"))
    out = _undo()
    assert _ids(db, "customers") == {"p1"} and out["records_deleted"] == 3
    assert "Asha Traders (another record that names it)" in out["message"]


def test_the_confirmation_no_longer_promises_what_was_never_true():
    import pathlib
    page = (pathlib.Path(__file__).resolve().parents[2] / "web/app/migration/page.tsx").read_text(encoding="utf-8")
    assert "left pointing at nothing" not in page and "recorded against since is kept, and you are ` +" in page
