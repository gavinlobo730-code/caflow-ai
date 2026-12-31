"""A GSTR-1's outstanding amendments are worked out from its own registration's filed returns (POST-B-091:
`services/gst_amendment_service.outstanding_amendments`).

THE RULES UNDER TEST
    * the earlier filed returns asked about are the registration's own: a second registration's amendments come from its own filed
      GSTR-1s, and the main registration's from its own (a filed return naming no GSTIN is the main one's);
    * each earlier return is rebuilt for that same registration (`gstr1_exceptions` is asked with its GSTIN), in the pool's threads too;
    * the routes pass the registration through.
"""
from __future__ import annotations

import pytest

import services.gst_amendment_service as amend
from tests.e2e_harness import FakeDB

FIRM, CLIENT = "FIRM-AM", "CLI-AM"
MAIN, KA = "27AAAAA0000A1Z2", "29AAAAA0000A1Z5"


@pytest.fixture
def db():
    d = FakeDB()
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": MAIN, "state_code": "27"})
    d.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": CLIENT, "gstin": KA, "state_code": "29",
                                        "registration_type": "regular", "filing_frequency": "monthly", "deleted_at": None})
    for period, gstin in (("042025", KA), ("052025", MAIN), ("032025", None)):
        d.seed("gstr1_returns", {"firm_id": FIRM, "client_id": CLIENT, "period": period, "gstin": gstin, "status": "submitted",
                                 "payload_json": {}})
    return d


@pytest.mark.parametrize("parallel", [1, 4], ids=["one-at-a-time", "in-the-pool"])
def test_each_registrations_amendments_come_from_its_own_filed_returns(db, monkeypatch, parallel):
    asked = []
    monkeypatch.setattr(amend, "_MAX_PARALLEL_REBUILDS", parallel)
    monkeypatch.setattr(amend, "_prime_reads", lambda *a, **k: None)
    monkeypatch.setattr(amend, "gstr1_exceptions",
                        lambda _db, _firm, _client, period, gstin=None: asked.append((period, gstin)) or {"status": "ok", "clean": True})
    amend.outstanding_amendments(db, FIRM, CLIENT, "062025", gstin=KA, annual_returns_filed={})
    assert asked == [("042025", KA)]
    asked.clear()
    amend.outstanding_amendments(db, FIRM, CLIENT, "062025", annual_returns_filed={})
    assert sorted(asked) == [("032025", MAIN), ("052025", MAIN)], "the main registration's own, and the one that named none"


def test_the_routes_pass_the_registration_through():
    import inspect
    from services.gst_from_books import books_returns
    from services.gst_workspace import gstr1_desk
    assert "gstin=base.get(\"gstin\")" in inspect.getsource(books_returns._with_outstanding_amendments)
    assert "gstin=gstin" in inspect.getsource(gstr1_desk.gstr1_outstanding_amendments)
