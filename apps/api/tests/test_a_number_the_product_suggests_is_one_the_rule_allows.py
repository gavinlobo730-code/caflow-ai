"""A number the product suggests for a document is one it will accept (POST-A-980).

CGST Rule 46(b) allows a tax invoice's serial number sixteen characters, and Rule 52(b) and Rule 50(b) word their own limb the same way.
The two documents of a reverse-charge purchase were suggested `RCM-SI/2026-27/001` and `RCM-PV/2026-27/001`, eighteen characters each, and
the issue then refused them: nobody could issue either document without typing a number of their own. The advance vouchers' heads fit.
"""
from __future__ import annotations

import pytest

from domain.gst import advance_vouchers, rcm_documents
from domain.gst.invoice_series import format_number, format_violation
from services import advance_voucher_service, rcm_document_service
from tests.e2e_harness import FakeDB

FIRM, CLIENT = "F1", "C1"
REVERSE_CHARGE = [(rcm_document_service, "rcm_documents", kind) for kind in rcm_documents.DEFAULT_PREFIX_FOR_KIND]
ADVANCES = [(advance_voucher_service, "advance_vouchers", kind) for kind in advance_vouchers.PREFIX_FOR_KIND]


def _suggested(service, db, kind: str) -> str:
    if service is advance_voucher_service:
        return service._suggested_number(db, FIRM, CLIENT, kind, "2026-06-10")
    return service.suggest_number(db, firm_id=FIRM, client_id=CLIENT, kind=kind, document_date="2026-06-10")


@pytest.mark.parametrize("service, table, kind", REVERSE_CHARGE + ADVANCES)
def test_the_number_suggested_is_never_one_the_issue_refuses(service, table, kind, monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(advance_voucher_service, "privileged_for", lambda _db: db)
    first = _suggested(service, db, kind)
    assert format_violation(first) is None, first
    db.seed(table, {"firm_id": FIRM, "client_id": CLIENT, "kind": kind, "document_no": first})
    second = _suggested(service, db, kind)
    assert second != first and format_violation(second) is None
    # and a busy year: the thousandth number is a digit longer
    db.seed(table, {"firm_id": FIRM, "client_id": CLIENT, "kind": kind, "document_no": first.rsplit("/", 1)[0] + "/999"})
    busy = _suggested(service, db, kind)
    assert busy.endswith("1000") and format_violation(busy) is None, busy


def test_the_heads_are_all_different_so_no_two_documents_share_a_series():
    heads = [h.rstrip("/") for h in (*rcm_documents.DEFAULT_PREFIX_FOR_KIND.values(), *advance_vouchers.PREFIX_FOR_KIND.values())]
    assert len(set(heads)) == len(heads) == 4


def test_PREMISE_the_old_head_is_refused():
    settings = rcm_document_service._series_settings(rcm_documents.KIND_SELF_INVOICE)
    old = format_number(type(settings)(**{**vars(settings), "prefix": "RCM-SI"}), "2026-27", 1)
    assert old == "RCM-SI/2026-27/001" and "sixteen" in (format_violation(old) or "")
