"""What the reports that read a client's bills do with one an Input Service Distributor received (POST-B-102: `client_gst_registration_service.distributors_of`, `domain/gst/isd.py`).

THE RULES UNDER TEST
    * a distributor has no GSTR-2B (its statement is FORM GSTR-6A) and claims nothing in a GSTR-3B, so its bills are not on the section 16(4) list or among the suppliers paid without
      credit, are not counted as bills nobody compared, and how many were set apart is said;
    * under Rule 37 its unpaid bills stay on the list, and it is said that each registration given their credit gives back its own part (CBIC Circular 260/06/2026-GST, clarification 2);
    * the distributor's own month says when purchases of it came from the client's old books, which are no bills here to share.
"""
from __future__ import annotations

from datetime import date

import pytest

from domain.gst import isd
from services import client_gst_registration_service, paid_without_credit_service
from tests import _isd_books as books
from tests import test_rule37_report as rule37
from tests import test_the_16_4_radar_dates_the_credit_that_is_not_yet_claimed as rig
from tests.e2e_harness import FakeDB

DISTRIBUTOR, KARNATAKA = "27AAPFU0939F2ZU", "29AAPFU0939F1ZR"
ONE_APART = isd.not_compared_here(1)


def _registration(gstin, kind, firm=rig.FIRM, client=rig.CLIENT, **more):
    return {"id": f"reg-{gstin}", "firm_id": firm, "client_id": client, "gstin": gstin, "state_code": gstin[:2], "registration_type": kind, "filing_frequency": "monthly", "deleted_at": None, **more}


@pytest.fixture
def world():
    store = rig._world([rig._bill("b1", "NOT-FILED", "2026-05-05"), rig._bill("b2", "TO-THE-ISD", "2026-05-06", registration_gstin=DISTRIBUTOR)])
    store["client_gst_registrations"] = [_registration(DISTRIBUTOR, "input_service_distributor"), _registration(KARNATAKA, "regular")]
    rig._reconcile(store, "052026", [])
    return store


def test_the_section_16_4_list_leaves_out_a_distributors_bill_and_says_so(world):
    out, _db = rig._radar(world, as_of=date(2026, 10, 1))
    assert rig._labels(out) == ["NOT-FILED"] and out["not_assessed_count"] == 0
    assert ONE_APART in out["notes"] and "GSTR-6" in ONE_APART and "is not on this list" in ONE_APART
    # The same bill under an ordinary registration is judged with the rest, as before, and nothing is said of a distributor.
    world["client_gst_registrations"][0]["registration_type"] = "regular"
    out, _db = rig._radar(world, as_of=date(2026, 10, 1))
    assert sorted(rig._labels(out)) == ["NOT-FILED", "TO-THE-ISD"] and not any("Input Service Distributor" in n for n in out["notes"])


def test_a_bill_paid_by_the_distributor_is_not_a_supplier_paid_without_credit(world):
    for bill in ("b1", "b2"):
        world.setdefault("purchase_payments", []).append({"id": f"p-{bill}", "firm_id": rig.FIRM, "purchase_bill_id": bill, "payment_date": "2026-06-15", "amount_paise": 1_18_000, "is_reversed": False})
    out = paid_without_credit_service.for_year(rig._DB(world), rig.FIRM, rig.CLIENT, "2026-27", as_of=date(2026, 10, 1))
    assert [b["bill_no"] for s in out["suppliers"] for b in s["bills"]] == ["NOT-FILED"] and out["notes"] == [ONE_APART]


def test_a_client_with_no_distributor_pays_for_no_second_read_of_its_bills(world):
    world["client_gst_registrations"] = [_registration(KARNATAKA, "regular"), _registration(DISTRIBUTOR, "input_service_distributor", deleted_at="2026-05-01T00:00:00+00:00"),
                                         _registration("24AAPFU0939F1ZX", "input_service_distributor", client="somebody-else")]
    assert client_gst_registration_service.distributors_of(rig._DB(world), rig.FIRM, rig.CLIENT) == [], "one removed, or another client's, is not this client's"
    out, _db = rig._radar(world, as_of=date(2026, 10, 1))
    assert not any("Input Service Distributor" in n for n in out["notes"])


def test_rule_37_says_each_office_gives_back_its_own_part():
    db = FakeDB()

    def received_under(gstin, number, **tax):
        rule37._bill(db, number, **tax)["registration_gstin"] = gstin

    for row in (_registration(DISTRIBUTOR, "input_service_distributor", rule37.FIRM, rule37.CLIENT), _registration(KARNATAKA, "regular", rule37.FIRM, rule37.CLIENT)):
        db.seed("client_gst_registrations", row)
    received_under(None, "PLAIN")
    received_under(KARNATAKA, "BENGALURU", cgst=0, sgst=0, igst=18_000_00)
    assert rule37._report(db)["bill_count"] == 2 and rule37._report(db)["shared_out_note"] is None
    received_under(DISTRIBUTOR, "TO-THE-ISD")
    out = rule37._report(db)
    assert out["bill_count"] == 3 and out["shared_out_note"] == isd.each_gives_back_its_own(1), "the bill stays on the list: the credit is still to be given back"
    assert "1 of these bills was received by an Input Service Distributor. Each registration" in out["shared_out_note"]


def test_a_distributors_month_says_what_the_old_books_hold(monkeypatch):
    db = books.a_client_with_a_distributor(monkeypatch)
    assert books.month(db)["old_books_note"] is None
    db.seed("carried_over_vouchers", {"firm_id": books.FIRM, "client_id": books.CLIENT, "voucher_date": "2026-05-12", "base_type": "Purchase", "total_paise": 1_18_000})
    said = books.month(db)["old_books_note"]
    assert said.startswith("1 purchase voucher of this time came from the client's old books") and said.endswith("from the old books.")
    assert books.month(db, books.JUNE)["old_books_note"] is None
