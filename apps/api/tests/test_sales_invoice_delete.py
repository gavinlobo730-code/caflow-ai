"""
Regression tests — hard-delete of DRAFT sales invoices (UX completion phase).

delete_invoice() must:
  * hard-delete a DRAFT (genuine DB row removal) and write an audit 'delete'
    event — the audit trail (create + delete events) survives independently
    of the row, since audit_log.entity_id is a bare text column, not an FK
  * REFUSE issued / partially_paid / paid / cancelled invoices (422) and never
    touch the row — these are legal records (CGST Act §31) with a posted journal
  * 404 on a missing/already-deleted invoice

These force the non-mock DB path with a recording fake Supabase client.
"""
import pytest
from fastapi import HTTPException

from routers import sales_invoices
from tests import seams


# ---------------------------------------------------------------------------
# Recording fake Supabase query-builder
# ---------------------------------------------------------------------------

class _Resp:
    def __init__(self, data=None, count=None):
        self.data = data
        self.count = count


class _Query:
    def __init__(self, table, recorder, controller):
        self._table = table
        self._rec = recorder
        self._ctl = controller
        self._op = "select"
        self._payload = None
        self._filters = {}

    def select(self, *a, **k):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"; self._payload = payload; return self

    def update(self, payload):
        self._op = "update"; self._payload = payload; return self

    def delete(self):
        self._op = "delete"; return self

    def eq(self, col, val):
        self._filters[col] = val; return self

    # chainable no-ops
    def is_(self, *a, **k): return self
    def ilike(self, *a, **k): return self
    def gte(self, *a, **k): return self
    def lte(self, *a, **k): return self
    def like(self, *a, **k): return self
    def limit(self, *a, **k): return self
    def order(self, *a, **k): return self
    def range(self, *a, **k): return self
    def maybe_single(self): return self

    def execute(self):
        event = {"table": self._table, "op": self._op,
                 "payload": self._payload, "filters": dict(self._filters)}
        self._rec.append(event)
        answered = self._ctl(event)
        if self._table == "clients" and self._op == "select" and not answered.data and self._filters.get("firm_id") == "F1":
            return _Resp(data=[{"id": self._filters.get("id")}])      # the client the caller names is one of their firm's
        return answered


class _FakeDB:
    def __init__(self, recorder, controller):
        self._rec = recorder
        self._ctl = controller

    def table(self, name):
        return _Query(name, self._rec, self._ctl)


_USER = {"firm_id": "F1", "auth_user_id": "u1", "email": "u@firm.test", "role": "Partner"}


@pytest.fixture
def fake_db(monkeypatch):
    recorder: list[dict] = []
    audit: list[dict] = []
    holder = {"controller": lambda event: _Resp(data=[])}

    monkeypatch.setattr("core.supabase_client.get_supabase",
                        lambda: _FakeDB(recorder, holder["controller"]))
    seams.put(monkeypatch, "sales_invoices", "log_event",
        lambda *a, **k: audit.append({"args": a, "kwargs": k}),
    )
    return recorder, holder, audit


def _invoice_row(status):
    return {"id": "INV-1", "invoice_no": "SINV-2627-0001",
            "status": status, "total_paise": 6018, "client_id": "C1"}


# ---------------------------------------------------------------------------
# Draft → hard-deleted
# ---------------------------------------------------------------------------

class TestDeleteDraft:
    def test_draft_is_hard_deleted_and_audited(self, fake_db):
        recorder, holder, audit = fake_db

        def _ctl(event):
            if event["table"] == "client_sales_invoices" and event["op"] == "select":
                return _Resp(data=[_invoice_row("draft")])
            if event["table"] == "journal_entries":
                return _Resp(data=[])               # nothing posted for this draft (an entry behind it refuses the delete, POST-A-092)
            return _Resp(data=[{"id": "INV-1"}])

        holder["controller"] = _ctl
        resp = sales_invoices.delete_invoice("INV-1", _USER)

        assert resp["success"] is True
        assert resp["data"]["deleted"] is True

        # A genuine hard DELETE was issued (no soft-delete UPDATE).
        hard_deletes = [e for e in recorder
                        if e["table"] == "client_sales_invoices" and e["op"] == "delete"]
        assert len(hard_deletes) == 1
        soft_updates = [e for e in recorder
                        if e["table"] == "client_sales_invoices" and e["op"] == "update"]
        assert soft_updates == [], "draft must be HARD-deleted, not soft-deleted via deleted_at"

        # Audit 'delete' event recorded with the invoice identity.
        assert len(audit) == 1
        assert audit[0]["args"][3] == "delete"          # action positional arg
        assert audit[0]["kwargs"]["old_data"]["invoice_no"] == "SINV-2627-0001"


# ---------------------------------------------------------------------------
# Non-draft → blocked
# ---------------------------------------------------------------------------

class TestDeleteBlocked:
    @pytest.mark.parametrize("status,word", [
        ("issued", "issued"),
        ("partially_paid", "partially-paid"),
        ("paid", "paid"),
        ("cancelled", "cancelled"),
    ])
    def test_non_draft_cannot_be_deleted(self, fake_db, status, word):
        recorder, holder, audit = fake_db
        holder["controller"] = lambda e: (
            _Resp(data=[_invoice_row(status)])
            if e["table"] == "client_sales_invoices" and e["op"] == "select"
            else _Resp(data=[])
        )

        with pytest.raises(HTTPException) as ei:
            sales_invoices.delete_invoice("INV-1", _USER)

        assert ei.value.status_code == 422
        assert word in ei.value.detail
        # The row must be untouched — no update/delete, no audit event.
        mutations = [e for e in recorder
                     if e["table"] == "client_sales_invoices" and e["op"] in ("update", "delete")]
        assert mutations == []
        assert audit == []

    def test_missing_invoice_404(self, fake_db):
        recorder, holder, audit = fake_db
        holder["controller"] = lambda e: _Resp(data=[])

        with pytest.raises(HTTPException) as ei:
            sales_invoices.delete_invoice("nope", _USER)

        assert ei.value.status_code == 404
        assert audit == []
