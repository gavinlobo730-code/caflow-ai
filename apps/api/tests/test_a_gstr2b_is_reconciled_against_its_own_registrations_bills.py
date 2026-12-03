"""A GSTR-2B is matched against the bills received under the registration it is for, and each registration keeps its own
reconciliation for a month (POST-B-091: `services/gst_2b_reconciliation_service.py`, migration 794).

THE RULES UNDER TEST
    * a 2B for a second registration is matched against that registration's bills alone: the main registration's bill is neither
      matched nor reported missing from it;
    * the main registration's 2B for the same month does not replace the second's, and each is read back for its own registration;
    * the return build for a registration reads its own 2B (was it reconciled, and when).
"""
from __future__ import annotations

import pytest

import services.gst_2b_reconciliation_service as recon
import services.gst_registration_scope as scope
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT, PERIOD = "FIRM-2B", "CLI-2B", "062025"
MAIN, KA, SUPPLIER = "27AAAAA0000A1Z2", "29AAAAA0000A1Z5", "27AAACB1234B1ZM"


def _bill(no, gstin=None):
    return {"firm_id": FIRM, "client_id": CLIENT, "vendor_id": "VEND", "registration_gstin": gstin, "bill_no": no,
            "bill_date": "2025-06-10", "status": "received", "taxable_amount_paise": 100_000, "cgst_paise": 9_000,
            "sgst_paise": 9_000, "igst_paise": 0, "is_opening": False, "deleted_at": None}


def _raw(recipient, number):
    return {"data": {"gstin": recipient, "rtnprd": PERIOD, "gendt": "14-07-2025", "docdata": {"b2b": [
        {"ctin": SUPPLIER, "trdnm": "Supplier", "supfildt": "10-07-2025",
         "inv": [{"inum": number, "dt": "10-06-2025", "val": 1180.0, "itcavl": "Y",
                  "items": [{"num": 1, "rt": 18.0, "txval": 1000.0, "cgst": 90.0, "sgst": 90.0, "igst": 0}]}]}]}}}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [recon])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": MAIN, "state_code": "27"})
    d.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": CLIENT, "gstin": KA, "state_code": "29",
                                        "registration_type": "regular", "filing_frequency": "monthly", "deleted_at": None})
    d.seed("vendors", {"id": "VEND", "firm_id": FIRM, "client_id": CLIENT, "name": "Supplier", "gstin": SUPPLIER})
    d.seed("purchase_bills", _bill("MH-1"))
    d.seed("purchase_bills", _bill("KA-1", KA))
    return d


def _statuses(result):
    return sorted((m.get("status"), m.get("bill_no") or m.get("document_number") or "") for m in result["matches"])


def test_a_second_registrations_2b_is_matched_against_its_own_bills(db):
    out = recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD, raw=_raw(KA, "KA-1"))
    numbers = {m.get("bill_no") for m in out["matches"] if m.get("bill_no")}
    assert numbers == {"KA-1"}, "the main registration's bill is neither matched nor missing from the Karnataka 2B"
    assert not any(m.get("bill_no") == "MH-1" for m in out["matches"])


def test_each_registration_keeps_its_own_reconciliation_for_the_month(db):
    recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD, raw=_raw(KA, "KA-1"))
    recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD, raw=_raw(MAIN, "MH-1"))
    ka = recon.read_reconciliation(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD, gstin=KA)
    main = recon.read_reconciliation(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD)
    assert ka["reconciled"] and ka["gstin"] == KA and [r["invoice_number"] for r in ka["records"]] == ["KA-1"]
    assert main["reconciled"] and main["gstin"] == MAIN and [r["invoice_number"] for r in main["records"]] == ["MH-1"]
    recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD, raw=_raw(MAIN, "MH-1"))
    assert recon.read_reconciliation(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD, gstin=KA)["record_count"] == 1


def test_a_return_for_a_registration_reads_its_own_2b(db):
    recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD, raw=_raw(KA, "KA-1"))
    with scope.for_gstin(db, FIRM, CLIENT, KA):
        assert recon.was_reconciled(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD)
        assert PERIOD in recon.reconciled_at_by_period(db, firm_id=FIRM, client_id=CLIENT)
    with scope.for_gstin(db, FIRM, CLIENT, MAIN):
        assert not recon.was_reconciled(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD), "the main registration has no 2B yet"
        assert PERIOD not in recon.reconciled_at_by_period(db, firm_id=FIRM, client_id=CLIENT)
