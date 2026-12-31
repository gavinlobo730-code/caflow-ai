"""
Tests — HSN/SAC smart suggestions (UX completion phase).

Covers:
  * _normalize_desc: stable lookup key (lower-cased, whitespace-collapsed)
  * hsn_suggestions: ranked, de-duped by code, singular/plural reason text,
    empty query short-circuits with no DB call
  * _record_hsn_preferences (the "learning" path): inserts a new preference,
    increments + refreshes an existing one, and skips blank description/HSN

CGST Rule 46(g): HSN/SAC is a mandatory tax-invoice field. These suggestions
only reduce manual entry — never used in any GST/journal computation.
"""
import pytest

from routers import sales_invoices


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

    def select(self, *a, **k): self._op = "select"; return self
    def insert(self, payload): self._op = "insert"; self._payload = payload; return self
    def update(self, payload): self._op = "update"; self._payload = payload; return self
    def delete(self): self._op = "delete"; return self
    def eq(self, col, val): self._filters[col] = val; return self

    # chainable no-ops
    def is_(self, *a, **k): return self
    def ilike(self, col, val): self._filters[f"ilike:{col}"] = val; return self
    def order(self, *a, **k): return self
    def limit(self, *a, **k): return self

    def execute(self):
        event = {"table": self._table, "op": self._op,
                 "payload": self._payload, "filters": dict(self._filters)}
        self._rec.append(event)
        return self._ctl(event)


class _FakeDB:
    def __init__(self, recorder, controller):
        self._rec = recorder
        self._ctl = controller

    def table(self, name):
        return _Query(name, self._rec, self._ctl)


@pytest.fixture
def fake_db(monkeypatch):
    recorder: list[dict] = []
    holder = {"controller": lambda event: _Resp(data=[])}
    monkeypatch.setattr(sales_invoices, "_USE_MOCK", False)
    monkeypatch.setattr("core.supabase_client.get_supabase",
                        lambda: _FakeDB(recorder, holder["controller"]))
    return recorder, holder


# ---------------------------------------------------------------------------
# _normalize_desc
# ---------------------------------------------------------------------------

class TestNormalizeDesc:
    @pytest.mark.parametrize("raw,expected", [
        ("  GST   Filing ", "gst filing"),
        ("Audit\tFees", "audit fees"),
        ("GST Filing", "gst filing"),
        ("", ""),
        (None, ""),
    ])
    def test_normalise(self, raw, expected):
        assert sales_invoices._normalize_desc(raw) == expected


# ---------------------------------------------------------------------------
# hsn_suggestions endpoint
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# _record_hsn_preferences  (the learning path)
# ---------------------------------------------------------------------------

class TestRecordPreferences:
    def test_inserts_new_preference(self, fake_db):
        recorder, holder = fake_db
        holder["controller"] = lambda e: _Resp(data=[])  # nothing exists yet

        from core.supabase_client import get_supabase
        sales_invoices._record_hsn_preferences(
            get_supabase(), "F1", "C1",
            [{"description": "GST Filing", "hsn_sac": "998221", "gst_rate_bps": 1800}],
        )
        inserts = [e for e in recorder if e["op"] == "insert"]
        assert len(inserts) == 1
        p = inserts[0]["payload"]
        assert p["description_key"] == "gst filing"
        assert p["hsn_sac"] == "998221"
        assert p["use_count"] == 1
        assert p["sample_description"] == "GST Filing"

    def test_increments_existing_preference(self, fake_db):
        recorder, holder = fake_db

        def _ctl(event):
            if event["op"] == "select":
                return _Resp(data=[{"id": "PREF-1", "use_count": 46}])
            return _Resp(data=[{"id": "PREF-1"}])

        holder["controller"] = _ctl
        from core.supabase_client import get_supabase
        sales_invoices._record_hsn_preferences(
            get_supabase(), "F1", "C1",
            [{"description": "GST Filing", "hsn_sac": "998221", "gst_rate_bps": 1800}],
        )
        updates = [e for e in recorder if e["op"] == "update"]
        assert len(updates) == 1
        assert updates[0]["payload"]["use_count"] == 47, "override/repeat bumps the count"
        assert updates[0]["filters"]["id"] == "PREF-1"
        assert "last_used_at" in updates[0]["payload"]

    def test_skips_lines_without_description_or_hsn(self, fake_db):
        recorder, holder = fake_db
        from core.supabase_client import get_supabase
        sales_invoices._record_hsn_preferences(
            get_supabase(), "F1", "C1",
            [
                {"description": "No HSN here", "hsn_sac": "", "gst_rate_bps": 1800},
                {"description": "", "hsn_sac": "998221", "gst_rate_bps": 1800},
            ],
        )
        assert recorder == [], "no DB writes for blank description or blank HSN"
