"""The Receipts tab's exchange difference is served by the receipts API, never read from the browser (POST-A-752).

A foreign-currency receipt relieves each invoice at the invoice's own booked rate, and the gap from the rate the money came in at goes
to the foreign exchange account, written with the receipt in one transaction (`settle_receipt_atomic`, migration 781) as an
`fx_adjustments` row: kind realized, document type receipt, a gain positive. The Receipts tab shows it beside Allocated and Unallocated
so the three add up to the Amount. The browser reads no FX record table (POST-A-299,
`test_the_fx_record_tables_and_the_portal_session_log_are_written_with_the_privileged_client_only`), so
`GET /api/receipts/exchange-differences` serves it.

What is held:
  * the route answers each realised receipt difference of the client asked, read under the caller's firm and that client only, and
    leaves out a payment's difference and an unrealised one;
  * a client the caller is not assigned to is refused before anything is read;
  * a client with no difference recorded is answered with none, and mock mode, which records no FX row, answers with none;
  * the Receipts tab asks this route and reads no FX table itself.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.receipts as rc

FIRM, OTHER_FIRM = "firm-1", "firm-2"
MINE, THEIRS = "client-mine", "client-theirs"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "u1", "role": "Manager"}
WEB = Path(__file__).resolve().parents[2] / "web"


class _Query:
    """A query double that filters on `.eq()` and answers once; the shared pager reads such a double in one call."""

    def __init__(self, db, table):
        self.db, self.table, self.filters = db, table, []

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.filters.append((col, val))
        return self

    def in_(self, col, vals):
        self.filters.append((col, tuple(vals)))
        return self

    def execute(self):
        self.db.reads.append((self.table, tuple(self.filters)))
        rows = [r for r in self.db.rows.get(self.table, []) if all(r.get(c) in v if isinstance(v, tuple) else r.get(c) == v for c, v in self.filters)]
        return type("R", (), {"data": rows})()


class _DB:
    def __init__(self, rows):
        self.rows, self.reads = rows, []

    def table(self, name):
        return _Query(self, name)


def _fx(doc_id, delta, *, firm=FIRM, client=MINE, kind="realized", doc_type="receipt"):
    return {"id": f"fx-{doc_id}-{kind}-{doc_type}", "firm_id": firm, "client_id": client, "kind": kind, "document_type": doc_type,
            "document_id": doc_id, "base_delta_paise": delta}


@pytest.fixture
def db(monkeypatch):
    rows = {"fx_adjustments": [
        _fx("r-gain", 20_000), _fx("r-loss", -15_000),
        _fx("p-1", 9_999, doc_type="purchase_payment"),        # a supplier payment's difference: not a receipt's
        _fx("ra-later", 3_000, doc_type="receipt_allocation"),  # a part of r-gain's advance applied to an invoice later (POST-A-957)
        _fx("pa-later", 8_888, doc_type="purchase_payment_allocation"),      # the same of a supplier's payment: not a receipt's
        _fx("r-gain", 7_777, kind="unrealized"),                # a revaluation's: not realised
        _fx("r-theirs", 5_000, client=THEIRS),                  # another client of the firm
        _fx("r-other-firm", 4_000, firm=OTHER_FIRM),            # another firm
    ], "receipt_allocations": [{"id": "ra-later", "receipt_id": "r-gain"}, {"id": "ra-settled-at-once", "receipt_id": "r-loss"}]}
    fake = _DB(rows)
    monkeypatch.setattr(rc, "_USE_MOCK", False)
    import core.supabase_client as sc
    monkeypatch.setattr(sc, "get_supabase", lambda: fake)
    monkeypatch.setattr(rc, "assert_client_access",
                        lambda user, client_id: (_ for _ in ()).throw(HTTPException(status_code=404, detail="Not found"))
                        if client_id == THEIRS else None)
    return fake


def test_the_route_serves_each_realised_receipt_difference_of_the_client_asked(db):
    out = rc.list_exchange_differences(client_id=MINE, current_user=USER)
    assert out["success"] is True
    got = {d["receipt_id"]: d["base_delta_paise"] for d in out["data"]["differences"]}
    assert got == {"r-gain": 23_000, "r-loss": -15_000}
    asked = [dict(filters) for table, filters in db.reads if table == "fx_adjustments"]
    assert asked == [{"firm_id": FIRM, "client_id": MINE, "document_type": of, "kind": "realized"} for of in ("receipt", "receipt_allocation")]
    assert {table for table, _filters in db.reads} == {"fx_adjustments", "receipt_allocations"}, "an allocation row is read only by the ids those rows name"


def test_a_client_the_caller_is_not_assigned_to_is_refused_before_anything_is_read(db):
    with pytest.raises(HTTPException) as e:
        rc.list_exchange_differences(client_id=THEIRS, current_user=USER)
    assert e.value.status_code == 404
    assert db.reads == []


def test_a_client_with_no_difference_recorded_is_answered_with_none(db):
    db.rows["fx_adjustments"] = []
    assert rc.list_exchange_differences(client_id=MINE, current_user=USER)["data"] == {"differences": []}


def test_mock_mode_records_no_fx_row_and_answers_with_none(monkeypatch):
    monkeypatch.setattr(rc, "_USE_MOCK", True)
    monkeypatch.setattr(rc, "assert_client_access", lambda user, client_id: None)
    assert rc.list_exchange_differences(client_id=MINE, current_user=USER)["data"] == {"differences": []}


def test_the_receipts_tab_asks_this_route_and_reads_no_fx_table_itself():
    src = (WEB / "components" / "sales" / "SalesReceipts.tsx").read_text(encoding="utf-8")
    assert "/api/receipts/exchange-differences?client_id=" in src
    assert '.from("fx_adjustments")' not in src and ".from('fx_adjustments')" not in src
