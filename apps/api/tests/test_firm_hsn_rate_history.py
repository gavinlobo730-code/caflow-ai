"""Firm HSN/SAC Rate History (Decision D) — CA-entered validity-dated rate
versions, the hint they give an invoice line, and the guardrails that keep this a
mechanism rather than a tax-determination engine.

Runs in mock mode (no SUPABASE_URL). `rates_on` (the pure resolution
helper) is asserted directly since it is the one piece of logic with real
correctness stakes; the endpoints are exercised through the mock store.
"""
from datetime import date

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from routers.firm_hsn_rate_history import router as rate_router, rates_on
from routers.firm_hsn_library import router as lib_router
from core.auth import get_current_user
from tests import stores

USER = {"id": "u-1", "firm_id": "firm-rate-1", "role": "Partner"}


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(rate_router)
    app.include_router(lib_router)
    app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def clear_store():
    stores.FIRM_HSN_RATE_HISTORY.clear()
    stores.FIRM_HSN_LIBRARY.clear()
    yield
    stores.FIRM_HSN_RATE_HISTORY.clear()
    stores.FIRM_HSN_LIBRARY.clear()


def _add_library_code(client, hsn_code="998221"):
    r = client.post("/api/firm-hsn-library/", json={
        "hsn_code": hsn_code, "description": "Financial auditing services", "hsn_type": "services",
    })
    return r.json()["data"]["id"]


# ── Pure resolution (the only real logic here) ─────────────────────────────────

OLD = {"effective_from": "2020-07-01", "effective_to": "2025-09-21", "gst_rate_pct": 12.0}
NEW = {"effective_from": "2025-09-22", "effective_to": None, "gst_rate_pct": 18.0}


def _pct(rows, day):
    return [r["gst_rate_pct"] for r in rates_on(rows, day)]


def test_the_rate_is_the_one_covering_the_day():
    assert _pct([OLD, NEW], date(2025, 9, 21)) == [12.0]
    assert _pct([OLD, NEW], date(2025, 9, 22)) == [18.0]
    assert _pct([OLD, NEW], date(2020, 6, 30)) == []
    assert _pct([], date(2025, 1, 1)) == []


def test_a_rate_left_open_gives_way_to_the_one_that_began_later():
    assert _pct([{**OLD, "effective_to": None}, NEW], date(2026, 1, 1)) == [18.0]


def test_two_rates_recorded_from_the_same_day_are_both_the_answer():
    """A code taxed by its sale price: which of the two a supply takes is the CA's to say, so neither is picked."""
    assert _pct([OLD, NEW, {**NEW, "gst_rate_pct": 5.0}], date(2026, 1, 1)) == [5.0, 18.0]


# ── Endpoint: add + list + resolve ─────────────────────────────────────────────

def test_add_and_list_history(client):
    lid = _add_library_code(client)
    r = client.post("/api/firm-hsn-rate-history/", json={
        "firm_hsn_library_id": lid, "gst_rate_pct": 18.0,
        "effective_from": "2025-09-22", "notes": "GST 2.0",
    })
    assert r.json()["success"] is True
    lst = client.get(f"/api/firm-hsn-rate-history/?firm_hsn_library_id={lid}").json()["data"]
    assert len(lst) == 1
    assert lst[0]["gst_rate_pct"] == 18.0


def test_add_rejects_a_code_not_in_the_callers_library(client):
    r = client.post("/api/firm-hsn-rate-history/", json={
        "firm_hsn_library_id": "nonexistent", "gst_rate_pct": 18.0,
        "effective_from": "2025-09-22",
    })
    assert r.status_code == 404
    assert client.get("/api/firm-hsn-rate-history/?firm_hsn_library_id=nonexistent").json()["data"] == []


def test_the_hint_answers_for_every_code_on_the_invoice(client):
    for code, rows in {"998221": [OLD, NEW], "7214": [NEW], "3401": []}.items():
        lid = _add_library_code(client, code)
        for r in rows:
            client.post("/api/firm-hsn-rate-history/", json={"firm_hsn_library_id": lid, **r})

    def on(day):
        got = client.get(f"/api/firm-hsn-rate-history/resolve?codes=998221, 7214,3401,9999,&as_of={day}").json()
        assert got["success"] is True
        return {c["hsn_code"]: [r["gst_rate_pct"] for r in c["rates"]] for c in got["data"]["codes"]}

    assert on("2026-01-01") == {"7214": [18.0], "998221": [18.0]}
    assert on("2021-01-01") == {"998221": [12.0]}, "a code with nothing recorded for the day is left out, never answered"
    assert client.get("/api/firm-hsn-rate-history/resolve?codes=,&as_of=2026-01-01").json()["data"] == {"codes": []}


def test_another_firms_rates_are_not_offered(client):
    lid = _add_library_code(client, "7214")
    client.post("/api/firm-hsn-rate-history/", json={"firm_hsn_library_id": lid, **NEW})
    stores.FIRM_HSN_LIBRARY[0]["firm_id"] = stores.FIRM_HSN_RATE_HISTORY[0]["firm_id"] = "firm-other"
    assert client.get("/api/firm-hsn-rate-history/resolve?codes=7214&as_of=2026-01-01").json()["data"] == {"codes": []}


# ── Validation (CA-entered, never auto-computed) ───────────────────────────────

def test_rejects_rate_out_of_range(client):
    lid = _add_library_code(client)
    r = client.post("/api/firm-hsn-rate-history/", json={
        "firm_hsn_library_id": lid, "gst_rate_pct": 150.0, "effective_from": "2025-09-22",
    })
    assert r.status_code == 422


def test_rejects_effective_to_before_effective_from(client):
    lid = _add_library_code(client)
    r = client.post("/api/firm-hsn-rate-history/", json={
        "firm_hsn_library_id": lid, "gst_rate_pct": 18.0,
        "effective_from": "2025-09-22", "effective_to": "2025-01-01",
    })
    assert r.status_code == 422


def test_rejects_invalid_supply_type(client):
    lid = _add_library_code(client)
    r = client.post("/api/firm-hsn-rate-history/", json={
        "firm_hsn_library_id": lid, "gst_rate_pct": 18.0,
        "effective_from": "2025-09-22", "supply_type": "wrong",
    })
    assert r.status_code == 422


def test_delete_removes_a_mistaken_entry(client):
    lid = _add_library_code(client)
    hid = client.post("/api/firm-hsn-rate-history/", json={
        "firm_hsn_library_id": lid, "gst_rate_pct": 18.0, "effective_from": "2025-09-22",
    }).json()["data"]["id"]
    client.delete(f"/api/firm-hsn-rate-history/{hid}")
    assert client.get(f"/api/firm-hsn-rate-history/?firm_hsn_library_id={lid}").json()["data"] == []
